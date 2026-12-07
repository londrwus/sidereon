"""Autopilot (docs/PLATFORM_V3.md): rules that watch the portfolio and turn into notifications and prepared quotes.

Never trades: `prepare_protection` only computes a HedgeQuote and links the notification to the plan step; the user
reviews and signs in the hedge ticket.

Triggers: odds_above / odds_below (indexed market YES probability vs a threshold), odds_move (points over a window),
bad_case_below (p5 - start of the session's portfolio, same simulation as the plan) and schedule (every day / week at
an hour, UTC; weekday 0 = Sunday). A condition rule fires at most once per 24 h; a schedule once per due slot after
the rule was created. Rules are evaluated on POST /autopilot/run and lazily inside GET /notifications when the
session's last run is older than 10 minutes.

Auto rules (source 'auto'): a session with holdings gets one weekly check-up, plus one odds rule per 'watch' event
with a watch level (app/services/materiality.py): odds_above / odds_below at that level (the event's bad side),
prepare_protection + notify. They follow the analysis: on every rebuild auto rules are created, moved or removed;
user-made rules are never touched. An auto rule the user deletes or re-targets is not recreated for that event.

Proportion: auto rules and materiality notify only when an event's tier goes up (quiet -> watch -> act). Hysteresis:
the tier only drops back after the odds moved >= 3 points from where we last notified, and the same tier is not
notified again within 24 h.
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import TypeAdapter

from app.core.cache import cached
from app.core.db import Database, NotificationRow, RuleRow, get_db, new_id
from app.domain.models import (
    AppNotification,
    AutopilotRule,
    AutopilotRuleInput,
    AutopilotRulePatch,
    AutopilotRunResult,
    BadCaseTrigger,
    HedgeQuoteRequest,
    Market,
    NotificationAction,
    OddsLevelTrigger,
    OddsMoveTrigger,
    RuleTrigger,
    ScheduleTrigger,
)
from app.services.plan import bad_side, k_usd, short_event, usd

log = logging.getLogger(__name__)

MAX_RULES = 20
MAX_AUTO_ODDS = 4
WIGGLE = 0.03  # a tier drops back only after the odds moved this far from where we last notified
TIER_RANK = {"quiet": 0, "watch": 1, "act": 2}
RUN_EVERY = timedelta(minutes=10)
COOLDOWN = timedelta(hours=24)
QUOTE_TIMEOUT = 8.0
CHECKUP_TIMEOUT = 4.0
BAD_CASE_TTL = 300
WEEKDAYS = ("Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday")
ODDS = ("odds_above", "odds_below", "odds_move")
ICONS = {"odds_above": "bell-ringing", "odds_below": "bell-ringing", "odds_move": "trend-down",
         "bad_case_below": "shield-warning", "schedule": "calendar-check"}
_TRIGGER = TypeAdapter(RuleTrigger)


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(d: datetime) -> str:
    return d.astimezone(UTC).isoformat()


def _parse(s: str | None) -> datetime | None:
    if not s:
        return None
    d = datetime.fromisoformat(s)
    return d if d.tzinfo else d.replace(tzinfo=UTC)


def _js_weekday(d: datetime) -> int:
    return d.isoweekday() % 7  # 0 = Sunday, like Date.getDay()


def last_slot(t: ScheduleTrigger, now: datetime) -> datetime:
    """The most recent due time <= now."""
    d = now.replace(hour=t.hour, minute=0, second=0, microsecond=0)
    if t.every == "day":
        return d if d <= now else d - timedelta(days=1)
    wd = 1 if t.weekday is None else t.weekday
    d -= timedelta(days=(_js_weekday(now) - wd) % 7)
    return d if d <= now else d - timedelta(days=7)


def next_slot(t: ScheduleTrigger, now: datetime) -> datetime:
    return last_slot(t, now) + timedelta(days=1 if t.every == "day" else 7)


def _pct(p: float) -> str:
    return f"{round(p * 100)}%"


class AutopilotServiceImpl:
    def __init__(self, container: Any) -> None:
        self.c = container
        self._locks: dict[str, asyncio.Lock] = {}
        self._synced: dict[str, tuple[str, float]] = {}  # session -> analysis stamp of the last auto-rule sync
        self._bg: set[asyncio.Task] = set()
        self._listening = False

    @property
    def db(self) -> Database:
        return getattr(self.c, "db", None) or get_db()

    def _lock(self, session: str) -> asyncio.Lock:
        if len(self._locks) > 2000:
            self._locks = {k: v for k, v in self._locks.items() if v.locked()}
        return self._locks.setdefault(session, asyncio.Lock())

    # -------------------------------------------------------------------------------- data helpers
    async def _market(self, market_id: str, ctx: dict[str, Any] | None = None) -> Market | None:
        ctx = ctx if ctx is not None else {}
        cache = ctx.setdefault("markets", {})
        if market_id in cache:
            return cache[market_id]
        idx = self.c.market_index
        m = idx.get_cached(market_id) if hasattr(idx, "get_cached") else None
        if m is None:
            try:
                m = await idx.get(market_id)
            except Exception:
                log.warning("autopilot: market %s lookup failed", market_id, exc_info=True)
                m = None
        cache[market_id] = m
        return m

    async def _bad_case(self, session: str, horizon: int, ctx: dict[str, Any] | None = None) -> float | None:
        """p5 - start of the session's portfolio over `horizon` days (same inputs and seed as /risk/simulate)."""
        ctx = ctx if ctx is not None else {}
        cache = ctx.setdefault("bad", {})
        if horizon in cache:
            return cache[horizon]
        try:
            a = await self.c.risk.analysis(session, fast=True)
        except Exception:
            log.warning("autopilot: analysis failed", exc_info=True)
            cache[horizon] = None
            return None
        if not a.holdings or a.total <= 0:
            cache[horizon] = None
            return None
        risk = self.c.risk

        async def compute() -> float:
            from app.services.risk import SIM_PATHS, SIM_SEED, STUDENT_T_DF

            inp = risk.sim_inputs(a, horizon)
            inp.pop("events")
            out = await asyncio.to_thread(risk.engine.run, **inp, paths=SIM_PATHS, seed=SIM_SEED,
                                          student_t_df=STUDENT_T_DF)
            return round(float(out["percentiles"]["p5"]) - a.total, 2)

        value = await cached(f"autopilot:bad:{a.key}:{getattr(a, 'bets_tag', '')}:{horizon}", BAD_CASE_TTL, compute)
        cache[horizon] = value
        return value

    def _subject(self, trigger: Any, market: Market | None, max_chars: int = 24) -> str:
        if getattr(trigger, "market_title", None):
            return str(trigger.market_title)
        return short_event(market.question, max_chars) if market else "This event"

    # -------------------------------------------------------------------------------- decoration
    async def _decorate(self, session: str, row: RuleRow, ctx: dict[str, Any]) -> AutopilotRule:
        t = _TRIGGER.validate_python(json.loads(row.trigger_json))
        actions = json.loads(row.actions_json)
        image = None
        if isinstance(t, OddsLevelTrigger | OddsMoveTrigger):
            m = await self._market(t.market_id, ctx)
            subject = self._subject(t, m)
            status = f"NOW {_pct(m.prob_yes)}" if m else "—"
            image = m.image if m else None
            if isinstance(t, OddsLevelTrigger):
                label = f"{subject} {'>' if t.type == 'odds_above' else '<'} {_pct(t.threshold)}"
            else:
                label = f"{subject} moves {t.points:g} pts"
        elif isinstance(t, BadCaseTrigger):
            label = f"Bad case worse than {k_usd(t.usd)}"
            bad = await self._bad_case(session, t.horizon_days, ctx)
            status = "—" if bad is None else k_usd(bad).upper()
        else:
            hh = f"{t.hour:02d}"
            label = f"Every {WEEKDAYS[1 if t.weekday is None else t.weekday]} {hh}:00" if t.every == "week" \
                else f"Every day {hh}:00"
            d = next_slot(t, _now())
            status = f"{d.strftime('%a')} {d.day} {d.strftime('%b')}".upper()
        if t.type == "schedule":
            action_label = "WEEKLY CHECK-UP" if t.every == "week" else "DAILY CHECK-UP"
        else:
            action_label = " · ".join("PREPARE COVER" if a == "prepare_protection" else "NOTIFY" for a in actions) \
                or "NOTIFY"
        return AutopilotRule(
            id=row.id, enabled=row.enabled, trigger=t, actions=actions, label=label, action_label=action_label,
            status=status, icon=ICONS[t.type], image=image, created_at=_parse(row.created_at) or _now(),
            last_checked_at=_parse(row.last_checked_at), last_fired_at=_parse(row.last_fired_at),
            source="auto" if row.id in (ctx.get("auto") or {}) else "user",
        )

    # -------------------------------------------------------------------------------- validation
    async def _validate(self, trigger: Any, actions: list[str] | None) -> list[str]:
        if trigger.type in ODDS and await self._market(trigger.market_id) is None:
            raise LookupError(f"unknown market {trigger.market_id}")
        out = list(dict.fromkeys(actions or ["notify"]))
        if trigger.type not in ODDS:  # a quote needs an event: other triggers only notify
            out = [a for a in out if a != "prepare_protection"]
        return out or ["notify"]

    # -------------------------------------------------------------------------------- seeding
    async def _ensure_seeded(self, session: str) -> None:
        """First use of a session with holdings: the weekly check-up (auto) and a first check-up notification; the
        auto odds rules follow from the analysis (_sync_auto)."""
        flag = f"autopilot:seeded:{session}"
        db = self.db
        if db.get_meta(flag):
            return
        try:
            portfolio = await self.c.portfolio.get_portfolio(session)
        except Exception:  # noqa: BLE001
            return
        if not any(h.value_usd > 0 and h.asset_class != "prediction" for h in portfolio.holdings):
            return
        now = _now()
        weekly = RuleRow(id=new_id("rule"), session=session, trigger_json=ScheduleTrigger(
            type="schedule", every="week", weekday=1, hour=8).model_dump_json(), actions_json=json.dumps(["notify"]),
            enabled=True, created_at=_iso(now))
        db.autopilot.add(weekly)
        auto = self._auto(session)
        auto["rules"][weekly.id] = {"kind": "schedule", "market_id": None}
        self._save_auto(session, auto)
        db.notifications.add_many([NotificationRow(
            id=new_id("ntf"), session=session, kind="checkup", title="Your first check-up is ready",
            caption="YOUR PLAN · TAP TO REVIEW", action_json=json.dumps({"type": "open_plan", "label": "Open"}),
            created_at=_iso(now))])
        db.set_meta(flag, _iso(now).encode())
        db.set_meta(f"autopilot:last_run:{session}", _iso(now).encode())

    async def _prepare_session(self, session: str) -> None:
        """Under the session lock: seed once, then bring the auto rules up to date with the analysis."""
        await self._ensure_seeded(session)
        await self._maybe_sync(session)

    # -------------------------------------------------------------------------------- auto rules
    def _meta_json(self, key: str) -> dict:
        raw = self.db.get_meta(key)
        if not raw:
            return {}
        try:
            v = json.loads(bytes(raw).decode())
        except ValueError:
            return {}
        return v if isinstance(v, dict) else {}

    def _auto(self, session: str) -> dict:
        """{"rules": {rule_id: {"kind": "odds"|"schedule", "market_id"}}, "dismissed": [market_id], "synced": bool}"""
        v = self._meta_json(f"autopilot:auto:{session}")
        v.setdefault("rules", {})
        v.setdefault("dismissed", [])
        v.setdefault("synced", False)
        return v

    def _save_auto(self, session: str, v: dict) -> None:
        self.db.set_meta(f"autopilot:auto:{session}", json.dumps(v).encode())

    def _forget_auto(self, session: str, rule_id: str) -> None:
        """A user deleted or re-targeted an auto rule: it is theirs now (or gone) and its event is not re-added."""
        auto = self._auto(session)
        info = auto["rules"].pop(rule_id, None)
        if info is None:
            return
        if info.get("market_id") and info["market_id"] not in auto["dismissed"]:
            auto["dismissed"].append(info["market_id"])
        self._save_auto(session, auto)

    def _listen(self) -> None:
        """Re-sync auto rules whenever a background analysis rebuild lands."""
        if self._listening:
            return
        self._listening = True
        listeners = getattr(self.c.risk, "rebuild_listeners", None)
        if listeners is not None:
            listeners.append(self._on_rebuild)

    def _on_rebuild(self, session: str) -> None:
        if not self.db.get_meta(f"autopilot:seeded:{session}"):
            return

        async def go() -> None:
            async with self._lock(session):
                await self._maybe_sync(session)

        task = asyncio.create_task(go())
        self._bg.add(task)
        task.add_done_callback(self._bg.discard)

    async def _maybe_sync(self, session: str) -> None:
        """Sync auto rules when the session's analysis changed since the last sync (or was never synced)."""
        if not self.db.get_meta(f"autopilot:seeded:{session}"):
            return
        self._listen()
        try:
            a = await self.c.risk.analysis(session, fast=True)
        except Exception:
            log.warning("autopilot: auto rules not synced, analysis failed", exc_info=True)
            return
        stamp = (a.key, round(float(a.built_at), 3))
        if self._synced.get(session) == stamp:
            return
        try:
            self._sync_auto(session, a)
        except Exception:
            log.warning("autopilot: auto rule sync failed", exc_info=True)
            return
        self._synced[session] = stamp

    def _sync_auto(self, session: str, a: Any) -> None:
        """Create / move / remove the auto odds rules from the analysis' materiality, and note tier changes."""
        from app.services.monitor import mat_level, mat_tier, materiality_for

        mats = materiality_for(a)
        if not mats:  # materiality unavailable: keep what we have (no watch levels to sync to)
            return
        db = self.db
        auto = self._auto(session)
        first = not auto["synced"]
        now = _now()
        events = {e.market.id: e for e in a.events if not e.mechanical}

        def up_side(mid: str) -> bool:
            return str(getattr(mats[mid], "bad_side", None) or bad_side(events[mid])) == "yes"

        desired: dict[str, OddsLevelTrigger] = {}
        ranked = sorted((mid for mid in events if mid in mats),
                        key=lambda mid: -float(getattr(mats[mid], "loss_share", 0.0) or 0.0))
        for mid in ranked:
            level = mat_level(mats[mid])
            if mat_tier(mats[mid]) != "watch" or level is None or mid in auto["dismissed"]:
                continue
            desired[mid] = OddsLevelTrigger(type="odds_above" if up_side(mid) else "odds_below", market_id=mid,
                                            threshold=round(min(max(level, 0.01), 0.99), 2))
            if len(desired) >= MAX_AUTO_ODDS:
                break
        rows = {r.id: r for r in db.autopilot.list(session)}
        for rid, info in list(auto["rules"].items()):
            row = rows.get(rid)
            if row is None:
                auto["rules"].pop(rid)
                continue
            if info.get("kind") != "odds":
                continue
            mid = info.get("market_id")
            want = desired.pop(mid, None)
            if want is not None:
                cur = json.loads(row.trigger_json)
                if cur.get("type") != want.type or abs(float(cur.get("threshold", -1)) - want.threshold) >= 0.005:
                    row.trigger_json = want.model_dump_json()
                    db.autopilot.update(row)
            elif mid in mats and mat_tier(mats[mid]) == "act":
                continue  # it crossed its level: the rule stays so its hysteresis holds
            else:
                db.autopilot.delete(session, rid)
                auto["rules"].pop(rid)
        for k, (mid, trig) in enumerate(desired.items()):
            if db.autopilot.count(session) >= MAX_RULES:
                break
            row = RuleRow(id=new_id("rule"), session=session, trigger_json=trig.model_dump_json(),
                          actions_json=json.dumps(["prepare_protection", "notify"]), enabled=True,
                          created_at=_iso(now + timedelta(microseconds=k + 1)))
            db.autopilot.add(row)
            auto["rules"][row.id] = {"kind": "odds", "market_id": mid}
        auto["synced"] = True
        self._save_auto(session, auto)

        notes: list[NotificationRow] = []
        tiers = self._tiers(session)
        for mid, ev in events.items():
            if mid not in mats:
                continue
            t, p = mat_tier(mats[mid]), float(ev.market.prob_yes)
            if first or mid not in tiers and t == "quiet":  # the first look sets the baseline silently
                tiers[mid] = {"tier": t, "n_tier": t, "n_at": None, "n_p": p}
                continue
            if self._observe(tiers, mid, t, p, now):
                notes.append(self._tier_note(session, ev.market, t, mat_level(mats[mid]), up_side(mid), now))
        self._save_tiers(session, tiers)
        db.notifications.add_many(notes)
        self._to_wallet(session, [n for n in notes if n.kind == "trigger"])  # tier notes: 'trigger' = act
        self._to_chat(session, [n for n in notes if n.kind == "trigger"])

    def _to_wallet(self, session: str, acts: list[NotificationRow]) -> None:
        """Act-tier items only (watch / quiet never leave the app) go on to the session's opted-in Solflare wallets."""
        if not acts:
            return
        try:
            from app.services.notify_solflare import solflare_notifier

            solflare_notifier(self.c).forward(session, acts)
        except Exception:
            log.warning("autopilot: wallet alert not forwarded", exc_info=True)

    def _to_chat(self, session: str, rows: list[NotificationRow]) -> None:
        """Act items and check-ups go on to the session's linked Telegram / WhatsApp chats ('info' stays in the app)."""
        if not rows:
            return
        try:
            from app.services.notify_chat import chat_notifier

            chat_notifier(self.c).forward(session, rows)
        except Exception:
            log.warning("autopilot: chat alert not forwarded", exc_info=True)

    def _tiers(self, session: str) -> dict:
        """market_id -> {"tier", "n_tier" (last notified tier), "n_at", "n_p" (odds when notified)}."""
        return self._meta_json(f"autopilot:tiers:{session}")

    def _save_tiers(self, session: str, tiers: dict) -> None:
        if len(tiers) > 200:
            tiers = dict(list(tiers.items())[-200:])
        self.db.set_meta(f"autopilot:tiers:{session}", json.dumps(tiers).encode())

    @staticmethod
    def _observe(tiers: dict, mid: str, tier: str, p: float, now: datetime) -> bool:
        """Record an event's tier; True when it went up and should be notified. Hysteresis: a tier drops only once
        the odds moved >= 3 points from where we last notified; the same tier is not notified twice within 24 h."""
        st = tiers.setdefault(mid, {"tier": "quiet", "n_tier": "quiet", "n_at": None, "n_p": None})
        cur = st.get("tier") or "quiet"
        if TIER_RANK[tier] < TIER_RANK[cur]:
            if st.get("n_p") is None or abs(p - float(st["n_p"])) >= WIGGLE - 1e-9:
                st["tier"] = tier
            return False
        if TIER_RANK[tier] == TIER_RANK[cur]:
            return False
        st["tier"] = tier
        last = _parse(st.get("n_at"))
        fire = TIER_RANK[tier] > TIER_RANK[st.get("n_tier") or "quiet"] or last is None or now - last >= COOLDOWN
        if fire:
            st.update(n_tier=tier, n_at=_iso(now), n_p=p)
        return fire

    def _tier_note(self, session: str, m: Market, tier: str, level: float | None, up: bool,
                   now: datetime) -> NotificationRow:
        subject = short_event(m.question, 22)
        if tier == "watch":
            title = f"Now watching: {subject}"
            caption = (f"ODDS {_pct(m.prob_yes)} · WE'LL FLAG {'ABOVE' if up else 'BELOW'} {_pct(level)}"
                       if level is not None else f"ODDS {_pct(m.prob_yes)} · NOTHING TO DO YET")
            kind = "info"
        else:
            title = f"{subject} at {_pct(m.prob_yes)}"
            caption = "WORTH A LOOK · SEE YOUR PLAN"
            kind = "trigger"
        return NotificationRow(id=new_id("ntf"), session=session, kind=kind, title=title, caption=caption,
                               image=m.image, created_at=_iso(now),
                               action_json=json.dumps({"type": "open_market", "market_id": m.id, "label": "Open"}))

    # -------------------------------------------------------------------------------- rules CRUD
    async def list_rules(self, session: str) -> list[AutopilotRule]:
        async with self._lock(session):
            await self._prepare_session(session)
        ctx: dict[str, Any] = {"auto": self._auto(session)["rules"]}
        return [await self._decorate(session, r, ctx) for r in self.db.autopilot.list(session)]

    async def create_rule(self, session: str, req: AutopilotRuleInput) -> AutopilotRule:
        async with self._lock(session):
            await self._ensure_seeded(session)
            if self.db.autopilot.count(session) >= MAX_RULES:
                raise ValueError(f"at most {MAX_RULES} rules")
            actions = await self._validate(req.trigger, req.actions)
            row = RuleRow(id=new_id("rule"), session=session, trigger_json=req.trigger.model_dump_json(),
                          actions_json=json.dumps(actions), enabled=req.enabled, created_at=_iso(_now()))
            self.db.autopilot.add(row)
        return await self._decorate(session, row, {"auto": self._auto(session)["rules"]})

    async def update_rule(self, session: str, rule_id: str, patch: AutopilotRulePatch) -> AutopilotRule:
        async with self._lock(session):
            row = self.db.autopilot.get(session, rule_id)
            if row is None:
                raise LookupError(f"unknown rule {rule_id}")
            fields = patch.model_fields_set
            trigger = patch.trigger if "trigger" in fields and patch.trigger is not None \
                else _TRIGGER.validate_python(json.loads(row.trigger_json))
            actions = patch.actions if "actions" in fields and patch.actions is not None else json.loads(row.actions_json)
            actions = await self._validate(trigger, actions)
            if "trigger" in fields and patch.trigger is not None:
                if trigger.model_dump_json() != row.trigger_json:
                    self._forget_auto(session, rule_id)  # re-targeted: the user's rule now
                row.trigger_json = trigger.model_dump_json()
                row.last_fired_at = None  # a new condition starts fresh
            row.actions_json = json.dumps(actions)
            if "enabled" in fields and patch.enabled is not None:
                row.enabled = patch.enabled
            self.db.autopilot.update(row)
        return await self._decorate(session, row, {"auto": self._auto(session)["rules"]})

    async def delete_rule(self, session: str, rule_id: str) -> None:
        async with self._lock(session):
            if not self.db.autopilot.delete(session, rule_id):
                raise LookupError(f"unknown rule {rule_id}")
            self._forget_auto(session, rule_id)

    # -------------------------------------------------------------------------------- evaluation
    async def run(self, session: str) -> AutopilotRunResult:
        async with self._lock(session):
            await self._prepare_session(session)
            return await self._run_locked(session)

    async def _run_locked(self, session: str) -> AutopilotRunResult:
        now = _now()
        ctx: dict[str, Any] = {"auto": self._auto(session)["rules"], "tiers": self._tiers(session)}
        rows = [r for r in self.db.autopilot.list(session) if r.enabled]
        fired: list[NotificationRow] = []
        for row in rows:
            try:
                note = await self._evaluate(session, row, now, ctx)
            except Exception:
                log.warning("autopilot: rule %s failed", row.id, exc_info=True)
                note = None
            row.last_checked_at = _iso(now)
            if note is not None:
                row.last_fired_at = _iso(now)
                fired.append(note)
            self.db.autopilot.update(row)
        self.db.notifications.add_many(fired)
        auto = ctx.get("auto") or {}
        self._to_wallet(session, [n for n in fired if n.rule_id in auto and n.kind != "checkup"])  # auto odds = act
        self._to_chat(session, fired)  # the user's own rules too: they asked for those
        self._save_tiers(session, ctx["tiers"])
        self.db.set_meta(f"autopilot:last_run:{session}", _iso(now).encode())
        return AutopilotRunResult(checked_at=now, checked=len(rows), fired=[self._to_api(n) for n in fired])

    async def _evaluate(self, session: str, row: RuleRow, now: datetime, ctx: dict[str, Any]) -> NotificationRow | None:
        t = _TRIGGER.validate_python(json.loads(row.trigger_json))
        actions = json.loads(row.actions_json)
        last_fired = _parse(row.last_fired_at)
        cooled = last_fired is None or now - last_fired >= COOLDOWN

        def note(kind: str, title: str, caption: str, action: dict | None, image: str | None = None) -> NotificationRow:
            return NotificationRow(id=new_id("ntf"), session=session, kind=kind, rule_id=row.id, title=title,
                                   caption=caption, image=image, action_json=json.dumps(action) if action else None,
                                   created_at=_iso(now))

        if isinstance(t, ScheduleTrigger):
            anchor = max(_parse(row.created_at) or now, last_fired or datetime.min.replace(tzinfo=UTC))
            if last_slot(t, now) <= anchor:
                return None
            title = "Weekly check-up is ready" if t.every == "week" else "Daily check-up is ready"
            return note("checkup", title, await self._checkup_caption(session),
                        {"type": "open_plan", "label": "Open"})

        if isinstance(t, BadCaseTrigger):
            if not cooled:
                return None
            bad = await self._bad_case(session, t.horizon_days, ctx)
            if bad is None or bad >= t.usd:
                return None
            return note("trigger", f"Bad case now {k_usd(bad)}", f"PAST YOUR {k_usd(t.usd).upper()} LINE",
                        {"type": "open_plan", "label": "See plan"})

        is_auto = isinstance(t, OddsLevelTrigger) and row.id in (ctx.get("auto") or {})
        if not cooled and not is_auto:  # auto rules: tier hysteresis instead of the 24 h cool-down
            return None
        m = await self._market(t.market_id, ctx)
        if m is None:
            return None
        p = float(m.prob_yes)
        subject = self._subject(t, m, 22)
        if is_auto:
            tiers = ctx.setdefault("tiers", {})
            hit = p > t.threshold if t.type == "odds_above" else p < t.threshold
            if not hit:
                if (tiers.get(m.id) or {}).get("tier") == "act":
                    self._observe(tiers, m.id, "watch", p, now)  # drops back only past the 3-point band
                return None
            if not self._observe(tiers, m.id, "act", p, now):
                return None
        if isinstance(t, OddsMoveTrigger):
            moved = await self._move_points(m, t.window_hours)
            if moved is None or abs(moved) < t.points:
                return None
            title = f"{subject} at {_pct(p)}"
            caption = f"MOVED {moved:+.0f} PTS IN {t.window_hours}H"
        else:
            hit = p > t.threshold if t.type == "odds_above" else p < t.threshold
            if not hit:
                return None
            title = f"{subject} at {_pct(p)}"
            caption = f"PASSED YOUR {_pct(t.threshold)} LINE"
        if "prepare_protection" in actions:
            q = await self._prepare(session, m.id)
            if q is not None:
                return note("prepared", f"{self._subject(t, m, 18)} cover is ready",
                            f"PAY {usd(q.cost_usd)} → GET {usd(q.payout_usd)}",
                            {"type": "open_step", "step_id": f"protect:{m.id}", "market_id": m.id, "label": "Review"},
                            image=m.image)
        return note("trigger", title, caption, {"type": "open_market", "market_id": m.id, "label": "Open"},
                    image=m.image)

    async def _move_points(self, m: Market, window_hours: int) -> float | None:
        """YES probability change in percentage points over the window (24 h: the index's change_24h)."""
        if window_hours <= 24 or not hasattr(self.c.market_index, "history"):
            return None if m.change_24h is None else float(m.change_24h)
        try:
            pts = await self.c.market_index.history(m.id, "1w" if window_hours <= 24 * 7 else "1m")
        except Exception:  # noqa: BLE001
            pts = []
        if not pts:
            return None if m.change_24h is None else float(m.change_24h)
        cutoff = _now().timestamp() - window_hours * 3600
        then = min(pts, key=lambda x: abs(x.t - cutoff))
        return (float(m.prob_yes) - float(then.p)) * 100.0

    async def _prepare(self, session: str, market_id: str):
        try:
            q = await asyncio.wait_for(self.c.hedge.quote(session, HedgeQuoteRequest(market_id=market_id, coverage=0.5)),
                                       QUOTE_TIMEOUT)
        except Exception:
            log.warning("autopilot: no quote for %s", market_id, exc_info=True)
            return None
        return q if q.shares > 0 and q.cost_usd > 0 else None

    async def _checkup_caption(self, session: str) -> str:
        plan_svc = getattr(self.c, "plan", None)
        if plan_svc is not None:
            try:
                plan = await asyncio.wait_for(plan_svc.plan(session), CHECKUP_TIMEOUT)
                n = len(plan.steps)
                bad = k_usd(plan.baseline.bad_case_usd).upper()
                if n == 0:
                    return f"BAD CASE {bad} · NOTHING URGENT"
                return f"BAD CASE {bad} · {n} STEP{'S' if n > 1 else ''}"
            except Exception:
                log.info("autopilot: check-up without plan numbers", exc_info=True)
        return "YOUR PLAN · TAP TO REVIEW"

    # -------------------------------------------------------------------------------- notifications
    @staticmethod
    def _to_api(n: NotificationRow) -> AppNotification:
        action = NotificationAction.model_validate(json.loads(n.action_json)) if n.action_json else None
        return AppNotification(id=n.id, kind=n.kind, rule_id=n.rule_id, title=n.title, caption=n.caption,  # type: ignore[arg-type]
                               image=n.image, created_at=_parse(n.created_at) or _now(), read=n.read, action=action)

    async def notifications(self, session: str, limit: int = 30) -> list[AppNotification]:
        async with self._lock(session):
            await self._prepare_session(session)
            raw = self.db.get_meta(f"autopilot:last_run:{session}")
            last = _parse(bytes(raw).decode()) if raw else None
            if last is None or _now() - last > RUN_EVERY:
                try:
                    await self._run_locked(session)
                except Exception:
                    log.warning("autopilot: lazy run failed", exc_info=True)
        return [self._to_api(n) for n in self.db.notifications.list(session, max(1, min(limit, 100)))]

    async def mark_read(self, session: str, ids: list[str] | None) -> None:
        self.db.notifications.mark_read(session, ids)

"""Daily AI brief: a headline and a few bullets about what markets say could move the user's money today.

Proportion first (materiality tiers act / watch / quiet): with no 'act' event the headline says nothing is urgent and
the bullets are mostly what we are watching, with their watch levels; never more than one bullet on a 'quiet' event.
Without materiality every event counts as 'watch' with no watch level."""

from __future__ import annotations

import asyncio
import hashlib
import logging
from typing import Any

import orjson

from app.ai.tools import event_risk_summary
from app.core.cache import cached
from app.domain.models import Brief, EventRisk, Portfolio
from app.services.market_quality import odds_label

log = logging.getLogger(__name__)

TTL_SECONDS = 600
LLM_WAIT = 12.0

SYSTEM = """You write Sidereon's daily brief: a short, calm, plain-English note telling one person which real-world \
events (priced by prediction markets) could move their portfolio. Use only the data given. Every bullet that mentions \
an event cites its odds exactly as given in odds_yes, the venue and the trading volume, and the dollar impact for this portfolio. \
Explain odds simply. This is information, not personalised advice: never tell the user to buy or sell; you may \
mention a hedge as an option.

Keep proportion. Each event has a materiality tier: "act" (worth a look now), "watch" (we are keeping an eye on it; \
watch_level is the odds at which it would start to matter) or "quiet" (small for this portfolio). If no event is \
"act", the headline says plainly that nothing is urgent, and most bullets say what we are watching and at which odds \
it would matter. Never write more than one bullet about a "quiet" event. Calm, never alarming.

Return JSON: {"headline": "<= 90 characters", "bullets": ["3 to 5 bullets, each <= 200 characters"]}"""


def _usd(x: float) -> str:
    return f"{'-' if x < 0 else '+'}${abs(x):,.0f}"


def _portfolio_hash(p: Portfolio) -> str:
    key = sorted((h.symbol, round(h.quantity, 6)) for h in p.holdings)
    return hashlib.sha1(orjson.dumps(key)).hexdigest()[:16]


def _context(p: Portfolio, risks: list[EventRisk], mats: dict[str, Any] | None = None) -> dict[str, Any]:
    top = sorted(p.holdings, key=lambda h: -h.value_usd)[:8]
    events = []
    for e in risks[:5]:
        s = _event_summary(e)
        m = _mat(mats, e)
        s["tier"] = _tier(m)
        level = _level(m)
        if level is not None:
            s["watch_level"] = odds_label(level)
        events.append(s)
    return {
        "portfolio": {
            "total_value_usd": round(p.total_value_usd),
            "change_24h_pct": round(p.change_24h_pct, 2),
            "top_holdings": [
                {"symbol": h.symbol, "weight_pct": round(h.weight * 100, 1)}
                for h in top
            ],
        },
        "event_risks": events,
        "anything_urgent": any(x["tier"] == "act" for x in events),
    }


def _event_summary(e: EventRisk) -> dict[str, Any]:
    """The tool summary with the odds exactly as the event cards show them (prob_yes, whole percent): no decimals
    and no de-biased probability for the model to quote instead."""
    s = event_risk_summary(e, 2)
    market = dict(s["market"])
    market.pop("odds_yes_pct", None)
    market.pop("odds_adjusted_pct", None)
    market["odds_yes"] = odds_label(e.market.prob_yes)
    s["market"] = market
    return s


def materiality_map(p: Portfolio, risks: list[EventRisk]) -> dict[str, Any]:
    """market_id -> Materiality: the events' own field when present, else materiality.assess; {} when unavailable."""
    out = {e.market.id: m for e in risks if (m := getattr(e, "materiality", None)) is not None}
    if out or not risks:
        return out
    try:
        from app.services.materiality import assess

        return dict(assess(risks, p.total_value_usd) or {})
    except Exception:
        log.info("brief: materiality unavailable", exc_info=True)
        return {}


def _mat(mats: dict[str, Any] | None, e: EventRisk) -> Any:
    if not mats:
        return None  # no materiality at all: 'watch', no level
    return mats.get(e.market.id) or "quiet"


def _tier(m: Any) -> str:
    if m is None:
        return "watch"
    if m == "quiet":
        return "quiet"
    t = str(getattr(m, "tier", "watch") or "watch")
    return t if t in ("act", "watch", "quiet") else "watch"


def _level(m: Any) -> float | None:
    v = getattr(m, "watch_level", None) if m not in (None, "quiet") else None
    return float(v) if isinstance(v, int | float) and 0.0 < float(v) < 1.0 else None


def _detail(e: EventRisk) -> str:
    mk = e.market
    names = ", ".join(x.symbol for x in sorted(e.exposures, key=lambda x: -abs(x.impact_yes_usd))[:2])
    return (f"{mk.question}: {odds_label(mk.prob_yes)} on {mk.venue.capitalize()} (${mk.volume_usd:,.0f} traded). "
            f"If yes {_usd(e.portfolio_impact_yes_usd)}, if no {_usd(e.portfolio_impact_no_usd)}"
            + (f" ({names})." if names else "."))


def _watch_bullet(e: EventRisk, m: Any) -> str:
    level = _level(m)
    bad_yes = e.portfolio_impact_yes_usd < e.portfolio_impact_no_usd
    side = str(getattr(m, "bad_side", "") or ("yes" if bad_yes else "no"))
    line = f"Watching: {_detail(e)}"
    if level is not None:
        line += f" It starts to matter {'above' if side == 'yes' else 'below'} {odds_label(level)}."
    return line


def rules_brief(p: Portfolio, risks: list[EventRisk], mats: dict[str, Any] | None = None) -> Brief:
    if not p.holdings:
        return Brief(
            headline="Connect an account to get your daily brief",
            bullets=[
                "Load the demo portfolio or connect a brokerage or wallet to see which events move your money."
            ],
            generated_by="rules",
        )
    if not risks:
        return Brief(
            headline=f"Quiet day: no major event risks for your ${p.total_value_usd:,.0f} portfolio",
            bullets=[
                f"Your portfolio is {p.change_24h_pct:+.1f}% over the last 24 hours."
            ],
            generated_by="rules",
        )
    tiered = [(e, _mat(mats, e)) for e in risks]
    act = [(e, m) for e, m in tiered if _tier(m) == "act"]
    watch = [(e, m) for e, m in tiered if _tier(m) == "watch"]
    quiet = [(e, m) for e, m in tiered if _tier(m) == "quiet"]
    bullets: list[str] = []
    if act:
        headline = f"Worth a look today: {act[0][0].market.question}"
        bullets += [_detail(e) for e, _ in act[:2]]
        bullets += [_watch_bullet(e, m) for e, m in watch[: max(0, 3 - len(bullets))]]
    else:
        n = len(watch)
        headline = (f"Watching {n} event{'s' if n != 1 else ''} for your ${p.total_value_usd:,.0f}; "
                    "your best deals are in the plan") if n else \
            f"Your ${p.total_value_usd:,.0f} portfolio: your best deals are in the plan"
        bullets += [_watch_bullet(e, m) for e, m in watch[:4]]
    if quiet and len(bullets) < 4:
        e = quiet[0][0]
        bullets.append(f"Small for you: {e.market.question} ({odds_label(e.market.prob_yes)}).")
    if len(headline) > 110:
        headline = headline[:109].rstrip() + "…"
    bullets.append(f"Portfolio value ${p.total_value_usd:,.0f}, {p.change_24h_pct:+.1f}% in 24h.")
    return Brief(headline=headline, bullets=bullets, generated_by="rules")


class BriefServiceImpl:
    def __init__(self, container: Any) -> None:
        self.container = container

    async def _risks(self, session: str) -> list[EventRisk]:
        try:
            return await self.container.risk.event_risks(session, limit=6)
        except Exception:
            log.exception("brief: event risks unavailable")
            return []

    async def brief(self, session: str) -> Brief:
        portfolio = await self.container.portfolio.get_portfolio(session)
        key = f"brief:{_portfolio_hash(portfolio)}"  # same positions, same brief: shared across sessions

        async def build() -> dict[str, Any]:
            risks = await self._risks(session)
            mats = materiality_map(portfolio, risks)
            fallback = rules_brief(portfolio, risks, mats)
            llm = self.container.llm
            if not portfolio.holdings or not risks or not llm.available:
                return fallback.model_dump()
            # a summary of given facts: no deep reasoning needed (xhigh took 22-38 s, past the app's 30 s timeout)
            fast = getattr(llm, "complete_json_fast", None)
            ask = fast if callable(fast) else llm.complete_json
            try:
                data = await asyncio.wait_for(
                    ask(SYSTEM, orjson.dumps(_context(portfolio, risks, mats)).decode(), max_tokens=900),
                    timeout=LLM_WAIT,
                )
            except TimeoutError:
                log.info("brief: LLM over %.0f s, rules brief this time", LLM_WAIT)
                return None  # not cached: the next request tries the LLM again
            if not isinstance(data, dict):
                return fallback.model_dump()
            headline = str(data.get("headline") or "").strip()
            bullets = [
                str(b).strip() for b in (data.get("bullets") or []) if str(b).strip()
            ]
            if not headline or not bullets:
                return fallback.model_dump()
            return Brief(
                headline=headline[:140], bullets=bullets[:6], generated_by="llm"
            ).model_dump()

        hit = await cached(key, TTL_SECONDS, build)
        if hit is None:  # the LLM was slow: the rules brief now, uncached
            risks = await self._risks(session)
            return rules_brief(portfolio, risks, materiality_map(portfolio, risks))
        return Brief.model_validate(hit)

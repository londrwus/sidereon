"""Solflare Notifications: act-tier alerts delivered inside the user's Solflare wallet.

Flow
- Subscribing happens in Solflare itself: a user who connects Solflare on our site (or opens the Solflare extension
  there) is offered our notifications and signs the subscription in the wallet. `subscription()` asks Solflare's public
  check endpoint whether a key is subscribed to our domain.
- Opting a key in on Sidereon's side needs a signed message (`optin_message` / `opt_in`), so alerts about a portfolio
  only go to a wallet its owner chose, never to a pasted watch-only address.
- The autopilot hands every act-tier notification it creates to `forward` (watch / quiet never leave the app). Each is
  unicast to the session's opted-in keys: one alert per event per ITEM_TTL, at most MAX_PER_DAY per key and one per
  MIN_GAP.
- A watcher runs the autopilot for opted-in sessions every SOLFLARE_WATCH_MINUTES, so alerts arrive while the app is
  closed.
Without SOLFLARE_NOTIFY_KEY everything except the subscription check is off: logged once, never raised.
"""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import re
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import quote, urlparse

import base58
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from pydantic import BaseModel

from app.core.cache import cached
from app.core.db import Database, NotificationRow, get_db
from app.core.http import get_client

log = logging.getLogger(__name__)

UNICAST_PATH = "/v1/casts/unicast"
CHECK_PATH = "/v1/connector/public-key/check"
TOPIC = "transactional"  # Solflare's topic for messages about one user's own events
TIMEOUT = 8.0
CHECK_TTL = 120
MAX_PER_DAY = 20
MIN_GAP = timedelta(minutes=3)
ITEM_TTL = timedelta(days=7)
OPTIN_MAX_AGE = timedelta(minutes=10)
MAX_KEYS = 3  # opted-in wallets per session
TITLE_MAX = 60
BODY_MAX = 140
RUN_TIMEOUT = 60.0
INDEX_KEY = "solflare:optins"  # {session: {public_key: opted-in at}}
OPTIN_HEAD = "Sidereon alerts in Solflare"
_B58 = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")


class SolflareStatus(BaseModel):
    public_key: str
    configured: bool  # SOLFLARE_NOTIFY_KEY is set: alerts can be sent
    domain: str
    subscribed: bool | None  # subscribed to our domain in Solflare; None = Solflare did not answer
    transactional: bool | None  # the user kept Solflare's "transactional" topic on (our alerts use it)
    app_listed: bool | None  # our domain is registered with Solflare Notifications
    opted_in: bool  # this session sends its act-tier alerts to this wallet
    sent_24h: int
    message: str  # what to sign to opt in


class SolflareOptIn(BaseModel):
    public_key: str
    message: str
    signature: str  # base58 (wallet-adapter signMessage bytes)


class SolflareTestResult(BaseModel):
    sent: bool
    reason: str


def _now() -> datetime:
    return datetime.now(UTC)


def _parse(s: Any) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(s))
    except (TypeError, ValueError):
        return None
    return d if d.tzinfo else d.replace(tzinfo=UTC)


def valid_key(pk: str | None) -> bool:
    if not pk or not _B58.match(pk):
        return False
    try:
        return len(base58.b58decode(pk)) == 32
    except ValueError:
        return False


def _session_tag(session: str) -> str:
    return hashlib.sha256(session.encode()).hexdigest()[:12]


def _clip(s: str, n: int) -> str:
    s = " ".join((s or "").split())
    return s if len(s) <= n else s[: n - 1].rstrip(" ,.;:·") + "…"


class SolflareNotifier:
    def __init__(self, container: Any) -> None:
        self.c = container
        self._send_lock = asyncio.Lock()
        self._bg: set[asyncio.Task] = set()
        self._warned = False
        self._watcher: asyncio.Task | None = None

    # ------------------------------------------------------------ settings
    def _setting(self, name: str, default: Any = None) -> Any:
        return getattr(getattr(self.c, "settings", None), name, default)

    @property
    def db(self) -> Database:
        return getattr(self.c, "db", None) or get_db()

    @property
    def key(self) -> str | None:
        k = (self._setting("solflare_notify_key") or "").strip()
        return k or None

    @property
    def configured(self) -> bool:
        return self.key is not None

    @property
    def api(self) -> str:
        return str(self._setting("solflare_notify_url") or "https://api.solana.cloud").rstrip("/")

    @property
    def base_url(self) -> str | None:
        b = (self._setting("public_base_url") or "").strip().rstrip("/")
        return b or None

    @property
    def domain(self) -> str:
        d = (self._setting("solflare_notify_domain") or "").strip()
        if d:
            return d
        host = urlparse(self.base_url).hostname if self.base_url else None
        return host or "localhost"

    def _auth(self) -> str:
        k = self.key or ""
        return k if k.lower().startswith("basic ") else f"Basic {k}"

    # ------------------------------------------------------------ opt-in store
    def _meta(self, key: str) -> dict:
        raw = self.db.get_meta(key)
        if not raw:
            return {}
        try:
            v = json.loads(bytes(raw).decode())
        except ValueError:
            return {}
        return v if isinstance(v, dict) else {}

    def _put(self, key: str, v: dict) -> None:
        self.db.set_meta(key, json.dumps(v).encode())

    def keys_for(self, session: str) -> list[str]:
        return list((self._meta(INDEX_KEY).get(session) or {}).keys())

    def sessions(self) -> list[str]:
        return [s for s, keys in self._meta(INDEX_KEY).items() if keys]

    def optin_message(self, session: str, public_key: str, at: datetime | None = None) -> str:
        at = (at or _now()).replace(microsecond=0)
        return (f"{OPTIN_HEAD}\nWallet: {public_key}\nSession: {_session_tag(session)}\n"
                f"Issued: {at.isoformat().replace('+00:00', 'Z')}\n"
                "Signing is free and sends no transaction.")

    def opt_in(self, session: str, req: SolflareOptIn) -> None:
        """Verify the signed opt-in message (ed25519, this session, issued in the last 10 minutes) and store the key."""
        pk = req.public_key.strip()
        if not valid_key(pk):
            raise ValueError("not a Solana public key")
        m = re.search(r"^Issued: (\S+)$", req.message, re.MULTILINE)
        issued = _parse(m.group(1).replace("Z", "+00:00")) if m else None
        if issued is None or req.message != self.optin_message(session, pk, issued):
            raise ValueError("the signed message does not match this wallet and session")
        if not timedelta(minutes=-1) <= _now() - issued <= OPTIN_MAX_AGE:
            raise ValueError("the signed message expired; sign again")
        try:
            sig = base58.b58decode(req.signature.strip())
            Ed25519PublicKey.from_public_bytes(base58.b58decode(pk)).verify(sig, req.message.encode())
        except (InvalidSignature, ValueError) as exc:
            raise ValueError("the signature does not match this wallet") from exc
        index = self._meta(INDEX_KEY)
        keys = index.setdefault(session, {})
        keys[pk] = _now().isoformat()
        if len(keys) > MAX_KEYS:
            for old in sorted(keys, key=lambda k: keys[k])[: len(keys) - MAX_KEYS]:
                keys.pop(old)
        self._put(INDEX_KEY, index)
        if self.configured:
            self.ensure_watcher()

    def opt_out(self, session: str, public_key: str) -> None:
        index = self._meta(INDEX_KEY)
        keys = index.get(session) or {}
        keys.pop(public_key, None)
        if keys:
            index[session] = keys
        else:
            index.pop(session, None)
        self._put(INDEX_KEY, index)

    # ------------------------------------------------------------ Solflare API
    async def subscription(self, public_key: str) -> dict | None:
        """{"subscribed", "transactional", "app_listed"} from Solflare's check endpoint (no auth); None when it
        did not answer (not cached, so the next look retries)."""
        domain = self.domain

        async def fetch() -> dict | None:
            try:
                r = await get_client("solflare", timeout=TIMEOUT).post(
                    self.api + CHECK_PATH, json={"domain": domain, "publicKey": public_key})
                if r.status_code >= 400:
                    log.info("solflare: subscription check HTTP %s", r.status_code)
                    return None
                data = (r.json() or {}).get("data") or {}
            except Exception as exc:  # noqa: BLE001
                log.info("solflare: subscription check failed (%s)", type(exc).__name__)
                return None
            provided = data.get("providedPublicKey")
            prefs = (provided or {}).get("preferences")
            return {
                "subscribed": bool(provided),
                "transactional": (TOPIC in prefs) if provided and isinstance(prefs, list) else (bool(provided) or None),
                "app_listed": bool(data.get("account")),
            }

        return await cached(f"solflare:check:{domain}:{public_key}", CHECK_TTL, fetch)

    async def status(self, session: str, public_key: str) -> SolflareStatus:
        sub = await self.subscription(public_key) or {}
        return SolflareStatus(
            public_key=public_key, configured=self.configured, domain=self.domain,
            subscribed=sub.get("subscribed"), transactional=sub.get("transactional"), app_listed=sub.get("app_listed"),
            opted_in=public_key in self.keys_for(session), sent_24h=len(self._recent(public_key)),
            message=self.optin_message(session, public_key))

    async def _unicast(self, public_key: str, payload: dict) -> bool:
        body = {**payload, "publicKey": public_key, "platform": "all", "topic": TOPIC}
        try:
            r = await get_client("solflare", timeout=TIMEOUT).post(
                self.api + UNICAST_PATH, json=body, headers={"Authorization": self._auth()})
        except Exception as exc:  # noqa: BLE001
            log.warning("solflare: unicast failed (%s)", type(exc).__name__)
            return False
        if r.status_code >= 400:
            log.warning("solflare: unicast HTTP %s: %s", r.status_code, r.text[:200])
            return False
        return True

    # ------------------------------------------------------------ messages
    def _url(self, path: str) -> str | None:
        return f"{self.base_url}{path}" if self.base_url else None

    def payload(self, n: NotificationRow) -> tuple[str, dict]:
        """(item key, unicast fields) for an act-tier notification. Plain and informational: what happened and where
        to look, never what to do."""
        try:
            action = json.loads(n.action_json) if n.action_json else {}
        except ValueError:
            action = {}
        mid = action.get("market_id")
        if action.get("type") == "open_step" and mid:
            path = f"/app/protect?market={quote(mid, safe='')}"
        elif action.get("type") == "open_market" and mid:
            path = f"/app/explore/{quote(mid, safe='')}"
        else:
            path = "/app#plan"
        if n.kind == "prepared":
            price = n.caption.replace("→", "to").lower() if n.caption else ""
            body = "An event that matters for your portfolio crossed its level. Protection is priced and waiting " \
                   f"for review{': ' + price if price else ''}."
        else:
            body = "An event that matters for your portfolio crossed its level. The details are in Sidereon."
        icon = self._url("/favicon.svg")
        fields = {"title": _clip(n.title, TITLE_MAX), "body": _clip(body, BODY_MAX),
                  "icon": icon or "https://solflare.com/assets/logo-128.png", "image": n.image,
                  "actionUrl": self._url(path)}
        return f"{mid or n.rule_id or n.id}:act", fields

    # ------------------------------------------------------------ dedupe + rate limit
    def _sent(self, public_key: str) -> dict:
        v = self._meta(f"solflare:sent:{public_key}")
        v.setdefault("items", {})
        v.setdefault("times", [])
        return v

    def _recent(self, public_key: str, now: datetime | None = None) -> list[datetime]:
        now = now or _now()
        times = [_parse(t) for t in self._sent(public_key)["times"]]
        return [t for t in times if t is not None and now - t < timedelta(hours=24)]

    def _allowed(self, public_key: str, item: str, now: datetime) -> str | None:
        """None when the item may go to this key now, else why not."""
        log_ = self._sent(public_key)
        last_item = _parse(log_["items"].get(item))
        if last_item is not None and now - last_item < ITEM_TTL:
            return "already sent"
        recent = self._recent(public_key, now)
        if len(recent) >= MAX_PER_DAY:
            return "daily limit"
        if recent and now - max(recent) < MIN_GAP:
            return "too soon"
        return None

    def _record(self, public_key: str, item: str, now: datetime) -> None:
        log_ = self._sent(public_key)
        log_["items"][item] = now.isoformat()
        log_["items"] = {k: v for k, v in log_["items"].items()
                         if (t := _parse(v)) is not None and now - t < ITEM_TTL}
        log_["times"] = [t.isoformat() for t in self._recent(public_key, now)] + [now.isoformat()]
        self._put(f"solflare:sent:{public_key}", log_)

    # ------------------------------------------------------------ forwarding
    def forward(self, session: str, rows: list[NotificationRow]) -> None:
        """Hand act-tier notifications to the session's opted-in Solflare wallets in the background. Never raises."""
        if not rows:
            return
        try:
            keys = self.keys_for(session)
        except Exception:
            log.warning("solflare: opt-ins unreadable", exc_info=True)
            return
        if not keys:
            return
        if not self.configured:
            if not self._warned:
                self._warned = True
                log.info("solflare: %d act-tier alert(s) not sent: SOLFLARE_NOTIFY_KEY is not set", len(rows))
            return
        try:
            task = asyncio.get_running_loop().create_task(self.deliver(session, list(rows)))
        except RuntimeError:
            return
        self._bg.add(task)
        task.add_done_callback(self._bg.discard)

    async def deliver(self, session: str, rows: list[NotificationRow]) -> int:
        """Send now (awaited by tests and the watcher); returns how many unicasts went out."""
        if not self.configured:
            return 0
        sent = 0
        async with self._send_lock:
            for pk in self.keys_for(session):
                sub = await self.subscription(pk)
                if sub is not None and (not sub["subscribed"] or sub["transactional"] is False):
                    continue  # not subscribed to us in Solflare (or muted our topic): nothing would arrive
                for n in rows:
                    item, fields = self.payload(n)
                    now = _now()
                    why = self._allowed(pk, item, now)
                    if why is not None:
                        log.info("solflare: %s skipped for %s… (%s)", item, pk[:6], why)
                        continue
                    if await self._unicast(pk, fields):
                        self._record(pk, item, now)
                        sent += 1
        return sent

    async def test(self, session: str, public_key: str) -> SolflareTestResult:
        if not self.configured:
            return SolflareTestResult(sent=False, reason="Alerts are not set up on this server yet.")
        if public_key not in self.keys_for(session):
            return SolflareTestResult(sent=False, reason="Turn on alerts for this wallet first.")
        row = NotificationRow(id=f"test:{_now().date().isoformat()}", session=session, kind="info",
                              title="Sidereon alerts are on",
                              action_json=json.dumps({"type": "open_plan"}))
        item, fields = self.payload(row)
        fields["body"] = "You will hear from us here only when an event crosses a level that matters for you."
        now = _now()
        why = self._allowed(public_key, item, now)
        if why is not None:
            return SolflareTestResult(sent=False, reason={"already sent": "A test alert already went out today.",
                                                          "daily limit": "Today's alert limit is reached.",
                                                          "too soon": "One alert per 15 minutes."}[why])
        async with self._send_lock:
            ok = await self._unicast(public_key, fields)
            if ok:
                self._record(public_key, item, now)
        return SolflareTestResult(sent=ok, reason="Sent. It shows in Solflare's notifications." if ok
                                  else "Solflare did not accept it. Try again later.")

    # ------------------------------------------------------------ watcher
    def ensure_watcher(self) -> asyncio.Task | None:
        """Start the background loop once (only with a key: without one there is nothing to deliver)."""
        if not self.configured or (self._watcher is not None and not self._watcher.done()):
            return self._watcher
        try:
            self._watcher = asyncio.get_running_loop().create_task(self._watch())
        except RuntimeError:
            return None
        return self._watcher

    async def _watch(self) -> None:
        every = max(60.0, float(self._setting("solflare_watch_minutes", 15.0) or 15.0) * 60.0)
        while True:
            await asyncio.sleep(every)
            for session in self.sessions():
                with contextlib.suppress(Exception):
                    await asyncio.wait_for(self.c.autopilot.run(session), RUN_TIMEOUT)


def solflare_notifier(container: Any) -> SolflareNotifier:
    """The container's notifier (attached on first use)."""
    svc = container.__dict__.get("_solflare_notifier")
    if svc is None:
        svc = SolflareNotifier(container)
        container.__dict__["_solflare_notifier"] = svc
    return svc

"""Telegram and WhatsApp alerts: the autopilot's messages in the user's own chat app, plus a small chat with it.

Linking
- The app asks for a one-time code (`link_code`, 15 minutes). Telegram: the user opens t.me/<bot>?start=<code> and taps
  Start. WhatsApp: the user opens wa.me/<number>?text=START <code> and sends it. The inbound message carries the code;
  the chat is linked to the session that asked for it. A session links at most one chat per channel.
- A chat that sends STOP (or /stop) is unlinked at once.

What is sent
- The autopilot hands what it creates to `forward`: prepared protection, crossed levels (act tier, auto or the user's
  own rules) and check-ups. 'info' items (now watching, nothing to do) never leave the app.
- One message per autopilot run (several items are merged), the same event at most once per ITEM_TTL, at most
  MAX_PER_DAY messages per chat. Copy is informational: what happened and where to look, never "you should".

Chatting
- /status: portfolio value, bad case now and with the plan, the first steps. /alerts: the latest items. /stop, /help.
- Anything else goes to the analyst (app/ai/agent.py, the same one as in the app), answered in the chat.

Transport
- Telegram: webhook when PUBLIC_BASE_URL is a public https origin (secret-token checked), else long polling, so it
  also works on localhost. WhatsApp (Meta Cloud API): webhook only (needs a public URL), payload signature checked with
  WHATSAPP_APP_SECRET. Inside WhatsApp's 24 h service window alerts are plain text; outside it the approved template
  WHATSAPP_TEMPLATE (two body variables: title, detail) is used.
- A watcher runs the autopilot for linked sessions every CHAT_WATCH_MINUTES, so alerts arrive while the app is closed.
Without a channel's credentials that channel is off: logged once, never raised.
"""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import hmac
import html
import json
import logging
import re
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from urllib.parse import quote, urlparse

from pydantic import BaseModel

from app.core.db import Database, NotificationRow, get_db
from app.core.http import get_client

log = logging.getLogger(__name__)

Channel = Literal["telegram", "whatsapp"]
CHANNELS: tuple[Channel, ...] = ("telegram", "whatsapp")
LINKS_KEY = "chat:links"  # {session: {channel: {"id", "name", "at", "inbound"}}}
CODES_KEY = "chat:codes"  # {code: {"session", "channel", "at"}}
CODE_TTL = timedelta(minutes=15)
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CODE_LEN = 8
ITEM_TTL = timedelta(hours=20)
MAX_PER_DAY = 40
FORWARD_KINDS = {"trigger", "prepared", "checkup"}
WA_WINDOW = timedelta(hours=23, minutes=30)  # WhatsApp's 24 h customer-service window, with a margin
TIMEOUT = 10.0
POLL_WAIT = 25  # Telegram long-poll seconds
AGENT_TIMEOUT = 45.0
RUN_TIMEOUT = 60.0
TG_MAX = 4000
TG_CAPTION_MAX = 1000
WA_MAX = 4000
GRAPH = "https://graph.facebook.com/v21.0"
TG_COMMANDS = [
    {"command": "status", "description": "Your portfolio and plan right now"},
    {"command": "alerts", "description": "The latest alerts"},
    {"command": "help", "description": "What this bot does"},
    {"command": "stop", "description": "Stop alerts in this chat"},
]
ICON = {"prepared": "🛡", "trigger": "🔔", "checkup": "🗓"}
_CODE_RE = re.compile(rf"\b([{CODE_ALPHABET}]{{{CODE_LEN}}})\b")


class ChannelStatus(BaseModel):
    channel: Channel
    configured: bool  # the server has this channel's credentials
    linked: bool
    name: str | None = None  # the chat's display name (Telegram first name / WhatsApp profile name)
    handle: str | None = None  # @bot username or the WhatsApp number we message from
    sent_24h: int = 0


class ChatStatus(BaseModel):
    telegram: ChannelStatus
    whatsapp: ChannelStatus


class LinkCode(BaseModel):
    channel: Channel
    code: str
    url: str | None  # deep link that opens the chat with the code filled in
    expires_at: datetime


class ChatTestResult(BaseModel):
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


def _sentence(s: str) -> str:
    """Our captions are uppercase tags (PAY $12 → GET $40): sentence case reads better in a chat."""
    s = " ".join((s or "").split())
    if not s or s != s.upper():
        return s
    s = s.lower()
    return s[0].upper() + s[1:]


def _clip(s: str, n: int) -> str:
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def _md_to_tg(text: str) -> str:
    """Analyst answers are light markdown: escape for Telegram HTML, keep **bold**."""
    out = html.escape(text, quote=False)
    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", out)


def _md_to_wa(text: str) -> str:
    return re.sub(r"\*\*(.+?)\*\*", r"*\1*", text)


class ChatNotifier:
    def __init__(self, container: Any) -> None:
        self.c = container
        self._lock = asyncio.Lock()
        self._bg: set[asyncio.Task] = set()
        self._warned: set[str] = set()
        self._tasks: list[asyncio.Task] = []
        self._bot_username: str | None = None
        self._replying: dict[str, asyncio.Lock] = {}

    # ------------------------------------------------------------ settings
    def _setting(self, name: str, default: Any = None) -> Any:
        v = getattr(getattr(self.c, "settings", None), name, default)
        return v.strip() if isinstance(v, str) else v

    @property
    def db(self) -> Database:
        return getattr(self.c, "db", None) or get_db()

    def configured(self, channel: Channel) -> bool:
        if channel == "telegram":
            return bool(self._setting("telegram_bot_token"))
        return bool(self._setting("whatsapp_token") and self._setting("whatsapp_phone_id"))

    @property
    def base_url(self) -> str | None:
        b = (self._setting("public_base_url") or "").rstrip("/")
        return b or None

    @property
    def public_https(self) -> bool:
        """Telegram buttons and webhooks need a public https origin (not localhost)."""
        if not self.base_url:
            return False
        u = urlparse(self.base_url)
        return u.scheme == "https" and (u.hostname or "") not in ("localhost", "127.0.0.1", "0.0.0.0")

    @property
    def tg_api(self) -> str:
        return f"https://api.telegram.org/bot{self._setting('telegram_bot_token')}"

    @property
    def tg_secret(self) -> str:
        """Webhook secret token: TELEGRAM_WEBHOOK_SECRET, else derived from the bot token."""
        s = self._setting("telegram_webhook_secret")
        if s:
            return re.sub(r"[^A-Za-z0-9_-]", "", s)[:256]
        return hashlib.sha256(f"sidereon:{self._setting('telegram_bot_token')}".encode()).hexdigest()

    @property
    def wa_number(self) -> str | None:
        n = re.sub(r"\D", "", self._setting("whatsapp_number") or "")
        return n or None

    # ------------------------------------------------------------ store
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

    def link_of(self, session: str, channel: Channel) -> dict | None:
        return (self._meta(LINKS_KEY).get(session) or {}).get(channel)

    def sessions(self) -> list[str]:
        return [s for s, chans in self._meta(LINKS_KEY).items() if any(chans.get(ch) for ch in CHANNELS)]

    def session_for(self, channel: Channel, chat_id: str) -> str | None:
        for s, chans in self._meta(LINKS_KEY).items():
            if str((chans.get(channel) or {}).get("id")) == str(chat_id):
                return s
        return None

    def _set_link(self, session: str, channel: Channel, chat_id: str, name: str | None) -> None:
        links = self._meta(LINKS_KEY)
        for s in list(links):  # one chat belongs to one session
            if str((links[s].get(channel) or {}).get("id")) == str(chat_id):
                links[s].pop(channel, None)
                if not links[s]:
                    links.pop(s)
        now = _now().isoformat()
        links.setdefault(session, {})[channel] = {"id": str(chat_id), "name": name, "at": now, "inbound": now}
        self._put(LINKS_KEY, links)

    def _touch_inbound(self, session: str, channel: Channel) -> None:
        links = self._meta(LINKS_KEY)
        link = (links.get(session) or {}).get(channel)
        if link is not None:
            link["inbound"] = _now().isoformat()
            self._put(LINKS_KEY, links)

    def unlink(self, session: str, channel: Channel) -> None:
        links = self._meta(LINKS_KEY)
        chans = links.get(session) or {}
        chans.pop(channel, None)
        if chans:
            links[session] = chans
        else:
            links.pop(session, None)
        self._put(LINKS_KEY, links)

    # ------------------------------------------------------------ link codes
    def link_code(self, session: str, channel: Channel) -> LinkCode:
        now = _now()
        codes = {k: v for k, v in self._meta(CODES_KEY).items()  # unexpired, minus this session's old code here
                 if (t := _parse(v.get("at"))) is not None and now - t < CODE_TTL
                 and not (v.get("session") == session and v.get("channel") == channel)}
        code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LEN))
        codes[code] = {"session": session, "channel": channel, "at": now.isoformat()}
        self._put(CODES_KEY, codes)
        return LinkCode(channel=channel, code=code, url=self._deep_link(channel, code), expires_at=now + CODE_TTL)

    def _deep_link(self, channel: Channel, code: str) -> str | None:
        if channel == "telegram":
            user = self._setting("telegram_bot_username") or self._bot_username
            return f"https://t.me/{user.lstrip('@')}?start={code}" if user else None
        return f"https://wa.me/{self.wa_number}?text={quote('START ' + code)}" if self.wa_number else None

    def _redeem(self, channel: Channel, text: str) -> str | None:
        """The session a code in `text` was issued to (single use), else None."""
        m = _CODE_RE.search((text or "").upper())
        if not m:
            return None
        codes = self._meta(CODES_KEY)
        entry = codes.get(m.group(1))
        if not entry or entry.get("channel") != channel:
            return None
        codes.pop(m.group(1))
        self._put(CODES_KEY, codes)
        t = _parse(entry.get("at"))
        return entry.get("session") if t is not None and _now() - t < CODE_TTL else None

    # ------------------------------------------------------------ status
    def _handle(self, channel: Channel) -> str | None:
        if channel == "telegram":
            u = self._setting("telegram_bot_username") or self._bot_username
            return f"@{u.lstrip('@')}" if u else None
        return f"+{self.wa_number}" if self.wa_number else None

    def status(self, session: str) -> ChatStatus:
        def one(ch: Channel) -> ChannelStatus:
            link = self.link_of(session, ch)
            return ChannelStatus(channel=ch, configured=self.configured(ch), linked=link is not None,
                                 name=(link or {}).get("name"), handle=self._handle(ch),
                                 sent_24h=len(self._recent(ch, link["id"])) if link else 0)

        return ChatStatus(telegram=one("telegram"), whatsapp=one("whatsapp"))

    # ------------------------------------------------------------ dedupe + rate limit
    def _sent(self, channel: Channel, chat_id: str) -> dict:
        v = self._meta(f"chat:sent:{channel}:{chat_id}")
        v.setdefault("items", {})
        v.setdefault("times", [])
        return v

    def _recent(self, channel: Channel, chat_id: str, now: datetime | None = None) -> list[datetime]:
        now = now or _now()
        times = [_parse(t) for t in self._sent(channel, chat_id)["times"]]
        return [t for t in times if t is not None and now - t < timedelta(hours=24)]

    def _record(self, channel: Channel, chat_id: str, items: list[str], now: datetime) -> None:
        log_ = self._sent(channel, chat_id)
        for it in items:
            log_["items"][it] = now.isoformat()
        log_["items"] = {k: v for k, v in log_["items"].items() if (t := _parse(v)) is not None and now - t < ITEM_TTL}
        log_["times"] = [t.isoformat() for t in self._recent(channel, chat_id, now)] + [now.isoformat()]
        self._put(f"chat:sent:{channel}:{chat_id}", log_)

    @staticmethod
    def _action(n: NotificationRow) -> dict:
        try:
            a = json.loads(n.action_json) if n.action_json else {}
        except ValueError:
            a = {}
        return a if isinstance(a, dict) else {}

    def _item(self, n: NotificationRow) -> str:
        a = self._action(n)
        return f"{a.get('market_id') or n.rule_id or n.id}:{'checkup' if n.kind == 'checkup' else 'event'}"

    def _pick(self, channel: Channel, chat_id: str, rows: list[NotificationRow], now: datetime) -> list[NotificationRow]:
        """Rows worth sending to this chat now: forwardable kinds, one per event (prepared cover wins), not sent
        within ITEM_TTL."""
        done = self._sent(channel, chat_id)["items"]
        best: dict[str, NotificationRow] = {}
        for n in rows:
            if n.kind not in FORWARD_KINDS:
                continue
            item = self._item(n)
            last = _parse(done.get(item))
            if last is not None and now - last < ITEM_TTL:
                continue
            if item not in best or n.kind == "prepared":
                best[item] = n
        return list(best.values())

    # ------------------------------------------------------------ message text
    def _path(self, n: NotificationRow | None) -> str:
        a = self._action(n) if n is not None else {}
        mid = a.get("market_id")
        if a.get("type") == "open_step" and mid:
            return f"/app/protect?market={quote(mid, safe='')}"
        if a.get("type") == "open_market" and mid:
            return f"/app/explore/{quote(mid, safe='')}"
        return "/app"

    def _url(self, n: NotificationRow | None) -> str | None:
        return f"{self.base_url}{self._path(n)}" if self.base_url else None

    @staticmethod
    def _detail(n: NotificationRow) -> str:
        cap = _sentence(n.caption)
        if n.kind == "prepared":
            return f"Protection is priced and waiting for your review. {cap}." if cap else \
                "Protection is priced and waiting for your review."
        return f"{cap}." if cap else ""

    def _compose(self, rows: list[NotificationRow], fmt: Literal["tg", "wa"]) -> str:
        b = (lambda s: f"<b>{html.escape(s)}</b>") if fmt == "tg" else (lambda s: f"*{s}*")
        e = (lambda s: html.escape(s)) if fmt == "tg" else (lambda s: s)
        if len(rows) == 1:
            n = rows[0]
            detail = self._detail(n)
            return f"{ICON.get(n.kind, '🔔')} {b(n.title)}" + (f"\n{e(detail)}" if detail else "")
        lines = [b(f"Sidereon · {len(rows)} updates")]
        for n in rows:
            cap = _sentence(n.caption)
            lines.append(f"{ICON.get(n.kind, '🔔')} {e(n.title)}" + (f" — {e(cap)}" if cap else ""))
        return "\n".join(lines)

    # ------------------------------------------------------------ transports
    async def _tg(self, method: str, payload: dict, timeout: float = TIMEOUT) -> dict | None:
        try:
            r = await get_client("telegram", timeout=timeout).post(f"{self.tg_api}/{method}", json=payload)
            data = r.json()
        except Exception as exc:  # noqa: BLE001
            log.warning("telegram: %s failed (%s)", method, type(exc).__name__)
            return None
        if not data.get("ok"):
            log.warning("telegram: %s: %s", method, str(data.get("description"))[:200])
            return None
        return data

    async def _tg_send(self, chat_id: str, text: str, image: str | None = None, url: str | None = None,
                       button: str = "Open in Sidereon") -> bool:
        markup = {"inline_keyboard": [[{"text": button, "url": url}]]} if url and self.public_https else None
        extra = {"reply_markup": markup} if markup else {}
        if image and len(text) <= TG_CAPTION_MAX:
            ok = await self._tg("sendPhoto", {"chat_id": chat_id, "photo": image, "caption": text,
                                              "parse_mode": "HTML", **extra})
            if ok:
                return True
        ok = await self._tg("sendMessage", {"chat_id": chat_id, "text": _clip(text, TG_MAX), "parse_mode": "HTML",
                                            "link_preview_options": {"is_disabled": True}, **extra})
        return ok is not None

    async def _wa(self, payload: dict) -> bool:
        try:
            r = await get_client("whatsapp", timeout=TIMEOUT).post(
                f"{GRAPH}/{self._setting('whatsapp_phone_id')}/messages", json={"messaging_product": "whatsapp",
                                                                               **payload},
                headers={"Authorization": f"Bearer {self._setting('whatsapp_token')}"})
        except Exception as exc:  # noqa: BLE001
            log.warning("whatsapp: send failed (%s)", type(exc).__name__)
            return False
        if r.status_code >= 400:
            log.warning("whatsapp: HTTP %s: %s", r.status_code, r.text[:200])
            return False
        return True

    async def _wa_text(self, to: str, text: str) -> bool:
        return await self._wa({"to": to, "type": "text", "text": {"body": _clip(text, WA_MAX), "preview_url": True}})

    async def _wa_send(self, link: dict, rows: list[NotificationRow]) -> bool:
        """Free text inside the 24 h service window, else the approved template (title, detail)."""
        to = link["id"]
        inbound = _parse(link.get("inbound"))
        if inbound is not None and _now() - inbound < WA_WINDOW:
            text = self._compose(rows, "wa")
            url = self._url(rows[0] if len(rows) == 1 else None)
            return await self._wa_text(to, f"{text}\n\n{url}" if url else text)
        template = self._setting("whatsapp_template")
        if not template:
            log.info("whatsapp: outside the 24 h window and no WHATSAPP_TEMPLATE: alert held back")
            return False
        n = rows[0]
        title = n.title if len(rows) == 1 else f"{len(rows)} updates for your portfolio"
        detail = self._detail(n) if len(rows) == 1 else "; ".join(r.title for r in rows)
        params = [{"type": "text", "text": _clip(title, 60)}, {"type": "text", "text": _clip(detail or "-", 200)}]
        return await self._wa({"to": to, "type": "template", "template": {
            "name": template, "language": {"code": self._setting("whatsapp_template_lang") or "en"},
            "components": [{"type": "body", "parameters": params}]}})

    async def send_text(self, channel: Channel, chat_id: str, text_tg: str, text_wa: str | None = None) -> bool:
        if channel == "telegram":
            return await self._tg_send(chat_id, text_tg)
        return await self._wa_text(chat_id, text_wa if text_wa is not None else re.sub(r"</?b>", "*", text_tg))

    # ------------------------------------------------------------ forwarding
    def forward(self, session: str, rows: list[NotificationRow]) -> None:
        """Hand autopilot notifications to the session's linked chats in the background. Never raises."""
        rows = [n for n in rows if n.kind in FORWARD_KINDS]
        if not rows:
            return
        try:
            linked = [ch for ch in CHANNELS if self.link_of(session, ch)]
        except Exception:
            log.warning("chat: links unreadable", exc_info=True)
            return
        if not linked:
            return
        try:
            task = asyncio.get_running_loop().create_task(self.deliver(session, list(rows)))
        except RuntimeError:
            return
        self._bg.add(task)
        task.add_done_callback(self._bg.discard)

    async def deliver(self, session: str, rows: list[NotificationRow]) -> int:
        """Send now (awaited by tests and the watcher); returns how many chat messages went out."""
        sent = 0
        async with self._lock:
            for ch in CHANNELS:
                link = self.link_of(session, ch)
                if not link:
                    continue
                if not self.configured(ch):
                    if ch not in self._warned:
                        self._warned.add(ch)
                        log.info("chat: %s alerts not sent: the channel has no credentials", ch)
                    continue
                now = _now()
                pick = self._pick(ch, link["id"], rows, now)
                if not pick:
                    continue
                if len(self._recent(ch, link["id"], now)) >= MAX_PER_DAY:
                    log.info("chat: %s daily limit reached for a chat", ch)
                    continue
                if ch == "telegram":
                    one = pick[0] if len(pick) == 1 else None
                    ok = await self._tg_send(link["id"], self._compose(pick, "tg"), image=one.image if one else None,
                                             url=self._url(one),
                                             button="Review" if one is not None and one.kind == "prepared"
                                             else "Open in Sidereon")
                else:
                    ok = await self._wa_send(link, pick)
                if ok:
                    self._record(ch, link["id"], [self._item(n) for n in pick], now)
                    sent += 1
        return sent

    async def test(self, session: str, channel: Channel) -> ChatTestResult:
        if not self.configured(channel):
            return ChatTestResult(sent=False, reason="This channel is not set up on this server yet.")
        link = self.link_of(session, channel)
        if not link:
            return ChatTestResult(sent=False, reason="Link a chat first.")
        if len(self._recent(channel, link["id"])) >= MAX_PER_DAY:
            return ChatTestResult(sent=False, reason="Today's alert limit is reached.")
        if channel == "telegram":
            ok = await self._tg_send(link["id"], "🔔 <b>Sidereon alerts are on</b>\nYou will hear from us here only "
                                     "when something matters for your portfolio. Send /status any time.",
                                     url=self._url(None))
        else:
            ok = await self._wa_send(link, [NotificationRow(
                id="test", session=session, kind="trigger", title="Sidereon alerts are on",
                caption="YOU WILL HEAR FROM US ONLY WHEN SOMETHING MATTERS")])
        if ok:
            self._record(channel, link["id"], [], _now())
        return ChatTestResult(sent=ok, reason="Sent. Check your chat." if ok else "It did not go through. Try again "
                                                                                  "later.")

    # ------------------------------------------------------------ inbound
    async def handle_inbound(self, channel: Channel, chat_id: str, name: str | None, text: str) -> None:
        """One message from a chat: link, command or a question for the analyst. Replies in the same chat."""
        text = (text or "").strip()
        cmd = text.split()[0].lower().lstrip("/").split("@")[0] if text else ""
        session = self.session_for(channel, chat_id)

        if cmd in ("start", "link") or (session is None and _CODE_RE.search(text.upper())):
            new = self._redeem(channel, text)
            if new is not None:
                self._set_link(new, channel, chat_id, name)
                await self.send_text(channel, chat_id, await self._welcome(new, name))
                return
            if session is None:
                await self.send_text(channel, chat_id, self._unlinked_text(code_given=len(text.split()) > 1))
                return
        if session is None:
            await self.send_text(channel, chat_id, self._unlinked_text(code_given=False))
            return
        self._touch_inbound(session, channel)
        if cmd in ("stop", "unsubscribe", "unlink"):
            self.unlink(session, channel)
            await self.send_text(channel, chat_id, "Alerts are off in this chat. Turn them on again in Sidereon → "
                                                   "Alerts.")
            return
        if cmd in ("help", "start"):
            await self.send_text(channel, chat_id, self._help_text())
            return
        if cmd == "status":
            await self.send_text(channel, chat_id, await self._status_text(session))
            return
        if cmd == "alerts":
            await self.send_text(channel, chat_id, self._alerts_text(session))
            return
        lock = self._replying.setdefault(f"{channel}:{chat_id}", asyncio.Lock())
        if lock.locked():
            await self.send_text(channel, chat_id, "Still working on your last question…")
            return
        async with lock:
            if channel == "telegram":
                await self._tg("sendChatAction", {"chat_id": chat_id, "action": "typing"})
            answer = await self._ask(session, text)
            await self.send_text(channel, chat_id, _md_to_tg(answer), _md_to_wa(answer))

    def _unlinked_text(self, code_given: bool) -> str:
        if code_given:
            return "That code is not valid any more. Open Sidereon → Alerts and tap the button again for a new one."
        return "Hi! I'm Sidereon's alert bot. To link this chat, open Sidereon → Alerts and tap Telegram or WhatsApp."

    def _help_text(self) -> str:
        return ("<b>Sidereon in your chat</b>\n"
                "I message you only when something matters for your portfolio: an event crossing its level, "
                "protection that is priced and ready, your weekly check-up.\n\n"
                "/status — your portfolio and plan now\n/alerts — the latest alerts\n/stop — stop alerts here\n\n"
                "Or just ask, e.g. <i>what is my biggest risk?</i>")

    async def _welcome(self, session: str, name: str | None) -> str:
        hi = f"Hi {html.escape(name.split()[0])}! " if name else ""
        status = await self._status_text(session)
        return (f"✅ {hi}<b>This chat is linked to Sidereon.</b>\nI'll message you only when something matters. "
                f"Send /help for what I can do.\n\n{status}")

    async def _status_text(self, session: str) -> str:
        from app.services.plan import k_usd

        plan_svc = getattr(self.c, "plan", None)
        if plan_svc is None:
            return "Your plan is not available right now."
        try:
            plan = await asyncio.wait_for(plan_svc.plan(session), 20.0)
        except Exception:
            log.info("chat: status without a plan", exc_info=True)
            return "I couldn't reach your plan just now. Try again in a minute."
        if plan.start_value_usd <= 0:
            return "No holdings yet. Connect an account in Sidereon and I'll start watching."
        lines = [f"<b>Your portfolio · {html.escape(k_usd(plan.start_value_usd))}</b>",
                 f"Bad case ({plan.horizon_days} days): {html.escape(k_usd(plan.baseline.bad_case_usd))}"]
        if plan.steps:
            lines[-1] += f" → {html.escape(k_usd(plan.with_plan.bad_case_usd))} with the plan"
            lines.append("")
            lines.append(f"<b>{len(plan.steps)} small step{'s' if len(plan.steps) > 1 else ''} ready</b>")
            lines += [f"{s.rank}. {html.escape(s.title)}" for s in plan.steps[:3]]
        else:
            lines.append("Nothing urgent. I'll keep watching.")
        return "\n".join(lines)

    def _alerts_text(self, session: str) -> str:
        rows = [n for n in self.db.notifications.list(session, 10) if n.kind in FORWARD_KINDS][:5]
        if not rows:
            return "No alerts yet. All quiet."
        out = ["<b>Latest alerts</b>"]
        now = _now()
        for n in rows:
            t = _parse(n.created_at)
            ago = ""
            if t is not None:
                mins = int((now - t).total_seconds() // 60)
                ago = f"{mins}m" if mins < 60 else f"{mins // 60}h" if mins < 48 * 60 else f"{mins // 1440}d"
            cap = _sentence(n.caption)
            out.append(f"{ICON.get(n.kind, '🔔')} {html.escape(n.title)}" + (f" — {html.escape(cap)}" if cap else "")
                       + (f" · {ago} ago" if ago else ""))
        return "\n".join(out)

    async def _ask(self, session: str, text: str) -> str:
        from app.ai.agent import ChatAgent
        from app.domain.models import ChatMessage

        parts: list[str] = []

        async def go() -> None:
            async for ev in ChatAgent(self.c).stream(session, [ChatMessage(role="user", content=text[:2000])]):
                if ev.get("type") == "text":
                    parts.append(ev.get("delta") or "")
                elif ev.get("type") == "error" and not parts:
                    parts.append(ev.get("message") or "")

        try:
            await asyncio.wait_for(go(), AGENT_TIMEOUT)
        except Exception:
            log.warning("chat: analyst failed", exc_info=True)
        answer = "".join(parts).strip()
        return answer or "I couldn't answer that just now. Try /status, or ask again in a minute."

    # ------------------------------------------------------------ Telegram updates
    async def telegram_update(self, update: dict) -> None:
        msg = update.get("message") or update.get("edited_message") or {}
        chat = msg.get("chat") or {}
        if chat.get("type") != "private" or not msg.get("text"):
            return
        sender = msg.get("from") or {}
        await self.handle_inbound("telegram", str(chat["id"]), sender.get("first_name"), msg["text"])

    async def _tg_setup(self) -> bool:
        """getMe (bot username), commands, and webhook (public https) or polling. True = poll."""
        me = await self._tg("getMe", {})
        if me:
            self._bot_username = (me.get("result") or {}).get("username")
        await self._tg("setMyCommands", {"commands": TG_COMMANDS})
        if self.public_https and not self._setting("telegram_polling"):
            ok = await self._tg("setWebhook", {"url": f"{self.base_url}/api/notify/telegram/webhook",
                                               "secret_token": self.tg_secret, "allowed_updates": ["message"]})
            if ok:
                return False
        await self._tg("deleteWebhook", {"drop_pending_updates": False})
        return True

    async def _tg_poll(self) -> None:
        offset = 0
        while True:
            data = await self._tg("getUpdates", {"offset": offset, "timeout": POLL_WAIT,
                                                 "allowed_updates": ["message"]}, timeout=POLL_WAIT + 15)
            if data is None:
                await asyncio.sleep(5)
                continue
            for upd in data.get("result") or []:
                offset = max(offset, int(upd.get("update_id", 0)) + 1)
                task = asyncio.create_task(self.telegram_update(upd))
                self._bg.add(task)
                task.add_done_callback(self._bg.discard)

    # ------------------------------------------------------------ WhatsApp webhook
    def wa_signature_ok(self, body: bytes, header: str | None) -> bool:
        secret = self._setting("whatsapp_app_secret")
        if not secret or not header or not header.startswith("sha256="):
            return False
        want = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(want, header.removeprefix("sha256="))

    async def whatsapp_payload(self, payload: dict) -> None:
        for entry in payload.get("entry") or []:
            for change in entry.get("changes") or []:
                value = change.get("value") or {}
                names = {c.get("wa_id"): (c.get("profile") or {}).get("name") for c in value.get("contacts") or []}
                for m in value.get("messages") or []:
                    if m.get("type") == "text":
                        text = (m.get("text") or {}).get("body") or ""
                    elif m.get("type") == "button":
                        text = (m.get("button") or {}).get("text") or ""
                    else:
                        continue
                    sender = str(m.get("from") or "")
                    if sender:
                        await self.handle_inbound("whatsapp", sender, names.get(sender), text)

    # ------------------------------------------------------------ background
    def start(self) -> None:
        """Telegram polling (when not on a webhook) and the autopilot watcher; idempotent, no-op without channels."""
        if self._tasks and not all(t.done() for t in self._tasks):
            return
        if not any(self.configured(ch) for ch in CHANNELS):
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._tasks = [loop.create_task(self._run_background())]

    async def _run_background(self) -> None:
        jobs = [self._watch()]
        if self.configured("telegram") and await self._tg_setup():
            jobs.append(self._tg_poll())
        await asyncio.gather(*jobs)

    def stop(self) -> None:
        for t in self._tasks:
            t.cancel()
        self._tasks = []

    async def _watch(self) -> None:
        every = max(60.0, float(self._setting("chat_watch_minutes", 15.0) or 15.0) * 60.0)
        while True:
            await asyncio.sleep(every)
            for session in self.sessions():
                with contextlib.suppress(Exception):
                    await asyncio.wait_for(self.c.autopilot.run(session), RUN_TIMEOUT)


def chat_notifier(container: Any) -> ChatNotifier:
    """The container's notifier (attached on first use)."""
    svc = container.__dict__.get("_chat_notifier")
    if svc is None:
        svc = ChatNotifier(container)
        container.__dict__["_chat_notifier"] = svc
    return svc

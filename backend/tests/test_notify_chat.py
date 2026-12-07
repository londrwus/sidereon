import asyncio
import hashlib
import hmac
import json
from datetime import UTC, datetime, timedelta
from functools import cached_property
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_intel_support import FakeContainer

from app.core.cache import MemoryCache
from app.core.db import Database, NotificationRow
from app.services import notify_chat as nc
from app.services.autopilot import AutopilotServiceImpl
from app.services.notify_chat import chat_notifier
from app.services.plan import PlanServiceImpl

SESSION = "sess-1"
TG_CHAT = "4242"
WA_ID = "447700900123"


def run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def _memory_cache(monkeypatch):
    from app.core import cache

    monkeypatch.setattr(cache, "_cache", MemoryCache())


class Apis:
    """Recorded Telegram Bot API + WhatsApp Cloud API."""

    def __init__(self) -> None:
        self.tg: list[tuple[str, dict]] = []
        self.wa: list[dict] = []
        self.wa_auth: list[str | None] = []
        self.fail_photo = False

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content or b"{}")
        if request.url.host == "api.telegram.org":
            method = request.url.path.rsplit("/", 1)[-1]
            self.tg.append((method, body))
            if method == "sendPhoto" and self.fail_photo:
                return httpx.Response(400, json={"ok": False, "description": "Bad Request: wrong file"})
            if method == "getMe":
                return httpx.Response(200, json={"ok": True, "result": {"username": "SidereonBot"}})
            return httpx.Response(200, json={"ok": True, "result": True})
        if request.url.host == "graph.facebook.com":
            self.wa.append(body)
            self.wa_auth.append(request.headers.get("authorization"))
            return httpx.Response(200, json={"messages": [{"id": "wamid.1"}]})
        return httpx.Response(404)

    def sent(self, method: str | None = None) -> list[dict]:
        return [b for m, b in self.tg if m in (("sendMessage", "sendPhoto") if method is None else (method,))]


@pytest.fixture
def apis(monkeypatch):
    fake = Apis()
    monkeypatch.setattr(nc, "get_client",
                        lambda *a, **k: httpx.AsyncClient(transport=httpx.MockTransport(fake.handler)))
    return fake


class ChatContainer(FakeContainer):
    def __init__(self, db: Database, **kw) -> None:
        super().__init__()
        self.db = db
        settings = {
            "telegram_bot_token": "123:abc", "telegram_bot_username": "SidereonBot", "telegram_webhook_secret": None,
            "telegram_polling": False, "whatsapp_token": "wa-token", "whatsapp_phone_id": "1001",
            "whatsapp_number": "+1 555 000 1234", "whatsapp_verify_token": "verify-me",
            "whatsapp_app_secret": "app-secret", "whatsapp_template": "sidereon_alert", "whatsapp_template_lang": "en",
            "public_base_url": "https://sidereon.app", "chat_watch_minutes": 15,
        }
        settings.update(kw)
        self.settings = SimpleNamespace(**vars(self.settings), **settings)

    @cached_property
    def plan(self):
        return PlanServiceImpl(self)

    @cached_property
    def autopilot(self):
        return AutopilotServiceImpl(self)


@pytest.fixture
def c(tmp_path):
    return ChatContainer(Database(tmp_path / "t.db"))


def link(n, channel="telegram", chat_id=TG_CHAT, name="Ada Lovelace"):
    code = n.link_code(SESSION, channel).code
    run(n.handle_inbound(channel, chat_id, name, f"/start {code}" if channel == "telegram" else f"START {code}"))
    return code


def row(market="polymarket:102", kind="prepared", rule="rule_1") -> NotificationRow:
    action = {"type": "open_step", "step_id": f"protect:{market}", "market_id": market, "label": "Review"} \
        if kind == "prepared" else {"type": "open_market", "market_id": market, "label": "Open"}
    return NotificationRow(id=f"ntf_{market}_{kind}", session=SESSION, kind=kind, rule_id=rule,
                           title="Fed cut cover is ready" if kind == "prepared" else "Fed cut at 62%",
                           caption="PAY $12 → GET $40" if kind == "prepared" else "PASSED YOUR 60% LINE",
                           image="https://img.example/fed.png", action_json=json.dumps(action))


# ------------------------------------------------------------------------------------------------ linking


def test_link_codes_and_deep_links(c):
    n = chat_notifier(c)
    tg = n.link_code(SESSION, "telegram")
    assert tg.url == f"https://t.me/SidereonBot?start={tg.code}" and len(tg.code) == nc.CODE_LEN
    wa = n.link_code(SESSION, "whatsapp")
    assert wa.url == f"https://wa.me/15550001234?text=START%20{wa.code}"
    again = n.link_code(SESSION, "telegram")  # a new code replaces this session's old one for the channel
    assert n._redeem("telegram", tg.code) is None
    assert n._redeem("whatsapp", again.code) is None  # codes are per channel
    assert n._redeem("telegram", f"start {again.code.lower()}") == SESSION
    assert n._redeem("telegram", again.code) is None  # single use


def test_telegram_start_links_the_chat_and_welcomes(c, apis):
    n = chat_notifier(c)
    link(n)
    st = n.status(SESSION)
    assert st.telegram.linked and st.telegram.name == "Ada Lovelace" and st.telegram.handle == "@SidereonBot"
    assert not st.whatsapp.linked
    welcome = apis.sent()[-1]
    assert welcome["chat_id"] == TG_CHAT and "linked to Sidereon" in welcome["text"] and "Hi Ada" in welcome["text"]
    assert welcome["parse_mode"] == "HTML"


def test_expired_or_unknown_code_does_not_link(c, apis):
    n = chat_notifier(c)
    code = n.link_code(SESSION, "telegram").code
    codes = n._meta(nc.CODES_KEY)
    codes[code]["at"] = (datetime.now(UTC) - timedelta(minutes=20)).isoformat()
    n._put(nc.CODES_KEY, codes)
    run(n.handle_inbound("telegram", TG_CHAT, None, f"/start {code}"))
    run(n.handle_inbound("telegram", TG_CHAT, None, "what is my risk?"))
    assert not n.status(SESSION).telegram.linked
    texts = [m["text"] for m in apis.sent()]
    assert "not valid any more" in texts[0] and "To link this chat" in texts[1]


def test_one_chat_belongs_to_one_session(c, apis):
    n = chat_notifier(c)
    link(n)
    code = n.link_code("sess-2", "telegram").code
    run(n.handle_inbound("telegram", TG_CHAT, None, f"/start {code}"))
    assert n.session_for("telegram", TG_CHAT) == "sess-2"
    assert not n.status(SESSION).telegram.linked


def test_stop_unlinks(c, apis):
    n = chat_notifier(c)
    link(n, "whatsapp", WA_ID)
    assert n.status(SESSION).whatsapp.linked
    run(n.handle_inbound("whatsapp", WA_ID, None, "STOP"))
    assert not n.status(SESSION).whatsapp.linked and n.sessions() == []
    assert "Alerts are off" in apis.wa[-1]["text"]["body"]


# ------------------------------------------------------------------------------------------------ delivery


def test_telegram_alert_is_one_photo_with_a_review_button(c, apis):
    n = chat_notifier(c)
    link(n)
    assert run(n.deliver(SESSION, [row()])) == 1
    msg = apis.sent("sendPhoto")[-1]
    assert msg["photo"] == "https://img.example/fed.png"
    assert "<b>Fed cut cover is ready</b>" in msg["caption"] and "Pay $12 → get $40" in msg["caption"]
    assert "should" not in msg["caption"].lower()
    button = msg["reply_markup"]["inline_keyboard"][0][0]
    assert button == {"text": "Review", "url": "https://sidereon.app/app/protect?market=polymarket%3A102"}
    # the same event never goes out twice within the TTL, even as a different notification
    assert run(n.deliver(SESSION, [row(kind="trigger")])) == 0


def test_several_items_are_one_message_and_info_stays_in_the_app(c, apis):
    n = chat_notifier(c)
    link(n)
    before = len(apis.sent())
    info = NotificationRow(id="i", session=SESSION, kind="info", title="Now watching: Fed", caption="X")
    rows = [row("polymarket:1", "trigger"), row("polymarket:1", "prepared"), row("polymarket:2", "trigger"), info]
    assert run(n.deliver(SESSION, rows)) == 1
    msgs = apis.sent()[before:]
    assert len(msgs) == 1
    text = msgs[0]["text"]
    assert "2 updates" in text and "Now watching" not in text
    assert text.count("Fed cut cover is ready") == 1  # one per event, the prepared cover wins


def test_photo_failure_falls_back_to_text_and_localhost_has_no_button(tmp_path, apis):
    c = ChatContainer(Database(tmp_path / "t.db"), public_base_url="http://localhost:5173")
    apis.fail_photo = True
    n = chat_notifier(c)
    link(n)
    assert run(n.deliver(SESSION, [row()])) == 1
    msg = apis.sent("sendMessage")[-1]
    assert "Fed cut cover is ready" in msg["text"] and "reply_markup" not in msg


def test_daily_cap(c, apis):
    n = chat_notifier(c)
    link(n)
    for i in range(nc.MAX_PER_DAY + 3):
        run(n.deliver(SESSION, [row(f"polymarket:{i}", "trigger")]))
    assert len(apis.sent()) - 1 == nc.MAX_PER_DAY  # minus the welcome
    assert n.status(SESSION).telegram.sent_24h == nc.MAX_PER_DAY


def test_whatsapp_text_inside_the_window_template_outside(c, apis):
    n = chat_notifier(c)
    link(n, "whatsapp", WA_ID, "Ada")
    assert run(n.deliver(SESSION, [row()])) == 1
    msg = apis.wa[-1]
    assert apis.wa_auth[-1] == "Bearer wa-token" and msg["messaging_product"] == "whatsapp"
    assert msg["type"] == "text" and msg["to"] == WA_ID
    assert "*Fed cut cover is ready*" in msg["text"]["body"]
    assert "https://sidereon.app/app/protect?market=polymarket%3A102" in msg["text"]["body"]
    links = n._meta(nc.LINKS_KEY)
    links[SESSION]["whatsapp"]["inbound"] = (datetime.now(UTC) - timedelta(days=2)).isoformat()
    n._put(nc.LINKS_KEY, links)
    assert run(n.deliver(SESSION, [row("polymarket:9", "trigger")])) == 1
    tpl = apis.wa[-1]
    assert tpl["type"] == "template" and tpl["template"]["name"] == "sidereon_alert"
    params = tpl["template"]["components"][0]["parameters"]
    assert params[0]["text"] == "Fed cut at 62%" and "Passed your 60% line" in params[1]["text"]


def test_unconfigured_channel_sends_nothing(tmp_path, apis):
    c = ChatContainer(Database(tmp_path / "t.db"), telegram_bot_token=None)
    n = chat_notifier(c)
    link(n)  # a stale link from when the bot was set up
    assert run(n.deliver(SESSION, [row()])) == 0
    assert run(n.test(SESSION, "telegram")).sent is False


# ------------------------------------------------------------------------------------------------ chatting


def test_status_help_alerts_and_questions(c, apis):
    n = chat_notifier(c)
    link(n)
    c.db.notifications.add_many([row()])
    run(n.handle_inbound("telegram", TG_CHAT, None, "/status"))
    assert "Your portfolio" in apis.sent()[-1]["text"] and "Bad case" in apis.sent()[-1]["text"]
    run(n.handle_inbound("telegram", TG_CHAT, None, "/alerts@SidereonBot"))
    assert "Fed cut cover is ready" in apis.sent()[-1]["text"]
    run(n.handle_inbound("telegram", TG_CHAT, None, "/help"))
    assert "/status" in apis.sent()[-1]["text"]
    run(n.handle_inbound("telegram", TG_CHAT, None, "what is my biggest risk?"))
    assert apis.tg[-2][0] == "sendChatAction"
    answer = apis.sent()[-1]["text"]
    assert answer and "couldn't answer" not in answer  # the rule-based analyst answered


def test_group_chats_are_ignored(c, apis):
    n = chat_notifier(c)
    run(n.telegram_update({"update_id": 1, "message": {"chat": {"id": -5, "type": "group"}, "text": "/status"}}))
    assert apis.tg == []


# ------------------------------------------------------------------------------------------------ autopilot


def test_autopilot_forwards_fired_rules_to_the_linked_chat(c, apis, monkeypatch):
    n = chat_notifier(c)
    link(n)
    got: list[list[NotificationRow]] = []
    monkeypatch.setattr(n, "forward", lambda session, rows: got.append(rows))
    from app.domain.models import AutopilotRuleInput, OddsLevelTrigger

    ap = c.autopilot
    mid = c.market_index.markets[0].id if hasattr(c.market_index, "markets") else None
    if mid is None:
        pytest.skip("fake index has no market list")
    p = float(c.market_index.markets[0].prob_yes)
    run(ap.create_rule(SESSION, AutopilotRuleInput(
        trigger=OddsLevelTrigger(type="odds_above", market_id=mid, threshold=max(0.01, round(p - 0.05, 2))),
        actions=["notify"])))
    run(ap.run(SESSION))
    fired = [r for batch in got for r in batch]
    assert any(r.kind == "trigger" and r.rule_id for r in fired)


# ------------------------------------------------------------------------------------------------ webhooks


@pytest.fixture
def client(c, apis):
    from app.api import notify
    from app.deps import get_container, get_session

    app = FastAPI()
    app.include_router(notify.router, prefix="/api")
    app.dependency_overrides[get_container] = lambda: c
    app.dependency_overrides[get_session] = lambda: SESSION
    return TestClient(app)


def test_api_link_status_unlink(client, c):
    r = client.post("/api/notify/link?channel=telegram")
    assert r.status_code == 200 and r.json()["url"].startswith("https://t.me/SidereonBot?start=")
    code = r.json()["code"]
    upd = {"update_id": 7, "message": {"chat": {"id": 99, "type": "private"}, "from": {"first_name": "Ada"},
                                       "text": f"/start {code}"}}
    assert client.post("/api/notify/telegram/webhook", json=upd).status_code == 403
    secret = chat_notifier(client.app.dependency_overrides[__import__("app.deps", fromlist=["x"]).get_container]()) \
        .tg_secret
    assert client.post("/api/notify/telegram/webhook", json=upd,
                       headers={"X-Telegram-Bot-Api-Secret-Token": secret}).status_code == 200
    st = client.get("/api/notify/status").json()
    assert st["telegram"]["linked"] and st["telegram"]["name"] == "Ada"
    st = client.delete("/api/notify/link?channel=telegram").json()
    assert not st["telegram"]["linked"]


def test_whatsapp_webhook_verify_and_signature(client):
    ok = client.get("/api/notify/whatsapp/webhook",
                    params={"hub.mode": "subscribe", "hub.verify_token": "verify-me", "hub.challenge": "42"})
    assert ok.status_code == 200 and ok.text == "42"
    bad = client.get("/api/notify/whatsapp/webhook",
                     params={"hub.mode": "subscribe", "hub.verify_token": "nope", "hub.challenge": "42"})
    assert bad.status_code == 403
    code = client.post("/api/notify/link?channel=whatsapp").json()["code"]
    body = json.dumps({"entry": [{"changes": [{"value": {
        "contacts": [{"wa_id": WA_ID, "profile": {"name": "Ada"}}],
        "messages": [{"from": WA_ID, "type": "text", "text": {"body": f"START {code}"}}]}}]}]}).encode()
    assert client.post("/api/notify/whatsapp/webhook", content=body,
                       headers={"X-Hub-Signature-256": "sha256=deadbeef"}).status_code == 403
    sig = "sha256=" + hmac.new(b"app-secret", body, hashlib.sha256).hexdigest()
    assert client.post("/api/notify/whatsapp/webhook", content=body,
                       headers={"X-Hub-Signature-256": sig, "Content-Type": "application/json"}).status_code == 200
    st = client.get("/api/notify/status").json()
    assert st["whatsapp"]["linked"] and st["whatsapp"]["name"] == "Ada"

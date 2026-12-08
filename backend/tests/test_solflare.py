import asyncio
import json
from datetime import UTC, datetime, timedelta
from functools import cached_property
from pathlib import Path
from types import SimpleNamespace

import base58
import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_intel_support import FakeContainer

from app.core.cache import MemoryCache
from app.core.db import Database, NotificationRow
from app.domain.models import Materiality
from app.services import notify_solflare as nf
from app.services.autopilot import AutopilotServiceImpl
from app.services.notify_solflare import SolflareNotifier, SolflareOptIn, solflare_notifier
from app.services.plan import PlanServiceImpl

FIX = Path(__file__).parent / "fixtures" / "solflare"
SESSION = "sess-1"


def run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def _memory_cache(monkeypatch):
    from app.core import cache

    monkeypatch.setattr(cache, "_cache", MemoryCache())


def fixture(name: str, **subs: str) -> dict:
    text = (FIX / name).read_text()
    for k, v in subs.items():
        text = text.replace("{" + k + "}", v)
    return json.loads(text)


class Wallet:
    def __init__(self) -> None:
        self.sk = Ed25519PrivateKey.generate()
        self.pk = base58.b58encode(self.sk.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode()

    def sign(self, message: str) -> str:
        return base58.b58encode(self.sk.sign(message.encode())).decode()


class Solflare:
    """Recorded Solflare API: answers the check endpoint from a fixture and records unicasts."""

    def __init__(self, check: str = "check_subscribed.json", unicast_status: int = 200) -> None:
        self.check = check
        self.unicast_status = unicast_status
        self.casts: list[dict] = []
        self.auth: list[str | None] = []
        self.checks = 0

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content or b"{}")
        if request.url.path == nf.CHECK_PATH:
            self.checks += 1
            assert "authorization" not in request.headers  # the check endpoint needs no auth
            return httpx.Response(200, json=fixture(self.check, PUBLIC_KEY=body["publicKey"]))
        if request.url.path == nf.UNICAST_PATH:
            self.casts.append(body)
            self.auth.append(request.headers.get("authorization"))
            if self.unicast_status >= 400:
                return httpx.Response(self.unicast_status, json={"error": "unauthorized"})
            return httpx.Response(200, json=fixture("unicast_ok.json", PUBLIC_KEY=body["publicKey"],
                                                    TITLE=body["title"], BODY=body["body"]))
        return httpx.Response(404)


@pytest.fixture
def api(monkeypatch):
    fake = Solflare()
    monkeypatch.setattr(nf, "get_client", lambda *a, **k: httpx.AsyncClient(transport=httpx.MockTransport(fake.handler)))
    return fake


class SFContainer(FakeContainer):
    def __init__(self, db: Database, key: str | None = "dGVzdDprZXk=", **kw) -> None:
        super().__init__(**kw)
        self.db = db
        self.settings = SimpleNamespace(**vars(self.settings), solflare_notify_key=key,
                                        solflare_notify_url="https://notify.example", solflare_notify_domain=None,
                                        public_base_url="https://sidereon.app", solflare_watch_minutes=15)

    @cached_property
    def plan(self):
        return PlanServiceImpl(self)

    @cached_property
    def autopilot(self):
        return AutopilotServiceImpl(self)


@pytest.fixture
def c(tmp_path):
    return SFContainer(Database(tmp_path / "t.db"))


def opt_in(n: SolflareNotifier, w: Wallet, session: str = SESSION) -> None:
    msg = n.optin_message(session, w.pk)
    n.opt_in(session, SolflareOptIn(public_key=w.pk, message=msg, signature=w.sign(msg)))


def act_row(market="polymarket:102", kind="prepared") -> NotificationRow:
    action = {"type": "open_step", "step_id": f"protect:{market}", "market_id": market, "label": "Review"} \
        if kind == "prepared" else {"type": "open_market", "market_id": market, "label": "Open"}
    return NotificationRow(id=f"ntf_{market}_{kind}", session=SESSION, kind=kind, rule_id="rule_1",
                           title="Fed cut cover is ready" if kind == "prepared" else "Fed cut at 62%",
                           caption="PAY $12 → GET $40" if kind == "prepared" else "WORTH A LOOK · SEE YOUR PLAN",
                           image="https://img.example/fed.png", action_json=json.dumps(action))


# ------------------------------------------------------------------------------------------------ opt-in


def test_opt_in_needs_the_wallets_signature_for_this_session(c):
    n = solflare_notifier(c)
    w, other = Wallet(), Wallet()
    msg = n.optin_message(SESSION, w.pk)
    assert w.pk in msg and "sends no transaction" in msg
    with pytest.raises(ValueError, match="signature"):
        n.opt_in(SESSION, SolflareOptIn(public_key=w.pk, message=msg, signature=other.sign(msg)))
    with pytest.raises(ValueError, match="does not match"):  # signed for another session
        n.opt_in("other", SolflareOptIn(public_key=w.pk, message=msg, signature=w.sign(msg)))
    old = n.optin_message(SESSION, w.pk, datetime.now(UTC) - timedelta(minutes=30))
    with pytest.raises(ValueError, match="expired"):
        n.opt_in(SESSION, SolflareOptIn(public_key=w.pk, message=old, signature=w.sign(old)))
    with pytest.raises(ValueError, match="public key"):
        n.opt_in(SESSION, SolflareOptIn(public_key="nope", message=msg, signature=w.sign(msg)))
    assert n.keys_for(SESSION) == []
    n.opt_in(SESSION, SolflareOptIn(public_key=w.pk, message=msg, signature=w.sign(msg)))
    assert n.keys_for(SESSION) == [w.pk] and n.sessions() == [SESSION]
    n.opt_out(SESSION, w.pk)
    assert n.keys_for(SESSION) == [] and n.sessions() == []


# ------------------------------------------------------------------------------------------------ delivery


def test_act_alert_is_unicast_once_with_a_deep_link(c, api):
    n = solflare_notifier(c)
    w = Wallet()
    opt_in(n, w)
    assert run(n.deliver(SESSION, [act_row()])) == 1
    cast = api.casts[0]
    assert api.auth[0] == "Basic dGVzdDprZXk="
    assert cast["publicKey"] == w.pk and cast["topic"] == "transactional" and cast["platform"] == "all"
    assert cast["title"] == "Fed cut cover is ready" and len(cast["title"]) <= nf.TITLE_MAX
    assert "pay $12 to get $40" in cast["body"] and len(cast["body"]) <= nf.BODY_MAX
    assert "should" not in cast["body"].lower()
    assert cast["actionUrl"] == "https://sidereon.app/app/protect?market=polymarket%3A102"
    assert cast["image"] == "https://img.example/fed.png" and cast["icon"] == "https://sidereon.app/favicon.svg"
    # the same item never goes out twice, even as a new notification row
    assert run(n.deliver(SESSION, [act_row(kind="trigger")])) == 0
    assert len(api.casts) == 1


def test_rate_limit_gap_and_daily_cap(c, api):
    n = solflare_notifier(c)
    w = Wallet()
    opt_in(n, w)
    assert run(n.deliver(SESSION, [act_row("polymarket:1"), act_row("polymarket:2")])) == 1  # MIN_GAP
    for i in range(3, nf.MAX_PER_DAY + 6):
        sent = n._sent(w.pk)
        sent["times"] = [(datetime.fromisoformat(t) - timedelta(minutes=20)).isoformat() for t in sent["times"]]
        n._put(f"solflare:sent:{w.pk}", sent)
        run(n.deliver(SESSION, [act_row(f"polymarket:{i}")]))
    assert len(api.casts) == nf.MAX_PER_DAY
    assert run(n.status(SESSION, w.pk)).sent_24h == nf.MAX_PER_DAY


@pytest.mark.parametrize("check", ["check_unsubscribed.json", "check_muted.json"])
def test_nothing_is_sent_to_a_wallet_that_is_not_subscribed(c, api, check):
    api.check = check
    n = solflare_notifier(c)
    opt_in(n, Wallet())
    assert run(n.deliver(SESSION, [act_row()])) == 0 and api.casts == []


def test_a_failed_unicast_is_not_recorded(c, api):
    api.unicast_status = 401
    n = solflare_notifier(c)
    opt_in(n, Wallet())
    assert run(n.deliver(SESSION, [act_row()])) == 0
    api.unicast_status = 200
    assert run(n.deliver(SESSION, [act_row()])) == 1  # retried next time


def test_without_a_key_nothing_is_sent_and_nothing_raises(tmp_path, api):
    c = SFContainer(Database(tmp_path / "t.db"), key=None)
    n = solflare_notifier(c)
    w = Wallet()
    opt_in(n, w)
    n.forward(SESSION, [act_row()])  # outside a loop and without a key: a logged no-op
    assert run(n.deliver(SESSION, [act_row()])) == 0
    st = run(n.status(SESSION, w.pk))
    assert st.configured is False and st.subscribed is True and st.opted_in is True  # the check needs no key
    assert run(n.test(SESSION, w.pk)).sent is False
    assert n.ensure_watcher() is None and api.casts == []


def test_status_when_solflare_does_not_answer(c, monkeypatch):
    def down(request):
        raise httpx.ConnectError("down")

    monkeypatch.setattr(nf, "get_client", lambda *a, **k: httpx.AsyncClient(transport=httpx.MockTransport(down)))
    st = run(solflare_notifier(c).status(SESSION, Wallet().pk))
    assert st.subscribed is None and st.app_listed is None and st.configured is True


def test_test_alert(c, api):
    n = solflare_notifier(c)
    w = Wallet()
    assert run(n.test(SESSION, w.pk)).sent is False  # not opted in
    opt_in(n, w)
    r = run(n.test(SESSION, w.pk))
    assert r.sent is True and api.casts[-1]["title"] == "Sidereon alerts are on"
    assert api.casts[-1]["actionUrl"] == "https://sidereon.app/app#plan"
    assert run(n.test(SESSION, w.pk)).sent is False


# ------------------------------------------------------------------------------------------------ autopilot hook


def _mat(tier, level=None, side="yes", share=0.03):
    return Materiality(tier=tier, loss_share=share, worst_share=share * 3, watch_level=level, note="x", bad_side=side)


def test_only_act_tier_autopilot_items_reach_the_wallet(c, monkeypatch):
    from app.services import monitor

    table = {"polymarket:102": _mat("watch", 0.4)}
    monkeypatch.setattr(monitor, "materiality_for", lambda a: dict(table))
    forwarded: list[list[NotificationRow]] = []
    monkeypatch.setattr(SolflareNotifier, "forward", lambda self, s, rows: forwarded.append(list(rows)))
    rule = next(r for r in run(c.autopilot.list_rules(SESSION)) if r.trigger.type == "odds_above")
    m = next(x for x in c.market_index.markets if x.id == "polymarket:102")

    monkeypatch.setattr(m, "prob_yes", 0.30)
    run(c.autopilot.run(SESSION))  # below its level, weekly check-up: nothing for the wallet
    assert forwarded == []
    monkeypatch.setattr(m, "prob_yes", 0.41)
    fired = run(c.autopilot.run(SESSION)).fired
    assert any(f.rule_id == rule.id and f.kind == "prepared" for f in fired)
    sent = [r for rows in forwarded for r in rows]
    assert [r.kind for r in sent] == ["prepared"] and sent[0].rule_id == rule.id

    # a tier note: watch -> info (stays in the app), act -> trigger (forwarded)
    forwarded.clear()
    table["polymarket:105"] = _mat("watch", 0.6)
    c.autopilot._synced.clear()
    run(c.autopilot.list_rules(SESSION))
    table["polymarket:105"] = _mat("act", 0.6)
    c.autopilot._synced.clear()
    run(c.autopilot.list_rules(SESSION))
    kinds = [r.kind for rows in forwarded for r in rows]
    assert kinds == ["trigger"]  # the watch note stayed in the app


def test_forward_delivers_in_the_background(c, api):
    n = solflare_notifier(c)
    opt_in(n, Wallet())

    async def go():
        n.forward(SESSION, [act_row()])
        await asyncio.gather(*list(n._bg))

    run(go())
    assert len(api.casts) == 1


# ------------------------------------------------------------------------------------------------ routes


def test_routes(c, api):
    from app.api import solflare as routes
    from app.deps import get_container

    app = FastAPI()
    app.include_router(routes.router, prefix="/api")
    app.dependency_overrides[get_container] = lambda: c
    client = TestClient(app)
    h = {"X-Sidereon-Session": SESSION}
    w = Wallet()
    st = client.get("/api/solflare/status", params={"public_key": w.pk}, headers=h).json()
    assert st["configured"] is True and st["subscribed"] is True and st["transactional"] is True
    assert st["app_listed"] is True and st["opted_in"] is False and st["domain"] == "sidereon.app"
    bad = client.post("/api/solflare/alerts", json={"public_key": w.pk, "message": st["message"],
                                                    "signature": Wallet().sign(st["message"])}, headers=h)
    assert bad.status_code == 400
    ok = client.post("/api/solflare/alerts", json={"public_key": w.pk, "message": st["message"],
                                                   "signature": w.sign(st["message"])}, headers=h)
    assert ok.status_code == 200 and ok.json()["opted_in"] is True
    assert client.post("/api/solflare/test", params={"public_key": w.pk}, headers=h).json()["sent"] is True
    assert client.delete("/api/solflare/alerts", params={"public_key": w.pk}, headers=h).json()["opted_in"] is False
    assert client.get("/api/solflare/status", params={"public_key": "x" * 40}, headers=h).status_code == 400


# ------------------------------------------------------------------------------------------------ staked SOL


def test_staked_sol_and_liquid_staking_tokens_move_with_sol():
    from app.domain.models import Holding
    from app.services.matching import get_factor_graph

    g = get_factor_graph()
    for sym in ("SOL-STAKED", "JITOSOL", "MSOL", "BSOL", "JUPSOL", "INF"):
        h = Holding(id=sym, account_id="a", symbol=sym, name=sym, asset_class="crypto", quantity=1, price_usd=1,
                    value_usd=1, source="solana")
        p = g.profile(h)
        assert p.known and p.underlying == "SOL", sym

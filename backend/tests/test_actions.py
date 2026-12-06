"""Solana Actions / Blinks + Solana Pay endpoints (offline: fake index and venues)."""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.middleware.cors import CORSMiddleware

from app.api import actions as actions_api
from app.deps import get_container
from app.services.actions import ActionError, action_url, is_public, parse_amount
from tests.test_intel_support import FakeContainer, FakeVenues

WALLET = "9WzDXwBbmkg8ZTbNMqUxvQRAyrZzDsGYdLVL9zYtAWWM"


class OrderVenues(FakeVenues):
    def __init__(self) -> None:
        self.bodies: list[dict] = []

    async def jupiter_order(self, body):
        self.bodies.append(body)
        return 200, {"transaction": "AQID", "order": {"contractsDecimal": "10"}}


def make_client(markets=None, public_base_url=None):
    c = FakeContainer(markets=markets)
    c.settings.public_base_url = public_base_url
    venues = OrderVenues()
    c.hedge.venues = venues
    app = FastAPI()
    app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173"], allow_credentials=True, allow_methods=["*"],
                       allow_headers=["*"])
    app.include_router(actions_api.router, prefix="/api")
    actions_api.install(app)
    app.dependency_overrides[get_container] = lambda: c
    return TestClient(app), venues


def test_actions_json_and_headers():
    client, _ = make_client()
    r = client.get("/actions.json", headers={"Origin": "https://dial.to"})
    assert r.status_code == 200
    assert r.json()["rules"][0] == {"pathPattern": "/protect/*", "apiPath": "/api/actions/protect/*"}
    assert r.headers["access-control-allow-origin"] == "*"
    assert r.headers["x-blockchain-ids"].startswith("solana:5eykt4")


def test_preflight_from_any_origin():
    client, _ = make_client()
    r = client.options("/api/actions/protect/polymarket%3A101",
                       headers={"Origin": "https://dial.to", "Access-Control-Request-Method": "POST"})
    assert r.status_code == 204
    assert r.headers["access-control-allow-origin"] == "*"
    assert "x-action-version" in r.headers


def test_get_action_lists_amounts():
    client, _ = make_client(public_base_url="https://sidereon.app")
    r = client.get("/api/actions/protect/polymarket%3A101?side=yes")
    body = r.json()
    assert r.status_code == 200 and body["type"] == "action"
    assert "25%" in body["title"] and body["label"] == "Buy YES"
    hrefs = [a["href"] for a in body["links"]["actions"]]
    assert hrefs[0] == "https://sidereon.app/api/actions/protect/polymarket%3A101?side=yes&amount=10"
    assert hrefs[-1].endswith("amount={amount}")
    assert body["links"]["actions"][-1]["parameters"][0]["min"] == 5
    assert body["icon"].startswith("https://")


def test_get_disabled_when_not_on_solana():
    client, _ = make_client()
    body = client.get("/api/actions/protect/kalshi%3AKXHACK").json()
    assert body["disabled"] is True and body["error"]["message"]


def test_unknown_market_is_404_with_message():
    client, _ = make_client()
    r = client.get("/api/actions/protect/polymarket%3A999")
    assert r.status_code == 404 and r.json()["message"]


def test_post_builds_jupiter_order_for_amount():
    client, venues = make_client()
    r = client.post("/api/actions/protect/polymarket%3A101?side=no&amount=25", json={"account": WALLET})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body == {"type": "transaction", "transaction": "AQID", "message": body["message"]}
    order = venues.bodies[0]
    assert order["marketId"] == "POLY-101" and order["isYes"] is False and order["ownerPubkey"] == WALLET
    assert abs(int(order["depositAmount"]) / 1e6 - 25) < 0.05


@pytest.mark.parametrize("query,account,msg", [
    ("side=yes&amount=2", WALLET, "smallest"),
    ("side=yes&amount=abc", WALLET, "amount"),
    ("side=maybe&amount=10", WALLET, "side"),
    ("side=yes&amount=10", None, "wallet"),
    ("side=yes&amount=10", "not-a-key", "valid Solana"),
])
def test_post_errors_are_messages(query, account, msg):
    client, _ = make_client()
    r = client.post(f"/api/actions/protect/polymarket%3A101?{query}", json={"account": account})
    assert r.status_code >= 400
    assert msg.lower() in r.json()["message"].lower()


def test_share_links():
    client, _ = make_client(public_base_url="https://sidereon.app")
    body = client.get("/api/actions/share/polymarket%3A101?side=yes&amount=25").json()
    assert body["public"] is True and body["note"] is None
    assert body["solana_pay_url"].startswith("solana:https%3A%2F%2Fsidereon.app%2Fapi%2Factions%2Fprotect%2F")
    assert body["blink_url"].startswith("https://dial.to/?action=solana-action%3Ahttps%3A%2F%2Fsidereon.app")
    local = make_client()[0].get("/api/actions/share/polymarket%3A101").json()
    assert local["public"] is False and local["note"]


def test_helpers():
    assert is_public("https://sidereon.app") and not is_public("http://localhost:5173")
    assert not is_public("https://localhost:5173")
    assert action_url("https://x.io/", "polymarket:1", "yes", 25) == "https://x.io/api/actions/protect/polymarket%3A1?side=yes&amount=25"
    with pytest.raises(ActionError):
        parse_amount("1e9")

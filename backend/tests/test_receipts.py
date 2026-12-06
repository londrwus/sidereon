import asyncio
import copy

import pytest

from app.core.db import Database
from app.services.attest import AttestServiceImpl, parse_memo
from tests.test_intel_support import FakeContainer

SIG = "5" * 88
SIGNER = "9xQeWvG816bUx9EPjHmaT23yvVM2ZWbrrpZb9PusVFin"


def run(coro):
    return asyncio.run(coro)


def memo_tx(memo: str, signer: str = SIGNER, block_time: int = 4_000_000_000, err=None) -> dict:
    return {
        "slot": 123,
        "blockTime": block_time,
        "meta": {"err": err, "logMessages": [f'Program log: Memo (len {len(memo)}): "{memo}"']},
        "transaction": {"message": {
            "accountKeys": [{"pubkey": signer, "signer": True, "writable": True}],
            "instructions": [{"program": "spl-memo", "programId": "MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr",
                              "parsed": memo}],
        }},
    }


class FakeChain:
    def __init__(self):
        self.txs: dict[str, dict] = {}
        self.sigs: list[dict] = []

    async def __call__(self, cluster, method, params):
        if method == "getTransaction":
            return self.txs.get(params[0])
        if method == "getSignaturesForAddress":
            return self.sigs
        raise AssertionError(method)


def service(chain=None):
    c = FakeContainer()
    return AttestServiceImpl(c, db=Database(":memory:"), rpc=chain or FakeChain())


def test_parse_memo():
    f = parse_memo("sidereon:v1:0123456789abcdef:var95=1200:cvar95=1800:v=100000:h=90d:ev=5:abc-def@0.25")
    assert f["hash_prefix"] == "0123456789abcdef" and f["var95"] == 1200 and f["h"] == 90
    assert f["events"] == [{"id": "abc-def", "p": 0.25}]
    assert parse_memo("hello") is None and parse_memo("sidereon:v1:xyz") is None


def test_stamp_store_and_verify_match():
    chain = FakeChain()
    svc = service(chain)
    att = run(svc.attest("s", SIGNER))
    chain.txs[SIG] = memo_tx(att.memo)
    v = run(svc.verify(SIG, "devnet"))
    assert v.status == "match" and v.source == "sidereon" and v.snapshot_hash == att.snapshot_hash
    assert v.signer == SIGNER and v.block_time is not None and all(c.ok for c in v.checks)
    assert svc.receipt(att.snapshot_hash)["signature"] == SIG


def test_trustless_receipt_file_and_tamper():
    chain = FakeChain()
    svc = service(chain)
    att = run(svc.attest("s", None))
    chain.txs[SIG] = memo_tx(att.memo)
    other = service(chain)  # a different server without our database
    assert run(other.verify(SIG, "devnet")).status == "unknown"
    assert run(other.verify(SIG, "devnet", copy.deepcopy(att.summary))).status == "match"
    tampered = copy.deepcopy(att.summary)
    tampered["var95_usd"] = 1.0
    v = run(other.verify(SIG, "devnet", tampered))
    assert v.status == "mismatch" and not next(c for c in v.checks if "Fingerprint" in c.label).ok


def test_wrong_signer_and_not_receipt_and_missing():
    chain = FakeChain()
    svc = service(chain)
    att = run(svc.attest("s", SIGNER))
    chain.txs[SIG] = memo_tx(att.memo, signer="11111111111111111111111111111111")
    assert run(svc.verify(SIG)).status == "mismatch"
    chain.txs[SIG] = memo_tx("gm")
    assert run(svc.verify(SIG)).status == "not_a_receipt"
    assert run(svc.verify("4" * 88)).status == "not_found"
    with pytest.raises(ValueError):
        run(svc.verify("not-a-sig"))


def test_history_filters_sidereon_memos():
    chain = FakeChain()
    svc = service(chain)
    att = run(svc.attest("s", SIGNER))
    chain.sigs = [
        {"signature": "3" * 88, "blockTime": 1, "memo": "[5] hello", "err": None},
        {"signature": "2" * 88, "blockTime": 2, "memo": f"[{len(att.memo)}] {att.memo}", "err": None},
        {"signature": "1" * 88, "blockTime": 3, "memo": "[60] sidereon:v1:00000000000000aa:var95=5:v=9", "err": None},
    ]
    items = run(svc.history(SIGNER))
    assert [i.signature[0] for i in items] == ["1", "2"]
    assert items[1].known and not items[0].known and items[1].memo_fields["hash_prefix"] == att.snapshot_hash[:16]


def test_hash_survives_javascript_number_format():
    from app.services.attest import snapshot_hash

    py = {"var95_usd": 1200.0, "top_events": [{"p": 0.0, "swing_usd": -50.5}], "horizon_days": 90}
    js = {"var95_usd": 1200, "top_events": [{"p": 0, "swing_usd": -50.5}], "horizon_days": 90}
    assert snapshot_hash(py) == snapshot_hash(js)

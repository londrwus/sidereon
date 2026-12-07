"""Calibration audit/refit (scripts/quant_fit/calibration.py): point-in-time snapshots, the edge rule's sizing,
the refit recovering a known longshot bias, and the pack section round trip through adjust_probability. Offline."""
import math

import numpy as np
import pytest

from app.providers.markets.base import adjust_probability
from app.services import belief, quant
from scripts.quant_fit import calibration as C

DAY = 86400


def _market(mid, event, created, end, close, ts, ps, yes, cat="politics"):
    return {"id": mid, "event": event, "created": created, "end": end, "close": close, "yes": yes, "vol": 50_000.0,
            "cat": cat, "ts": np.array(ts, dtype=np.int64), "ps": np.array(ps, dtype=float)}


def test_snapshots_are_point_in_time():
    end = 200 * DAY
    # open for the whole window: 1/7/30/90 day snapshots, each the last price at or before end - h
    m1 = _market("a", "e1", 0, end, end, [0, end - 91 * DAY, end - 31 * DAY, end - 8 * DAY, end - 2 * DAY],
                 [0.5, 0.4, 0.3, 0.2, 0.1], 0.0)
    # created 20 days before end: only the 1 and 7 day snapshots exist
    m2 = _market("b", "e2", end - 20 * DAY, end, end, [end - 8 * DAY, end - 2 * DAY], [0.6, 0.7], 1.0)
    # resolved early (closed 10 days before the scheduled end): no 1 / 7 day snapshot after it closed
    m3 = _market("c", "e3", 0, end, end - 10 * DAY, [0, end - 31 * DAY], [0.2, 0.9], 1.0)
    R = C.snapshots([m1, m2, m3], "old")
    got = {(i, int(h)): float(p) for i, h, p in zip(R["id"], R["h"], R["p"])}
    assert got[("a", 90)] == 0.4 and got[("a", 30)] == 0.3 and got[("a", 7)] == 0.2 and got[("a", 1)] == 0.1
    assert ("b", 30) not in got and got[("b", 7)] == 0.6 and got[("b", 1)] == 0.7
    assert ("c", 1) not in got and ("c", 7) not in got and got[("c", 30)] == 0.9
    # stale price (> 3 days old) is not used
    m4 = _market("d", "e4", 0, end, end, [end - 91 * DAY, end - 60 * DAY], [0.5, 0.5], 0.0)
    R4 = C.snapshots([m4], "old")
    assert set(R4["h"].tolist()) == {90}


def test_finish_weights_each_event_horizon_once():
    end = 100 * DAY
    ms = [_market(f"m{i}", "multi", 0, end, end, [0], [0.1 * (i + 1)], float(i == 0)) for i in range(4)]
    ms[0]["ts"] = ms[1]["ts"] = ms[2]["ts"] = ms[3]["ts"] = np.array([end - 2 * DAY])
    R = C.finish(C.snapshots(ms, "old"))
    assert R["w"].sum() == pytest.approx(1.0)  # one event x one horizon (1 day)


def test_edge_rule_side_and_stake_match_belief_kelly():
    R = {"p": np.array([0.10, 0.50, 0.80]), "y": np.array([0.0, 1.0, 1.0]), "event": np.array(["a", "b", "c"])}
    q = np.array([0.05, 0.50, 0.86])  # NO edge on the longshot, none at 50/50, YES edge on the favourite
    side, c, stake, pnl, _flat = C.edge_bets(R, q, np.ones(3, bool), k=0.01, half_spread=0.005)
    assert side.tolist() == [-1, 0, 1]
    for i, (fair, ask) in enumerate([(0.95, 0.905), (None, None), (0.86, 0.805)]):
        if fair is None:
            assert stake[i] == 0 and pnl[i] == 0
            continue
        s, _ = belief.kelly_stake(fair, ask, 1.0)
        assert c[i] == pytest.approx(ask) and stake[i] == pytest.approx(s)
        assert pnl[i] == pytest.approx(s * (1.0 / ask - 1))  # both bets won
    # a fair price inside the spread never bets
    side, *_ = C.edge_bets(R, R["p"] + 0.004, np.ones(3, bool), k=0.0, half_spread=0.005)
    assert not side.any()


def test_carry_rule_matches_yield_ideas_arithmetic():
    # NO at 0.88 mid (ask 0.885), 28 days out; fair NO 0.93 -> E[return] = 0.93*0.998/0.885 - 1, APY over 30 days
    R = {"p": np.array([0.12, 0.12, 0.50]), "y": np.array([0.0, 1.0, 0.0]), "h": np.array([28, 28, 5]),
         "event": np.array(["a", "b", "c"]), "raw": np.array([0.12, 0.12, 0.5])}
    q = np.array([0.07, 0.07, 0.5])
    taken, side, ask, pred, ret, excess = C.carry_bets(R, q, np.ones(3, bool))
    er = 0.93 * 0.998 / 0.885 - 1
    assert taken.tolist() == [True, True, False] and side[:2].tolist() == [-1, -1]
    assert pred[0] == pytest.approx(er) and ask[0] == pytest.approx(0.885)
    assert ret[0] == pytest.approx(0.998 / 0.885 - 1) and ret[1] == pytest.approx(-1.0)
    assert excess[0] == pytest.approx(ret[0] - 0.033 * 30 / 365)
    # half the confidence halves the claimed edge; a fair price at the ask never bets
    _, _, _, pred_half, _, _ = C.carry_bets(R, q, np.ones(3, bool), conf=0.5)
    assert pred_half[0] == pytest.approx((0.885 + 0.5 * (0.93 - 0.885)) * 0.998 / 0.885 - 1)
    assert not C.carry_bets(R, 1 - (1 - R["p"]) - 0.005, np.ones(3, bool))[0].any()
    # the no-model baseline takes every favourite in the 85-98.5c band
    assert C.carry_bets(R, R["raw"], np.ones(3, bool), filter_on=False)[0].tolist() == [True, True, False]


def _synthetic(n_events=1500, b_true=1.35, seed=7):
    rng = np.random.default_rng(seed)
    z = rng.normal(0, 1.6, n_events)
    p = 1 / (1 + np.exp(-z))
    y = (rng.random(n_events) < 1 / (1 + np.exp(-b_true * z))).astype(float)
    return {"event": np.array([f"e{i}" for i in range(n_events)]), "id": np.array([f"m{i}" for i in range(n_events)]),
            "cat": rng.integers(0, len(C.CATS), n_events), "h": rng.choice(C.HORIZONS, n_events), "p": p, "y": y,
            "ev_close": np.arange(n_events) * 3600 + 1_700_000_000, "t": np.zeros(n_events),
            "logvol": np.full(n_events, 5.0), "n_event": np.ones(n_events), "src": np.array(["old"] * n_events)}


def test_refit_recovers_longshot_bias_and_beats_raw_out_of_sample():
    R = C.finish(_synthetic())
    train = np.arange(len(R["p"])) < 1000
    cells, _ = C.fit_cells(R, train, lam_h=10, lam_c=30)
    bs = [v["b"] for v in cells.values()]
    assert min(bs) > 1.0 and np.mean(bs) > 1.15 and all(abs(v["a"]) < 0.4 for v in cells.values())
    q = C.apply_cells(R, C.section_of(cells))
    sc = C.scores(R, ~train, {"raw": R["raw"], "refit": q})
    assert sc["refit"]["logloss"] < sc["raw"]["logloss"]
    # the edge rule on held-out rows makes money when the bias is real
    out = C.pnl_summary(R, q, ~train, k=0.01, half_spread=0.005)
    assert out["bets"] > 50 and out["kelly_roi"][0] > 0


def test_apply_cells_matches_adjust_probability():
    sec = C.section_of({"politics|90": {"a": -0.1, "b": 1.2, "n": 1}, "crypto|7": {"a": 0.05, "b": 1.1, "n": 1}})
    quant.set_pack({"calibration": sec})
    try:
        R = C.finish({"event": np.array(["a", "b", "c", "d"]), "id": np.array(["1", "2", "3", "4"]),
                      "cat": np.array([0, 2, 2, 1]), "h": np.array([90, 7, 30, 90]),
                      "p": np.array([0.3, 0.8, 0.4, 0.002]), "y": np.zeros(4), "ev_close": np.zeros(4),
                      "t": np.zeros(4), "logvol": np.zeros(4), "n_event": np.ones(4), "src": np.array(["old"] * 4)})
        q = C.apply_cells(R, sec)
        for i in range(4):
            assert q[i] == pytest.approx(adjust_probability(float(R["p"][i]), float(R["h"][i]),
                                                            C.CATS[int(R["cat"][i])]), abs=1e-9)
        assert q[2] == pytest.approx(0.4) and q[0] != pytest.approx(0.3)
    finally:
        quant.clear_pack_override()


def test_handset_matches_the_no_pack_fallback():
    quant.set_pack({})
    try:
        R = C.finish({"event": np.array(["a", "b", "c"]), "id": np.array(["1", "2", "3"]),
                      "cat": np.array([0, 3, 5]), "h": np.array([90, 30, 1]), "p": np.array([0.2, 0.7, 0.1]),
                      "y": np.zeros(3), "ev_close": np.zeros(3), "t": np.zeros(3), "logvol": np.zeros(3),
                      "n_event": np.ones(3), "src": np.array(["old"] * 3)})
        q = C.handset(R)
        for i in range(3):
            assert q[i] == pytest.approx(adjust_probability(float(R["p"][i]), float(R["h"][i]),
                                                            C.CATS[int(R["cat"][i])]))
    finally:
        quant.clear_pack_override()


def test_cluster_boot_and_cell_returns():
    x = np.array([1.0, 1.0, -1.0, 3.0])
    pt, lo, hi = C.cluster_boot(x, np.ones(4), np.array(["a", "a", "b", "c"]))
    assert pt == pytest.approx(1.0) and lo <= pt <= hi
    R = C.finish(_synthetic(n_events=3000))
    rows = C.cell_returns(R, np.ones(len(R["p"]), bool), 0.005, ("pb",))
    lows = [r for r in rows if r["pb"] == "<5"]
    # with b > 1 longshots are overpriced: buying NO in the <5% bucket returns more than buying YES there
    assert lows and lows[0]["no"][0] > lows[0]["yes"][0]


def test_live_pack_section_is_well_formed():
    pack = quant.get_pack()
    if pack is None or not pack.has_calibration():
        pytest.skip("no fitted pack")
    sec = pack.raw["calibration"]
    for key, v in sec["cells"].items():
        cat, h = key.split("|")
        assert cat in C.CATS and int(h) in C.HORIZONS
        assert 0.2 <= v["b"] <= 4.0 and abs(v["a"]) < 3
        q = adjust_probability(0.2, float(h), cat)
        assert 0.0 < q < 1.0 and math.isfinite(q)

"""Best mix for gain: the weights of the ordinary long holdings with the most expected gain over a year at a bad case
no worse than today's, as a few trades.

Objective. Maximise the expected 1y value of the portfolio, net of estimated trading costs, subject to the bad tail
staying where it is: CVaR95 of the end-value loss (the average of the worst 5% of years) no worse than today's, on the
risk model's own simulated scenarios (diffusion, fat tails, prediction-market event jumps). A Rockafellar-Uryasev LP
(HiGHS, the same machinery as allocation.solve_min_cvar). "More gain for the same bad case": money moves out of
holdings whose swings are poorly paid into holdings where the same risk earns more, and idle cash goes to work only as
far as the tail allows.

Estimation error. A max-return objective amplifies errors in expected returns, so the LP reads them shrunk halfway
(James-Stein) toward an equal reward-to-risk prior: cash rate + the holdings' average premium per unit of volatility x
each one's own volatility (Black-Litterman's equilibrium idea; shrinking toward the plain grand mean instead would hand
a low-volatility index fund a large unearned premium). A tilt needs to survive a large haircut on how much better or
worse each holding is paid for its risk. Cash keeps its rate. The tail comes from the model's paths unchanged.

Numbers shown. The bad case (5th percentile), the good case (95th), the average of the worst 5% (CVaR95), the chance of
a losing year and the certainty equivalent come from the forecast's own engine run (same inputs, paths and seed as POST
/risk/simulate at 365 days, common random numbers between before and after). The expected value before is that run's;
its change is the model's expected returns times the money moved, minus costs: a sample mean of fat-tailed paths is
ruled by a few huge right-tail draws (a small coin's sample mean can be twice its model return), so the exact model
figure is the honest one for a difference.

Constraints (all automatic, no knobs):
  * only ordinary long holdings move: stocks, ETFs, crypto, stablecoins and cash with a known profile, worth at least
    TINY_SHARE of the portfolio. Phoenix perps and their collateral, prediction-market shares, unknown tickers and dust
    stay exactly as they are (they are still in every scenario, so the mix is chosen around them);
  * long-only, the moved money stays the same (sum preserved), no position cut by more than half in one round;
  * a per-holding ceiling that keeps the mix diversified: 2 / (number of movable holdings), clipped to 15%..35%, for a
    single name or coin; DIVERSIFIER_CAP for cash, stablecoins and broad index funds; never below today's weight;
  * turnover: the full way to the best mix inside those bounds is measured first; one round moves at most half that
    distance, at least TURNOVER_MIN, at most TURNOVER_MAX of the portfolio (one-way);
  * estimated trading costs (TRADE_COST per side by class) are charged in the objective, the tail and the numbers.

Answer: "ok" with the trades as pairwise moves (sell X, buy Y), ordered greedily: the move adding the most expected gain
that keeps the optimiser's tail within today's, else the one freeing the most tail room. A move is kept only when it
adds more expected gain than the plan's step bar (materiality.step_bar) AND, on the forecast's own run (a second,
independent scenario set), the bad case (5th percentile) and the average of the worst 5% are both no worse than today's
beyond BAD_TOL of the portfolio. "close" when the round's expected gain is below max(MIN_GAIN_SHARE of the portfolio,
materiality.STEP_CE_USD); "none" when fewer than two holdings can move. Informational only: nothing trades.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

import numpy as np
from scipy import sparse
from scipy.optimize import linprog

from app.core.cache import cached
from app.domain.models import BestMix, BestMixHolding, BestMixMetrics, BestMixStep, BestMixTrade
from app.services import materiality, quant

log = logging.getLogger(__name__)

HORIZON = 365
OPT_PATHS = 4000  # scenarios the LP reads (the shown numbers use the forecast's own 20,000-path run) ...
DISTANCE_PATHS = 2000  # ... and the first of them that measure the full way (only its length is used)
BACK_OFF = (1.0, 0.75, 0.5)  # a group the second simulation rejects is retried at these shares of its size
OPT_SEED = 23
BETA = 0.95
BETAS = (0.95, 0.90)  # the LP holds the average of the worst 5% and of the worst 10% of years
SHRINK = 0.5  # James-Stein intensity toward an equal reward-to-risk prior
RISK_FREE = 0.035  # cash rate when no cash or stablecoin can move (factors.yaml risk_free)
TRADABLE = ("equity", "etf", "crypto", "stablecoin", "cash")
NON_RISKY = ("stablecoin", "cash")
TINY_SHARE = 0.005  # holdings below 0.5% of the portfolio (or TINY_USD) stay as they are
TINY_USD = 5.0
CUT_MAX = 0.5  # one round never sells more than half of a holding
SINGLE_CAP = (0.15, 0.35)  # clip(2 / n, ...) for a single stock or coin
DIVERSIFIER_CAP = 0.60  # cash, stablecoins, broad index funds
TURNOVER_SHARE = 0.5  # one round goes at most half the way to the best mix ...
TURNOVER_MIN = 0.10  # ... but may always move this much (or the whole way when it is shorter) ...
TURNOVER_MAX = 0.25  # ... and never more than this share of the portfolio
MIN_TRADE_SHARE = 0.01  # trades below 1% of the portfolio (or MIN_TRADE_USD) are dropped
MIN_TRADE_USD = 5.0
MIN_GAIN_SHARE = 0.001  # the round must add 0.1% of the portfolio a year in expected value ...
BAD_TOL = 0.001  # the bad case may move by at most 0.1% of the portfolio (simulation noise)
TRADE_COST = {"crypto": 0.003, "equity": 0.001, "etf": 0.001, "stablecoin": 0.0, "cash": 0.0}  # per side, estimated
MAX_STEPS = 8
CACHE_TTL = 120
METHOD = ("Most expected gain over a year for a bad case no worse than today's (the average of the worst 5% of "
          "simulated years, event jumps included); expected returns shrunk halfway toward equal pay for risk to allow "
          "for estimation error; long-only, per-holding ceilings, turnover capped at half the distance; costs included.")


# ===================================================================================================== the optimiser
def tail_loss(x: np.ndarray, g: np.ndarray, f: np.ndarray, charge: float = 0.0, beta: float = BETA) -> float:
    """CVaR_beta of the end-value loss 1 - (f + g x - charge), Rockafellar-Uryasev form (the LP's exact measure)."""
    loss = 1.0 - (f + g @ x - charge)
    a = float(np.quantile(loss, beta))
    return a + float(np.maximum(loss - a, 0.0).mean()) / (1.0 - beta)


def solve(m: np.ndarray, g: np.ndarray, f: np.ndarray, x0: np.ndarray, lo: np.ndarray, hi: np.ndarray,
          cost: np.ndarray, turnover: float | None = None, betas: tuple[float, ...] = BETAS) -> np.ndarray:
    """max (1 + m) . x - cost . |x - x0|   s.t.   CVaR_beta(1 - f - g x + cost . |x - x0|) <= today's for each beta,
    lo <= x <= hi, sum x = sum x0, sum |x - x0| <= 2 turnover.

    m: expected 1y return per movable holding; g: scenarios x movable holdings, gross returns; f: the fixed holdings'
    end value per scenario; weights are shares of today's whole portfolio. Two tail levels (worst 5% and worst 10%)
    keep the whole bad side in place, so the 1-in-20 bad case does not drift while the worst-5% average holds.
    Variables [x (n), d (n) >= |x - x0|, a_k (VaR), u_k (S) >= 0 per level]. x0 is feasible, so the answer never has
    less expected value or a worse tail on these scenarios; on failure, today's mix."""
    s, n = g.shape
    if n < 2 or np.all(hi - lo <= 1e-12):
        return x0.copy()
    k = len(betas)
    nv = 2 * n + k * (1 + s)
    c = np.concatenate([-(1.0 + m), cost, np.zeros(k * (1 + s))])
    eye = sparse.identity(n, format="csr")
    zn = sparse.csr_matrix((n, k * (1 + s)))
    rows = [sparse.hstack([eye, -eye, zn]), sparse.hstack([-eye, -eye, zn])]  # +-(x - x0) <= d
    b: list[Any] = [x0, -x0]
    scen = sparse.hstack([sparse.csr_matrix(-g), sparse.csr_matrix(np.tile(cost, (s, 1)))]).tocsr()
    for j, beta in enumerate(betas):
        # scenario s: loss - a - u_s <= 0  <=>  -g_s x + cost d - a - u_s <= f_s - 1
        blocks = [scen]
        for jj in range(k):
            if jj == j:
                blocks += [sparse.csr_matrix(-np.ones((s, 1))), -sparse.identity(s)]
            else:
                blocks += [sparse.csr_matrix((s, 1 + s))]
        rows.append(sparse.hstack(blocks))
        b.append(f - 1.0)
        tail = np.zeros(nv)
        off = 2 * n + j * (1 + s)
        tail[off] = 1.0
        tail[off + 1:off + 1 + s] = 1.0 / ((1.0 - beta) * s)
        rows.append(sparse.csr_matrix(tail.reshape(1, -1)))
        b.append([tail_loss(x0, g, f, beta=beta)])
    if turnover is not None:
        row = np.zeros(nv)
        row[n:2 * n] = 1.0
        rows.append(sparse.csr_matrix(row.reshape(1, -1)))
        b.append([2.0 * turnover])
    a_ub = sparse.vstack(rows).tocsr()
    b_ub = np.concatenate([np.atleast_1d(np.asarray(x, dtype=float)) for x in b])
    a_eq = sparse.csr_matrix(np.concatenate([np.ones(n), np.zeros(nv - n)]).reshape(1, -1))
    bounds = ([(float(lo_), float(hi_)) for lo_, hi_ in zip(lo, hi)] + [(0.0, None)] * n
              + ([(None, None)] + [(0.0, None)] * s) * k)
    try:
        res = linprog(c, A_ub=a_ub, b_ub=b_ub, A_eq=a_eq, b_eq=[float(x0.sum())], bounds=bounds, method="highs")
    except Exception:  # numerical failure: keep today's mix
        log.warning("best mix: LP failed", exc_info=True)
        return x0.copy()
    if not res.success:
        log.info("best mix: LP not solved: %s", res.message)
        return x0.copy()
    return np.clip(res.x[:n], lo, hi)


def within_tails(x: np.ndarray, x0: np.ndarray, g: np.ndarray, f: np.ndarray, cost: np.ndarray,
                 betas: tuple[float, ...] = BETAS, tol: float = 1e-9) -> bool:
    charge = float(cost @ np.abs(x - x0))
    return all(tail_loss(x, g, f, charge, b) <= tail_loss(x0, g, f, beta=b) + tol for b in betas)


def clean(x: np.ndarray, x0: np.ndarray, min_w: float) -> np.ndarray:
    """Drop trades below min_w and rebalance the rest so buys equal sells."""
    d = np.where(np.abs(x - x0) >= min_w, x - x0, 0.0)
    buys, sells = float(d[d > 0].sum()), float(-d[d < 0].sum())
    if buys <= 0 or sells <= 0:
        return x0.copy()
    if buys > sells:
        d = np.where(d > 0, d * sells / buys, d)
    else:
        d = np.where(d < 0, d * buys / sells, d)
    return x0 + d


def shrink_means(m: np.ndarray, risky: np.ndarray, vol: np.ndarray | None = None,
                 intensity: float = SHRINK) -> np.ndarray:
    """James-Stein shrinkage of the risky expected returns, `intensity` of the way toward a common target.

    With `vol` (each holding's own volatility) the target is an equal reward-to-risk prior: cash rate + k vol_i, k the
    holdings' average premium per unit of volatility (the equilibrium idea behind Black-Litterman: absent better
    information every asset is paid alike for its risk). A max-return objective then tilts only on the part of each
    premium that beats that prior, halved. Without `vol`: the grand mean (Jorion 1986). Cash keeps its rate."""
    out = m.copy()
    if risky.sum() < 2:
        return out
    if vol is None:
        bar = float(m[risky].mean())
        out[risky] = bar + (1.0 - intensity) * (m[risky] - bar)
        return out
    rf = float(m[~risky].mean()) if (~risky).any() else RISK_FREE
    v = np.maximum(vol[risky], 1e-6)
    k = max(float((m[risky] - rf).sum() / v.sum()), 0.0)
    prior = rf + k * v
    out[risky] = prior + (1.0 - intensity) * (m[risky] - prior)
    return out


def turnover_cap(full_way: float) -> float:
    """One round's one-way turnover: half the distance to the best mix, within [TURNOVER_MIN, TURNOVER_MAX], never
    more than the whole way."""
    return float(min(full_way, max(TURNOVER_MIN, TURNOVER_SHARE * full_way), TURNOVER_MAX))


def order_moves(x0: np.ndarray, x: np.ndarray, m: np.ndarray, g: np.ndarray, f: np.ndarray, cost: np.ndarray,
                max_steps: int = MAX_STEPS) -> list[tuple[int, int, float]]:
    """The round x0 -> x as pairwise moves (sell i, buy j, weight). Greedy: the pair adding the most expected value
    whose cumulative tails stay within today's on these scenarios; when none fits, the pair freeing the most tail
    room (so room-freeing moves come right before the ones that use the room)."""
    d = x - x0
    sells = {k: float(-d[k]) for k in range(d.size) if d[k] < 0}
    buys = {k: float(d[k]) for k in range(d.size) if d[k] > 0}
    caps = [tail_loss(x0, g, f, beta=b) + 1e-9 for b in BETAS]
    cur = x0.copy()
    moves: list[tuple[int, int, float]] = []
    while sells and buys and len(moves) < max_steps:
        fit = room = None
        for i, si in sells.items():
            for j, bj in buys.items():
                amt = min(si, bj)
                nxt = cur.copy()
                nxt[i] -= amt
                nxt[j] += amt
                charge = float(cost @ np.abs(nxt - x0))
                ts = [tail_loss(nxt, g, f, charge, b) for b in BETAS]
                t = sum(x - c for x, c in zip(ts, caps))
                gain = amt * (m[j] - m[i] - cost[i] - cost[j])
                if all(x <= c for x, c in zip(ts, caps)) and (fit is None or gain > fit[0]):
                    fit = (gain, i, j, amt, nxt)
                if room is None or t < room[0]:
                    room = (t, i, j, amt, nxt)
        _, i, j, amt, cur = fit or room
        moves.append((i, j, amt))
        for book, k in ((sells, i), (buys, j)):
            book[k] -= amt
            if book[k] <= 1e-9:
                del book[k]
    return moves


# ===================================================================================================== the service
@dataclass
class _Setup:
    idx: list[int]  # movable columns (holding indices)
    fixed: dict[int, str]  # holding index -> why it stays
    x0: np.ndarray
    lo: np.ndarray
    hi: np.ndarray
    cost: np.ndarray
    mean: np.ndarray  # the model's expected 1y simple return per movable holding
    risky: np.ndarray


def _usd(x: float) -> str:
    x = abs(x)
    if x >= 1e6:
        return f"${x / 1e6:.1f}M"
    if x >= 1e4:
        return f"${x / 1e3:.0f}k"
    if x >= 1e3:
        return f"${x / 1e3:.1f}k"
    return f"${x:,.0f}"


def _signed(x: float) -> str:
    return ("+" if x >= 0 else "−") + _usd(x)


def _pct(x: float) -> str:
    return f"{x * 100:.0f}%" if abs(x) >= 0.095 or x == 0 else f"{x * 100:.1f}%"


def _quant_cls(h: Any, prof: Any) -> str:
    cls = getattr(prof, "asset_class", None) or h.asset_class
    return "stablecoin" if cls == "stablecoin" or h.asset_class == "stablecoin" else (
        "cash" if cls == "cash" or h.asset_class == "cash" else str(cls))


def _broad(h: Any, prof: Any) -> bool:
    return (h.asset_class == "etf" or getattr(prof, "asset_class", None) == "etf") and \
        getattr(prof, "sector", None) == "broad"


class BestMixAdvisor:
    def __init__(self, risk: Any) -> None:
        self.risk = risk

    # ----------------------------------------------------------------------------------------- inputs
    def _setup(self, a: Any, mu: list[float]) -> _Setup:
        total = a.total
        fixed: dict[int, str] = {}
        idx: list[int] = []
        for i, h in enumerate(a.holdings):
            prof = a.profiles.get(h.id)
            cls = _quant_cls(h, prof)
            if h.source == "phoenix":
                fixed[i] = "perp position or its margin"
            elif h.value_usd <= 0:
                fixed[i] = "no long value"
            elif h.asset_class not in TRADABLE:
                fixed[i] = "not an ordinary holding"
            elif cls not in NON_RISKY and prof is not None and not getattr(prof, "known", True):
                fixed[i] = "not enough data on it"
            elif h.value_usd < max(TINY_SHARE * total, TINY_USD):
                fixed[i] = "too small to matter"
            else:
                idx.append(i)
        n = len(idx)
        x0 = np.array([a.holdings[i].value_usd / total for i in idx])
        risky = np.array([_quant_cls(a.holdings[i], a.profiles.get(a.holdings[i].id)) not in NON_RISKY for i in idx],
                         dtype=bool)
        single = float(np.clip(2.0 / max(n, 1), *SINGLE_CAP))
        hi = np.array([max(x0[k], DIVERSIFIER_CAP if (not risky[k] or _broad(a.holdings[i], a.profiles.get(
            a.holdings[i].id))) else single) for k, i in enumerate(idx)])
        lo = (1.0 - CUT_MAX) * x0
        cost = np.array([TRADE_COST.get(_quant_cls(a.holdings[i], a.profiles.get(a.holdings[i].id)), 0.003)
                         for i in idx])
        mean = np.expm1(np.array([float(mu[i]) for i in idx]) * HORIZON / 365.0)
        return _Setup(idx, fixed, x0, lo, hi, cost, mean, risky)

    def _scenarios(self, inp: dict) -> np.ndarray | None:
        try:
            g = self.risk.engine.scenarios(inp["values"], inp["mu"], inp["cov"], inp["event_probs"],
                                           inp["event_deltas"], inp["event_corr"], HORIZON, OPT_PATHS, OPT_SEED,
                                           self.risk.t_df(HORIZON), event_corr_vec=inp.get("event_corr_vec"),
                                           exit_ratio=inp.get("exit_ratio"))
        except Exception:
            log.warning("best mix: no scenarios", exc_info=True)
            return None
        g = np.asarray(g, dtype=float)
        return g if g.ndim == 2 and g.shape[1] == len(inp["values"]) else None

    # ----------------------------------------------------------------------------------------- engine reads
    def _reader(self, inp: dict, gamma: float):
        """values -> engine output on the forecast's own run (paths, seed, tails, gamma): common random numbers."""
        from app.services.risk import SIM_PATHS, SIM_SEED

        kw = {k: v for k, v in inp.items() if k != "values"}
        kw.update(paths=SIM_PATHS, seed=SIM_SEED, student_t_df=self.risk.t_df(HORIZON),
                  **quant.engine_kwargs(self.risk.engine, gamma))

        def run(values: list[float]) -> dict:
            return self.risk.engine.run(values=values, **kw)

        return run

    @staticmethod
    def _metrics(out: dict, start: float, gamma: float, expected: float | None = None) -> BestMixMetrics:
        """expected: the end value's expected change to show (default: the run's own sample mean)."""
        p = out["percentiles"]
        ce = quant.certainty_equivalent(out, gamma)
        exp = float(out["expected"]) - start if expected is None else expected
        return BestMixMetrics(expected_usd=round(exp, 2),
                              good_case_usd=round(float(p["p95"]) - start, 2),
                              bad_case_usd=round(float(p["p5"]) - start, 2),
                              prob_loss=round(min(max(1.0 - float(out["prob_gain"]), 0.0), 1.0), 4),
                              certainty_equivalent_usd=None if ce is None else round(ce - start, 2),
                              worst_avg_usd=round(-float(out["cvar95"]), 2))

    # ----------------------------------------------------------------------------------------- answer
    def compute(self, a: Any, gamma: float | None = None) -> BestMix:
        """gamma: the risk aversion of the certainty equivalent shown next to the numbers (default: by size); the
        objective itself does not use it."""
        total = float(a.total)
        gamma = quant.risk_gamma(total) if gamma is None else float(gamma)
        style = quant.risk_style(gamma)
        empty = {"total_usd": round(total, 2), "gamma": gamma, "style": style, "method": METHOD}
        if not a.holdings or total <= 0:
            return BestMix(status="none", headline="Nothing to rebalance yet",
                           explanation="Add holdings to see the mix with the most expected gain for your bad case.",
                           **empty)
        inp = self.risk.sim_inputs(a, HORIZON)
        inp.pop("events", None)
        st = self._setup(a, inp["mu"])
        holdings_out = self._holdings(a, st, st.x0)
        if len(st.idx) < 2:
            return BestMix(status="none", headline="Nothing to rebalance",
                           explanation="Fewer than two of your holdings are ordinary ones we can move (perps, "
                                       "prediction shares and very small positions stay as they are).",
                           holdings=holdings_out, **empty)
        raw = self._scenarios(inp)
        if raw is None:
            return BestMix(status="none", headline="Could not read your mix right now",
                           explanation="The simulation is not available; try again in a moment.",
                           holdings=holdings_out, **empty)
        values = np.asarray(inp["values"], dtype=float)
        mov = np.zeros(values.size, dtype=bool)
        mov[st.idx] = True
        f = raw[:, ~mov] @ (values[~mov] / total)  # the fixed holdings' end value (share of today's total)
        g = raw[:, st.idx]  # the model's own paths: the tail is what the LP reads from them
        m_opt = shrink_means(st.mean, st.risky, np.log(np.maximum(g, 1e-6)).std(axis=0))

        k = DISTANCE_PATHS
        full = solve(m_opt, g[:k], f[:k], st.x0, st.lo, st.hi, st.cost)
        full_way = float(np.clip(full - st.x0, 0.0, None).sum())
        cap = turnover_cap(full_way)
        x = solve(m_opt, g, f, st.x0, st.lo, st.hi, st.cost, turnover=cap if cap < full_way - 1e-9 else None)
        min_w = max(MIN_TRADE_SHARE, MIN_TRADE_USD / total)
        x = clean(x, st.x0, min_w)
        full = clean(full, st.x0, min_w)

        run = self._reader(inp, gamma)
        base_out = run(values.tolist())
        before = self._metrics(base_out, total, gamma)
        bar = max(MIN_GAIN_SHARE * total, materiality.STEP_CE_USD)
        step_bar = materiality.step_bar(total)
        tol = BAD_TOL * total

        def vals(xw: np.ndarray) -> list[float]:
            v = values.copy()
            spent = float(st.cost @ np.abs(xw - st.x0)) * total
            moved = float(xw.sum()) * total
            # costs come out of the moved money, pro rata
            v[st.idx] = xw * total * (1.0 - spent / moved if moved > 0 else 1.0)
            return v.tolist()

        def gain_of(xw: np.ndarray) -> float:
            """Expected 1y gain vs today's mix on the model's expected returns, net of costs (USD)."""
            d = xw - st.x0
            return float(d @ st.mean - st.cost @ np.abs(d)) * total

        def worse(out: dict) -> bool:
            p5 = float(out["percentiles"]["p5"]) - total
            return p5 < before.bad_case_usd - tol or -float(out["cvar95"]) < before.worst_avg_usd - tol

        # pairwise moves, kept in groups: a group (usually one move; a room-freeing move joins the move that uses
        # the room) is kept only when it adds more expected gain than the step bar and the forecast's own run (a
        # second, independent scenario set) agrees the bad case and the worst-5% average are no worse than today's
        state, prev = st.x0.copy(), 0.0
        kept: list[tuple[int, int, float, float, dict, float]] = []
        pending: list[tuple[int, int, float]] = []
        for move in order_moves(st.x0, x, st.mean, g, f, st.cost):
            if move[2] < 0.5 * min_w:  # a sliver left over by the pairing: not worth a trade of its own
                continue
            pending.append(move)
            for share in BACK_OFF:  # the optimiser's tail sits on the line: back off until both simulations agree
                trial = state.copy()
                for i, j, amt in pending:
                    trial[i] -= share * amt
                    trial[j] += share * amt
                if gain_of(trial) - prev > step_bar and not worse(run(vals(trial))):
                    break
            else:
                continue
            for i, j, amt in [(i, j, share * amt) for i, j, amt in pending]:
                state = state.copy()
                state[i] -= amt
                state[j] += amt
                gain = gain_of(state)
                kept.append((i, j, amt, gain - prev, run(vals(state)), gain))
                prev = gain
            pending = []
        lp_gain = gain_of(x)
        x = state
        gain = prev
        after = (self._metrics(kept[-1][4], total, gamma, before.expected_usd + gain) if kept else before)
        spent = float(st.cost @ np.abs(x - st.x0)) * total
        full_gain = gain_of(full)
        turnover = float(np.clip(x - st.x0, 0.0, None).sum())
        captured = round(min(max(gain / full_gain, 0.0), 1.0), 3) if full_gain > 0 else None
        common = {**empty, "before": before, "notes": self._notes(a, st), "turnover_cap_share": round(cap, 4)}

        if not kept or gain < bar:
            best = max(gain, lp_gain, 0.0)
            return BestMix(status="close", headline="Your mix is already close to the best one for gain",
                           explanation=(f"The best change we find adds about {_usd(best)} a year in expected value "
                                        f"without a worse bad case, under the {_usd(bar)} that would make the trades "
                                        f"worth doing. Expected returns are estimates, so smaller reshuffles are "
                                        f"noise."),
                           holdings=holdings_out, after=before, **common)

        tails = self._tails(g, f, st.x0)
        steps = [BestMixStep(rank=r, sell=a.holdings[st.idx[i]].symbol, buy=a.holdings[st.idx[j]].symbol,
                             usd=round(amt * total, 2), gain_usd=round(dg, 2),
                             why=self._pair_why(st, i, j, tails, a.holdings[st.idx[i]].symbol,
                                                a.holdings[st.idx[j]].symbol),
                             cumulative=self._metrics(out, total, gamma, before.expected_usd + cum))
                 for r, (i, j, amt, dg, out, cum) in enumerate(kept, start=1)]
        better = after.bad_case_usd > before.bad_case_usd + tol and after.worst_avg_usd > before.worst_avg_usd + tol
        ce_gain = (after.certainty_equivalent_usd or 0.0) - (before.certainty_equivalent_usd or 0.0)
        return BestMix(
            status="ok",
            headline=(f"One option: about {_signed(gain)} a year expected, "
                      f"{'with a better bad case' if better else 'same bad case'}"),
            explanation=self._explain(before, after, gain, spent, turnover * total),
            after=after, expected_gain_usd=round(gain, 2), ce_gain_usd=round(ce_gain, 2),
            turnover_usd=round(turnover * total, 2), turnover_share=round(turnover, 4), captured_share=captured,
            turnover_note=self._turnover_note(full_way, cap, turnover, captured),
            cost_usd=round(spent, 2), holdings=self._holdings(a, st, x),
            trades=self._trades(a, st, x, tails, total), steps=steps, **common)

    # ----------------------------------------------------------------------------------------- words
    @staticmethod
    def _explain(before: BestMixMetrics, after: BestMixMetrics, gain: float, cost: float, moved: float) -> str:
        def change(what: str, x: float, y: float) -> str:
            return (f"{what} stays at about {_signed(x)}" if _signed(x) == _signed(y)
                    else f"{what} goes from {_signed(x)} to {_signed(y)}")

        return (f"Moving {_usd(moved)} from holdings whose swings are poorly paid to ones where the same risk earns more "
                f"adds about {_signed(gain)} a year to the expected result, after about {_usd(cost)} of estimated "
                f"trading costs. {change('The bad case (1 in 20)', before.bad_case_usd, after.bad_case_usd)}; "
                f"{change('the average of the worst 5% of years', before.worst_avg_usd or 0.0, after.worst_avg_usd or 0.0)}"
                f". Returns are model estimates.")

    @staticmethod
    def _turnover_note(full_way: float, cap: float, turnover: float, captured: float | None) -> str:
        if full_way <= 0 or turnover <= 0:
            return ""
        if cap >= full_way - 1e-9:
            head = f"The best mix is a small move away ({_pct(full_way)} of the portfolio), so one round may take all of it."
        else:
            head = (f"The best mix is {_pct(full_way)} of the portfolio away; one round is capped at {_pct(cap)} (half "
                    f"that distance, kept between {_pct(TURNOVER_MIN)} and {_pct(TURNOVER_MAX)}).")
        held = (f" The moves here ({_pct(turnover)}) are the ones that keep the bad case in place on a second, "
                f"independent simulation." if turnover < 0.9 * min(cap, full_way) else "")
        rest = (f" This round gets about {_pct(captured)} of the full gain; check again later for the rest."
                if captured is not None and captured < 0.95 else "")
        return head + held + rest

    @staticmethod
    def _notes(a: Any, st: _Setup) -> list[str]:
        out = []
        reasons: dict[str, list[str]] = {}
        for i, why in st.fixed.items():
            reasons.setdefault(why, []).append(a.holdings[i].symbol)
        for why, syms in reasons.items():
            names = ", ".join(dict.fromkeys(syms))
            out.append(f"Kept as they are ({why}): {names}.")
        if getattr(a, "bets", None):
            out.append("Your prediction-market shares stay as they are; they are part of every scenario.")
        return out

    def _holdings(self, a: Any, st: _Setup, x: np.ndarray) -> list[BestMixHolding]:
        total = a.total
        target = {i: float(x[k]) for k, i in enumerate(st.idx)}
        rows: dict[str, dict] = {}
        for i, h in enumerate(a.holdings):
            w0 = h.value_usd / total
            w1 = target.get(i, w0)
            r = rows.get(h.symbol)
            if r is None:
                rows[h.symbol] = {"symbol": h.symbol, "name": h.name, "asset_class": h.asset_class,
                                  "logo_url": h.logo_url, "current_usd": h.value_usd, "target_usd": w1 * total,
                                  "fixed": i in st.fixed, "fixed_reason": st.fixed.get(i)}
            else:
                r["current_usd"] += h.value_usd
                r["target_usd"] += w1 * total
                if i not in st.fixed:
                    r["fixed"], r["fixed_reason"] = False, None
        for b in getattr(a, "bets", []) or []:
            r = rows.setdefault(f"bet:{b.id}", {"symbol": b.symbol, "name": b.name, "asset_class": b.asset_class,
                                                "logo_url": b.logo_url, "current_usd": 0.0, "target_usd": 0.0,
                                                "fixed": True, "fixed_reason": "prediction-market shares"})
            r["current_usd"] += b.value_usd
            r["target_usd"] += b.value_usd
        out = [BestMixHolding(**{**r, "current_usd": round(r["current_usd"], 2), "target_usd": round(r["target_usd"], 2),
                                 "current_weight": round(r["current_usd"] / total, 4),
                                 "target_weight": round(r["target_usd"] / total, 4)}) for r in rows.values()]
        out.sort(key=lambda r: -abs(r.current_usd))
        return out

    @staticmethod
    def _tails(g: np.ndarray, f: np.ndarray, x0: np.ndarray) -> np.ndarray:
        """Per movable holding: its average loss in the portfolio's worst 5% of years (as it is today), a share of
        the money in it (0.3 = it loses 30% in those years)."""
        port = f + g @ x0
        bad = port <= np.quantile(port, 1.0 - BETA)
        return np.maximum(-(g[bad].mean(axis=0) - 1.0), 0.0)

    def _account(self, a: Any, h: Any) -> str | None:
        return next((acc.label for acc in getattr(a.portfolio, "accounts", []) if acc.id == h.account_id), None)

    def _trades(self, a: Any, st: _Setup, x: np.ndarray, tails: np.ndarray, total: float) -> list[BestMixTrade]:
        out = []
        for k, i in enumerate(st.idx):
            d = float(x[k] - st.x0[k])
            if abs(d) * total < 0.5:
                continue
            h = a.holdings[i]
            m, t = st.mean[k], tails[k]
            if d < 0:
                why = (f"Expected about {_pct(m)} a year but loses about {_pct(t)} in the worst years: its risk is "
                       f"paid less than elsewhere in your mix." if st.risky[k] else
                       f"Earns about {_pct(m)} a year; part of it can earn more in your other holdings without a "
                       f"worse bad case.")
            elif not st.risky[k]:
                why = f"A steady part earning about {_pct(m)} a year that holds the bad case in place."
            else:
                why = (f"Expected about {_pct(m)} a year for a loss of about {_pct(t)} in the worst years: more "
                       f"return for its risk than what it replaces.")
            out.append(BestMixTrade(symbol=h.symbol, side="buy" if d > 0 else "sell", usd=round(abs(d) * total, 2),
                                    from_weight=round(float(st.x0[k]), 4), to_weight=round(float(x[k]), 4), why=why,
                                    account_label=self._account(a, h)))
        out.sort(key=lambda t: (t.side != "sell", -t.usd))
        return out

    @staticmethod
    def _pair_why(st: _Setup, i: int, j: int, tails: np.ndarray, sx: str, sy: str) -> str:
        mx, my, tx, ty = st.mean[i], st.mean[j], tails[i], tails[j]
        if not st.risky[i]:
            return (f"Puts idle money to work: {sy} is expected to earn about {_pct(my)} a year against {_pct(mx)}, "
                    f"and the other moves keep the bad case where it is.")
        if not st.risky[j]:
            return (f"Frees room in the bad case: {sx} loses about {_pct(tx)} in the worst years, more than its "
                    f"{_pct(mx)} a year pays for.")
        if my > mx and ty <= tx + 0.02:
            return (f"{sx}'s swings are not paid for as well as {sy}'s: "
                    f"{'same' if ty >= tx - 0.05 else 'less'} risk in the worst years, more expected return "
                    f"({_pct(my)} against {_pct(mx)} a year).")
        if my > mx:
            return (f"{sy} is expected to earn more ({_pct(my)} against {_pct(mx)} a year); its extra risk fits in the "
                    f"room the other moves free up.")
        if ty < 0.01:
            return (f"{sy} holds up in the worst years while {sx} loses about {_pct(tx)}, which makes room for the "
                    f"higher-return moves.")
        return (f"{sy} falls less in the worst years ({_pct(ty)} against {_pct(tx)}), which makes room for the "
                f"higher-return moves.")


async def best_mix(risk: Any, session: str, gamma: float | None = None) -> BestMix:
    """GET /api/risk/best-mix (cached per portfolio state)."""
    import asyncio

    a = await risk.analysis(session)
    key = f"risk:bestmix2:{a.key}:{a.built_at:.3f}:{getattr(a, 'bets_tag', '')}:{gamma}"

    async def compute() -> dict:
        out = await asyncio.to_thread(BestMixAdvisor(risk).compute, a, gamma)
        return out.model_dump(mode="json")

    return BestMix.model_validate(await cached(key, CACHE_TTL, compute))

"""How much an event matters for THIS portfolio: 'act' | 'watch' | 'quiet' (proportionate advice).

Most events are noise for a diversified portfolio. The tier answers "does a long-term investor need to do anything?"
with the same cost-aware hedge maths the plan uses (quant/03 section 4.2), so the two never disagree:

    D  = impact if YES - impact if NO (the event's swing), q = calibrated probability of the bad side,
    c' = ask of the side that pays in the bad state (mid + half spread + fee), markup m = c' - q
    theta* = 1 - W m / (gamma q (1-q) |D|) in [0, 1]                         (quant.hedge_theta)
    value of covering theta |D| (mean-variance on the event term, a = gamma q (1-q) D^2 / W, b = |D| m):
        G(theta) = a/2 (2 theta - theta^2) - b theta;   at the interior optimum G = a theta*^2 / 2

  act    theta* > 0 AND G(theta*) clears the plan's own step bar max(0.05% of W, $10). Judged on the
         confidence-weighted swing (quant/03 4.2: shrink a noisy |D|): each exposure counts min(1, confidence /
         FULL_CONF), and not at all below LOW_CONF, so a low-confidence impact never reaches 'act' alone. The markup
         never counts a calibration edge (m >= spread + fee): a cheap-looking hedge is a bet, not a reason to act.
         Price-level markets (the asset's own volatility, never covered by the plan) stop at 'watch'.
         With a free cover this is a swing of about 3.5% of wealth at q = 0.3 (3.2% at a coin flip), the doc's
         "worth-it threshold in units of wealth", so no separate loss cut-off is needed.
  watch  not act, but big enough that a FREE cover at coin-flip odds would clear the step bar (a horizon swing of
         about 3.2% of wealth: gamma/8 (|D|/W)^2 >= 0.05%, the doc's worth-it threshold), or the odds at which it
         would become 'act' (watch_level) are within 15 points of today's. Uses the full swing, so a big
         low-confidence impact is still watched. (A flat 2% line left 11 of the demo's 23 events on 'watch'.)
  quiet  everything else ("Small for you"). A typical portfolio has a handful of 'watch' events, not dozens.

Horizon: act, watch and watch_level use the impact the plan's simulator sees over its horizon (90 days by default):
an event resolving after the horizon carries only part of its jump, d = D sqrt(T / tau) (RiskService.sim_inputs).
The plan has the last word: settle() turns an 'act' event without a plan step into 'watch' ("A cover costs more than
it saves"), and /risk/events and /overview apply the same rule from the cached plan, so 'act' <=> a plan step.

Monotone in the bad side's odds: the variance term q (1-q) is held at its coin-flip peak once the bad side is the
likelier one, so a bad event getting MORE likely never makes the tier calmer. The swing (not the bad-side loss, which
shrinks as the market prices the event in) is the watch test for the same reason; worst_share and loss_share are
reported as they are.

Pure and fast: no engine runs, no I/O (a 1-D bisection per event for watch_level).
"""
from __future__ import annotations

import math
from collections.abc import Iterable
from typing import Any

from app.domain.models import Materiality
from app.services.quant import hedge_theta, risk_gamma

STEP_CE_SHARE = 0.0005  # a plan step (and an 'act' event) must be worth 0.05% of the portfolio ...
STEP_CE_USD = 10.0  # ... and at least this much, in certainty-equivalent dollars
WATCH_POINTS = 0.15  # ... or odds within 15 points of the level where it would become 'act'
PLAN_HORIZON_DAYS = 90  # the plan's default horizon
LOW_CONF = 0.3  # exposures below this confidence count for 'watch' but never toward 'act'
FULL_CONF = 0.6  # ... and from this confidence on they count in full (in between: confidence / FULL_CONF)
Q_MIN = 0.01


def step_bar(wealth: float) -> float:
    """Certainty-equivalent gain a plan step must exceed (USD)."""
    return max(STEP_CE_SHARE * max(wealth, 0.0), STEP_CE_USD)


def cover_value(wealth: float, markup: float, q: float, move: float, gamma: float | None = None) -> tuple[float, float]:
    """(theta*, certainty-equivalent gain of covering theta* |D|) for bad-side probability q, held at its coin-flip
    peak above 0.5. markup = ask - q (spread + fees + mispricing), move = |D|. gamma None = risk_gamma(wealth)."""
    gamma = risk_gamma(wealth) if gamma is None else gamma
    q_e = min(max(q, 1e-4), 0.5)
    price = min(max(q_e + markup, 0.01), 0.99)
    theta = hedge_theta(wealth, price, q_e, move, gamma)
    if theta <= 0:
        return 0.0, 0.0
    a = gamma * q_e * (1.0 - q_e) * move * move / wealth
    b = abs(move) * (price - q_e)
    return theta, a / 2.0 * (2.0 * theta - theta * theta) - b * theta


def horizon_scale(market: Any, horizon_days: float = PLAN_HORIZON_DAYS) -> float:
    """Share of an event's jump that arrives within the horizon: sqrt(min(1, T / tau)), as in RiskService.sim_inputs."""
    from app.services.impact import years_to

    t = max(float(horizon_days), 1.0) / 365.0
    return math.sqrt(min(1.0, t / max(years_to(market, floor_days=1.0, cap_days=3650.0), 1e-6)))


def _impacts(ev: Any) -> tuple[float, float]:
    """(impact if YES, impact if NO) in USD from an analysis EventModel or an API EventRisk."""
    if hasattr(ev, "impact_yes_usd"):
        return float(ev.impact_yes_usd), float(ev.impact_no_usd)
    return float(ev.portfolio_impact_yes_usd), float(ev.portfolio_impact_no_usd)


def conf_weight(confidence: float | None) -> float:
    c = float(confidence or 0.0)
    return 0.0 if c < LOW_CONF else min(1.0, c / FULL_CONF)


def _confident_move(ev: Any, swing: float) -> float:
    """Confidence-weighted |D| (0 when the trusted exposures point the other way)."""
    exps = list(getattr(ev, "exposures", None) or [])
    if not exps:
        return abs(swing)
    d = sum((e.impact_yes_usd - e.impact_no_usd) * conf_weight(e.confidence) for e in exps)
    return abs(d) if d * swing > 0 else 0.0


def _pct(p: float) -> str:
    return f"{round(p * 100):.0f}%"


def assess_event(ev: Any, wealth: float, horizon_days: float = PLAN_HORIZON_DAYS) -> Materiality:
    """Materiality of one event (EventModel or EventRisk) for a portfolio worth `wealth` over the plan's horizon."""
    from app.services.hedge import outcome_price

    m = ev.market
    yes, no = _impacts(ev)
    swing = yes - no
    p = float(m.prob_yes)
    if wealth <= 0 or abs(swing) < 0.01:
        return Materiality(tier="quiet", loss_share=0.0, worst_share=0.0, watch_level=None, note="Small for you",
                           bad_side="yes" if yes < no else "no")
    side, price, q = outcome_price(swing, m)  # side that pays in the bad state = the bad side
    p_side = p if side == "yes" else 1.0 - p
    worst = max(-min(yes, no), 0.0)
    worst_share = worst / wealth
    loss_share = q * worst_share
    markup = max(price - q, price - p_side)  # spread + fee, plus any overpricing; never a calibration edge
    scale = horizon_scale(m, horizon_days)
    move_full = abs(swing) * scale
    move_conf = _confident_move(ev, swing) * scale

    def act_at(q_bad: float, move: float) -> bool:
        theta, gain = cover_value(wealth, markup, q_bad, move)
        return theta > 0 and gain >= step_bar(wealth)

    mechanical = bool(getattr(ev, "mechanical", False))
    act_full = not mechanical and act_at(q, move_full)
    act = not mechanical and act_at(q, move_conf)

    # watch_level: the bad side's lowest calibrated odds at which 'act' holds (monotone: bisection), as a market
    # probability of YES (the calibration offset prob_adj - prob_yes is kept)
    level: float | None = None
    if not mechanical and move_conf > 0 and act_at(0.5, move_conf):
        lo, hi = Q_MIN, 0.5
        if act_at(lo, move_conf):
            hi = lo
        for _ in range(30):
            if hi - lo < 1e-4:
                break
            mid = (lo + hi) / 2
            if act_at(mid, move_conf):
                hi = mid
            else:
                lo = mid
        offset = float(m.prob_adj if m.prob_adj is not None else p) - p
        level = hi - offset if side == "yes" else 1.0 - hi - offset
        level = round(min(max(level, 0.0), 1.0), 4)

    if act:
        tier, note = "act", "Worth a small cover"
    elif cover_value(wealth, 0.0, 0.5, move_full)[1] >= step_bar(wealth) or (level is not None and abs(level - p) <= WATCH_POINTS):
        tier = "watch"
        if act_full:
            note = "Large, but the estimate is uncertain"
        elif level is not None:
            note = f"Matters if odds pass {_pct(level)}" if side == "yes" else f"Matters if odds fall below {_pct(level)}"
        else:
            note = "Worth keeping an eye on"
    else:
        tier, note = "quiet", "Small for you"
    return Materiality(tier=tier, loss_share=round(loss_share, 6), worst_share=round(worst_share, 6),  # type: ignore[arg-type]
                       watch_level=level, note=note, bad_side=side)  # type: ignore[arg-type]


def settle(m: Materiality | None, covered: bool) -> Materiality | None:
    """The plan's last word: an 'act' event the plan does not cover is 'watch' (its cover did not clear the step bar
    on the paired simulation, or other steps already handle that risk)."""
    if m is None or m.tier != "act" or covered:
        return m
    return m.model_copy(update={"tier": "watch", "note": "A cover costs more than it saves"})


def assess(analysis: Any, total_value: float | None = None, horizon_days: float = PLAN_HORIZON_DAYS,
           covered: set[str] | None = None) -> dict[str, Materiality]:
    """{market_id: Materiality} for every event of a PortfolioAnalysis (or any iterable of events). covered = the
    market ids the plan covers (PlanService.cached_covers); given, 'act' without a plan step becomes 'watch'."""
    events: Iterable[Any] = getattr(analysis, "events", analysis)
    wealth = float(total_value if total_value is not None else getattr(analysis, "total", 0.0))
    out: dict[str, Materiality] = {}
    for ev in events:
        if ev.market.id not in out:
            m = assess_event(ev, wealth, horizon_days)
            out[ev.market.id] = settle(m, ev.market.id in covered) if covered is not None else m
    return out


TIER_RANK = {"quiet": 0, "watch": 1, "act": 2}

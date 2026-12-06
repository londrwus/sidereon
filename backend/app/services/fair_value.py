"""Fair value of price-threshold markets ("BTC above $X on <date>", "NVDA closes above $Y", "ETH reaches $Z in
December") from our own fitted price model, and the list of rungs whose ask is far enough from it to be worth a look.

    parse       asset (alias table below), strike and direction (outcomes.rung, the same reading belief.py uses for
                ladders), terminal ("be above on", "close above") vs touch ("reach", "dip to", "how high"), expiry =
                market.end_date; touch windows that have not opened yet, ranges, two-strike questions and strikes far
                from spot (market cap, wrong underlying) are skipped
    vol         crypto / index / commodity: the pack's factor GJR-GARCH horizon vol (quant.factor_horizon_vols, live
                state when the quant store has it, else the long-run level); single stocks: GJR-GARCH on the
                stock's own weekly series (warm()) with the pack's class parameters, VIX-blended like quant.py
    terminal    log S_T = log S + mu + sigma_h X, X Student-t at the pack's dof (M3) scaled to unit variance,
                mu = -sigma_h^2 / 2 (no drift in price); sigma_h^2 = sigma^2 tau + basis^2, tau in calendar years
                for crypto, trading years for the rest; basis = feed mismatch between our spot and the venue's source
    touch       reflection principle: P(max over [now, T] >= K) = 2 P(S_T >= K) for K above spot (and mirrored below)
    regime      the weekly GARCH reacts slowly; when the last 10 days realise a different vol, price at the log
                midpoint of the two and widen the band by their whole gap (BTC realising 120% against a 60% forecast
                is a regime the model has not caught up with, not an edge)
    band        model SE = half the move in the price when sigma is moved by -+s, s = max(the source's log forecast
                error, |log(10-day realised vol / forecast)|)
    shrink      the market is usually right: fair = logistic(w logit(model) + (1 - w) logit(market)), market = the
                ladder's mids made monotone across strikes (pool adjacent violators, liquidity weighted)
    edge        per side: fair_side - ask_side - venue fee, ask = mid + half the quoted spread;
                EV per $1 = fair_side / (ask + fee) - 1. Reported only when edge >= max(EDGE_MIN, 2 x the shrunk SE),
                the market has liquidity, the ask is not in the extreme tails and the expiry is in [1 h, 400 d];
                one rung per ladder (the rungs share one price path, so they are one bet, not several).

Spots must be fresh (the PriceBook's ~60 s quotes): on resolved ladders the model's edge over the market came from
pricing off the current spot and was gone once that spot was an hour old. Informational only: nothing here places orders; copy says "one option is", never "you should".
"""
from __future__ import annotations

import contextlib
import logging
import math
import re
import time
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel
from scipy.stats import t as student_t

from app.domain.models import Market
from app.services import quant
from app.services.impact import half_spread_of
from app.services.outcomes import _STRIKE, by_event, rung

log = logging.getLogger(__name__)

# ----------------------------------------------------------------------------------------------- constants
# Weight of our model vs the market's own price in the shrunk fair (logit space). Calibration on ~6,500 resolved
# Polymarket BTC/ETH/SOL daily "above" rungs (2025-01..2026-11, model vs market vs outcome, train = first half by
# expiry): a logistic stack fitted on the train half gave the model 0.05-0.23 of the weight; the market wins
# outright once our spot is an hour stale. 0.25 is the tested arm; the market stays the anchor.
MODEL_WEIGHT = 0.25
EDGE_MIN = 0.03  # 3 probability points after spread and fees
SE_MULT = 2.0  # and at least twice the shrunk model SE
MIN_LIQUIDITY_USD = 2000.0
MAX_SPREAD = 0.10
UNKNOWN_SPREAD = 0.04  # assumed when the venue gave no book
ASK_RANGE = (0.03, 0.97)  # deep tails are where the tail model is least trustworthy
MIN_DAYS = 1.0 / 24.0
MAX_DAYS = 400.0
STRIKE_RANGE = (0.25, 4.0)  # strike / spot outside this: wrong underlying (market cap, index points vs ETF)
SPOT_BASIS = 0.002  # log mismatch between our spot quote and the venue's resolution source
DEFAULT_DOF = 5.92
TRADING_DAYS = 252.0
VOL_LOG_SE = {"garch": 0.15, "long_run": 0.25, "own": 0.20, "override": 0.15}
KALSHI_FEE = 0.07  # Kalshi taker fee per contract: 0.07 p (1 - p) (DFlow / Jupiter route Kalshi books)
FEE_RATE = {"kalshi": KALSHI_FEE, "dflow": KALSHI_FEE, "jupiter": KALSHI_FEE, "polymarket": 0.0, "world": 0.0}
OWN_TTL_S = 6 * 3600.0
RECENT_DAYS = 10  # two trading weeks of daily returns: what the asset is doing now

Kind = Literal["above", "below", "touch_up", "touch_down"]


@dataclass(frozen=True)
class AssetSpec:
    id: str
    label: str
    pattern: re.Pattern[str]
    price_key: str
    factor: str | None  # pack factor whose vol prices it; None = own series (single stocks)
    clock: Literal["calendar", "trading"]


def _a(id_: str, label: str, rx: str, key: str, factor: str | None, clock: str = "trading") -> AssetSpec:
    return AssetSpec(id_, label, re.compile(rx, re.IGNORECASE), key, factor, clock)  # type: ignore[arg-type]


ASSETS: tuple[AssetSpec, ...] = (
    _a("BTC", "Bitcoin", r"\b(bitcoin|btc)\b", "cg:bitcoin", "BTC", "calendar"),
    _a("ETH", "Ether", r"\b(ethereum|ether|eth)\b", "cg:ethereum", "ETH", "calendar"),
    _a("SOL", "Solana", r"\b(solana|sol)\b", "cg:solana", "SOL", "calendar"),
    _a("SPX", "S&P 500", r"s&p\s?500|\bspx\b|\bs&p\b", "yahoo:^GSPC", "SPY"),
    _a("NDX", "Nasdaq-100", r"nasdaq[- ]?100|\bndx\b", "yahoo:^NDX", "QQQ"),
    _a("GOLD", "Gold", r"\bgold\b|\bxau\b", "yahoo:GC=F", "GLD"),
    _a("WTI", "WTI crude", r"\b(wti|crude oil|crude)\b", "yahoo:CL=F", "USO"),
    _a("NVDA", "NVIDIA", r"\bnvidia\b|\bnvda\b", "yahoo:NVDA", None),
    _a("TSLA", "Tesla", r"\btesla\b|\btsla\b", "yahoo:TSLA", None),
    _a("AAPL", "Apple", r"\bapple\b|\baapl\b", "yahoo:AAPL", None),
    _a("MSFT", "Microsoft", r"\bmicrosoft\b|\bmsft\b", "yahoo:MSFT", None),
    _a("AMZN", "Amazon", r"\bamazon\b|\bamzn\b", "yahoo:AMZN", None),
    _a("GOOGL", "Alphabet", r"\balphabet\b|\bgoogl?\b|\bgoogle\b", "yahoo:GOOGL", None),
    _a("META", "Meta", r"\bmeta platforms\b|\$meta\b|\bmeta stock\b", "yahoo:META", None),
    _a("COIN", "Coinbase", r"\bcoinbase\b|\$coin\b", "yahoo:COIN", None),
    _a("MSTR", "Strategy", r"\bmicrostrategy\b|\bmstr\b", "yahoo:MSTR", None),
    _a("HOOD", "Robinhood", r"\brobinhood\b|\$hood\b", "yahoo:HOOD", None),
    _a("PLTR", "Palantir", r"\bpalantir\b|\bpltr\b", "yahoo:PLTR", None),
)
ASSET_BY_ID = {a.id: a for a in ASSETS}

_SKIP = re.compile(r"market cap|\bmcap\b|\bfdv\b|dominance|\betfs?\b|inflows?|outflows?|funding|volume|hash ?rate|"
                   r"\bgas\b|\bfees?\b|%|percent|ratio|\bflips?\b|\bvs\.?\b|largest|\bfirst\b|reserve|holdings?|"
                   r"treasury|\bowns?\b|\bbuys?\b|\bsells?\b|up or down|\bannual\b", re.IGNORECASE)
_TOUCH = re.compile(r"\b(reach|reaches|hit|hits|touch|touches|dip|dips|fall to|falls to|drop to|drops to|sink to|"
                    r"how high|how low|all[- ]time high|trade (?:above|below)|go (?:above|below))\b", re.IGNORECASE)
_TERMINAL = re.compile(r"\b(above|below|over|under|less than|greater than|higher than|lower than|at or above|"
                       r"at or below|or above|or below|or more|or less|close|closes|settle|settles|end|ends)\b",
                       re.IGNORECASE)
_MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
           "november", "december")
_MON = r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|" \
       r"oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
_IN_MONTH = re.compile(rf"\bin {_MON}\b(?!\s+\d)", re.IGNORECASE)
_SPAN = re.compile(rf"\b{_MON}\s+(\d{{1,2}})\s?(?:-|–|to)\s?(?:{_MON}\s+)?\d{{1,2}}\b", re.IGNORECASE)
_ON_DAY = re.compile(rf"\bon {_MON}\s+(\d{{1,2}})\b", re.IGNORECASE)


# ----------------------------------------------------------------------------------------------- models
class FairValue(BaseModel):
    """Our price of one rung's YES (probabilities, 0..1)."""

    market_id: str
    asset: str
    kind: Kind
    strike: float
    spot: float
    expiry: datetime
    days: float
    vol_annual: float
    vol_source: str
    dof: float
    model_prob: float  # our model alone
    model_se: float
    market_prob: float  # the ladder's monotone mid
    fair_prob: float  # shrunk toward the market
    fair_se: float


class Edge(BaseModel):
    market: Market
    side: Literal["yes", "no"]
    ask: float  # what one share costs on that side, before fees
    fee: float  # venue fee per share at that ask
    fair: float  # our shrunk probability that this side pays
    band: float  # 1 SE of `fair`
    edge: float  # fair - ask - fee, probability points (0.05 = 5 points)
    ev_per_dollar: float  # fair / (ask + fee) - 1
    model_prob: float  # model alone, for this side
    asset: str
    kind: Kind
    strike: float
    spot: float
    expiry: datetime
    days: float
    vol_annual: float
    note: str


@dataclass(frozen=True)
class Parsed:
    asset: AssetSpec
    kind: Kind
    strike: float
    expiry: datetime


@dataclass(frozen=True)
class VolQuote:
    annual: float
    log_se: float
    source: str
    recent: float | None = None  # realised vol of the last RECENT_DAYS daily returns, annualised

    def _gap(self) -> float:
        if self.recent and self.recent > 0 and self.annual > 0:
            return abs(math.log(self.recent / self.annual))
        return 0.0

    def centre(self) -> float:
        """Vol to price with: the forecast, moved halfway (in logs) to what the asset is realising right now."""
        if self.recent and self.recent > 0 and self.annual > 0:
            return math.sqrt(self.annual * self.recent)
        return self.annual

    def band_log_se(self) -> float:
        """The forecast is at least as uncertain as its gap to the asset's recent realised vol: a weekly GARCH at
        60% while BTC realises 120% is a regime it has not caught up with, not an edge."""
        return max(self.log_se, self._gap())


# ----------------------------------------------------------------------------------------------- parsing
def _aware(d: datetime) -> datetime:
    return d if d.tzinfo else d.replace(tzinfo=UTC)


def _month_no(tok: str) -> int:
    return next(i + 1 for i, m in enumerate(_MONTHS) if m.startswith(tok.lower()[:3]))


def _et_midnight(year: int, month: int, day: int) -> datetime:
    return datetime(year, month, day, 5, tzinfo=UTC)  # 00:00 New York (EST; 1 h early in summer, harmless here)


def window_start(text: str, expiry: datetime) -> datetime | None:
    """When a touch market's window opens: "in December" -> Dec 1, "November 30-December 6" -> Nov 30, "on
    December 4" -> that day; None = open since listing ("by December 31", "before 2027")."""
    end = _aware(expiry)
    for rx, day_group in ((_SPAN, 2), (_ON_DAY, 2), (_IN_MONTH, None)):
        mt = rx.search(text)
        if not mt:
            continue
        month = _month_no(mt.group(1))
        day = int(mt.group(day_group)) if day_group else 1
        year = end.year if month <= end.month else end.year - 1
        with contextlib.suppress(ValueError):
            return _et_midnight(year, month, day)
    return None


def asset_of(text: str) -> AssetSpec | None:
    hits = [a for a in ASSETS if a.pattern.search(text)]
    return hits[0] if len(hits) == 1 else None  # "BTC vs ETH" style questions are not single-asset thresholds


def parse(m: Market, now: datetime | None = None) -> Parsed | None:
    """(asset, kind, strike, expiry) of a price-threshold market, None for anything else."""
    if m.mutually_exclusive or m.end_date is None:
        return None
    text = " ".join(x for x in (m.event_title, m.question, m.outcome_label) if x)
    q = " ".join(x for x in (m.question, m.outcome_label) if x)
    if _SKIP.search(text):
        return None
    if len({mt.group(0) for mt in _STRIKE.finditer(m.question)}) > 1 and not m.outcome_label:
        return None  # "$100k or $80k first?"
    asset = asset_of(text)
    r = rung(m)
    if asset is None or r is None:
        return None
    d, k = r
    if _TOUCH.search(q):
        kind: Kind = "touch_up" if d > 0 else "touch_down"
        start = window_start(text, m.end_date)
        now = _aware(now or datetime.now(UTC))
        if start is not None and start > now + timedelta(hours=1):
            return None  # the window has not opened: P(touch in [start, T]) is not the path from now
    elif _TERMINAL.search(q):
        kind = "above" if d > 0 else "below"
    else:
        return None
    return Parsed(asset, kind, float(k), _aware(m.end_date))


# ----------------------------------------------------------------------------------------------- pricing (pure)
def year_fraction(now: datetime, end: datetime, clock: str) -> float:
    """Calendar years for 24/7 assets; trading years (weekdays / 252) for exchange-traded ones."""
    now, end = _aware(now), _aware(end)
    secs = (end - now).total_seconds()
    if secs <= 0:
        return 0.0
    if clock == "calendar":
        return secs / (365.25 * 86400.0)
    days = secs / 86400.0
    if days > 21:
        return days * (5.0 / 7.0) / TRADING_DAYS
    weekdays, t = 0.0, now
    while t < end:  # fractional weekdays, hour by hour (short horizons only)
        step = min(timedelta(hours=1), end - t)
        if t.weekday() < 5:
            weekdays += step.total_seconds() / 86400.0
        t += step
    return weekdays / TRADING_DAYS


def prob_above(spot: float, strike: float, sigma_h: float, dof: float) -> float:
    """P(S_T > K) with log S_T = log S - sigma_h^2/2 + sigma_h X, X ~ unit-variance Student-t(dof)."""
    if spot <= 0 or strike <= 0:
        return float("nan")
    if sigma_h <= 1e-9:
        return 1.0 if spot > strike else 0.0
    z = (math.log(strike / spot) + 0.5 * sigma_h * sigma_h) / sigma_h
    scale = math.sqrt((dof - 2.0) / dof) if dof > 2.0 else 1.0
    return float(student_t.sf(z / scale, dof))


def model_prob(kind: Kind, spot: float, strike: float, sigma_h: float, dof: float) -> float | None:
    """YES probability by kind; None for a touch market whose barrier is already behind the spot."""
    up = prob_above(spot, strike, sigma_h, dof)
    if kind == "above":
        return up
    if kind == "below":
        return 1.0 - up
    if kind == "touch_up":
        return None if spot >= strike else min(1.0, 2.0 * up)
    return None if spot <= strike else min(1.0, 2.0 * (1.0 - up))


def sigma_horizon(vol_annual: float, years: float) -> float:
    return math.sqrt(max(vol_annual, 0.0) ** 2 * max(years, 0.0) + SPOT_BASIS**2)


def price_with_band(kind: Kind, spot: float, strike: float, vol: VolQuote, years: float,
                    dof: float) -> tuple[float, float] | None:
    """(model probability, its SE from the vol forecast error)."""
    v = vol.centre()
    p = model_prob(kind, spot, strike, sigma_horizon(v, years), dof)
    if p is None or not math.isfinite(p):
        return None
    s = vol.band_log_se()
    lo = model_prob(kind, spot, strike, sigma_horizon(v * math.exp(-s), years), dof)
    hi = model_prob(kind, spot, strike, sigma_horizon(v * math.exp(s), years), dof)
    se = abs((hi if hi is not None else p) - (lo if lo is not None else p)) / 2.0
    return p, se


def _logit(p: float) -> float:
    p = min(max(p, 1e-4), 1.0 - 1e-4)
    return math.log(p / (1.0 - p))


def _sigmoid(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-x))


def shrink(model: float, market: float, w: float = MODEL_WEIGHT) -> float:
    return _sigmoid(w * _logit(model) + (1.0 - w) * _logit(market))


def isotonic(values: list[float], weights: list[float] | None = None, increasing: bool = False) -> list[float]:
    """Pool-adjacent-violators: the closest monotone sequence (weighted least squares)."""
    sign = 1.0 if increasing else -1.0
    ws = list(weights) if weights else [1.0] * len(values)
    blocks: list[list[float]] = []  # [mean (signed), weight, count]
    for v, w in zip(values, ws):
        blocks.append([sign * v, max(w, 1e-9), 1])
        while len(blocks) > 1 and blocks[-2][0] > blocks[-1][0]:
            m2, w2, c2 = blocks.pop()
            m1, w1, c1 = blocks.pop()
            blocks.append([(m1 * w1 + m2 * w2) / (w1 + w2), w1 + w2, c1 + c2])
    out: list[float] = []
    for m, _, c in blocks:
        out.extend([sign * m] * c)
    return out


def venue_fee(venue: str, price: float) -> float:
    rate = FEE_RATE.get(venue, 0.02)
    return rate * price * (1.0 - price)


def side_quote(m: Market, side: str) -> tuple[float, float]:
    """(ask, half spread) for one side; an unknown book is assumed UNKNOWN_SPREAD wide."""
    half = half_spread_of(m, default=UNKNOWN_SPREAD)
    p = m.prob_yes if side == "yes" else 1.0 - m.prob_yes
    return float(min(max(p + half, 0.01), 0.99)), half


# ----------------------------------------------------------------------------------------------- vol inputs
_own: dict[str, tuple[float, tuple]] = {}  # symbol -> (at, (next_var, long_run_var, persistence, rms))
_recent: dict[str, tuple[float, float]] = {}  # asset id -> (at, recent realised vol)


def _own_state(symbol: str) -> tuple | None:
    hit = _own.get(symbol)
    return hit[1] if hit and time.time() - hit[0] < OWN_TTL_S else None


def recent_vol(series: list[tuple[int, float]], clock: str = "calendar", days: int | None = None) -> float | None:
    """Annualised realised vol of the last `days` daily log returns (one close per UTC day)."""
    days = days or RECENT_DAYS
    closes: dict[int, float] = {}
    for t, p in series or []:
        if p and p > 0:
            closes[int(t) // 86400] = float(p)
    c = [closes[d] for d in sorted(closes)][-(days + 1):]
    if len(c) < days // 2 + 1:
        return None
    r = np.diff(np.log(np.array(c)))
    return float(np.sqrt(np.mean(r * r)) * math.sqrt(365.0 if clock == "calendar" else TRADING_DAYS))


def set_recent_series(asset_id: str, series: list[tuple[int, float]]) -> float | None:
    spec = ASSET_BY_ID.get(asset_id)
    rv = recent_vol(series, spec.clock if spec else "calendar")
    if rv is not None:
        _recent[asset_id] = (time.time(), rv)
    return rv


def _recent_state(asset_id: str) -> float | None:
    hit = _recent.get(asset_id)
    return hit[1] if hit and time.time() - hit[0] < OWN_TTL_S else None


def set_own_series(symbol: str, series: list[tuple[int, float]], pack: quant.Pack | None = None) -> bool:
    """GJR-GARCH state of a single stock from its own daily series (class parameters, variance shrunk to class)."""
    pack = pack if pack is not None else quant.get_pack()
    g = pack.class_garch("equity_single") if pack is not None else None
    r = quant.weekly_returns(series or [])
    if g is None or len(r) < quant.MIN_WEEKS_GARCH:
        return False
    x = np.array(list(r.values()))
    xc = x - x.mean()
    n = len(xc)
    lr = quant.shrink_var(float(xc @ xc) / n, n, g["long_run_vol"] ** 2 / quant.WEEKS_PER_YEAR,
                          pack.var_prior_weeks)
    nxt = quant.gjr_garch_next(xc, g["alpha"], g["gamma"], g["beta"], lr)
    _own[symbol] = (time.time(), (nxt, lr, quant.persistence(g["alpha"], g["gamma"], g["beta"]),
                                  quant.trailing_rms(r)))
    set_recent_series(symbol, series)
    return True


def horizon_vol(asset: AssetSpec, days: float, pack: quant.Pack | None = None) -> VolQuote | None:
    """Annual vol to price this horizon with, and how sure we are of it; None = no basis to price."""
    pack = pack if pack is not None else quant.get_pack()
    if pack is None:
        return None
    fs = quant.store().factors
    if asset.factor is not None:
        if asset.factor not in pack.factors:
            return None
        i = pack.factors.index(asset.factor)
        vols = quant.factor_horizon_vols(pack, days, fs)
        live = fs is not None and asset.factor in fs.next_var
        src = "garch" if live else "long_run"
        return VolQuote(float(vols[i]), VOL_LOG_SE[src], src, _recent_state(asset.id))
    st = _own_state(asset.id)
    if st is None:
        return None  # a class-average vol for one stock (KO 15%, TSLA 60%) is no basis for an edge
    nxt, lr, pers, rms = st
    v = math.sqrt(max(quant.term_variance(nxt, lr, pers, quant.horizon_weeks(days)), 0.0) * quant.WEEKS_PER_YEAR)
    v = quant.blended(v, "equity_single", rms, pack, fs)
    return VolQuote(v, VOL_LOG_SE["own"], "own", _recent_state(asset.id))


def dof_for(days: float) -> float:
    return quant.t_df(days, DEFAULT_DOF)


# ----------------------------------------------------------------------------------------------- ladders
def _group_key(p: Parsed) -> tuple[str, str, int]:
    fam = "terminal" if p.kind in ("above", "below") else p.kind
    return p.asset.id, fam, int(p.expiry.timestamp() // 3600)


def _up_prob(kind: Kind, p_yes: float) -> float:
    """Express a rung on its family's monotone curve: terminal rungs as P(above K)."""
    return 1.0 - p_yes if kind == "below" else p_yes


def fair_values(markets: Iterable[Market], spots: Mapping[str, float], *, now: datetime | None = None,
                vols: Mapping[str, VolQuote] | None = None, pack: quant.Pack | None = None,
                w: float = MODEL_WEIGHT) -> list[tuple[Market, FairValue]]:
    """Price every parsable rung; market mids are made monotone across each ladder (same asset, family, expiry)."""
    now = _aware(now or datetime.now(UTC))
    pack = pack if pack is not None else quant.get_pack()
    rows: list[tuple[Market, Parsed, float, float, VolQuote, float, float]] = []
    for m in markets:
        p = parse(m, now)
        if p is None:
            continue
        spot = spots.get(p.asset.id)
        if not spot or spot <= 0 or not STRIKE_RANGE[0] <= p.strike / spot <= STRIKE_RANGE[1]:
            continue
        days = (p.expiry - now).total_seconds() / 86400.0
        if not MIN_DAYS <= days <= MAX_DAYS:
            continue
        vq = (vols or {}).get(p.asset.id) or horizon_vol(p.asset, days, pack)
        if vq is None:
            continue
        dof = dof_for(days)
        priced = price_with_band(p.kind, spot, p.strike, vq, year_fraction(now, p.expiry, p.asset.clock), dof)
        if priced is None:
            continue
        rows.append((m, p, spot, days, vq, dof, *priced))  # type: ignore[arg-type]
    groups: dict[tuple, list[int]] = {}
    for i, (_, p, *_rest) in enumerate(rows):
        groups.setdefault(_group_key(p), []).append(i)
    market_mono: dict[int, float] = {}
    for key, idx in groups.items():
        idx.sort(key=lambda i: rows[i][1].strike)
        increasing = key[1] == "touch_down"  # P(dip to K) rises with K; P(above K), P(reach K) fall
        ups = [_up_prob(rows[i][1].kind, rows[i][0].prob_yes) for i in idx]
        wts = [max(rows[i][0].liquidity_usd, 1.0) for i in idx]
        for i, v in zip(idx, isotonic(ups, wts, increasing=increasing)):
            market_mono[i] = 1.0 - v if rows[i][1].kind == "below" else v
    out: list[tuple[Market, FairValue]] = []
    for i, (m, p, spot, days, vq, dof, mp, se) in enumerate(rows):
        mk = min(max(market_mono[i], 0.0), 1.0)
        fair = shrink(mp, mk, w)
        lo, hi = shrink(min(max(mp - se, 0.0), 1.0), mk, w), shrink(min(max(mp + se, 0.0), 1.0), mk, w)
        out.append((m, FairValue(
            market_id=m.id, asset=p.asset.id, kind=p.kind, strike=p.strike, spot=spot, expiry=p.expiry,
            days=round(days, 4), vol_annual=round(vq.centre(), 4), vol_source=vq.source, dof=round(dof, 2),
            model_prob=round(mp, 4), model_se=round(se, 4), market_prob=round(mk, 4), fair_prob=round(fair, 4),
            fair_se=round(abs(hi - lo) / 2.0, 4))))
    return out


def _fmt_strike(k: float) -> str:
    return f"${k:,.0f}" if k >= 100 else f"${k:,.2f}"


def _note(asset: AssetSpec, fv: FairValue, side: str, ask: float, fair: float, ev: float) -> str:
    what = {"above": f"be above {_fmt_strike(fv.strike)}", "below": f"be below {_fmt_strike(fv.strike)}",
            "touch_up": f"reach {_fmt_strike(fv.strike)}", "touch_down": f"dip to {_fmt_strike(fv.strike)}"}[fv.kind]
    when = "today" if fv.days < 1 else f"within {fv.days:.0f} day{'s' if round(fv.days) != 1 else ''}"
    pays = "YES" if side == "yes" else "NO"
    return (f"Our price model, from {asset.label}'s recent volatility, puts the chance it will {what} ({when}) at "
            f"{fv.model_prob:.0%}; the market says {fv.market_prob:.0%}. Leaning toward the market, we price {pays} "
            f"at {fair:.0%} against an ask of {ask * 100:.0f}c, about {ev:+.0%} expected per $1. "
            f"One option is a small {pays} position; models miss news, so size it like a bet you can lose.")


def ladder_edges(markets: Iterable[Market], spots: Mapping[str, float], *, now: datetime | None = None,
                 vols: Mapping[str, VolQuote] | None = None, pack: quant.Pack | None = None,
                 w: float = MODEL_WEIGHT, limit: int | None = None, per_ladder: int = 1) -> list[Edge]:
    """Rungs whose ask is mispriced vs our shrunk fair by more than the bar, best first (by edge, then EV).

    Rungs of one ladder are one bet on one price path (selling every far rung is a single "it stays calm" view), so
    only the best `per_ladder` of each (asset, family, expiry) are kept. `spots` maps asset ids (ASSETS: "BTC",
    "SPX", "NVDA", ...) to a current price; warm() / fetch_spots() fill it."""
    out: list[Edge] = []
    for m, fv in fair_values(markets, spots, now=now, vols=vols, pack=pack, w=w):
        if m.liquidity_usd < MIN_LIQUIDITY_USD or (m.spread is not None and m.spread > MAX_SPREAD):
            continue
        for side in ("yes", "no"):
            ask, _ = side_quote(m, side)
            if not ASK_RANGE[0] <= ask <= ASK_RANGE[1]:
                continue
            fair = fv.fair_prob if side == "yes" else 1.0 - fv.fair_prob
            fee = venue_fee(m.venue, ask)
            edge = fair - ask - fee
            if edge < max(EDGE_MIN, SE_MULT * fv.fair_se):
                continue
            ev = fair / (ask + fee) - 1.0
            asset = ASSET_BY_ID[fv.asset]
            out.append(Edge(
                market=m, side=side, ask=round(ask, 4), fee=round(fee, 4), fair=round(fair, 4),
                band=fv.fair_se, edge=round(edge, 4), ev_per_dollar=round(ev, 4),
                model_prob=fv.model_prob if side == "yes" else round(1.0 - fv.model_prob, 4), asset=fv.asset,
                kind=fv.kind, strike=fv.strike, spot=fv.spot, expiry=fv.expiry, days=fv.days,
                vol_annual=fv.vol_annual, note=_note(asset, fv, side, ask, fair, ev)))
    out.sort(key=lambda e: (-e.edge, -e.ev_per_dollar))
    seen: dict[tuple, int] = {}
    kept: list[Edge] = []
    for e in out:
        fam = "terminal" if e.kind in ("above", "below") else e.kind
        key = (e.asset, fam, int(e.expiry.timestamp() // 3600))
        if seen.get(key, 0) < per_ladder:
            seen[key] = seen.get(key, 0) + 1
            kept.append(e)
    return kept[:limit] if limit else kept


def ladders(markets: Iterable[Market]) -> dict[str, list[Market]]:
    """Non-exclusive event groups with at least two parsable rungs (handy for UI grouping)."""
    return {k: g for k, g in by_event(list(markets)).items()
            if not any(m.mutually_exclusive for m in g) and sum(parse(m) is not None for m in g) >= 2}


# ----------------------------------------------------------------------------------------------- live inputs
def assets_in(markets: Iterable[Market], now: datetime | None = None) -> set[str]:
    return {p.asset.id for m in markets if (p := parse(m, now)) is not None}


async def fetch_spots(container: Any, asset_ids: Iterable[str]) -> dict[str, float]:
    """Current prices through the app's PriceBook (cache first); missing quotes are simply absent."""
    ids = [a for a in asset_ids if a in ASSET_BY_ID]
    book = getattr(getattr(container, "portfolio", None), "prices", None)
    if book is None or not ids:
        return {}
    keys = {a: ASSET_BY_ID[a].price_key for a in ids}
    try:
        quotes = await book.quotes(list(set(keys.values())))
    except Exception:
        log.info("fair_value: spot quotes unavailable", exc_info=True)
        return {}
    return {a: float(quotes[k].price_usd) for a, k in keys.items() if k in quotes and quotes[k].price_usd > 0}


async def warm(container: Any, markets: Iterable[Market], wait: bool = False) -> dict[str, float]:
    """Spots for every asset the markets mention; refreshes the factor GARCH state and single stocks' own series
    (cached prices first; network only when `wait` or in the background)."""
    markets = list(markets)
    ids = assets_in(markets)
    pack = quant.get_pack()
    if pack is not None:
        st = quant.store()
        if wait and st.factors is None:
            with contextlib.suppress(Exception):
                await st.refresh_factors(container, pack, wait=True)
        else:
            st.ensure_factors(container, pack)
        for a in ids:
            spec = ASSET_BY_ID[a]
            if spec.factor is None:
                if _own_state(a) is None and (series := await st.series(container, spec.price_key, wait)):
                    set_own_series(a, series, pack)
            elif (_recent_state(a) is None and spec.factor in pack.factors
                  and (series := await st.series(container, pack.proxy_key(spec.factor), wait))):
                set_recent_series(a, series)
    return await fetch_spots(container, ids)

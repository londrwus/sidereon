"""Market liveness and quality: one policy shared by search, matching and the event ranking.

    expired   the end date has passed (a snapshot or a stale index can still hold it)
    dead      nothing trades and nothing rests on the book (or the book is so wide there is no real price)
    decided   priced at or beyond [edge, 1 - edge]: an outcome the market already treats as settled
    liquidity_score in [0, 1]: log-scaled lifetime volume + today's volume + resting depth (1.0 at ~$10M activity)
    quality         0.75 * liquidity_score + 0.25 * the venue confidence (spread / depth / horizon, providers/base.py)
"""
from __future__ import annotations

import math
from datetime import UTC, datetime

from app.domain.models import Market

DECIDED_EDGE = 0.01
DEAD_MAX_VOLUME = 25_000.0
DEAD_MAX_DEPTH = 2_500.0
DEAD_SPREAD = 0.30
ACTIVITY_FULL = 1e7
ACTIVITY_24H_WEIGHT = 20.0
ACTIVITY_DEPTH_WEIGHT = 2.0


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def is_expired(m: Market, now: datetime | None = None) -> bool:
    if m.end_date is None:
        return False
    return _aware(m.end_date) <= (now or datetime.now(UTC))


def is_decided(m: Market, edge: float = DECIDED_EDGE) -> bool:
    return m.prob_yes <= edge or m.prob_yes >= 1.0 - edge


def is_dead(m: Market) -> bool:
    vol, v24, depth = m.volume_usd or 0.0, m.volume_24h_usd or 0.0, m.liquidity_usd or 0.0
    if vol <= 0 and v24 <= 0 and depth <= 0:
        return True
    idle = v24 < 1.0
    if idle and vol < DEAD_MAX_VOLUME and depth < DEAD_MAX_DEPTH:
        return True
    return idle and m.spread is not None and m.spread >= DEAD_SPREAD


def is_live(m: Market, now: datetime | None = None, min_prob: float = DECIDED_EDGE) -> bool:
    """Open, traded and still uncertain. min_prob is inclusive: a market exactly at the edge stays in."""
    if not (min_prob <= m.prob_yes <= 1.0 - min_prob):
        return False
    return not is_expired(m, now) and not is_dead(m)


def odds_label(p: float) -> str:
    """A probability as the UI shows it (frontend lib/format.ts prob()): whole percent rounded half up, "<1%" and
    ">99%" at the edges. Every server-written sentence quoting odds uses this so text and cards agree."""
    if 0 < p < 0.01:
        return "<1%"
    if 0.99 < p < 1:
        return ">99%"
    return f"{math.floor(p * 100 + 0.5):.0f}%"


def activity_usd(m: Market) -> float:
    return ((m.volume_usd or 0.0) + ACTIVITY_24H_WEIGHT * (m.volume_24h_usd or 0.0)
            + ACTIVITY_DEPTH_WEIGHT * (m.liquidity_usd or 0.0))


def liquidity_score(m: Market) -> float:
    act = activity_usd(m)
    return min(1.0, math.log10(1.0 + act / 1000.0) / math.log10(1.0 + ACTIVITY_FULL / 1000.0))


def quality(m: Market) -> float:
    conf = m.confidence if m.confidence is not None else 0.5
    return round(0.75 * liquidity_score(m) + 0.25 * min(max(conf, 0.0), 1.0), 4)

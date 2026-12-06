"""Response models for the first-paint overview and the in-browser simulation model (GET /overview, /risk/model)."""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from app.domain.models import EventRisk, Portfolio, PortfolioPoint, Simulation


class SimInputs(BaseModel):
    """Ready-to-run engine arguments (`simulate(inputs)` in the WebAssembly package; same as POST /risk/simulate)."""

    values: list[float]
    mu: list[float]
    cov: list[list[float]]
    event_probs: list[float]
    event_deltas: list[list[float]]
    event_corr: float
    horizon_days: int
    paths: int
    seed: int
    student_t_df: float
    market_ids: list[str]
    questions: list[str]
    exit_ratio: list[float] | None = None  # per column exit price ratio (0 = none): end value >= value x ratio


class ModelAsset(BaseModel):
    holding_id: str
    symbol: str
    name: str
    value_usd: float


class ModelEvent(BaseModel):
    market_id: str
    question: str
    prob_market: float  # market price of YES
    prob: float  # simulated probability of YES before orientation (de-biased price)
    years_to_resolution: float
    flip: bool  # YES is good for the portfolio: the engine simulates the NO side as the bad outcome
    deltas: list[float]  # N relative moves YES vs NO, before horizon scaling


class ModelBet(BaseModel):
    """A held prediction-market position: a zero-vol column after `values` paying `shares` if `side` wins."""

    holding_id: str
    symbol: str
    market_id: str
    event: int  # index into events
    value_usd: float
    shares: float
    side: str  # "yes" | "no"


class RiskModel(BaseModel):
    version: int
    portfolio_key: str
    start_value_usd: float
    horizon_days: int
    horizons: list[int]
    paths: int
    seed: int
    student_t_df: float
    event_corr: float
    shrink: float
    assets: list[ModelAsset]
    values: list[float]
    mu: list[float]  # annual drift (risk premium) per asset, before belief drift
    vol: list[float]  # annual vol per asset, before event variance is taken out
    corr: list[list[float]]
    events: list[ModelEvent]
    exit_ratio: list[float] | None = None  # per asset exit price ratio (perp stop-loss / liquidation), 0 = none
    bets: list[ModelBet] = []
    inputs: SimInputs
    # fitted-model details: vol_source / vol_now / vol_long_run / history_weeks per asset, vol_by_horizon and
    # t_df_by_horizon for the model horizons (vol and student_t_df above hold for horizon_days), gamma
    quant: dict[str, Any] | None = None


class Overview(BaseModel):
    portfolio: Portfolio
    events: list[EventRisk]
    simulation: Simulation | None
    history: list[PortfolioPoint]
    elapsed_ms: float

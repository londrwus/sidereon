"""Composition root. Concrete classes are imported lazily so modules can be developed in parallel.

Each Impl class takes the Container in its constructor and pulls collaborators from it.
"""
from __future__ import annotations

import importlib
from functools import cached_property
from typing import Any

from fastapi import Header

from app.core.config import Settings, get_settings
from app.services import interfaces as I


def _load(path: str) -> Any:
    module, cls = path.split(":")
    return getattr(importlib.import_module(module), cls)


class Container:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    @cached_property
    def llm(self) -> I.LLMClient:
        return _load("app.providers.llm.anthropic_client:AnthropicLLM")(self.settings)

    @cached_property
    def embedder(self) -> I.Embedder:
        return _load("app.providers.llm.embeddings:build_embedder")(self.settings)

    @cached_property
    def reranker(self) -> I.Reranker:
        return _load("app.providers.llm.voyage_client:VoyageReranker")(self.settings)

    @cached_property
    def market_index(self) -> I.MarketIndex:
        return _load("app.services.market_index:MarketIndexImpl")(self)

    @cached_property
    def portfolio(self) -> I.PortfolioService:
        return _load("app.services.portfolio:PortfolioServiceImpl")(self)

    @cached_property
    def portfolio_history(self) -> I.PortfolioHistoryService:
        return _load("app.services.portfolio_history:PortfolioHistoryImpl")(self)

    @cached_property
    def risk(self) -> I.RiskService:
        return _load("app.services.risk:RiskServiceImpl")(self)

    @cached_property
    def hedge(self) -> I.HedgeService:
        return _load("app.services.hedge:HedgeServiceImpl")(self)

    @cached_property
    def belief(self) -> I.BeliefService:
        return _load("app.services.belief:BeliefServiceImpl")(self)

    @cached_property
    def whatif(self) -> Any:
        return _load("app.services.whatif:WhatIfReader")(self)

    @cached_property
    def attest(self) -> I.AttestService:
        return _load("app.services.attest:AttestServiceImpl")(self)

    @cached_property
    def brief(self) -> I.BriefService:
        return _load("app.services.brief:BriefServiceImpl")(self)

    @cached_property
    def precompute(self) -> Any:
        return _load("app.services.precompute:Precomputer")(self)

    # platform v3
    @cached_property
    def plan(self) -> I.PlanService:
        return _load("app.services.plan:PlanServiceImpl")(self)

    @cached_property
    def autopilot(self) -> I.AutopilotService:
        return _load("app.services.autopilot:AutopilotServiceImpl")(self)

    @cached_property
    def foryou(self) -> Any:
        return _load("app.services.profile:ForYouService")(self)


_container: Container | None = None


def get_container() -> Container:
    global _container
    if _container is None:
        _container = Container()
    return _container


def get_session(x_sidereon_session: str | None = Header(default=None)) -> str:
    return (x_sidereon_session or "anonymous")[:64]

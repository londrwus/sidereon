"""Trailing returns per known ticker -> backend/data/model_pack.json `trailing_returns`.

For every ticker in data/factors.yaml (crypto via its proxy, as SYMBOL-USD): up to 5 years of monthly closes from
Yahoo's chart API, the arithmetic mean annual return (mean monthly simple return x 12), the annual volatility (std x
sqrt 12) and the years of data. Only these summary numbers are written; raw prices are not kept.
matching.FactorGraph.expected_return blends them into the CAPM prior (precision-weighted shrinkage).

    uv run --no-sync python scripts/fit_trailing_returns.py [--years 5] [--no-write]
"""
from __future__ import annotations

import argparse
import asyncio
import json
import math
from datetime import UTC, datetime
from pathlib import Path

import httpx
import numpy as np
import yaml

ROOT = Path(__file__).resolve().parents[1]
FACTORS = ROOT / "data" / "factors.yaml"
PACK = ROOT / "data" / "model_pack.json"
CHART = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
MIN_MONTHS = 24


def yahoo_symbol(sym: str, row: dict) -> str | None:
    cls = row.get("class", "equity")
    if cls in ("stablecoin", "cash"):
        return None
    if cls == "crypto":
        return f"{str(row.get('proxy') or sym).upper()}-USD"
    return sym


def stats(closes: list[float]) -> dict | None:
    c = np.array([x for x in closes if x and x > 0], dtype=float)
    if len(c) < MIN_MONTHS + 1:
        return None
    r = c[1:] / c[:-1] - 1.0
    return {"mean": round(float(r.mean() * 12), 4), "vol": round(float(r.std(ddof=1) * math.sqrt(12)), 4),
            "years": round(len(r) / 12, 2)}


async def fetch(http: httpx.AsyncClient, sem: asyncio.Semaphore, symbol: str, years: int) -> list[float] | None:
    async with sem:
        try:
            r = await http.get(CHART.format(symbol=symbol), params={"range": f"{years}y", "interval": "1mo"},
                               headers={"User-Agent": UA})
            r.raise_for_status()
            res = (r.json().get("chart") or {}).get("result") or []
        except (httpx.HTTPError, ValueError):
            return None
    if not res:
        return None
    q = ((res[0].get("indicators") or {}).get("adjclose") or [{}])[0].get("adjclose")
    q = q or (((res[0].get("indicators") or {}).get("quote") or [{}])[0].get("close"))
    return [x for x in (q or []) if x is not None]


async def main(years: int, write: bool) -> None:
    tickers = yaml.safe_load(FACTORS.read_text(encoding="utf-8"))["tickers"]
    wanted = {s: y for s, row in tickers.items() if (y := yahoo_symbol(s, row or {}))}
    sem = asyncio.Semaphore(6)
    async with httpx.AsyncClient(timeout=20) as http:
        got = await asyncio.gather(*(fetch(http, sem, y, years) for y in wanted.values()))
    out = {}
    for (sym, ysym), closes in zip(wanted.items(), got, strict=True):
        st = stats(closes or [])
        if st:
            out[sym] = {**st, "source": ysym}
    print(f"{len(out)} of {len(wanted)} tickers")
    for s in ("SPY", "QQQ", "NVDA", "AAPL", "TSLA", "BTC", "ETH", "SOL"):
        if s in out:
            print(f"  {s:5s} mean {out[s]['mean']:+.1%}  vol {out[s]['vol']:.0%}  years {out[s]['years']}")
    if write:
        pack = json.loads(PACK.read_text(encoding="utf-8"))
        pack["trailing_returns"] = {"fitted_at": datetime.now(UTC).strftime("%Y-%m-%d"), "years": years,
                                    "tickers": out}
        PACK.write_text(json.dumps(pack, indent=1), encoding="utf-8")
        print(f"wrote {PACK}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--years", type=int, default=5)
    ap.add_argument("--no-write", action="store_true")
    a = ap.parse_args()
    asyncio.run(main(a.years, not a.no_write))

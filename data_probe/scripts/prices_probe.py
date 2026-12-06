"""Price data probe: Yahoo chart (daily, max range) quality over ~34 tickers incl. delisted, plus crypto cross-checks.

Usage: python -I prices_probe.py yahoo | crypto | report
"""
import json
import statistics
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import client, dump, get_json, load  # noqa: E402

TICKERS = ["SPY", "QQQ", "IWM", "TLT", "IEF", "HYG", "LQD", "GLD", "USO", "EEM", "VNQ", "XLE", "XLF", "UVXY",
           "AAPL", "MSFT", "NVDA", "TSLA", "JPM", "XOM", "AMZN", "META", "GOOGL", "BRK-B", "KO", "GME",
           "^GSPC", "^VIX", "^TNX", "VUSA.L", "SAP.DE",
           "BTC-USD", "ETH-USD", "SOL-USD",
           # delisted / renamed (survivorship test)
           "SIVB", "FRC", "BBBY", "TWTR", "ATVI", "FB"]
BROWSER_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"


def yahoo():
    c = client()
    out = {}
    for t in TICKERS:
        d = get_json(c, f"https://query1.finance.yahoo.com/v8/finance/chart/{t}",
                     {"period1": 0, "period2": int(time.time()), "interval": "1d", "events": "div,splits", "includeAdjustedClose": "true"},
                     headers={"User-Agent": BROWSER_UA}, sleep=0.6)
        out[t] = d
        ok = isinstance(d, dict) and d.get("chart", {}).get("result")
        print(t, "ok" if ok else str(d)[:160], flush=True)
    dump("prices/yahoo_max_daily.json", out)
    report()


def analyse(t, d, cal):
    if not (isinstance(d, dict) and d.get("chart", {}).get("result")):
        err = d.get("chart", {}).get("error") if isinstance(d, dict) and "chart" in d else d
        return {"ticker": t, "ok": False, "err": str(err)[:120]}
    r = d["chart"]["result"][0]
    meta = r["meta"]
    ts = r.get("timestamp") or []
    q = r["indicators"]["quote"][0]
    adj = (r["indicators"].get("adjclose") or [{}])[0].get("adjclose") or [None] * len(ts)
    df = pd.DataFrame({"ts": ts, "o": q.get("open"), "h": q.get("high"), "l": q.get("low"), "c": q.get("close"),
                       "v": q.get("volume"), "adj": adj})
    df["date"] = pd.to_datetime(df.ts, unit="s", utc=True).dt.tz_convert(meta.get("exchangeTimezoneName") or "UTC").dt.date
    ev = r.get("events") or {}
    n_div = len(ev.get("dividends") or {})
    n_split = len(ev.get("splits") or {})
    null_c = int(df.c.isna().sum())
    dup = int(df.date.duplicated().sum())
    c = df.c.dropna()
    rets = c.pct_change().dropna()
    stale = int((c.diff() == 0).sum())
    max_stale_run = 0
    run = 0
    for x in (c.diff() == 0):
        run = run + 1 if x else 0
        max_stale_run = max(max_stale_run, run)
    zero_vol = int((df.v == 0).sum()) if df.v.notna().any() else None
    bad_hl = int(((df.h < df.l) | (df.c > df.h * 1.0001) | (df.c < df.l * 0.9999)).sum())
    big = int((rets.abs() > 0.4).sum())
    res = {"ticker": t, "ok": True, "type": meta.get("instrumentType"), "tz": meta.get("exchangeTimezoneName"),
           "gmtoffset": meta.get("gmtoffset"), "currency": meta.get("currency"), "first": str(df.date.iloc[0]),
           "last": str(df.date.iloc[-1]), "rows": len(df), "null_close": null_c, "dup_dates": dup, "stale_days": stale,
           "max_stale_run": max_stale_run, "zero_vol": zero_vol, "bad_ohlc": bad_hl, "abs_ret_gt_40pct": big,
           "n_div": n_div, "n_split": n_split, "adj_ratio_first": round(df.adj.iloc[0] / df.c.iloc[0], 4) if df.adj.iloc[0] and df.c.iloc[0] else None,
           "first_ts_hour_utc": datetime.fromtimestamp(ts[0], timezone.utc).hour if ts else None,
           "last_ts_hour_utc": datetime.fromtimestamp(ts[-1], timezone.utc).hour if ts else None}
    if cal is not None and meta.get("exchangeTimezoneName") == "America/New_York" and meta.get("instrumentType") != "CRYPTOCURRENCY":
        start = max(df.date.iloc[0], pd.Timestamp("2000-01-03").date())
        exp = [x for x in cal if x >= start and x <= df.date.iloc[-1]]
        have = set(df.loc[df.c.notna(), "date"])
        res["missing_vs_SPY_cal_since2000"] = sum(1 for x in exp if x not in have)
        res["extra_vs_SPY_cal"] = sum(1 for x in have if x >= start and x not in set(exp))
    return res


def report():
    out = load("prices/yahoo_max_daily.json")
    spy = out["SPY"]["chart"]["result"][0]
    cal = sorted(pd.to_datetime(pd.Series(spy["timestamp"]), unit="s", utc=True).dt.tz_convert("America/New_York").dt.date)
    rows = [analyse(t, out[t], cal) for t in out]
    df = pd.DataFrame(rows)
    pd.set_option("display.width", 250)
    pd.set_option("display.max_columns", 30)
    print(df.to_string(index=False))
    dump("prices/yahoo_quality.json", rows)


def crypto():
    c = client()
    res = {}
    # CoinGecko keyless market_chart depth
    for days in ("max", "365", "400"):
        d = get_json(c, "https://api.coingecko.com/api/v3/coins/bitcoin/market_chart", {"vs_currency": "usd", "days": days}, sleep=3)
        if isinstance(d, dict) and d.get("prices"):
            p = d["prices"]
            res[f"coingecko_days_{days}"] = {"n": len(p), "first": datetime.fromtimestamp(p[0][0] / 1000, timezone.utc).isoformat(),
                                             "last": datetime.fromtimestamp(p[-1][0] / 1000, timezone.utc).isoformat()}
        else:
            res[f"coingecko_days_{days}"] = str(d)[:300]
    d = get_json(c, "https://api.coingecko.com/api/v3/coins/bitcoin/market_chart/range",
                 {"vs_currency": "usd", "from": 1420070400, "to": 1451606400}, sleep=3)
    res["coingecko_range_2015"] = str(d)[:300] if not (isinstance(d, dict) and d.get("prices")) else {"n": len(d["prices"])}
    # Binance spot klines (geo-restricted in some places)
    d = get_json(c, "https://api.binance.com/api/v3/klines", {"symbol": "BTCUSDT", "interval": "1d", "limit": 1000, "startTime": 1502928000000})
    res["binance_klines"] = {"n": len(d), "first": d[0][0], "last": d[-1][0]} if isinstance(d, list) else str(d)[:300]
    d = get_json(c, "https://data-api.binance.vision/api/v3/klines", {"symbol": "BTCUSDT", "interval": "1d", "limit": 1000, "startTime": 1502928000000})
    res["binance_vision_klines"] = {"n": len(d), "first": d[0][0]} if isinstance(d, list) else str(d)[:300]
    try:
        h = c.head("https://data.binance.vision/data/spot/monthly/klines/BTCUSDT/1d/BTCUSDT-1d-2024-01.zip")
        res["binance_vision_bulk_head"] = {"status": h.status_code, "len": h.headers.get("content-length")}
    except Exception as e:  # noqa: BLE001
        res["binance_vision_bulk_head"] = str(e)[:200]
    # Coinbase Exchange candles (300 max per request)
    d = get_json(c, "https://api.exchange.coinbase.com/products/BTC-USD/candles",
                 {"granularity": 86400, "start": "2016-01-01T00:00:00Z", "end": "2016-10-01T00:00:00Z"})
    res["coinbase_candles_2016"] = {"n": len(d), "first": d[-1][0], "last": d[0][0]} if isinstance(d, list) else str(d)[:300]
    # Kraken OHLC (720 most recent only)
    d = get_json(c, "https://api.kraken.com/0/public/OHLC", {"pair": "XBTUSD", "interval": 1440, "since": 1420070400})
    if isinstance(d, dict) and d.get("result"):
        k = [v for kk, v in d["result"].items() if kk != "last"][0]
        res["kraken_ohlc"] = {"n": len(k), "first": datetime.fromtimestamp(k[0][0], timezone.utc).isoformat()}
    else:
        res["kraken_ohlc"] = str(d)[:300]
    # cross-venue BTC daily close comparison for the last ~300 days: Yahoo vs Coinbase
    yd = load("prices/yahoo_max_daily.json")["BTC-USD"]["chart"]["result"][0]
    ydf = pd.DataFrame({"ts": yd["timestamp"], "y": yd["indicators"]["quote"][0]["close"]})
    ydf["date"] = pd.to_datetime(ydf.ts, unit="s", utc=True).dt.date
    now = int(time.time())
    d = get_json(c, "https://api.exchange.coinbase.com/products/BTC-USD/candles", {"granularity": 86400,
                 "start": datetime.fromtimestamp(now - 299 * 86400, timezone.utc).isoformat(),
                 "end": datetime.fromtimestamp(now, timezone.utc).isoformat()})
    if isinstance(d, list):
        cdf = pd.DataFrame(d, columns=["ts", "lo", "hi", "op", "cb", "vol"])
        cdf["date"] = pd.to_datetime(cdf.ts, unit="s", utc=True).dt.date
        m = ydf.merge(cdf[["date", "cb"]], on="date")
        dev = ((m.y / m.cb) - 1).abs()
        res["yahoo_vs_coinbase_btc_close"] = {"n": len(m), "median_abs_dev": float(dev.median()), "p99": float(dev.quantile(0.99)),
                                              "max": float(dev.max())}
    dump("prices/crypto_probe.json", res)
    print(json.dumps(res, indent=1, default=str))


def macro():
    c = client()
    res = {}
    for sid in ("VIXCLS", "DGS10", "CPIAUCSL", "FEDFUNDS", "T10YIE"):
        r = c.get("https://fred.stlouisfed.org/graph/fredgraph.csv", params={"id": sid})
        lines = r.text.strip().splitlines()
        res[f"fred_csv_{sid}"] = {"status": r.status_code, "rows": len(lines) - 1, "header": lines[0][:80] if lines else None,
                                  "first": lines[1][:40] if len(lines) > 1 else None, "last": lines[-1][:40] if lines else None,
                                  "missing_dot": sum(1 for x in lines[1:] if x.endswith(",") or x.endswith(".")) if lines else None}
        time.sleep(1)
    r = c.get("https://api.stlouisfed.org/fred/series/observations", params={"series_id": "VIXCLS", "file_type": "json"})
    res["fred_api_nokey"] = {"status": r.status_code, "body": r.text[:200]}
    r = c.get("https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv")
    lines = r.text.strip().splitlines()
    res["cboe_vix_csv"] = {"status": r.status_code, "rows": len(lines) - 1, "header": lines[0] if lines else None,
                           "first": lines[1] if len(lines) > 1 else None, "last": lines[-1] if lines else None}
    for name, url in (("fomc_calendar", "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"),
                      ("fomc_historical", "https://www.federalreserve.gov/monetarypolicy/fomc_historical_year.htm"),
                      ("bls_cpi_schedule", "https://www.bls.gov/schedule/news_release/cpi.htm"),
                      ("stooq_csv", "https://stooq.com/q/d/l/?s=spy.us&i=d"),
                      ("tiingo_nokey", "https://api.tiingo.com/tiingo/daily/spy/prices?startDate=2020-01-01"),
                      ("alphavantage_demo", "https://www.alphavantage.co/query?function=TIME_SERIES_DAILY&symbol=IBM&outputsize=full&apikey=demo"),
                      ("alphavantage_nokey", "https://www.alphavantage.co/query?function=TIME_SERIES_DAILY&symbol=SPY&outputsize=full")):
        try:
            r = c.get(url, headers={"User-Agent": BROWSER_UA})
            body = r.text
            res[name] = {"status": r.status_code, "len": len(body), "head": body[:220].replace("\n", " ")}
            if name == "fomc_calendar":
                import re
                res[name]["n_meeting_mentions"] = len(re.findall(r"fomc-meeting__date", body))
                res[name]["years"] = sorted(set(re.findall(r"(\d{4}) FOMC Meetings", body)))
            if name == "alphavantage_demo" and body.startswith("{"):
                j = json.loads(body)
                ts = j.get("Time Series (Daily)") or {}
                res[name]["n_days"] = len(ts)
                res[name]["first"] = min(ts) if ts else None
        except Exception as e:  # noqa: BLE001
            res[name] = str(e)[:200]
        time.sleep(1)
    dump("macro/macro_probe.json", res)
    print(json.dumps(res, indent=1, default=str)[:6000])


if __name__ == "__main__":
    {"yahoo": yahoo, "report": report, "crypto": crypto, "macro": macro}[sys.argv[1]]()

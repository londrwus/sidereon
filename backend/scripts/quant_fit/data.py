"""Downloads with a disk cache (data_probe/raw/fit/). Every source is fetched once; re-runs read the cache.

Sources and licences:
  Alpha Vantage TIME_SERIES_WEEKLY_ADJUSTED (free key, personal non-commercial; 25 requests/day)
  Binance public archive data.binance.vision daily klines (CC BY-NC-SA 4.0)
  Cboe VIX_History.csv; US Treasury daily par yield curve; Fed H.10 broad dollar index (public domain)
  Polymarket gamma (metadata, via the probe walk) + clob prices-history (non-commercial ML use allowed)
"""
from __future__ import annotations

import csv
import gzip
import io
import json
import os
import time
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[3]
RAW = ROOT / "data_probe" / "raw"
CACHE = RAW / "fit"
CACHE.mkdir(parents=True, exist_ok=True)
UA = "Mozilla/5.0 (compatible; research-fit/0.1)"

AV_SYMBOLS = ["SPY", "QQQ", "IWM", "EFA", "TLT", "IEF", "HYG", "GLD", "UUP", "USO",
              "NVDA", "TSLA", "AAPL", "MSFT", "AMZN", "JPM", "XOM", "META", "KO"]
CRYPTO = ["BTC", "ETH", "SOL", "DOGE", "XRP", "ADA", "AVAX", "LINK"]


def _client(timeout: float = 60.0) -> httpx.Client:
    return httpx.Client(headers={"User-Agent": UA}, timeout=timeout, follow_redirects=True)


def _env_key(name: str) -> str | None:
    if os.environ.get(name):
        return os.environ[name]
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith(name + "="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    return None


# ------------------------------------------------------------------ Alpha Vantage (weekly adjusted)
def av_path(sym: str) -> Path:
    if sym == "SPY" and (RAW / "av_spy_weekly.json").exists():
        return RAW / "av_spy_weekly.json"
    return CACHE / "av" / f"{sym}.json"


def fetch_av(symbols=AV_SYMBOLS) -> list[str]:
    """Fetch missing symbols only. Stops at the first rate-limit message (never caches an error)."""
    key = _env_key("ALPHAVANTAGE_API_KEY")
    missing = [s for s in symbols if not av_path(s).exists()]
    if not missing:
        return []
    if not key:
        raise RuntimeError("ALPHAVANTAGE_API_KEY missing and uncached symbols: " + ",".join(missing))
    (CACHE / "av").mkdir(exist_ok=True)
    got = []
    with _client() as c:
        for s in missing:
            r = c.get("https://www.alphavantage.co/query",
                      params={"function": "TIME_SERIES_WEEKLY_ADJUSTED", "symbol": s, "apikey": key})
            d = r.json() if r.status_code == 200 else {}
            if "Weekly Adjusted Time Series" not in d:
                print(f"  AV {s}: no data ({str(d)[:160]}); stopping AV fetches")
                break
            av_path(s).write_text(json.dumps(d), encoding="utf-8")
            got.append(s)
            print(f"  AV {s}: {len(d['Weekly Adjusted Time Series'])} weeks")
            time.sleep(1.5)
    return got


def load_av(sym: str) -> dict[date, float]:
    """Weekly adjusted close keyed by the week's last trading date (US/Eastern)."""
    p = av_path(sym)
    if not p.exists():
        return {}
    d = json.loads(p.read_text(encoding="utf-8"))["Weekly Adjusted Time Series"]
    return {date.fromisoformat(k): float(v["5. adjusted close"]) for k, v in d.items()}


# ------------------------------------------------------------------ Binance archive (daily klines)
def _months(start: date, end: date):
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        yield y, m
        m += 1
        if m == 13:
            y, m = y + 1, 1


def fetch_binance(coins=CRYPTO, until: date | None = None) -> None:
    until = until or date.today()
    last_full = (until.replace(day=1) - timedelta(days=1))
    with _client(30) as c:
        for coin in coins:
            pair = f"{coin}USDT"
            out = CACHE / "binance" / f"{pair}.json"
            if out.exists():
                continue
            out.parent.mkdir(parents=True, exist_ok=True)
            rows: dict[str, float] = {}
            for y, m in _months(date(2017, 8, 1), last_full):
                url = f"https://data.binance.vision/data/spot/monthly/klines/{pair}/1d/{pair}-1d-{y}-{m:02d}.zip"
                r = c.get(url)
                if r.status_code != 200:
                    continue
                _parse_kline_zip(r.content, rows)
            d = last_full + timedelta(days=1)
            while d < until:
                url = f"https://data.binance.vision/data/spot/daily/klines/{pair}/1d/{pair}-1d-{d.isoformat()}.zip"
                r = c.get(url)
                if r.status_code == 200:
                    _parse_kline_zip(r.content, rows)
                d += timedelta(days=1)
            out.write_text(json.dumps(rows), encoding="utf-8")
            print(f"  Binance {pair}: {len(rows)} days {min(rows) if rows else ''}..{max(rows) if rows else ''}")


def _parse_kline_zip(blob: bytes, rows: dict[str, float]) -> None:
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        for name in z.namelist():
            if not name.endswith(".csv"):
                continue
            for rec in csv.reader(io.TextIOWrapper(z.open(name), encoding="utf-8")):
                if not rec or not rec[0].isdigit():
                    continue
                ts = int(rec[0])
                ts = ts // 1000 if ts > 10**14 else ts  # spot archive switched to microseconds in 2025
                day = datetime.fromtimestamp(ts / 1000, tz=timezone.utc).date().isoformat()
                rows[day] = float(rec[4])


def load_binance(coin: str) -> dict[date, float]:
    p = CACHE / "binance" / f"{coin}USDT.json"
    if not p.exists():
        return {}
    return {date.fromisoformat(k): v for k, v in json.loads(p.read_text(encoding="utf-8")).items()}


# ------------------------------------------------------------------ VIX, Treasury, H.10
def fetch_vix() -> None:
    out = CACHE / "vix.csv"
    if out.exists():
        return
    with _client() as c:
        r = c.get("https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv")
        r.raise_for_status()
        out.write_text(r.text, encoding="utf-8")


def load_vix() -> dict[date, float]:
    rows = {}
    for rec in csv.DictReader(io.StringIO((CACHE / "vix.csv").read_text(encoding="utf-8"))):
        m, d, y = rec["DATE"].split("/")
        rows[date(int(y), int(m), int(d))] = float(rec["CLOSE"])
    return rows


def fetch_treasury(years=range(2022, 2027)) -> None:
    with _client() as c:
        for y in years:
            out = CACHE / "treasury" / f"{y}.csv"
            if out.exists() and (y < date.today().year
                                 or date.fromtimestamp(out.stat().st_mtime) >= date.today()):
                continue
            out.parent.mkdir(parents=True, exist_ok=True)
            url = (f"https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/"
                   f"{y}/all?type=daily_treasury_yield_curve&field_tdr_date_value={y}&page&_format=csv")
            r = c.get(url)
            r.raise_for_status()
            out.write_text(r.text, encoding="utf-8")


def load_treasury() -> dict[date, dict[str, float]]:
    rows: dict[date, dict[str, float]] = {}
    for p in sorted((CACHE / "treasury").glob("*.csv")):
        for rec in csv.DictReader(io.StringIO(p.read_text(encoding="utf-8"))):
            m, d, y = rec["Date"].split("/")
            vals = {}
            for k in ("2 Yr", "10 Yr", "20 Yr"):
                try:
                    vals[k] = float(rec[k])
                except (KeyError, ValueError):
                    pass
            rows[date(int(y), int(m), int(d))] = vals
    return rows


def fetch_h10() -> None:
    out = CACHE / "h10_broad.csv"
    if out.exists():
        return
    with _client() as c:
        r = c.get("https://www.federalreserve.gov/datadownload/Output.aspx?rel=H10&series=122e3bcb627e8e53f1bf72a1a09cfb81"
                  "&lastobs=&from=01/01/2020&to=12/31/2026&filetype=csv&label=include&layout=seriescolumn")
        if "JRXWTFB" not in r.text:
            raise RuntimeError("H.10 download returned no series")
        r.raise_for_status()
        out.write_text(r.text, encoding="utf-8")


def load_h10() -> dict[date, float]:
    rows = {}
    for rec in csv.reader(io.StringIO((CACHE / "h10_broad.csv").read_text(encoding="utf-8"))):
        if rec and len(rec) > 1 and rec[0][:2] in ("19", "20") and rec[1] not in ("ND", ""):
            rows[date.fromisoformat(rec[0])] = float(rec[1])
    return rows


# ------------------------------------------------------------------ Polymarket
def pm_walk_rows():
    """Closed markets created before 2026 from the probe's full gamma keyset walk (data_probe/scripts/pm_walk.py)."""
    p = RAW / "polymarket" / "closed_walk.jsonl.gz"
    with gzip.open(p, "rt", encoding="utf-8") as f:
        for line in f:
            yield json.loads(line)


def fetch_pm_histories(tokens: list[str], workers: int = 8) -> None:
    """Daily prices-history (interval=max, fidelity=1440) per YES token, one JSON file per token."""
    import concurrent.futures as cf

    out_dir = CACHE / "pm_hist"
    out_dir.mkdir(parents=True, exist_ok=True)
    todo = [t for t in tokens if not (out_dir / f"{t[-40:]}.json").exists()]
    if not todo:
        return
    print(f"  Polymarket: fetching {len(todo)} daily histories")

    def one(tok: str):
        with _client(30) as c:
            for i in range(4):
                try:
                    r = c.get("https://clob.polymarket.com/prices-history",
                              params={"market": tok, "interval": "max", "fidelity": 1440})
                except httpx.HTTPError:
                    time.sleep(1.5 * (i + 1))
                    continue
                if r.status_code == 429 or r.status_code >= 500:
                    time.sleep(2.0 * (i + 1))
                    continue
                hist = r.json().get("history", []) if r.status_code == 200 else []
                (out_dir / f"{tok[-40:]}.json").write_text(json.dumps(hist), encoding="utf-8")
                return len(hist)
        return -1

    done = 0
    with cf.ThreadPoolExecutor(workers) as ex:
        for _ in ex.map(one, todo):
            done += 1
            if done % 500 == 0:
                print(f"    {done}/{len(todo)}", flush=True)


def load_pm_history(tok: str) -> list[tuple[int, float]]:
    p = CACHE / "pm_hist" / f"{tok[-40:]}.json"
    if not p.exists():
        return []
    return [(int(h["t"]), float(h["p"])) for h in json.loads(p.read_text(encoding="utf-8"))]

"""Shared helpers for data probes: polite HTTP client, JSON dump into data_probe/raw."""
import json
import os
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "raw"
RAW.mkdir(exist_ok=True)
UA = "Mozilla/5.0 (X11; Linux x86_64) research-probe/0.1"


def client(timeout: float = 30.0) -> httpx.Client:
    return httpx.Client(headers={"User-Agent": UA, "Accept": "application/json"}, timeout=timeout,
                        follow_redirects=True)


def get_json(c: httpx.Client, url: str, params=None, tries: int = 4, sleep: float = 0.0, headers=None):
    for i in range(tries):
        try:
            r = c.get(url, params=params, headers=headers)
        except httpx.HTTPError as e:
            last = str(e)
            time.sleep(1.5 * (i + 1))
            continue
        if r.status_code == 429 or r.status_code >= 500:
            last = f"HTTP {r.status_code}"
            time.sleep(2.0 * (i + 1))
            continue
        if sleep:
            time.sleep(sleep)
        if r.status_code != 200:
            return {"_status": r.status_code, "_text": r.text[:300]}
        try:
            return r.json()
        except ValueError:
            return {"_status": r.status_code, "_text": r.text[:300]}
    return {"_status": -1, "_text": last}


def dump(name: str, obj) -> Path:
    p = RAW / name
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(obj, f, default=str)
    return p


def load(name: str):
    with open(RAW / name, encoding="utf-8") as f:
        return json.load(f)

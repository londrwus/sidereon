"""CSV import with column auto-detection.

Handles: generic `symbol,quantity[,price]` files, IBKR Flex / Activity Statement ("Open Positions" section),
Trading 212 history exports (buys minus sells), Coinbase transaction history (signed by type, converts parsed),
CoinMarketCap / CoinGecko-style portfolio exports (Symbol + Holdings/Amount).
"""

from __future__ import annotations

import csv
import io
import re

from app.providers.portfolio.base import PositionDraft, SourceError, merge_drafts

SYMBOL_COLS = ["symbol", "ticker", "asset", "coin", "instrument", "security", "code", "currency symbol"]
QTY_COLS = [
    "quantity",
    "qty",
    "shares",
    "no. of shares",
    "units",
    "amount",
    "holdings",
    "holding",
    "balance",
    "position",
    "quantity transacted",
    "volume",
    "size",
    "count",
]
PRICE_COLS = [
    "price",
    "markprice",
    "mark price",
    "close price",
    "current price",
    "last price",
    "price / share",
    "price per share",
    "spot price at transaction",
    "price at transaction",
    "price (usd)",
    "price usd",
]
NAME_COLS = ["name", "description", "security name", "company", "asset name"]
ACTION_COLS = ["action", "transaction type", "type", "side"]
PRICE_CCY_COLS = ["currency (price / share)", "price currency", "spot price currency", "currencyprimary", "currency"]

_POSITIVE = ("buy", "receive", "reward", "income", "staking", "learning", "airdrop", "inflation")
_NEGATIVE = ("sell", "send", "convert")
_TRADE_WORDS = ("buy", "sell", "send", "receive", "convert")
_CONVERT_RE = re.compile(r"converted\s+([\d.,]+)\s+(\S+)\s+to\s+([\d.,]+)\s+(\S+)", re.IGNORECASE)


def _norm(h: str) -> str:
    return re.sub(r"\s+", " ", (h or "").replace("﻿", "").strip().strip('"').lower())


def _num(v: str | None) -> float | None:
    """Parse '1,234.56', '1.234,56', '0,5', '$12', '(3.5)' -> float."""
    if v is None:
        return None
    raw = str(v).strip()
    neg = raw.startswith("(") and raw.endswith(")")
    s = re.sub(r"[^0-9.,-]", "", raw)
    if not any(ch.isdigit() for ch in s):
        return None
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".") if s.rfind(",") > s.rfind(".") else s.replace(",", "")
    elif "," in s:
        head, _, tail = s.rpartition(",")
        s = s.replace(",", "") if (s.count(",") > 1 or len(tail) == 3) else f"{head}.{tail}"
    try:
        x = float(s)
    except ValueError:
        return None
    return -x if neg else x


def _find(headers: list[str], candidates: list[str]) -> int | None:
    for cand in candidates:
        if cand in headers:
            return headers.index(cand)
    for cand in candidates:
        for i, h in enumerate(headers):
            if h.startswith((cand + " ", cand + "(")):
                return i
    return None


def _decode(content: bytes) -> str:
    for enc in ("utf-8-sig", "utf-16", "cp1252", "latin-1"):
        try:
            text = content.decode(enc)
            if "\x00" not in text:
                return text
        except UnicodeDecodeError:
            continue
    raise SourceError("Could not decode the file; please upload a UTF-8 CSV")


def _rows(text: str) -> list[list[str]]:
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    return [r for r in csv.reader(io.StringIO(text), dialect) if any(c.strip() for c in r)]


def _clean_symbol(s: str) -> str:
    s = s.strip().upper().replace("$", "")
    return s.split()[0] if s else s


def _ibkr_positions(rows: list[list[str]]) -> list[PositionDraft] | None:
    header: list[str] | None = None
    drafts: list[PositionDraft] = []
    for r in rows:
        if len(r) < 3 or _norm(r[0]) not in ("open positions", "positions"):
            continue
        if _norm(r[1]) == "header":
            header = [_norm(c) for c in r]
            continue
        if _norm(r[1]) != "data" or header is None:
            continue
        if "datadiscriminator" in header and _norm(r[header.index("datadiscriminator")]) not in ("summary", ""):
            continue
        si, qi = _find(header, ["symbol"]), _find(header, ["quantity", "position"])
        if si is None or qi is None or si >= len(r) or qi >= len(r):
            continue
        qty = _num(r[qi])
        if not qty:
            continue
        pi = _find(header, ["close price", "mark price", "price"])
        ci = _find(header, ["currency"])
        ccy = _norm(r[ci]) if ci is not None and ci < len(r) else "usd"
        price = _num(r[pi]) if pi is not None and pi < len(r) else None
        drafts.append(
            PositionDraft(symbol=_clean_symbol(r[si]), quantity=qty, price_usd=price if ccy == "usd" else None)
        )
    return drafts if header is not None else None


def parse_csv(content: bytes) -> list[PositionDraft]:
    rows = _rows(_decode(content))
    if not rows:
        raise SourceError("The CSV file is empty")

    ibkr = _ibkr_positions(rows)
    if ibkr is not None:
        if not ibkr:
            raise SourceError("IBKR statement has no open positions")
        return merge_drafts(ibkr)

    # Find the header row (exports such as Coinbase have a preamble).
    hdr_idx = None
    for i, r in enumerate(rows[:40]):
        h = [_norm(c) for c in r]
        if _find(h, SYMBOL_COLS) is not None and _find(h, QTY_COLS) is not None:
            hdr_idx = i
            break
    if hdr_idx is None:
        raise SourceError("Could not find symbol and quantity columns (expected e.g. 'symbol,quantity')")
    headers = [_norm(c) for c in rows[hdr_idx]]
    si, qi = _find(headers, SYMBOL_COLS), _find(headers, QTY_COLS)
    pi, ni = _find(headers, PRICE_COLS), _find(headers, NAME_COLS)
    ai, ci = _find(headers, ACTION_COLS), _find(headers, PRICE_CCY_COLS)
    notes_i = _find(headers, ["notes"])
    if ni == si:
        ni = None
    body = rows[hdr_idx + 1 :]
    if ai is not None and not any(ai < len(r) and any(w in r[ai].lower() for w in _TRADE_WORDS) for r in body):
        ai = None  # a "type" column that holds asset types, not transactions

    drafts: list[PositionDraft] = []
    for r in body:

        def cell(idx: int | None, r: list[str] = r) -> str:
            return r[idx].strip() if idx is not None and idx < len(r) else ""

        sym, qty = cell(si), _num(cell(qi))
        if qty is None:
            continue
        action = cell(ai).lower()
        if ai is not None and action:
            if any(k in action for k in _NEGATIVE):
                m = _CONVERT_RE.search(cell(notes_i)) if "convert" in action else None
                if m:
                    got = _num(m.group(3))
                    if got:
                        drafts.append(PositionDraft(symbol=_clean_symbol(m.group(4)), quantity=got))
                qty = -abs(qty)
            elif any(k in action for k in _POSITIVE):
                qty = abs(qty)
            else:
                continue  # dividends, interest, fees, deposits of cash etc.
        if not sym:
            continue
        ccy = cell(ci).lower()
        price = _num(cell(pi))
        drafts.append(
            PositionDraft(
                symbol=_clean_symbol(sym),
                quantity=qty,
                name=cell(ni) or None,
                price_usd=price if price and ccy in ("", "usd") and ai is None else None,
            )
        )
    drafts = [d for d in merge_drafts(drafts) if d.quantity > 0 and d.symbol]
    if not drafts:
        raise SourceError("No positions with a positive quantity found in the file")
    return drafts

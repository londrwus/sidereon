"""xStocks: tokenized US stocks and ETFs on Solana (Backed Finance, Token-2022, 1 token tracks 1 share).

Mints below were checked against Jupiter Tokens v2 on 2026-12-06: each one is deployed by Backed's issuer
(`dev` = XSTOCK_ISSUER) and is Jupiter-verified. Copycat tokens with the same ticker exist, so the issuer, not the
symbol, decides; any other issuer-deployed "<TICKER>x" token is recognised at sync time from its Jupiter metadata.
xStocks are not offered to US persons.
"""
from __future__ import annotations

XSTOCK_ISSUER = "S7vYFFWH6BjJyEsdrPQpqpYTqLTrPRK6KW3VwsJuRaS"
XSTOCK_DECIMALS = 8

# mint -> (token symbol, underlying ticker, asset class)
XSTOCKS: dict[str, tuple[str, str, str]] = {
    "Xsc9qvGR1efVDFGLrVsmkzv3qi45LTBjeUKSPmx9qEh": ("NVDAx", "NVDA", "equity"),
    "XsDoVfqeBukxuZHWhdvWHBhgEHjGNst4MLodqsJHzoB": ("TSLAx", "TSLA", "equity"),
    "XsbEhLAtcf6HdfpFZ5xEMdqW8nfAvcsP5bdudRLJzJp": ("AAPLx", "AAPL", "equity"),
    "XspzcW1PRtgf6Wj92HCiZdjzKCyFekVD8P5Ueh3dRMX": ("MSFTx", "MSFT", "equity"),
    "Xs3eBt7uRfJX8QUs4suhyU8p2M6DoUDrJyWBa8LLZsg": ("AMZNx", "AMZN", "equity"),
    "XsCPL9dNWBMvFtTmwcCA5v3xWPSMEBCszbQdiLLq6aN": ("GOOGLx", "GOOGL", "equity"),
    "Xsa62P5mvPszXL1krVUnU5ar38bBSVcWAB6fmPCo5Zu": ("METAx", "META", "equity"),
    "XsXcJ6GZ9kVnjqGsjBnktRcuwMBmvKWh8S93RefZ1rF": ("AMDx", "AMD", "equity"),
    "XsEH7wWfJJu2ZT3UCFeVfALnVA6CP5ur7Ee11KmzVpL": ("NFLXx", "NFLX", "equity"),
    "XsgSaSvNSqLTtFuyWPBhK9196Xb9Bbdyjj4fH3cPJGo": ("AVGOx", "AVGO", "equity"),
    "XsjFwUPiLofddX5cWFHW35GCbXcSu1BCUGfxoQAQjeL": ("ORCLx", "ORCL", "equity"),
    "XsoBhf2ufR8fTyNSjqfU71DYGaE6Z3SUGAidpzriAA4": ("PLTRx", "PLTR", "equity"),
    "Xs7ZdzSHLU9ftNJsii5fCeJhoRWSC32SQGzGQtePxNu": ("COINx", "COIN", "equity"),
    "XsP7xzNPvEHS1m6qfanPUGjNmdnmsLKEoNAnHjdxxyZ": ("MSTRx", "MSTR", "equity"),
    "XsvNBAYkrDRNhA7wPHQfX3ZUXZyZLdnCQDfHZ56bzpg": ("HOODx", "HOOD", "equity"),
    "XsueG8BtpquVJX9LVLLEGuViXUungE6WmK5YZ3p3bd1": ("CRCLx", "CRCL", "equity"),
    "XsMAqkcKsUewDrzVkait4e5u4y8REgtyS7jWgCpLV2C": ("JPMx", "JPM", "equity"),
    "XsoCS1TfEyfFhfvj8EtZ528L3CaKBDBRqRapnBbDF2W": ("SPYx", "SPY", "etf"),
    "Xs8S1uUs1zvS2p7iwtsG3b6fkhpvmwz4GYU3gWAmWHZ": ("QQQx", "QQQ", "etf"),
    "Xsv9hRk1z5ystj9MhnA7Lq4vjSsLwzL2nxrwmwtD3re": ("GLDx", "GLD", "etf"),
}


def xstock_from_meta(mint: str, symbol: str | None, name: str | None, dev: str | None) -> tuple[str, str, str] | None:
    """(token symbol, underlying, class) for a known mint, or for any issuer-deployed '<TICKER>x' token."""
    if mint in XSTOCKS:
        return XSTOCKS[mint]
    if dev != XSTOCK_ISSUER or not symbol or len(symbol) < 2 or not symbol.endswith("x"):
        return None
    base = symbol[:-1].upper()
    if not base.replace(".", "").isalnum():
        return None
    return symbol, base, "etf" if "ETF" in (name or "").upper() else "equity"


def xstock_underlying(symbol: str | None) -> str | None:
    """'NVDAx' -> 'NVDA' for symbols of known xStocks (exact token symbol, case-sensitive suffix)."""
    if not symbol:
        return None
    for sym, base, _ in XSTOCKS.values():
        if sym == symbol or sym.upper() == symbol.upper():
            return base
    return None


def xstock_symbol(symbol: str | None) -> str | None:
    """Canonical token symbol ('NVDAX' -> 'NVDAx') for known xStocks, else None."""
    if not symbol:
        return None
    up = symbol.upper()
    return next((sym for sym, _, _ in XSTOCKS.values() if sym.upper() == up), None)

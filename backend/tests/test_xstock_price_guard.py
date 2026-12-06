from app.providers.portfolio.base import PositionDraft
from app.services.portfolio import PortfolioServiceImpl, canonical_symbol, xstock_base


def test_xstock_base_only_for_jupiter_priced_equities():
    assert xstock_base("NVDAx", "jup:Xsc9", "equity") == "NVDA"
    assert xstock_base("CLSKX", "jup:abc", "equity") == "CLSK"
    assert xstock_base("NVDAx", "yahoo:NVDA", "equity") is None
    assert xstock_base("JUPX", "jup:abc", "crypto") is None


def test_canonical_symbol_keeps_lowercase_suffix():
    assert canonical_symbol(PositionDraft(symbol="NVDAX", quantity=1, asset_class="equity", price_key="jup:x")) == "NVDAx"
    assert canonical_symbol(PositionDraft(symbol="CLSKX", quantity=1, asset_class="equity", price_key="jup:x")) == "CLSKx"
    assert canonical_symbol(PositionDraft(symbol="aapl", quantity=1, asset_class="equity", price_key="yahoo:AAPL")) == "AAPL"


def test_thin_pool_quote_falls_back_to_share_price():
    refs = {"SPCE": 3.1, "NVDA": 180.0}
    sane = PortfolioServiceImpl._sane_price
    assert sane("SPCEx", "jup:m", "equity", 2583.4, refs) == 3.1
    assert sane("NVDAx", "jup:m", "equity", 181.2, refs) == 181.2
    assert sane("NVDAx", "jup:m", "equity", 181.2, {}) == 181.2
    assert sane("SOL", "jup:m", "crypto", 60.0, refs) == 60.0

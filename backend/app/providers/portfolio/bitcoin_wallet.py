"""Bitcoin addresses and extended public keys via the free, keyless mempool.space Esplora API.

Addresses: `GET /api/address/{addr}` -> confirmed + mempool (funded - spent) sats. Extended public keys (account-level
xpub / ypub / zpub, as exported by hardware wallets) are derived locally with BIP32 public derivation (coincurve
secp256k1) into P2PKH / P2SH-P2WPKH / P2WPKH addresses on the receive and change chains, scanned until 20 unused
addresses in a row (BIP44 gap limit). Nothing secret is ever needed: an xpub only reveals balances.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging
import re
from dataclasses import dataclass

import base58
import httpx

from app.providers.portfolio.base import PositionDraft, SourceAccount, SourceError
from app.providers.portfolio.connectors import (
    BaseConnector,
    ConnectorContext,
    ConnectorSpec,
    FieldSpec,
    SyncResult,
    gather_limited,
    request_with_retry,
    short,
    split_addresses,
)
from app.providers.prices.catalog import known

log = logging.getLogger(__name__)

API = "https://mempool.space/api"
FALLBACK_APIS = ("https://blockstream.info/api",)  # same Esplora API, also free and keyless
PRIMARY_TIMEOUT_S = 8.0  # busy addresses can take mempool.space 10-20 s: hand those to the fallback quickly
REQUEST_TIMEOUT_S = 30.0
GAP_LIMIT = 20
MAX_DERIVED = 400  # per chain: hard stop for pathological xpubs
CONCURRENCY = 6  # per xpub chain window; Esplora answers slowly for busy addresses
XPUB_BUDGET_S = 90.0  # wall-clock cap per xpub scan so a connect request never hangs for minutes
SATS = 100_000_000

_BASE58 = re.compile(r"^[13][1-9A-HJ-NP-Za-km-z]{25,34}$")
_BECH32_CHARS = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"
_BECH32 = re.compile(r"^bc1[qpzry9x8gf2tvdw0s3jn54khce6mua7l]{8,87}$")
# version bytes -> script type (mainnet only)
XKEY_VERSIONS = {
    bytes.fromhex("0488b21e"): "p2pkh",  # xpub
    bytes.fromhex("049d7cb2"): "p2sh-p2wpkh",  # ypub
    bytes.fromhex("04b24746"): "p2wpkh",  # zpub
}

SPEC = ConnectorSpec(
    key="bitcoin",
    kind="wallet",
    label="Bitcoin",
    logo="https://coin-images.coingecko.com/coins/images/1/large/bitcoin.png",
    docs_url="https://mempool.space/docs/api/rest",
    address_field="addresses",
    fields=(
        FieldSpec(
            "addresses",
            "Addresses or xpub",
            type="textarea",
            help="Bitcoin addresses (1…, 3…, bc1…) and/or account extended public keys (xpub/ypub/zpub), "
            "comma or newline separated. Public data only.",
            placeholder="bc1q… or zpub…",
        ),
    ),
    instructions=(
        "Paste one or more public Bitcoin addresses, or the account extended public key from your wallet "
        "(Ledger Live: Account > Edit account > Advanced; Trezor Suite: Account > Details > Show public key; "
        "Sparrow/Electrum: Wallet > Information). An xpub/ypub/zpub covers every address of the account (watch-only); "
        "it cannot spend. Balances come from mempool.space (free, no key). "
        "Never paste a seed phrase or private key (xprv)."
    ),
)


# ---------------------------------------------------------------------------------------------- encoding helpers
def _bech32_polymod(values: list[int]) -> int:
    gen = (0x3B6A57B2, 0x26508E6D, 0x1EA119FA, 0x3D4233DD, 0x2A1462B3)
    chk = 1
    for v in values:
        b = chk >> 25
        chk = ((chk & 0x1FFFFFF) << 5) ^ v
        for i in range(5):
            chk ^= gen[i] if (b >> i) & 1 else 0
    return chk


def _hrp_expand(hrp: str) -> list[int]:
    return [ord(x) >> 5 for x in hrp] + [0] + [ord(x) & 31 for x in hrp]


def _convertbits(data: bytes, frombits: int, tobits: int) -> list[int]:
    acc = bits = 0
    out: list[int] = []
    maxv = (1 << tobits) - 1
    for value in data:
        acc = (acc << frombits) | value
        bits += frombits
        while bits >= tobits:
            bits -= tobits
            out.append((acc >> bits) & maxv)
    if bits:
        out.append((acc << (tobits - bits)) & maxv)
    return out


def segwit_address(program: bytes, version: int = 0, hrp: str = "bc") -> str:
    data = [version] + _convertbits(program, 8, 5)
    const = 1 if version == 0 else 0x2BC830A3
    poly = _bech32_polymod(_hrp_expand(hrp) + data + [0] * 6) ^ const
    checksum = [(poly >> 5 * (5 - i)) & 31 for i in range(6)]
    return hrp + "1" + "".join(_BECH32_CHARS[d] for d in data + checksum)


def _bech32_valid(addr: str) -> bool:
    a = addr.lower()
    if not _BECH32.match(a):
        return False
    hrp, _, rest = a.rpartition("1")
    data = [_BECH32_CHARS.index(c) for c in rest]
    poly = _bech32_polymod(_hrp_expand(hrp) + data)
    if not data:
        return False
    return (data[0] == 0 and poly == 1) or (data[0] >= 1 and poly == 0x2BC830A3)


def _ripemd160(data: bytes) -> bytes:
    try:
        return hashlib.new("ripemd160", data).digest()
    except (ValueError, TypeError):  # OpenSSL 3 builds without the legacy provider
        return _ripemd160_py(data)


def hash160(data: bytes) -> bytes:
    return _ripemd160(hashlib.sha256(data).digest())


def is_bitcoin_address(addr: str) -> bool:
    if addr.lower().startswith("bc1"):
        return _bech32_valid(addr)
    if not _BASE58.match(addr):
        return False
    try:
        raw = base58.b58decode_check(addr)
    except ValueError:
        return False
    return len(raw) == 21 and raw[0] in (0x00, 0x05)


# ---------------------------------------------------------------------------------------------- BIP32 (public)
@dataclass(frozen=True)
class XPub:
    kind: str  # p2pkh | p2sh-p2wpkh | p2wpkh
    chain_code: bytes
    key: bytes  # 33-byte compressed public key
    depth: int


def parse_xpub(text: str) -> XPub:
    try:
        raw = base58.b58decode_check(text)
    except ValueError as exc:
        raise SourceError("That extended public key has a bad checksum") from exc
    if len(raw) != 78:
        raise SourceError("That extended public key has the wrong length")
    kind = XKEY_VERSIONS.get(raw[:4])
    if kind is None:
        raise SourceError("Only mainnet xpub / ypub / zpub keys are supported (never paste an xprv)")
    key = raw[45:78]
    if key[0] not in (2, 3):
        raise SourceError("That extended key is not a public key")
    return XPub(kind=kind, chain_code=raw[13:45], key=key, depth=raw[4])


def _ckd_pub(key: bytes, chain_code: bytes, index: int) -> tuple[bytes, bytes]:
    from coincurve import PublicKey

    digest = hmac.new(chain_code, key + index.to_bytes(4, "big"), hashlib.sha512).digest()
    child = PublicKey(key).add(digest[:32])
    return child.format(compressed=True), digest[32:]


def address_for(kind: str, pubkey: bytes) -> str:
    h = hash160(pubkey)
    if kind == "p2wpkh":
        return segwit_address(h, 0)
    if kind == "p2sh-p2wpkh":
        return base58.b58encode_check(b"\x05" + hash160(b"\x00\x14" + h)).decode()
    return base58.b58encode_check(b"\x00" + h).decode()


class XPubDeriver:
    """Derives addresses of m/<account>/<chain>/<i> from an account-level extended public key."""

    def __init__(self, xpub: XPub) -> None:
        self.xpub = xpub
        self._chains: dict[int, tuple[bytes, bytes]] = {}

    def address(self, chain: int, index: int) -> str:
        if chain not in self._chains:
            self._chains[chain] = _ckd_pub(self.xpub.key, self.xpub.chain_code, chain)
        key, cc = self._chains[chain]
        child, _ = _ckd_pub(key, cc, index)
        return address_for(self.xpub.kind, child)


def _xpub_supported() -> bool:
    try:
        import coincurve  # noqa: F401
    except ImportError:
        return False
    return True


def classify(entry: str) -> str:
    """'address' | 'xpub'; raises SourceError for anything else."""
    if entry[:4] in ("xpub", "ypub", "zpub"):
        if not _xpub_supported():
            raise SourceError("Extended public keys need the coincurve package; paste addresses instead")
        parse_xpub(entry)
        return "xpub"
    if entry[:4] in ("xprv", "yprv", "zprv", "tprv"):
        raise SourceError("That is a PRIVATE key. Never share it; paste the xpub / zpub instead")
    if is_bitcoin_address(entry):
        return "address"
    raise SourceError(f"Not a valid Bitcoin address or xpub: {entry[:24]}…")


def validate_btc_entries(raw: str | None) -> list[str]:
    entries = split_addresses(raw)
    if not entries:
        raise SourceError("Enter at least one Bitcoin address or xpub")
    for e in entries:
        classify(e)
    return entries


# ---------------------------------------------------------------------------------------------- connector
class BitcoinWalletSource(BaseConnector):
    provider = "bitcoin"
    spec = SPEC

    def __init__(self, ctx: ConnectorContext, api: str = API, fallbacks: tuple[str, ...] = FALLBACK_APIS) -> None:
        self._http: httpx.AsyncClient = ctx.http
        self._apis = tuple(a.rstrip("/") for a in (api, *fallbacks))

    def validate(self, values: dict[str, str]) -> dict[str, str]:
        values["addresses"] = ",".join(validate_btc_entries(values.get("addresses")))
        return values

    def default_label(self, values: dict[str, str]) -> str:
        entries = (values.get("address") or "").split(",")
        extra = f" +{len(entries) - 1}" if len(entries) > 1 else ""
        return f"Bitcoin {short(entries[0])}{extra}" if entries and entries[0] else "Bitcoin"

    async def _stats(self, addr: str) -> tuple[int, int]:
        """-> (balance sats, tx count) for one address."""
        r: httpx.Response | None = None
        error = "no API"
        for n, api in enumerate(self._apis):
            last = n == len(self._apis) - 1
            try:
                r = await request_with_retry(
                    self._http,
                    "GET",
                    f"{api}/address/{addr}",
                    attempts=2 if last else 1,
                    timeout=REQUEST_TIMEOUT_S if last else PRIMARY_TIMEOUT_S,
                )
            except httpx.HTTPError as exc:
                error, r = type(exc).__name__, None
                continue
            if r.status_code == 400:
                raise SourceError(f"The Bitcoin explorer rejected address {short(addr)}")
            if r.status_code < 400:
                break
            error = f"HTTP {r.status_code}"
        if r is None or r.status_code >= 400:
            raise SourceError(f"mempool.space and blockstream.info unreachable ({error}); try again shortly")
        body = r.json()
        bal = txs = 0
        for k in ("chain_stats", "mempool_stats"):
            s = body.get(k) or {}
            bal += int(s.get("funded_txo_sum") or 0) - int(s.get("spent_txo_sum") or 0)
            txs += int(s.get("tx_count") or 0)
        return bal, txs

    async def _scan_xpub(self, text: str) -> tuple[int, int]:
        """-> (balance sats, used addresses) over receive (0) and change (1) chains with the gap limit."""
        deriver = XPubDeriver(parse_xpub(text))
        total = used = 0
        for chain in (0, 1):
            start, gap = 0, 0
            while gap < GAP_LIMIT and start < MAX_DERIVED:
                addrs = [deriver.address(chain, i) for i in range(start, start + GAP_LIMIT)]
                results = await gather_limited(CONCURRENCY, [self._stats(a) for a in addrs])
                for res in results:
                    if isinstance(res, BaseException):
                        raise res
                    bal, txs = res
                    total += bal
                    if txs:
                        used += 1
                        gap = 0
                    else:
                        gap += 1
                start += GAP_LIMIT
        return total, used

    async def _scan_xpub_bounded(self, text: str) -> tuple[int, int]:
        try:
            return await asyncio.wait_for(self._scan_xpub(text), XPUB_BUDGET_S)
        except TimeoutError:
            raise SourceError(
                "Scanning this extended public key took too long (very busy wallet); paste its addresses instead"
            ) from None

    async def fetch(self, account: SourceAccount) -> list[PositionDraft]:
        entries = validate_btc_entries(account.address)
        jobs = [self._scan_xpub_bounded(e) if classify(e) == "xpub" else self._stats(e) for e in entries]
        results = await gather_limited(2, jobs)
        sats = 0
        for res in results:
            if isinstance(res, BaseException):
                if isinstance(res, SourceError):
                    raise res
                raise SourceError(f"Bitcoin sync failed ({type(res).__name__})")
            sats += res[0]
        if sats <= 0:
            return SyncResult([], note=None)
        info = known("BTC")
        return SyncResult(
            [
                PositionDraft(
                    symbol="BTC",
                    quantity=sats / SATS,
                    name=info.name if info else "Bitcoin",
                    asset_class="crypto",
                    logo_url=info.logo_url if info else None,
                    price_key=info.price_key if info else "cg:bitcoin",
                )
            ]
        )


# ---------------------------------------------------------------------------------------------- pure-python RIPEMD-160
def _ripemd160_py(message: bytes) -> bytes:  # reference implementation, used only without OpenSSL legacy
    def rol(x: int, n: int) -> int:
        return ((x << n) | (x >> (32 - n))) & 0xFFFFFFFF

    # fmt: off
    r1 = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 7, 4, 13, 1, 10, 6, 15, 3, 12, 0, 9, 5, 2, 14, 11, 8,
          3, 10, 14, 4, 9, 15, 8, 1, 2, 7, 0, 6, 13, 11, 5, 12, 1, 9, 11, 10, 0, 8, 12, 4, 13, 3, 7, 15, 14, 5, 6, 2,
          4, 0, 5, 9, 7, 12, 2, 10, 14, 1, 3, 8, 11, 6, 15, 13]
    r2 = [5, 14, 7, 0, 9, 2, 11, 4, 13, 6, 15, 8, 1, 10, 3, 12, 6, 11, 3, 7, 0, 13, 5, 10, 14, 15, 8, 12, 4, 9, 1, 2,
          15, 5, 1, 3, 7, 14, 6, 9, 11, 8, 12, 2, 10, 0, 4, 13, 8, 6, 4, 1, 3, 11, 15, 0, 5, 12, 2, 13, 9, 7, 10, 14,
          12, 15, 10, 4, 1, 5, 8, 7, 6, 2, 13, 14, 0, 3, 9, 11]
    s1 = [11, 14, 15, 12, 5, 8, 7, 9, 11, 13, 14, 15, 6, 7, 9, 8, 7, 6, 8, 13, 11, 9, 7, 15, 7, 12, 15, 9, 11, 7, 13,
          12, 11, 13, 6, 7, 14, 9, 13, 15, 14, 8, 13, 6, 5, 12, 7, 5, 11, 12, 14, 15, 14, 15, 9, 8, 9, 14, 5, 6, 8, 6,
          5, 12, 9, 15, 5, 11, 6, 8, 13, 12, 5, 12, 13, 14, 11, 8, 5, 6]
    s2 = [8, 9, 9, 11, 13, 15, 15, 5, 7, 7, 8, 11, 14, 14, 12, 6, 9, 13, 15, 7, 12, 8, 9, 11, 7, 7, 12, 7, 6, 15, 13,
          11, 9, 7, 15, 11, 8, 6, 6, 14, 12, 13, 5, 14, 13, 13, 7, 5, 15, 5, 8, 11, 14, 14, 6, 14, 6, 9, 12, 9, 12, 5,
          15, 8, 8, 5, 12, 9, 12, 5, 14, 6, 8, 13, 6, 5, 15, 13, 11, 11]
    k1 = [0x00000000, 0x5A827999, 0x6ED9EBA1, 0x8F1BBCDC, 0xA953FD4E]
    k2 = [0x50A28BE6, 0x5C4DD124, 0x6D703EF3, 0x7A6D76E9, 0x00000000]
    # fmt: on

    def f(j: int, x: int, y: int, z: int) -> int:
        if j < 16:
            return x ^ y ^ z
        if j < 32:
            return (x & y) | (~x & z)
        if j < 48:
            return (x | ~y) ^ z
        if j < 64:
            return (x & z) | (y & ~z)
        return x ^ (y | ~z)

    msg = bytearray(message)
    ml = (8 * len(message)) & 0xFFFFFFFFFFFFFFFF
    msg.append(0x80)
    while len(msg) % 64 != 56:
        msg.append(0)
    msg += ml.to_bytes(8, "little")
    h = [0x67452301, 0xEFCDAB89, 0x98BADCFE, 0x10325476, 0xC3D2E1F0]
    for off in range(0, len(msg), 64):
        x = [int.from_bytes(msg[off + 4 * i : off + 4 * i + 4], "little") for i in range(16)]
        al, bl, cl, dl, el = h
        ar, br, cr, dr, er = h
        for j in range(80):
            t = rol((al + (f(j, bl, cl, dl) & 0xFFFFFFFF) + x[r1[j]] + k1[j // 16]) & 0xFFFFFFFF, s1[j]) + el
            al, el, dl, cl, bl = el, dl, rol(cl, 10), bl, t & 0xFFFFFFFF
            t = rol((ar + (f(79 - j, br, cr, dr) & 0xFFFFFFFF) + x[r2[j]] + k2[j // 16]) & 0xFFFFFFFF, s2[j]) + er
            ar, er, dr, cr, br = er, dr, rol(cr, 10), br, t & 0xFFFFFFFF
        t = (h[1] + cl + dr) & 0xFFFFFFFF
        h[1] = (h[2] + dl + er) & 0xFFFFFFFF
        h[2] = (h[3] + el + ar) & 0xFFFFFFFF
        h[3] = (h[4] + al + br) & 0xFFFFFFFF
        h[4] = (h[0] + bl + cr) & 0xFFFFFFFF
        h[0] = t
    return b"".join(v.to_bytes(4, "little") for v in h)

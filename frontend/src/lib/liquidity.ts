// GET /api/liquidity: can the user get out of what they hold on Solana, and at what cost? Pool liquidity and volume
// from CoinGecko's on-chain API, the cost of selling each whole position from a live Jupiter quote (else a CoinGecko
// pool estimate), days to exit at 10% of daily volume, and each xStock's premium to its share.

export type LiquidityLevel = 'deep' | 'ok' | 'thin' | 'illiquid' | 'unknown'

export interface LiquidityPool {
  name: string
  dex: string
  liquidity_usd: number
  volume_24h_usd: number
  url: string
}

export interface LiquidityRow {
  holding_id: string
  symbol: string
  name: string
  mint: string
  value_usd: number
  price_usd?: number | null
  liquidity_usd?: number | null
  volume_24h_usd?: number | null
  exit_cost_pct?: number | null
  exit_cost_usd?: number | null
  days_to_exit?: number | null
  /** largest sale whose estimated impact stays under 1% */
  max_clean_sale_usd?: number | null
  exit_cost_source?: 'jupiter' | 'coingecko' | null
  level: LiquidityLevel
  reference_symbol?: string | null
  reference_price_usd?: number | null
  premium_pct?: number | null
  pools: LiquidityPool[]
  note: string
  coingecko_url?: string | null
}

export interface LiquidityResponse {
  available: boolean
  rows: LiquidityRow[]
  solana_value_usd: number
  exit_cost_usd: number
  thin_count: number
  headline: string
  method: string
  source: string
  source_url: string
  updated_at: string
}

/** The demo portfolio's Solana positions, read live on 11 Dec 2026 (CoinGecko pools + Jupiter quotes). */
export const OFFLINE_LIQUIDITY: LiquidityResponse = {
  "available": true,
  "rows": [
    {
      "holding_id": "h-sol",
      "symbol": "SOL",
      "name": "Solana",
      "mint": "So11111111111111111111111111111111111111112",
      "value_usd": 28565.0,
      "price_usd": 57.3798,
      "liquidity_usd": 14179009.17,
      "volume_24h_usd": 91122418.72,
      "exit_cost_pct": 7.9e-05,
      "exit_cost_usd": 2.27,
      "days_to_exit": 0.0,
      "max_clean_sale_usd": 71611.16,
      "exit_cost_source": "jupiter",
      "level": "deep",
      "reference_symbol": null,
      "reference_price_usd": null,
      "premium_pct": null,
      "pools": [
        {
          "name": "SOL / USDC",
          "dex": "orca",
          "liquidity_usd": 14083417.75,
          "volume_24h_usd": 55357110.77,
          "url": "https://www.geckoterminal.com/solana/pools/Czfq3xZZDmsdGdUyrNLtRhGc47cXcZtLG4crryfu44zE"
        },
        {
          "name": "SOL / USDC",
          "dex": "humidifi",
          "liquidity_usd": 95591.42,
          "volume_24h_usd": 35765307.95,
          "url": "https://www.geckoterminal.com/solana/pools/8sKQHfjNhvmAw94PhfvfMcytmqW6jmxvwieYyzXCCPu"
        }
      ],
      "note": "Selling all $29k now costs under 0.1% (Jupiter quote). $14.2M of pool liquidity, $91.1M traded in 24h.",
      "coingecko_url": "https://www.coingecko.com/en/coins/wrapped-solana"
    },
    {
      "holding_id": "h-nvdax",
      "symbol": "NVDAx",
      "name": "NVIDIA xStock",
      "mint": "Xsc9qvGR1efVDFGLrVsmkzv3qi45LTBjeUKSPmx9qEh",
      "value_usd": 1895.7,
      "price_usd": 126.3803,
      "liquidity_usd": 3353497.3,
      "volume_24h_usd": 7787376.43,
      "exit_cost_pct": 9e-05,
      "exit_cost_usd": 0.17,
      "days_to_exit": 0.0,
      "max_clean_sale_usd": 16936.86,
      "exit_cost_source": "jupiter",
      "level": "deep",
      "reference_symbol": "NVDA",
      "reference_price_usd": 125.57,
      "premium_pct": 0.006453,
      "pools": [
        {
          "name": "NVDAx / USDC",
          "dex": "raydium-clmm",
          "liquidity_usd": 2329855.85,
          "volume_24h_usd": 3131948.45,
          "url": "https://www.geckoterminal.com/solana/pools/49iMatQtoyabsYAQc8GafVq6aeBFVDxSRH44oiatyyw6"
        },
        {
          "name": "NVDAx / SOL",
          "dex": "raydium-clmm",
          "liquidity_usd": 329099.23,
          "volume_24h_usd": 646351.02,
          "url": "https://www.geckoterminal.com/solana/pools/38rXq2BuwdNcfnwydw6S2srpNK9N4gVzf39f69suPMsF"
        },
        {
          "name": "NVDAx / USDC",
          "dex": "byreal",
          "liquidity_usd": 193035.36,
          "volume_24h_usd": 163173.72,
          "url": "https://www.geckoterminal.com/solana/pools/GjLusGo2z3mnXPmebhhNt9ocMDJgfdxrDFctVF8Ev3Kg"
        }
      ],
      "note": "Selling all $1,896 now costs under 0.1% (Jupiter quote). $3.4M of pool liquidity, $7.8M traded in 24h. Trades 0.6% above NVDA's last price.",
      "coingecko_url": "https://www.coingecko.com/en/coins/nvidia-xstock"
    },
    {
      "holding_id": "h-jup",
      "symbol": "JUP",
      "name": "Jupiter",
      "mint": "JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN",
      "value_usd": 380.17,
      "price_usd": 0.1905,
      "liquidity_usd": 2217036.75,
      "volume_24h_usd": 2252349.61,
      "exit_cost_pct": 0.000289,
      "exit_cost_usd": 0.11,
      "days_to_exit": 0.0,
      "max_clean_sale_usd": 11197.16,
      "exit_cost_source": "jupiter",
      "level": "deep",
      "reference_symbol": null,
      "reference_price_usd": null,
      "premium_pct": null,
      "pools": [
        {
          "name": "JUP / SOL",
          "dex": "meteora",
          "liquidity_usd": 1321137.38,
          "volume_24h_usd": 671970.27,
          "url": "https://www.geckoterminal.com/solana/pools/C8Gr6AUuq9hEdSYJzoEpNcdjpojPZwqG5MtQbeouNNwg"
        },
        {
          "name": "JUP / SOL",
          "dex": "orca",
          "liquidity_usd": 405711.08,
          "volume_24h_usd": 1068058.31,
          "url": "https://www.geckoterminal.com/solana/pools/C1MgLojNLWBKADvu9BHdtgzz1oZX4dZ5zGdGcgvvW8Wz"
        },
        {
          "name": "JUP / USDC",
          "dex": "meteora",
          "liquidity_usd": 172988.16,
          "volume_24h_usd": 88695.32,
          "url": "https://www.geckoterminal.com/solana/pools/HfgjZDmexhFVD28Vkb1NbQwWeXP3uDcVTLPjSGHmRHhL"
        }
      ],
      "note": "Selling all $380 now costs under 0.1% (Jupiter quote). $2.2M of pool liquidity, $2.3M traded in 24h.",
      "coingecko_url": "https://www.coingecko.com/en/coins/jupiter-exchange-solana"
    }
  ],
  "solana_value_usd": 30840.87,
  "exit_cost_usd": 2.55,
  "thin_count": 0,
  "headline": "You can exit all $31k on Solana for about $2.55 in price impact (0.01%).",
  "method": "Cost of selling each whole position into USDC now: Jupiter's live quote, else a constant-product estimate on the reserves of the CoinGecko pools pairing it with USDC/USDT/SOL. Orderly exit at 10% of those pools' 24h volume. xStocks vs their share's last price. Pool data by CoinGecko API.",
  "source": "Data by CoinGecko API",
  "source_url": "https://www.coingecko.com/en/api",
  "updated_at": "2026-12-11T15:00:00Z"
}

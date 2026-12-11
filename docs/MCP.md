# Sidereon MCP server

Sidereon exposes its analyst over the Model Context Protocol (streamable HTTP), so you can ask Claude Desktop,
Claude Code, Cursor or any MCP client about your portfolio's event risks, and get wallet-signable protection links back.

- URL: `http://localhost:8000/mcp` (mounted by the FastAPI app; start it with
  `cd backend && uv run uvicorn app.main:app --port 8000`)
- Transport: streamable HTTP, stateless, JSON responses. No auth (hackathon demo; do not expose it publicly).
- Implementation: `backend/app/mcp_server.py` (low-level `mcp` 2.x `Server`). The first 10 tools are the in-app chat's
  registry (`backend/app/ai/tools.py`); the rest are MCP-only. Tests: `backend/tests/test_mcp_server.py`.
- Nothing trades through MCP: protection comes back as a link the user signs in their own wallet.

## Tools

| Tool | What it returns |
|---|---|
| `get_portfolio` | Total value, 24h change, accounts, largest holdings with weights |
| `get_event_risks` | Events that move the portfolio most: odds, venue, volume, USD impact if YES / NO, most-exposed holdings |
| `get_holding_events` | The events that affect one holding (`symbol`) |
| `search_markets` | Live Polymarket / Kalshi markets matching a query |
| `get_market` | One market with resolution rules and an odds-history summary |
| `simulate_portfolio` | Monte Carlo VaR / CVaR; `prob_overrides` (market id or search phrase -> probability) for what-ifs, compared with the baseline |
| `get_for_you` | What matters for this portfolio: profile (size, mix, risk style), upside events, a read on prediction-market positions, idle SOL for staking |
| `get_allocation_suggestions` | CVaR-optimiser trims / adds / hedges with the tail-risk reduction |
| `quote_hedge` | Hedge sizing and cost for one event (prediction-market shares or a Phoenix perp); quote only |
| `analyze_belief` | A stated belief vs the market odds: gap, holdings affected, EV, capped Kelly stake |
| `get_plan` | Up to 3 ranked steps (protect / trim) with bad-case improvement, cost and payback |
| `whats_changed` | Today's vs yesterday's 90-day forecast, split into odds / price / volatility drivers, with a tier (act / watch / quiet) |
| `get_brief` | A short written brief: headline and bullets |
| `get_protection_link` | Blink, Action URL and Solana Pay payload to buy protection on one event via Jupiter Prediction (side auto-picked); reports `tradable_on_solana` |
| `list_autopilot_rules` | Autopilot rules with their live reading |
| `create_autopilot_rule` | Write: alert on odds above / below a level, an odds move, a bad-case loss, or a schedule; optional prepared protection |
| `delete_autopilot_rule` | Write (destructive): remove a rule by id |
| `get_notifications` | Autopilot notifications, newest first (`unread_only` supported) |
| `get_exit_liquidity` | Exit liquidity of every Solana-held position from CoinGecko on-chain pools: liquidity and volume of its exit pools, cost of selling it all now (Jupiter quote, else a pool estimate), days to exit at 10% of daily volume, the largest sale under 1% impact, xStock premium to its share. Data by CoinGecko API |
| `verify_receipt` | Check an on-chain Sidereon receipt by signature: memo vs recorded snapshot, signer, block time, explorer link (tries devnet, then mainnet) |

Tool annotations follow the spec: everything is `readOnlyHint` except the two Autopilot write tools
(`delete_autopilot_rule` is `destructiveHint`), so clients can auto-approve reads and ask before writes.

Every tool takes an optional `session_id` (the `X-Sidereon-Session` value from the web app, shown in
`localStorage["sidereon.session"]`). Without it, calls use a shared `demo` session that loads the demo
portfolio automatically, so a fresh client works immediately. A session with no holdings gets a `hint` saying so.
The demo session is shared by every client, so Autopilot rules created there are visible to all of them.

Blink / Solana Pay links use `PUBLIC_BASE_URL` (falls back to `http://localhost:8000`, which wallets cannot open).

## Prompts

Ready-made workflows, shown as slash commands in Claude Code (`/mcp__sidereon__risk_checkup`) and in the
prompt picker of Claude Desktop / other clients:

| Prompt | Arguments | Does |
|---|---|---|
| `risk_checkup` | none | What changed, top 3 event risks in dollars, the plan, one next step |
| `what_if` | `event`, `probability` | Re-runs the simulation with your odds and compares with the baseline |
| `test_my_view` | `belief` | Your view vs market odds, holdings affected, EV and capped stake |
| `protect_me` | none | Biggest risk -> hedge quote -> signable protection link |

## Claude Code

```bash
claude mcp add --transport http sidereon http://localhost:8000/mcp
```

Then ask, for example: "Use sidereon: what's the biggest risk to my portfolio this month?"

## Claude Desktop

Claude Desktop connects to local stdio servers; bridge to the HTTP endpoint with `mcp-remote`
(`claude_desktop_config.json`, Settings -> Developer -> Edit Config):

```json
{
  "mcpServers": {
    "sidereon": {
      "command": "npx",
      "args": ["-y", "mcp-remote", "http://localhost:8000/mcp"]
    }
  }
}
```

If the server is reachable over HTTPS, you can instead add it as a custom connector
(Settings -> Connectors -> Add custom connector) with the URL `https://<host>/mcp`.

## Cursor

`~/.cursor/mcp.json` (global) or `.cursor/mcp.json` (project):

```json
{
  "mcpServers": {
    "sidereon": {
      "url": "http://localhost:8000/mcp"
    }
  }
}
```

## Quick checks

```bash
# list tools with raw JSON-RPC (stateless server: no initialize needed for this smoke test)
curl -s http://localhost:8000/mcp \
  -H 'Content-Type: application/json' -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'

# MCP Inspector
npx @modelcontextprotocol/inspector   # transport: Streamable HTTP, URL: http://localhost:8000/mcp
```

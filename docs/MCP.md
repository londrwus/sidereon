# Sidereon MCP server

Sidereon exposes the same tools as its in-app chat analyst over the Model Context Protocol (streamable HTTP),
so you can ask Claude Desktop, Claude Code, Cursor or any MCP client about your portfolio's event risks.

- URL: `http://localhost:8000/mcp` (mounted by the FastAPI app; start it with
  `cd backend && uv run uvicorn app.main:app --port 8000`)
- Transport: streamable HTTP, stateless, JSON responses. No auth (hackathon demo; do not expose it publicly).
- Implementation: `backend/app/mcp_server.py` (low-level `mcp` 2.x `Server`), tools from `backend/app/ai/tools.py`.

## Tools

| Tool | What it returns |
|---|---|
| `get_portfolio` | Total value, 24h change, accounts, largest holdings with weights |
| `get_event_risks` | Events that move the portfolio most: odds, venue, volume, USD impact if YES / NO, most-exposed holdings |
| `get_holding_events` | The events that affect one holding (`symbol`) |
| `search_markets` | Live Polymarket / Kalshi markets matching a query |
| `get_market` | One market with resolution rules and an odds-history summary |
| `simulate_portfolio` | Monte Carlo VaR / CVaR; `prob_overrides` (market id or search phrase -> probability) for what-ifs, compared with the baseline |
| `get_allocation_suggestions` | CVaR-optimiser trims / adds / hedges with the tail-risk reduction |
| `quote_hedge` | Hedge sizing and cost for one event (prediction-market shares or a Phoenix perp); quote only |
| `analyze_belief` | A stated belief vs the market odds: gap, holdings affected, EV, capped Kelly stake |

Every tool takes an optional `session_id` (the `X-Sidereon-Session` value from the web app, shown in
`localStorage["sidereon.session"]`). Without it, calls use a shared `demo` session that loads the demo
portfolio automatically, so a fresh client works immediately.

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

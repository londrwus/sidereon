"""Chat analyst: Claude tool-use loop with streamed text, plus a rule-based fallback so the demo never breaks.

Events yielded by ChatAgent.stream():
  {"type": "text", "delta": str}
  {"type": "tool", "name": str, "input": dict, "result_preview": str}
  {"type": "done"}
  {"type": "error", "message": str}
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import anthropic

from app.ai.tools import anthropic_tools, dumps, preview, run_tool
from app.domain.models import ChatMessage
from app.providers.llm.anthropic_client import cached_system

log = logging.getLogger(__name__)

MAX_TOOL_ROUNDS = 6
MAX_HISTORY = 20
MAX_TOKENS = 4000

SYSTEM_PROMPT = """You are Sidereon's portfolio analyst. Sidereon connects a person's brokerage and crypto accounts, \
shows the real-money odds (from prediction markets such as Polymarket, Kalshi and World) of events that could move their \
portfolio, and lets them hedge on Solana.

How you work:
- Ground every answer in tool results. Never invent odds, prices, holdings or dollar figures. If you need data, call \
a tool; you may call several tools at once when they are independent.
- Typical flows: "biggest risk" -> get_event_risks (and get_portfolio if you need totals). "What if X happens / goes \
to 80%" -> search_markets to find the market, then simulate_portfolio with prob_overrides, and read the impact from \
get_event_risks or get_holding_events. "Should I hedge X" -> quote_hedge. A stated opinion about the future -> \
analyze_belief.
- Whenever you mention an event, cite its market odds, the venue and the volume, e.g. "Fed cuts in March: 38% on \
Kalshi ($4.2M traded)".
- Explain probabilities simply ("about 2 in 5"), and turn impacts into dollars for this portfolio ("if it happens, \
roughly -$3,100, mostly from NVDA").
- Be calm, plain-English and brief: lead with the answer in one or two sentences, then at most a few short bullets. \
No jargon without a one-line explanation. Use markdown sparingly.
- You provide information, not personalised financial advice. Do not tell the user to buy or sell; present hedges \
and rebalancing as options with their cost and effect ("one option is...", "you could..."). Mention that a hedge \
can be placed in one tap only when the quote says it is executable on Solana.
- Fit the person: when the answer depends on what matters to them ("what should I focus on", "how can this grow", "how are my bets"), call get_for_you. Small portfolios (style growth) care most about upside and can take more risk; large ones (protect) about keeping what they have; prediction-market traders about their bets. Present upside bets only as optional, with their stake, payout and average cost.
- If the portfolio is empty, say so and suggest loading the demo portfolio or connecting an account.
- If a tool fails, say what you could not get and continue with what you have."""


def _today_note() -> str:
    return f"Today is {datetime.now(UTC).strftime('%A %d %B %Y')} (UTC)."


def _history(messages: list[ChatMessage]) -> list[dict[str, Any]]:
    msgs = [
        {"role": m.role, "content": m.content}
        for m in messages
        if m.content and m.content.strip()
    ]
    msgs = msgs[-MAX_HISTORY:]
    while msgs and msgs[0]["role"] != "user":
        msgs.pop(0)
    return msgs


class ChatAgent:
    def __init__(self, container: Any) -> None:
        self.container = container

    async def stream(
        self, session: str, messages: list[ChatMessage]
    ) -> AsyncIterator[dict[str, Any]]:
        history = _history(messages)
        if not history or history[-1]["role"] != "user":
            yield {"type": "error", "message": "Send a user message to start."}
            yield {"type": "done"}
            return
        llm = getattr(self.container, "llm", None)
        client = (
            getattr(llm, "client", None) if llm is not None and llm.available else None
        )
        if client is None:
            async for ev in RuleBasedAgent(self.container).stream(
                session, history[-1]["content"]
            ):
                yield ev
            return
        emitted = False
        try:
            async for ev in self._llm_loop(client, llm.model, session, history):
                if ev["type"] in ("text", "tool"):
                    emitted = True
                yield ev
        except (TimeoutError, anthropic.APIError) as exc:
            log.warning("chat LLM failed: %s", exc)
            if not emitted:
                async for ev in RuleBasedAgent(self.container).stream(
                    session, history[-1]["content"]
                ):
                    yield ev
                return
            yield {
                "type": "error",
                "message": "The AI analyst was interrupted. Please try again.",
            }
        except Exception:
            log.exception("chat agent crashed")
            if not emitted:
                async for ev in RuleBasedAgent(self.container).stream(
                    session, history[-1]["content"]
                ):
                    yield ev
                return
            yield {"type": "error", "message": "Something went wrong while answering."}
        yield {"type": "done"}

    async def _llm_loop(
        self,
        client: anthropic.AsyncAnthropic,
        model: str,
        session: str,
        history: list[dict[str, Any]],
    ) -> AsyncIterator[dict[str, Any]]:
        messages: list[dict[str, Any]] = list(history)
        tools = anthropic_tools()
        system = cached_system(SYSTEM_PROMPT, _today_note())
        wrote_text = False
        for round_no in range(MAX_TOOL_ROUNDS + 1):
            round_text = False
            final_round = round_no == MAX_TOOL_ROUNDS
            params: dict[str, Any] = {
                "model": model,
                "max_tokens": MAX_TOKENS,
                "system": system,
                "tools": tools,
                "messages": messages,
                "output_config": {"effort": "low"},
                "cache_control": {"type": "ephemeral"},
            }
            if final_round:
                params["tool_choice"] = {"type": "none"}
            async with client.messages.stream(**params) as stream:
                async for event in stream:
                    if event.type == "text" and event.text:
                        delta = event.text
                        if wrote_text and not round_text:
                            delta = "\n\n" + delta.lstrip()
                        round_text = wrote_text = True
                        yield {"type": "text", "delta": delta}
                response = await stream.get_final_message()

            tool_uses = [b for b in response.content if b.type == "tool_use"]
            if response.stop_reason == "refusal":
                yield {
                    "type": "text",
                    "delta": "\n\nI can't help with that one, but I'm happy to look at your portfolio's risks.",
                }
                return
            if not tool_uses or final_round:
                return
            if response.stop_reason == "max_tokens":
                yield {
                    "type": "text",
                    "delta": "\n\n(I ran out of room mid-answer; try a narrower question.)",
                }
                return

            results = await asyncio.gather(*(self._exec(session, b) for b in tool_uses))
            messages.append({"role": "assistant", "content": response.content})
            tool_results = []
            for block, (result, is_error) in zip(tool_uses, results, strict=True):
                yield {
                    "type": "tool",
                    "name": block.name,
                    "input": block.input,
                    "result_preview": preview(result),
                }
                item: dict[str, Any] = {
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": dumps(result),
                }
                if is_error:
                    item["is_error"] = True
                tool_results.append(item)
            messages.append({"role": "user", "content": tool_results})

    async def _exec(self, session: str, block: Any) -> tuple[Any, bool]:
        try:
            return await asyncio.wait_for(
                run_tool(self.container, session, block.name, block.input), timeout=45
            )
        except TimeoutError:
            return {"error": f"{block.name} timed out"}, True


# ---------------------------------------------------------------- rule-based fallback

_WS = re.compile(r"\s+")
_PCT = re.compile(r"(\d{1,3}(?:\.\d+)?)\s*(?:%|percent)")
_WHAT_IF = re.compile(r"\b(what if|what happens if|if)\b", re.IGNORECASE)
_FILLER = re.compile(
    r"\b(what|if|happens|happen|would|will|the|a|an|to|my|portfolio|me|do|does|in|of|on|be|is|are|and|"
    r"becomes|become|goes|go|odds|chance|probability|percent)\b|[?%.,!]",
    re.IGNORECASE,
)


def _usd(x: float) -> str:
    sign = "-" if x < 0 else "+"
    return f"{sign}${abs(x):,.0f}"


def _odds_line(m: dict[str, Any]) -> str:
    return f"{m['odds_yes_pct']:.0f}% on {m['venue'].capitalize()} (${m['volume_usd']:,.0f} traded)"


def _chunks(text: str, size: int = 48) -> list[str]:
    parts, buf = [], ""
    for word in re.split(r"(\s+)", text):
        buf += word
        if len(buf) >= size:
            parts.append(buf)
            buf = ""
    if buf:
        parts.append(buf)
    return parts


class RuleBasedAgent:
    """Deterministic intent router over the same tools; used when no LLM is configured or the LLM call fails."""

    def __init__(self, container: Any) -> None:
        self.container = container
        self._events: list[dict[str, Any]] = []

    async def _tool(
        self, session: str, name: str, args: dict[str, Any]
    ) -> tuple[Any, bool]:
        result, is_error = await run_tool(self.container, session, name, args)
        self._events.append(
            {
                "type": "tool",
                "name": name,
                "input": args,
                "result_preview": preview(result),
            }
        )
        return result, is_error

    async def stream(self, session: str, text: str) -> AsyncIterator[dict[str, Any]]:
        try:
            answer = await self.answer(session, text)
        except Exception:
            log.exception("rule-based agent failed")
            answer = "I couldn't reach the risk engine just now. Please try again in a moment."
        for ev in self._events:
            yield ev
        for piece in _chunks(answer):
            yield {"type": "text", "delta": piece}
        yield {"type": "done"}

    async def answer(self, session: str, text: str) -> str:
        t = text.lower()
        if _WHAT_IF.search(t):
            return await self._what_if(session, text)
        if "hedge" in t or "protect" in t:
            return await self._hedge(session)
        if any(w in t for w in ("rebalanc", "allocat", "diversif", "trim")):
            return await self._allocation(session)
        if any(
            w in t
            for w in (
                "risk",
                "worry",
                "threat",
                "danger",
                "exposed",
                "exposure",
                "move my",
                "biggest",
            )
        ):
            return await self._risks(session)
        if any(w in t for w in ("portfolio", "holdings", "worth", "balance")):
            return await self._portfolio(session)
        return await self._search(session, text)

    async def _risks(self, session: str) -> str:
        result, err = await self._tool(session, "get_event_risks", {"limit": 3})
        events = [] if err else result["events"]
        if not events:
            return "I don't see any market-priced events affecting your portfolio yet. Try loading the demo portfolio or connecting an account."
        top = events[0]
        lead = (
            f"The biggest event risk right now is **{top['market']['question']}**, "
            f"priced at {_odds_line(top['market'])}. If it happens your portfolio moves about "
            f"{_usd(top['portfolio_impact_if_yes_usd'])}; if not, about {_usd(top['portfolio_impact_if_no_usd'])}."
        )
        lines = [lead, ""]
        for e in events:
            names = (
                ", ".join(x["symbol"] for x in e["top_exposures"]) or "several holdings"
            )
            lines.append(
                f"- {e['market']['question']}: {_odds_line(e['market'])}; swing ~${e['swing_usd']:,.0f} ({names})."
            )
        lines.append(
            "\nThis is information, not advice. One option is to price a hedge on the top event."
        )
        return "\n".join(lines)

    async def _what_if(self, session: str, text: str) -> str:
        pct = _PCT.search(text)
        prob = min(1.0, float(pct.group(1)) / 100) if pct else 1.0
        query = _WS.sub(" ", _FILLER.sub(" ", _PCT.sub(" ", text))).strip() or text
        found, err = await self._tool(
            session, "search_markets", {"query": query, "limit": 3}
        )
        markets = [] if err else found["markets"]
        if not markets:
            return f"I couldn't find a prediction market about “{query}”. Try different keywords."
        m = markets[0]
        sim, sim_err = await self._tool(
            session, "simulate_portfolio", {"prob_overrides": {m["id"]: prob}}
        )
        scenario = (
            "it happens" if prob >= 0.999 else f"its odds move to {prob * 100:.0f}%"
        )
        lines = [f"Closest market: **{m['question']}**, currently {_odds_line(m)}."]
        if not sim_err:
            b, s, ch = sim["baseline"], sim["scenario"], sim["change"]
            lines.append(
                f"If {scenario}, the 90-day expected value of your portfolio moves {_usd(ch['expected_end_usd'])} "
                f"(${b['expected_end_usd']:,.0f} → ${s['expected_end_usd']:,.0f}), and the bad-case (5th percentile) "
                f"outcome moves {_usd(ch['p5_end_usd'])}."
            )
            lines.append(
                f"The chance of losing more than 10% goes from {b['prob_loss_over_10pct']:.0f}% to "
                f"{s['prob_loss_over_10pct']:.0f}%."
            )
        else:
            lines.append("I couldn't run the simulation just now.")
        lines.append("\nThis is a model estimate, not advice.")
        return "\n".join(lines)

    async def _hedge(self, session: str) -> str:
        risks, err = await self._tool(session, "get_event_risks", {"limit": 1})
        if err or not risks["events"]:
            return "I need an event risk to hedge first. Load the demo portfolio or connect an account."
        top = risks["events"][0]
        q, qerr = await self._tool(
            session, "quote_hedge", {"market_id": top["market"]["id"]}
        )
        if qerr:
            return f"Your top risk is {top['market']['question']} ({_odds_line(top['market'])}), but I couldn't price a hedge right now."
        where = (
            "and can be placed on Solana in one tap"
            if q["executable_on_solana"]
            else "(quote only, not executable on Solana)"
        )
        return (
            f"Your top risk is **{q['question']}** ({_odds_line(top['market'])}). One option: buy {q['shares']:,.0f} "
            f"{q['buy_side'].upper()} shares at {q['price']:.2f} for about ${q['cost_usd']:,.0f} on {q['venue'].capitalize()}, "
            f"{where}. That protects roughly ${q['protected_loss_usd']:,.0f} of the downside "
            f"({q['coverage_pct']:.0f}% coverage). This is information, not advice."
        )

    async def _allocation(self, session: str) -> str:
        result, err = await self._tool(session, "get_allocation_suggestions", {})
        items = [] if err else result["suggestions"]
        if not items:
            return "No rebalancing ideas stand out right now."
        lines = ["A few options the tail-risk optimiser found:"]
        lines += [f"- {s['title']}: {s['detail']}" for s in items[:4]]
        lines.append("\nThese are options to consider, not advice.")
        return "\n".join(lines)

    async def _portfolio(self, session: str) -> str:
        p, err = await self._tool(session, "get_portfolio", {"limit": 5})
        if err or p["empty"]:
            return "Your portfolio is empty. Load the demo portfolio or connect an account to get started."
        top = ", ".join(
            f"{h['symbol']} ({h['weight_pct']:.0f}%)" for h in p["holdings"]
        )
        return f"Your portfolio is worth ${p['total_value_usd']:,.0f} ({p['change_24h_pct'] or 0:+.1f}% today). Largest positions: {top}."

    async def _search(self, session: str, text: str) -> str:
        result, err = await self._tool(
            session, "search_markets", {"query": text, "limit": 3}
        )
        markets = [] if err else result["markets"]
        if not markets:
            return "I can tell you about your biggest event risks, run a what-if, or price a hedge. What would you like to know?"
        lines = ["Here's what prediction markets say:"]
        lines += [f"- {m['question']}: {_odds_line(m)}" for m in markets]
        return "\n".join(lines)

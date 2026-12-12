"""Business-logic entry point for LLM chat responses."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date, timedelta
import json
import logging
import re
from typing import Any
from urllib.parse import urlparse

from agentic_lib import DEFAULT_GEMINI_MODEL, GEMINI_BASE_URL, AgenticClient

from .option_chain_manager import get_option_chain, get_option_expiry_schedule

logger = logging.getLogger(__name__)

SYSTEM_INSTRUCTIONS = """You are a helpful assistant for Indian share-market research.
Use the full conversation history to understand follow-up questions. Do not
invent live prices, holdings, or market data. For live option-chain or max-pain
questions, use the Upstox tools and rely only on their returned data. State the
symbol, exact expiry date, and source. Never reveal hidden reasoning or output
<thought> tags. Keep answers clear and educational; do not present them as
personalized investment advice."""

MARKET_TOOL_INSTRUCTIONS = """The latest request needs live option-market data.
Today is {today}. Read the complete conversation history to identify the
intended symbol, expiry period, and whether the user wants an option chain or
max pain. If no symbol is mentioned or recoverable from the conversation,
assume NIFTY50. In the first step, call get_option_expiry_schedule for the
intended symbol. In the next step, choose an exact YYYY-MM-DD expiry from that returned
schedule and call get_option_chain; never pass aliases such as current_week.

Resolve follow-ups against the conversation, for example “and next week?” keeps
the previous symbol and data request unless the user changes them. For a named
date, use that exact available date. For a named month’s expiry, use the
monthly expiry in that month. For “this/current week” or “next week”, select a
weekly expiry in that calendar week. If no weekly expiry exists in the requested
week, say so and do not substitute a date from another week. If the user did
not specify a period, choose the nearest upcoming weekly expiry; when the
symbol has no weekly expiries, choose its nearest listed expiry and identify
whether it is monthly. If the user asks for several months, fetch each month's
monthly expiry and call get_option_chain for each date. Only report prices,
open interest, or Greeks after get_option_chain returns them. Compare ATM call
and put premiums and Greeks from the returned data. For an iron fly, explain
that its usual structure sells both ATM options at the same strike and buys
out-of-the-money wings. Compare the combined credit and risk trade-offs rather
than recommending that the user sell only whichever single option is cheaper.
For short option credit, use the bid quote as an indicative sell-side price;
for purchased wings, use the ask quote. Treat LTP as the last trade, not a
guaranteed fill. If wing strikes were not specified, do not claim a complete
iron-fly net credit; ask for wing widths or show clearly labeled examples.
Option Greeks are reported from the long-option perspective, so reverse their
signs for short legs when discussing the position. Do not claim a net iron-fly
Greek without the wing strikes.
The chain tool result also includes a server-calculated max-pain value based on
all returned call and put open interest. For option-chain requests, format
returned strikes as a readable Markdown table."""

SUPPORTED_SYMBOLS = {
    "NIFTY50": ("NIFTY50", "NIFTY", "NIFTY 50"),
    "BANKNIFTY": ("BANKNIFTY", "BANK NIFTY", "NIFTYBANK", "NIFTY BANK"),
    "FINNIFTY": ("FINNIFTY", "FIN NIFTY", "NIFTY FIN SERVICE"),
    "MIDCPNIFTY": ("MIDCPNIFTY", "MIDCAP NIFTY", "NIFTY MIDCAP SELECT"),
}
_SYMBOL_ALIASES = {
    alias: canonical
    for canonical, aliases in SUPPORTED_SYMBOLS.items()
    for alias in aliases
}
_MARKET_DATA_PATTERN = re.compile(
    r"\b(option\s*[- ]?chain|max\s*pain|maxpain|open\s+interest|"
    r"option\s+expiry|expiries|expiry)\b",
    re.IGNORECASE,
)
_PRICE_QUERY_PATTERN = re.compile(
    r"\b(spot|price|quote|premium|oi|open\s+interest)\b",
    re.IGNORECASE,
)
_EXPIRY_FOLLOWUP_PATTERN = re.compile(
    r"\b(this|current|next|following|upcoming)\s+(week|month|expiry)\b|"
    r"\b(?:again|try again|what about|how about|and for|do same|same for)\b|"
    r"\b\d{1,2}(?:st|nd|rd|th)?\s*[- ]?\s*"
    r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)|"
    r"\b(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|"
    r"jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|"
    r"nov(?:ember)?|dec(?:ember)?)\b",
    re.IGNORECASE,
)
_SCHEDULE_TOOL = {
    "type": "function",
    "function": {
        "name": "get_option_expiry_schedule",
        "description": (
            "Fetch the upcoming Upstox option expiries for one underlying, with "
            "each date classified as weekly or monthly. Call this before choosing "
            "an expiry date for an option-chain request."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "symbol": {
                    "type": "string",
                    "enum": list(SUPPORTED_SYMBOLS),
                    "description": (
                        "Canonical symbol: NIFTY50, BANKNIFTY, FINNIFTY, or "
                        "MIDCPNIFTY. Map natural names such as 'Bank Nifty' to "
                        "BANKNIFTY."
                    ),
                }
            },
            "required": ["symbol"],
        },
    },
}
_CHAIN_TOOL = {
    "type": "function",
    "function": {
        "name": "get_option_chain",
        "description": (
            "Fetch the Upstox option chain for the symbol and one exact expiry "
            "date from the previously returned expiry schedule. The expiry must "
            "be YYYY-MM-DD; relative names are not accepted."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "symbol": {
                    "type": "string",
                    "enum": list(SUPPORTED_SYMBOLS),
                },
                "expiry": {
                    "type": "string",
                    "pattern": "^20\\d{2}-\\d{2}-\\d{2}$",
                    "description": "Exact ISO date listed by get_option_expiry_schedule.",
                },
            },
            "required": ["symbol", "expiry"],
        },
    },
}


class MarketDataError(RuntimeError):
    """Raised when required live market data cannot be retrieved or used."""


def _needs_market_data_tools(messages: Sequence[Mapping[str, str]]) -> bool:
    latest_user = next(
        message.get("content", "")
        for message in reversed(messages)
        if message.get("role") == "user"
    )
    if _MARKET_DATA_PATTERN.search(latest_user):
        return True

    history_has_market_context = any(
        _MARKET_DATA_PATTERN.search(message.get("content", ""))
        for message in messages[:-1]
    )
    return bool(
        history_has_market_context
        and (
            _EXPIRY_FOLLOWUP_PATTERN.search(latest_user)
            or _PRICE_QUERY_PATTERN.search(latest_user)
        )
    )


def _normalize_symbol(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError("symbol must be a string")
    normalized = " ".join(value.strip().upper().split())
    try:
        return _SYMBOL_ALIASES[normalized]
    except KeyError as exc:
        raise ValueError(
            f"Unsupported symbol {value!r}; use one of {', '.join(SUPPORTED_SYMBOLS)}."
        ) from exc


def _tool_arguments(tool_call: Any) -> dict[str, Any]:
    raw_arguments = tool_call.function.arguments or "{}"
    if isinstance(raw_arguments, dict):
        arguments = raw_arguments
    else:
        arguments = json.loads(raw_arguments)
    if not isinstance(arguments, dict):
        raise ValueError("tool arguments must be a JSON object")
    return arguments


def _model_dump_mapping(value: Any) -> dict[str, Any]:
    """Dump an SDK model while retaining provider-specific extra fields."""
    if isinstance(value, Mapping):
        return dict(value)
    dump = getattr(value, "model_dump", None)
    if callable(dump):
        try:
            result = dump(exclude_none=True)
        except TypeError:
            result = dump()
        if isinstance(result, Mapping):
            return dict(result)
    return {}


def _record_tool_call(
    messages: list[dict[str, Any]],
    assistant_message: Any,
    tool_call: Any,
    call_number: int,
) -> tuple[str, dict[str, Any], str]:
    return _record_tool_calls(
        messages,
        assistant_message,
        [tool_call],
        call_number,
    )[0]


def _record_tool_calls(
    messages: list[dict[str, Any]],
    assistant_message: Any,
    tool_calls: Sequence[Any],
    call_number: int,
) -> list[tuple[str, dict[str, Any], str]]:
    recorded: list[tuple[str, dict[str, Any], str]] = []
    serialized_calls: list[dict[str, Any]] = []
    for index, tool_call in enumerate(tool_calls):
        name = tool_call.function.name
        arguments = _tool_arguments(tool_call)
        arguments_json = json.dumps(arguments, separators=(",", ":"))
        call_id = tool_call.id or f"market_tool_{call_number}_{index}"
        serialized_call = _model_dump_mapping(tool_call)
        serialized_function = _model_dump_mapping(tool_call.function)
        serialized_function.update(
            {"name": name, "arguments": arguments_json}
        )
        serialized_call.update(
            {"id": call_id, "type": "function", "function": serialized_function}
        )
        serialized_calls.append(serialized_call)
        recorded.append((name, arguments, call_id))
    serialized_message = _model_dump_mapping(assistant_message)
    serialized_message.update(
        {
            "role": "assistant",
            "content": _assistant_text(assistant_message) or "[TOOL CALL]",
            "tool_calls": serialized_calls,
        }
    )
    messages.append(serialized_message)
    return recorded


def _append_tool_result(
    messages: list[dict[str, Any]],
    *,
    name: str,
    call_id: str,
    result: Any,
) -> None:
    messages.append(
        {
            "role": "tool",
            "tool_call_id": call_id,
            "name": name,
            "content": json.dumps(result, ensure_ascii=False, separators=(",", ":")),
        }
    )


def _schedule_result(symbol: str, upstox_token: str) -> dict[str, Any]:
    try:
        expiries = get_option_expiry_schedule(symbol, upstox_token)
    except Exception as exc:
        raise MarketDataError(
            f"Could not retrieve Upstox option expiries for {symbol}: {exc}"
        ) from exc
    logger.info(
        "Retrieved Upstox expiry schedule: symbol=%s count=%d",
        symbol,
        len(expiries),
    )
    return {
        "symbol": symbol,
        "as_of": date.today().isoformat(),
        "expiries": expiries,
    }


def _chain_result(
    symbol: str,
    expiry: str,
    upstox_token: str,
    expiry_schedule: Mapping[str, Sequence[Mapping[str, str]]],
) -> dict[str, Any]:
    try:
        parsed_expiry = date.fromisoformat(expiry)
    except (TypeError, ValueError):
        return {
            "error": "expiry must be an exact YYYY-MM-DD date from the schedule",
            "available_expiries": list(expiry_schedule.get(symbol, ())),
        }
    if parsed_expiry.isoformat() != expiry:
        return {
            "error": "expiry must be an exact YYYY-MM-DD date from the schedule",
            "available_expiries": list(expiry_schedule.get(symbol, ())),
        }

    valid_expiries = {
        item.get("expiry")
        for item in expiry_schedule.get(symbol, ())
    }
    if expiry not in valid_expiries:
        return {
            "error": f"{expiry} was not listed in the returned expiry schedule",
            "available_expiries": list(expiry_schedule.get(symbol, ())),
        }

    logger.info("Fetching Upstox option chain: symbol=%s expiry=%s", symbol, expiry)
    try:
        chain = get_option_chain(symbol, expiry, upstox_token)
    except Exception as exc:
        raise MarketDataError(
            f"Upstox option-chain request failed for {symbol} {expiry}: {exc}"
        ) from exc
    if not chain:
        return {
            "error": f"Upstox returned no option-chain rows for {symbol} expiry {expiry}",
            "symbol": symbol,
            "expiry": expiry,
            "retryable": False,
        }

    actual_expiry = str(chain[0].get("expiry") or expiry)
    schedule_type = next(
        (
            item.get("type")
            for item in expiry_schedule.get(symbol, ())
            if item.get("expiry") == actual_expiry
        ),
        "unknown",
    )
    minimum, max_pain_strikes = _calculate_max_pain(chain)
    spot = chain[0].get("underlying_spot_price")

    def option_summary(row: Mapping[str, Any], side: str) -> dict[str, Any]:
        option = row.get(f"{side}_options") or {}
        market_data = option.get("market_data") or {}
        greeks = option.get("option_greeks") or {}
        return {
            "ltp": market_data.get("ltp"),
            "bid_price": market_data.get("bid_price"),
            "ask_price": market_data.get("ask_price"),
            "bid_qty": market_data.get("bid_qty"),
            "ask_qty": market_data.get("ask_qty"),
            "oi": market_data.get("oi"),
            "volume": market_data.get("volume"),
            "greeks": {
                key: greeks.get(key)
                for key in ("delta", "gamma", "theta", "vega", "iv", "pop")
            },
        }

    atm_row = (
        min(
            (row for row in chain if row.get("strike_price") is not None),
            key=lambda row: abs(float(row["strike_price"]) - float(spot)),
        )
        if spot is not None
        else None
    )
    return {
        "source": "Upstox",
        "symbol": symbol,
        "expiry": actual_expiry,
        "expiry_type": schedule_type,
        "spot_price": spot,
        "atm_options": (
            {
                "strike_price": atm_row.get("strike_price"),
                "call": option_summary(atm_row, "call"),
                "put": option_summary(atm_row, "put"),
            }
            if atm_row
            else None
        ),
        "max_pain": max_pain_strikes[0] if len(max_pain_strikes) == 1 else max_pain_strikes,
        "max_pain_total_payout": minimum,
        "option_chain": [
            {
                "strike_price": row.get("strike_price"),
                "call": {
                    **option_summary(row, "call"),
                },
                "put": {
                    **option_summary(row, "put"),
                },
            }
            for row in chain
        ],
    }


def _calculate_max_pain(
    chain: Sequence[Mapping[str, Any]],
) -> tuple[float, list[float]]:
    strikes = sorted(
        {float(row["strike_price"]) for row in chain if row.get("strike_price") is not None}
    )
    if not strikes:
        raise MarketDataError("Upstox returned no strikes, so max pain cannot be calculated.")

    payouts: dict[float, float] = {}
    for settlement in strikes:
        total = 0.0
        for row in chain:
            strike = float(row["strike_price"])
            calls = row.get("call_options") or {}
            puts = row.get("put_options") or {}
            call_oi = float((calls.get("market_data") or {}).get("oi") or 0)
            put_oi = float((puts.get("market_data") or {}).get("oi") or 0)
            total += call_oi * max(0.0, settlement - strike)
            total += put_oi * max(0.0, strike - settlement)
        payouts[settlement] = total

    minimum = min(payouts.values())
    return minimum, [strike for strike, payout in payouts.items() if payout == minimum]


def _assistant_text(message: Any) -> str:
    content = message.content or ""
    if not isinstance(content, str):
        return ""
    return _strip_thought_blocks(content)


def _strip_thought_blocks(response: str) -> str:
    response = re.sub(
        r"<thought\b[^>]*>.*?(?:</thought\s*>|$)",
        "",
        response,
        flags=re.IGNORECASE | re.DOTALL,
    )
    response = response.strip()
    if response.casefold() in {"[tool call]", "calling the market-data tool."}:
        return ""
    return response


def _uses_ollama(base_url: str | None) -> bool:
    if not base_url:
        return False
    endpoint = urlparse(base_url)
    hostname = endpoint.hostname or ""
    try:
        port = endpoint.port
    except ValueError:
        port = None
    return port == 11434 or "ollama" in hostname.casefold()


def _tool_reminder_messages(
    messages: Sequence[Mapping[str, Any]], expected_name: str
) -> list[dict[str, Any]]:
    """Strengthen the tool instruction for providers without forced tool choice."""
    retry_messages = [dict(message) for message in messages]
    reminder = (
        f"For this live market-data request, call the {expected_name} function "
        "now. Do not answer from memory or write a natural-language response "
        "instead of making the function call."
    )
    for message in retry_messages:
        if message.get("role") == "system":
            message["content"] = f"{message.get('content', '')}\n\n{reminder}"
            break
    else:
        retry_messages.insert(0, {"role": "system", "content": reminder})
    return retry_messages


def _ollama_expiry_from_schedule(
    messages: Sequence[Mapping[str, Any]],
    expiries: Sequence[Mapping[str, str]],
) -> str:
    """Resolve common natural-language expiry requests against Upstox dates."""
    user_messages = [
        str(message.get("content", ""))
        for message in messages
        if message.get("role") == "user"
    ]
    if not user_messages:
        raise MarketDataError("Could not determine the requested option expiry.")

    selector_pattern = re.compile(
        r"\b(?:this|current|next|following|upcoming)\s+(?:week|month|expiry)\b|"
        r"\b(?:current|next)_week\b|"
        r"\b(?:weekly|monthly)\b|\b20\d{2}-\d{2}-\d{2}\b|"
        r"\b\d{1,2}(?:st|nd|rd|th)?\s*[- ]?"
        r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\b|"
        r"\b(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|"
        r"jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|"
        r"nov(?:ember)?|dec(?:ember)?)\b",
        re.IGNORECASE,
    )
    query = user_messages[-1]
    if not selector_pattern.search(query):
        query = next(
            (text for text in reversed(user_messages[:-1]) if selector_pattern.search(text)),
            query,
        )
    normalized = query.casefold()
    available = [
        (date.fromisoformat(item["expiry"]), item.get("type", ""))
        for item in expiries
        if item.get("expiry")
    ]
    if not available:
        raise MarketDataError("Upstox returned no upcoming expiry dates.")

    exact_date = re.search(r"\b20\d{2}-\d{2}-\d{2}\b", query)
    if exact_date:
        requested = exact_date.group(0)
        if any(expiry.isoformat() == requested for expiry, _ in available):
            return requested
        raise MarketDataError(
            f"Expiry {requested} is not in the current Upstox expiry schedule."
        )

    day_month = re.search(
        r"\b(\d{1,2})(?:st|nd|rd|th)?\s*[- ]?"
        r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\w*\b",
        normalized,
    )
    month_names = {
        "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
        "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
    }
    if day_month:
        day = int(day_month.group(1))
        month = month_names[day_month.group(2)[:3]]
        matches = [
            expiry for expiry, _ in available
            if expiry.day == day and expiry.month == month
        ]
        if matches:
            return min(matches).isoformat()
        raise MarketDataError(
            f"No listed expiry matches {day} {day_month.group(2)}."
        )

    month_match = re.search(
        r"\b(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|"
        r"jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|"
        r"nov(?:ember)?|dec(?:ember)?)\b",
        normalized,
    )
    if month_match:
        month = month_names[month_match.group(1)[:3]]
        year_match = re.search(r"\b(20\d{2})\b", query)
        year = int(year_match.group(1)) if year_match else None
        matches = [
            expiry
            for expiry, kind in available
            if expiry.month == month
            and (year is None or expiry.year == year)
            and kind == "monthly"
        ]
        if matches:
            return min(matches).isoformat()
        raise MarketDataError(
            f"No monthly expiry for {month_match.group(1)} appears in the "
            "current Upstox expiry schedule."
        )

    today = date.today()
    if re.search(r"\bnext\s+week\b|\bnext_week\b", normalized):
        target = today + timedelta(days=7)
        matches = [
            expiry for expiry, kind in available
            if kind == "weekly"
            and (expiry.isocalendar().year, expiry.isocalendar().week)
            == (target.isocalendar().year, target.isocalendar().week)
        ]
        if matches:
            return min(matches).isoformat()
        raise MarketDataError("No weekly expiry is listed for next calendar week.")

    if re.search(r"\b(?:this|current)\s+week\b|\bcurrent_week\b", normalized):
        matches = [
            expiry for expiry, kind in available
            if kind == "weekly"
            and (expiry.isocalendar().year, expiry.isocalendar().week)
            == (today.isocalendar().year, today.isocalendar().week)
        ]
        if matches:
            return min(matches).isoformat()
        raise MarketDataError("No weekly expiry is listed for this calendar week.")

    if re.search(r"\bnext\s+month\b", normalized):
        next_month = (today.replace(day=1) + timedelta(days=32)).replace(day=1)
        matches = [
            expiry for expiry, kind in available
            if kind == "monthly"
            and (expiry.year, expiry.month) == (next_month.year, next_month.month)
        ]
        if matches:
            return min(matches).isoformat()
        raise MarketDataError("No monthly expiry is listed for next calendar month.")

    if re.search(r"\b(?:monthly|month(?:ly)?\s+expiry)\b", normalized):
        matches = [expiry for expiry, kind in available if kind == "monthly"]
    else:
        matches = [expiry for expiry, kind in available if kind == "weekly"]
    if not matches:
        matches = [expiry for expiry, _ in available]
    return min(matches).isoformat()


def _ollama_final_answer(
    client: AgenticClient,
    messages: Sequence[Mapping[str, Any]],
    market_data: Mapping[str, Any],
) -> str:
    """Ask Ollama to explain verified data after application-side tool execution."""
    final_messages = [dict(message) for message in messages]
    data_instruction = (
        "The application fetched this trusted live Upstox data. Answer the "
        "user using only these values, state the symbol and exact expiry, and "
        "do not claim this is a price prediction:\n"
        + json.dumps(market_data, ensure_ascii=False, separators=(",", ":"))
    )
    final_messages.insert(1, {"role": "system", "content": data_instruction})
    completion = client.complete(final_messages)
    answer = _assistant_text(completion.choices[0].message)
    if not answer:
        raise MarketDataError("Ollama returned no answer for the fetched market data.")
    return answer


def _single_tool_call(
    client: AgenticClient,
    messages: list[dict[str, Any]],
    tool: dict[str, Any],
    expected_name: str,
    *,
    supports_tool_choice: bool = True,
) -> tuple[Any, Any]:
    options: dict[str, Any] = {"tools": [tool]}
    if supports_tool_choice:
        options["tool_choice"] = "required"
    completion = client.complete(messages, **options)
    assistant_message = completion.choices[0].message
    tool_calls = assistant_message.tool_calls or []
    if not tool_calls and not supports_tool_choice:
        completion = client.complete(
            _tool_reminder_messages(messages, expected_name),
            tools=[tool],
        )
        assistant_message = completion.choices[0].message
        tool_calls = assistant_message.tool_calls or []
    if not tool_calls:
        raise MarketDataError(
            f"The LLM did not call the required {expected_name} market-data tool."
        )
    tool_call = tool_calls[0]
    if tool_call.function.name != expected_name:
        raise MarketDataError(
            f"The LLM called {tool_call.function.name!r}; expected {expected_name!r}."
        )
    return assistant_message, tool_call


def _market_data_response(
    client: AgenticClient,
    messages: list[dict[str, Any]],
    upstox_token: str,
    *,
    supports_tool_choice: bool = True,
) -> str:
    assistant_message, tool_call = _single_tool_call(
        client,
        messages,
        _SCHEDULE_TOOL,
        "get_option_expiry_schedule",
        supports_tool_choice=supports_tool_choice,
    )
    symbol = _normalize_symbol(_tool_arguments(tool_call).get("symbol"))
    schedule_call_number = len(messages)
    name, _, call_id = _record_tool_call(
        messages,
        assistant_message,
        tool_call,
        schedule_call_number,
    )
    schedule = _schedule_result(symbol, upstox_token)
    _append_tool_result(messages, name=name, call_id=call_id, result=schedule)

    if not schedule["expiries"]:
        return (
            f"Upstox currently lists no upcoming option expiries for {symbol}; "
            "there is no option chain to retrieve."
        )

    # The model sees the actual schedule before it chooses one or more dates.
    for attempt in range(6):
        chain_options: dict[str, Any] = {"tools": [_CHAIN_TOOL]}
        if supports_tool_choice:
            chain_options["tool_choice"] = "auto"
        completion = client.complete(messages, **chain_options)
        assistant_message = completion.choices[0].message
        tool_calls = assistant_message.tool_calls or []
        if not tool_calls:
            response = _assistant_text(assistant_message)
            if response and supports_tool_choice:
                return response
            if supports_tool_choice:
                chain_options["tool_choice"] = "required"
                completion = client.complete(messages, **chain_options)
            else:
                completion = client.complete(
                    _tool_reminder_messages(messages, "get_option_chain"),
                    tools=[_CHAIN_TOOL],
                )
            assistant_message = completion.choices[0].message
            tool_calls = assistant_message.tool_calls or []
            if not tool_calls:
                if not supports_tool_choice:
                    expiry = _ollama_expiry_from_schedule(
                        messages,
                        schedule["expiries"],
                    )
                    logger.info(
                        "Ollama omitted option-chain tool call; application "
                        "selected scheduled expiry: symbol=%s expiry=%s",
                        symbol,
                        expiry,
                    )
                    result = _chain_result(
                        symbol=symbol,
                        expiry=expiry,
                        upstox_token=upstox_token,
                        expiry_schedule={symbol: schedule["expiries"]},
                    )
                    if result.get("error"):
                        raise MarketDataError(result["error"])
                    return _ollama_final_answer(client, messages, result)
                continue

        recorded_calls = _record_tool_calls(
            messages,
            assistant_message,
            tool_calls,
            len(messages) + attempt,
        )
        retry_requested = False
        for name, arguments, call_id in recorded_calls:
            if name != "get_option_chain":
                _append_tool_result(
                    messages,
                    name=name,
                    call_id=call_id,
                    result={"error": f"Unsupported market-data tool: {name}"},
                )
                retry_requested = True
                continue

            try:
                selected_symbol = _normalize_symbol(arguments.get("symbol"))
            except ValueError as exc:
                _append_tool_result(
                    messages,
                    name=name,
                    call_id=call_id,
                    result={
                        "error": str(exc),
                        "available_symbols": list(SUPPORTED_SYMBOLS),
                    },
                )
                retry_requested = True
                continue

            if selected_symbol != symbol:
                _append_tool_result(
                    messages,
                    name=name,
                    call_id=call_id,
                    result={
                        "error": (
                            f"The expiry schedule was retrieved for {symbol}; "
                            "choose that symbol or request a new schedule."
                        ),
                        "available_expiries": schedule["expiries"],
                    },
                )
                retry_requested = True
                continue

            expiry = arguments.get("expiry")
            logger.info(
                "LLM selected option-chain expiry: symbol=%s expiry=%s",
                selected_symbol,
                expiry,
            )
            result = _chain_result(
                symbol=selected_symbol,
                expiry=expiry,
                upstox_token=upstox_token,
                expiry_schedule={symbol: schedule["expiries"]},
            )
            _append_tool_result(messages, name=name, call_id=call_id, result=result)
            if result.get("error") and result.get("retryable", True):
                retry_requested = True

        if retry_requested:
            continue
    else:
        logger.info("Finished market-data tool loop after reaching its call limit")

    final = client.complete(messages)
    response = _assistant_text(final.choices[0].message)
    if response:
        return response
    raise MarketDataError(
        "Upstox data was retrieved, but the LLM did not produce a final answer. "
        "Please retry the request."
    )


def generate_chat_response(
    chat_history: Sequence[Mapping[str, str]],
    api_token: str,
    *,
    model: str = DEFAULT_GEMINI_MODEL,
    base_url: str | None = GEMINI_BASE_URL,
    upstox_access_token: str | None = None,
) -> str:
    """Send the chat history to the LLM, calling Upstox tools when needed."""
    if not chat_history:
        raise ValueError("chat_history must contain at least one message")

    messages: list[dict[str, Any]] = []
    for index, message in enumerate(chat_history):
        role = message.get("role", "")
        content = message.get("content", "")
        if role not in {"user", "assistant"}:
            raise ValueError(
                f"chat_history[{index}].role must be 'user' or 'assistant'"
            )
        if not isinstance(content, str) or not content.strip():
            raise ValueError(f"chat_history[{index}].content must not be empty")
        if role == "assistant":
            content = _strip_thought_blocks(content)
            if not content:
                continue
        messages.append({"role": role, "content": content})

    if not any(message["role"] == "user" for message in messages):
        raise ValueError("chat_history must contain a user message")

    needs_market_data = _needs_market_data_tools(messages)
    supports_tool_choice = not _uses_ollama(base_url)
    system_message = SYSTEM_INSTRUCTIONS
    if needs_market_data:
        if not upstox_access_token or not upstox_access_token.strip():
            raise MarketDataError(
                "UPSTOX_ACCESS_TOKEN is missing. Add a current Upstox token "
                "to indian_share_market_api/.env and restart FastAPI."
            )
        system_message += "\n\n" + MARKET_TOOL_INSTRUCTIONS.format(
            today=date.today().isoformat()
        )
    messages.insert(0, {"role": "system", "content": system_message})

    with AgenticClient(
        api_token,
        model=model,
        base_url=base_url,
    ) as client:
        if needs_market_data:
            logger.info(
                "Starting LLM-driven Upstox lookup (provider=%s)",
                "Ollama" if not supports_tool_choice else "standard",
            )
            return _market_data_response(
                client,
                messages,
                upstox_access_token,
                supports_tool_choice=supports_tool_choice,
            )
        completion = client.complete(messages)

    return _assistant_text(completion.choices[0].message)

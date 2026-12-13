# Indian Share Market Manager

Business-logic project for the repository. Provider-specific API calls are
delegated to provider libraries such as `upstox-lib`.

## LLM chat response

The manager sends the complete user/assistant conversation history to the
configured OpenAI-compatible provider and returns its text response:

```python
from indian_share_market_manager import generate_chat_response

reply = generate_chat_response(
    [
        {"role": "user", "content": "What is open interest?"},
        {"role": "assistant", "content": "It is the number of open contracts."},
        {"role": "user", "content": "How is that different from volume?"},
    ],
    api_token="YOUR_PROVIDER_API_TOKEN",
)
```

The API token is passed to the manager by the FastAPI server and is never sent
from the browser.
Pass `upstox_access_token` to `generate_chat_response` to enable live option
data. For option-chain and max-pain requests, the LLM first calls the expiry
schedule tool for the symbol in the conversation, then selects an exact date
from that schedule and calls the chain tool. The manager validates the selected
date and computes max pain from all call and put open interest returned by
Upstox before the LLM writes its answer. For multi-month comparisons, the LLM
can request each monthly chain; it receives ATM call/put bid and ask quotes,
last prices, open interest, and Greeks before comparing premiums and the
position-level trade-offs.

The manager uses the shared `observability-lib` hooks for tool and named
Upstox-operation spans. `upstox-lib` records the actual request route, status,
and duration. See
`../observability-lib/README.md` for environment variables and reusable hooks.

## Get an option chain

The option-chain manager currently uses Upstox by default:

```python
from indian_share_market_manager import (
    get_option_chain,
    get_option_expiries,
    get_option_expiry_schedule,
)

schedule = get_option_expiry_schedule(
    symbol="NIFTY50",
    api_token="YOUR_UPSTOX_ACCESS_TOKEN",
)
print(schedule)
# [{"expiry": "2026-12-15", "type": "weekly"}, ...]

chain = get_option_chain(
    symbol="NIFTY50",
    expiry=schedule[0]["expiry"],
    api_token="YOUR_UPSTOX_ACCESS_TOKEN",
)
```

`get_option_chain` accepts an ISO date. The chat flow uses
`get_option_expiry_schedule` to discover symbol-specific weekly and monthly
dates before choosing one. The library also supports relative aliases such as
`current_week`; for symbols without weekly contracts, it resolves that alias
to the nearest listed expiry. Pass
`provider="upstox"` to select it explicitly. Other provider names will be
supported as their adapters are added.

# Indian Share Market Manager

Business-logic project for the repository. Provider-specific API calls are
delegated to provider libraries such as `upstox-lib`.

## Get an option chain

The option-chain manager currently uses Upstox by default:

```python
from indian_share_market_manager import get_option_chain

chain = get_option_chain(
    symbol="NIFTY50",
    expiry="current_week",
    api_token="YOUR_UPSTOX_ACCESS_TOKEN",
)
```

Pass `provider="upstox"` to select it explicitly. Other provider names will
be supported as their adapters are added.

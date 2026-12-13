# upstox-lib

The option-chain HTTP requests use the repository's shared
`observability-lib` API hook when telemetry is enabled. In the FastAPI app,
the manager adds tool spans above these provider request spans. Configure
`OBSERVABILITY_ENABLED` and the OTLP endpoint in the consuming app; see
`../observability-lib/README.md`.

Small Upstox API helpers for option expiry discovery and option-chain retrieval.

```python
from upstox_lib import (
    get_option_chain,
    get_option_expiries,
    get_option_expiry_schedule,
)

token = "YOUR_UPSTOX_ACCESS_TOKEN"
expiries = get_option_expiries("NIFTY50", token)
chain = get_option_chain("NIFTY50", expiries[0], token)
schedule = get_option_expiry_schedule("BANKNIFTY", token)
print(schedule)  # [{"expiry": "2026-12-29", "type": "monthly"}, ...]
```

Expiry discovery returns upcoming dates in `YYYY-MM-DD` format.
`get_option_expiry_schedule` also labels each date weekly or monthly.
Relative expiry aliases accepted by `get_option_chain` are resolved through
the option-contracts endpoint before the option-chain request. For symbols
without weekly contracts, `current_week` resolves to the nearest listed expiry.

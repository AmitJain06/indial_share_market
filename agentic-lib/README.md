# agentic-lib

A reusable Python client for Gemini and other OpenAI-compatible chat APIs. The
import package is `agentic_lib`.

## Generate a string response

```python
from agentic_lib import generate_text

answer = generate_text(
    "Explain what an option chain is in one sentence.",
    api_token="YOUR_API_TOKEN",
)
print(answer)
```

Gemini is the default provider. To use OpenAI, pass `base_url=None` and the
model name. For another OpenAI-compatible provider, pass its `base_url` and
model name. The API token is passed explicitly and is not stored by the
library.

The repository's `examples` project installs this library as an editable local
dependency, so library changes are available there after syncing.

# Examples

Reusable OpenTelemetry hooks are available from `observability-lib`. The API
project's `.env.example` documents the local Grafana OTLP settings.

This directory is the Python examples project in the `indian_share_market` repository. It uses [uv](https://docs.astral.sh/uv/) for Python version selection, dependencies, and environment management. JupyterLab and `ipykernel` are included as development dependencies for notebook work.

## After checkout

From the repository root, enter this project directory:

```powershell
cd examples
```

Install the project and its development dependencies (including notebook support):

```powershell
uv sync --dev
```

`uv sync` creates the local `.venv` if needed and installs the dependencies recorded in `uv.lock`.

## Run notebooks

Put your Upstox token in the ignored `examples/.env` file:

```dotenv
UPSTOX_ACCESS_TOKEN=your_token_here
AGENTIC_API_TOKEN=your_provider_token_here
```

Do not commit `.env` or paste the token into a notebook cell. Start JupyterLab from this directory with the environment file loaded:

```powershell
uv run --env-file .env jupyter lab
```

In JupyterLab, open or create a `.ipynb` notebook and choose the **Python (examples)** kernel if prompted. Read the token in a notebook without displaying it:

```python
import os

access_token = os.environ["UPSTOX_ACCESS_TOKEN"]
```

To call the local `agentic-lib` and get a string response:

```python
import os
from agentic_lib import generate_text

answer = generate_text(
    "Explain what an option chain is in one sentence.",
    api_token=os.environ["AGENTIC_API_TOKEN"],
)
print(answer)
```

If Jupyter is already running, stop the server and relaunch it with the command above so the notebook kernel inherits the environment variable. The environment is managed by `uv`, so packages added to this project are available after syncing.

## Use the local libraries

The examples project uses the sibling `agentic-lib` and `upstox-lib` projects as editable dependencies. After `uv sync --dev`, they can be imported directly. For example, in a notebook:

```python
from agentic_lib import hello

hello()
```

The `indian_share_market_manager` project is also installed as an editable
dependency. Use its business-logic entry point to get an option chain through
Upstox:

```python
import os
from indian_share_market_manager import get_option_chain

chain = get_option_chain(
    symbol="NIFTY50",
    expiry="current_week",
    api_token=os.environ["UPSTOX_ACCESS_TOKEN"],
)
```

The same example is available as a runnable module:

```powershell
uv run python -m examples.agentic_lib_usage
```

To add a dependency for the examples project:

```powershell
uv add package-name
```

For a tool used only during development, such as another notebook utility:

```powershell
uv add --dev package-name
```

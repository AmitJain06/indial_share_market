# Examples

This directory is the Python examples project in the `indian_share_market` repository. It uses [uv](https://docs.astral.sh/uv/) for Python version selection, dependencies, and environment management. JupyterLab and `ipykernel` are included as development dependencies for notebook work.

## After checkout

From the repository root, switch to the example project branch and enter this project directory:

```powershell
git switch example-project
cd examples
```

Install the project and its development dependencies (including notebook support):

```powershell
uv sync --dev
```

`uv sync` creates the local `.venv` if needed and installs the dependencies recorded in `uv.lock`.

## Run notebooks

Start JupyterLab from this directory:

```powershell
uv run jupyter lab
```

In JupyterLab, open or create a `.ipynb` notebook and choose the **Python (examples)** kernel if prompted. The environment is managed by `uv`, so packages added to this project are available to notebooks after syncing.

To add a dependency for the examples project:

```powershell
uv add package-name
```

For a tool used only during development, such as another notebook utility:

```powershell
uv add --dev package-name
```

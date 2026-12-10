# Indian Share Market API

FastAPI service for exposing the repository's business logic over HTTP.

## Configure the environment

Put local API credentials in this project's ignored `.env` file. For Upstox, add your token like this:

```dotenv
UPSTOX_ACCESS_TOKEN=your_upstox_access_token
```

Do not commit `.env` or put credentials in source files.

## Run locally

From this directory, sync dependencies and start the development server with the environment loaded:

```powershell
uv sync
uv run --env-file .env fastapi dev
```

The API runs at `http://127.0.0.1:8000`. Interactive API documentation is at
`http://127.0.0.1:8000/docs`; the health endpoint is `/health`.

To start the production server locally, use:

```powershell
uv run --env-file .env fastapi run
```

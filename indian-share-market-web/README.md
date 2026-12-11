# Indian Share Market Web

Angular chat interface for the Indian Share Market API. The browser sends the
full user/assistant conversation history to FastAPI; the API calls the manager
and configured LLM provider. Provider credentials stay on the server.

## Run locally

Start the API first from `indian_share_market_api` in another terminal:

```powershell
uv sync
uv run --env-file .env fastapi dev
```

Set `AGENTIC_API_TOKEN` in the API project's ignored `.env` file. Then, from
this directory, install and start the frontend:

```powershell
npm install
npm start
```

Open `http://localhost:4200/` in your browser. The chat includes suggested
prompts, a responsive message composer, sending state, and API error feedback.

## Build

```powershell
npm run build
```

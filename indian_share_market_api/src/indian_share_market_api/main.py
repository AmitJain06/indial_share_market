"""FastAPI application entry point."""

from fastapi import FastAPI

app = FastAPI(
    title="Indian Share Market API",
    version="0.1.0",
    description="HTTP API for the Indian share market business logic.",
)


@app.get("/")
async def root() -> dict[str, str]:
    return {"name": "indian-share-market-api", "status": "running"}


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}

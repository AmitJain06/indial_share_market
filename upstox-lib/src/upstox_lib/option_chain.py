"""Helpers for retrieving option chains from the Upstox API."""

from __future__ import annotations

from datetime import date
from typing import Any

import requests


_OPTION_CHAIN_URL = "https://api.upstox.com/v2/option/chain"
_OPTION_CONTRACT_URL = "https://api.upstox.com/v2/option/contract"
_RELATIVE_EXPIRIES = {
    "current_week": (True, 0),
    "next_week": (True, 1),
    "far_week": (True, 2),
    "current_month": (False, 0),
    "next_month": (False, 1),
    "far_month": (False, 2),
}
_UNDERLYING_KEYS = {
    "NIFTY": "NSE_INDEX|Nifty 50",
    "NIFTY50": "NSE_INDEX|Nifty 50",
    "NIFTY 50": "NSE_INDEX|Nifty 50",
    "BANKNIFTY": "NSE_INDEX|Nifty Bank",
    "NIFTYBANK": "NSE_INDEX|Nifty Bank",
    "FINNIFTY": "NSE_INDEX|Nifty Fin Service",
    "MIDCPNIFTY": "NSE_INDEX|Nifty Midcap Select",
}


class UpstoxAPIError(RuntimeError):
    """Raised when Upstox returns an error or an unexpected response."""


def _resolve_instrument_key(symbol: str) -> str:
    normalized_symbol = symbol.strip().upper()
    if not normalized_symbol:
        raise ValueError("symbol must not be empty")

    # Allow callers to supply any Upstox instrument key directly.
    if "|" in symbol:
        return symbol.strip()

    try:
        return _UNDERLYING_KEYS[normalized_symbol]
    except KeyError as exc:
        supported = ", ".join(sorted(_UNDERLYING_KEYS))
        raise ValueError(
            f"Unsupported symbol {symbol!r}. Use one of {supported}, "
            "or pass an Upstox instrument_key such as 'NSE_INDEX|Nifty 50'."
        ) from exc


def _get_json(
    url: str,
    *,
    params: dict[str, str],
    headers: dict[str, str],
    timeout: float,
) -> dict[str, Any]:
    try:
        response = requests.get(url, params=params, headers=headers, timeout=timeout)
        response.raise_for_status()
        payload = response.json()
    except requests.HTTPError as exc:
        details = exc.response.text if exc.response is not None else str(exc)
        status_code = exc.response.status_code if exc.response is not None else "error"
        raise UpstoxAPIError(
            f"Upstox request failed with HTTP {status_code}: {details}"
        ) from exc
    except requests.exceptions.JSONDecodeError as exc:
        raise UpstoxAPIError("Upstox returned invalid JSON") from exc
    except requests.RequestException as exc:
        raise UpstoxAPIError(f"Could not complete the Upstox request: {exc}") from exc

    if not isinstance(payload, dict):
        raise UpstoxAPIError("Upstox response was not a JSON object")
    if payload.get("status") != "success":
        raise UpstoxAPIError(f"Upstox request failed: {payload}")
    return payload


def _resolve_relative_expiry(
    instrument_key: str,
    expiry_keyword: str,
    *,
    headers: dict[str, str],
    timeout: float,
) -> str | None:
    weekly, index = _RELATIVE_EXPIRIES[expiry_keyword]
    payload = _get_json(
        _OPTION_CONTRACT_URL,
        params={"instrument_key": instrument_key},
        headers=headers,
        timeout=timeout,
    )
    contracts = payload.get("data")
    if not isinstance(contracts, list):
        raise UpstoxAPIError("Upstox response did not contain an option-contract list")

    today = date.today().isoformat()
    available_expiries = sorted(
        {
            contract["expiry"]
            for contract in contracts
            if isinstance(contract, dict)
            and contract.get("weekly") is weekly
            and isinstance(contract.get("expiry"), str)
            and contract["expiry"] >= today
        }
    )
    return available_expiries[index] if len(available_expiries) > index else None


def get_option_chain(
    symbol: str,
    expiry: str,
    access_token: str,
    *,
    timeout: float = 15,
) -> list[dict[str, Any]]:
    """Return the Upstox option chain for an underlying and expiry.

    ``expiry`` can be an ISO date (``YYYY-MM-DD``) or an Upstox expiry keyword
    such as ``current_week`` or ``current_month``. ``access_token`` is an
    Upstox OAuth access token. Each returned dictionary is one strike row and
    contains the call and put option details returned by Upstox.
    """
    if not expiry.strip():
        raise ValueError("expiry must not be empty")
    if not access_token.strip():
        raise ValueError("access_token must not be empty")

    params = {
        "instrument_key": _resolve_instrument_key(symbol),
        "expiry_date": expiry.strip(),
    }
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "Authorization": f"Bearer {access_token.strip()}",
    }
    payload = _get_json(
        _OPTION_CHAIN_URL,
        params=params,
        headers=headers,
        timeout=timeout,
    )
    data = payload.get("data")
    if not isinstance(data, list):
        raise UpstoxAPIError("Upstox response did not contain an option-chain list")

    # Some successful responses return no rows for relative expiry keywords.
    # Resolve the keyword through the option-contract endpoint and retry once
    # with the concrete expiry date returned by Upstox.
    keyword = expiry.strip().lower()
    if not data and keyword in _RELATIVE_EXPIRIES:
        resolved_expiry = _resolve_relative_expiry(
            params["instrument_key"],
            keyword,
            headers=headers,
            timeout=timeout,
        )
        if resolved_expiry is not None:
            payload = _get_json(
                _OPTION_CHAIN_URL,
                params={
                    "instrument_key": params["instrument_key"],
                    "expiry_date": resolved_expiry,
                },
                headers=headers,
                timeout=timeout,
            )
            data = payload.get("data")
            if not isinstance(data, list):
                raise UpstoxAPIError("Upstox response did not contain an option-chain list")
    return data

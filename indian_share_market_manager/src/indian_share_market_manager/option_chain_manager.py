"""Business-logic entry point for retrieving option chains."""

from __future__ import annotations

from typing import Any

from upstox_lib import (
    get_option_chain as _get_upstox_option_chain,
    get_option_expiries as _get_upstox_option_expiries,
    get_option_expiry_schedule as _get_upstox_option_expiry_schedule,
)

DEFAULT_OPTION_CHAIN_PROVIDER = "upstox"


def get_option_expiries(
    symbol: str,
    api_token: str,
    *,
    monthly_only: bool = False,
    weekly_only: bool = False,
    provider: str = DEFAULT_OPTION_CHAIN_PROVIDER,
    timeout: float = 15,
) -> list[str]:
    """List upcoming ISO expiry dates for a symbol using the selected provider."""
    selected_provider = provider.strip().lower()
    if selected_provider != "upstox":
        raise ValueError(
            f"Unsupported option-chain provider {provider!r}; "
            "currently supported provider: 'upstox'."
        )
    return _get_upstox_option_expiries(
        symbol=symbol,
        access_token=api_token,
        monthly_only=monthly_only,
        weekly_only=weekly_only,
        timeout=timeout,
    )


def get_option_expiry_schedule(
    symbol: str,
    api_token: str,
    *,
    provider: str = DEFAULT_OPTION_CHAIN_PROVIDER,
    timeout: float = 15,
) -> list[dict[str, str]]:
    """List upcoming expiry dates and whether each is weekly or monthly."""
    selected_provider = provider.strip().lower()
    if selected_provider != "upstox":
        raise ValueError(
            f"Unsupported option-chain provider {provider!r}; "
            "currently supported provider: 'upstox'."
        )
    return _get_upstox_option_expiry_schedule(
        symbol=symbol,
        access_token=api_token,
        timeout=timeout,
    )


def get_option_chain(
    symbol: str,
    expiry: str,
    api_token: str,
    *,
    provider: str = DEFAULT_OPTION_CHAIN_PROVIDER,
    timeout: float = 15,
) -> list[dict[str, Any]]:
    """Get an option chain through the selected provider.

    The manager currently delegates to ``upstox_lib``. Provider selection is
    kept at this layer so another provider can be added without changing
    business-logic callers.
    """
    selected_provider = provider.strip().lower()
    if selected_provider != "upstox":
        raise ValueError(
            f"Unsupported option-chain provider {provider!r}; "
            "currently supported provider: 'upstox'."
        )

    return _get_upstox_option_chain(
        symbol=symbol,
        expiry=expiry,
        access_token=api_token,
        timeout=timeout,
    )

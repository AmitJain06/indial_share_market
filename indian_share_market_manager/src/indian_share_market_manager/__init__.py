def hello() -> str:
    return "Hello from indian-share-market-manager!"
from .option_chain_manager import (
    DEFAULT_OPTION_CHAIN_PROVIDER,
    get_option_chain,
)

__all__ = ["DEFAULT_OPTION_CHAIN_PROVIDER", "get_option_chain"]

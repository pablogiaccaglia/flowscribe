"""flowscribe: unofficial Python client, CLI and MCP server for the Wispr Flow API.

Start with `Flow()`; see the README for the services it gathers.
"""

__version__ = "0.1.0.dev0"

from flowscribe.client import Flow  # noqa: E402
from flowscribe.dictation import DictationOptions, TextContext  # noqa: E402
from flowscribe.errors import (  # noqa: E402
    AuthError,
    ConfirmationRequired,
    Conflict,
    FlowError,
    NotFound,
    ProtocolError,
    QuotaError,
)

__all__ = [
    "AuthError",
    "ConfirmationRequired",
    "Conflict",
    "DictationOptions",
    "Flow",
    "FlowError",
    "NotFound",
    "ProtocolError",
    "QuotaError",
    "TextContext",
    "__version__",
]

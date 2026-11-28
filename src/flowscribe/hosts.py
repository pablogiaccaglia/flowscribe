"""Hosts the Wispr Flow service uses, as the desktop app (1.6.x) configures them for production."""

API = "https://api.wisprflow.ai"                     # REST API, server-sent events and websockets
API_WS = "wss://api.wisprflow.ai"
WEB = "https://wisprflow.ai"                         # browser sign-in page for the device-code login
WORKOS_API = "https://api.workos.com"                # WorkOS user management (token refresh)
DICTATION = "inference.wisprflow.com"                # gRPC dictation stream (port 443)
DICTATION_LOOKUP = "https://inference-info.wisprflow.com/dictation_url.txt"
# The app accepts only these hosts from the lookup above.
DICTATION_ALLOWED = frozenset({
    DICTATION,
    "wispr-ai-prod--prod-grpc-server-flowgrpcserver.us-east.modal.direct",
})

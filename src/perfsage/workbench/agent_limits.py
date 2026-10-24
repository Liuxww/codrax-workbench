"""Shared wall-clock limits for the isolated dialogue and its parent owner."""

MODEL_CALL_LIMIT = 4
MODEL_TIMEOUT_MAX = 120
# Four slow model calls plus bounded component/MCP/tool overhead.
TURN_SECONDS = 600

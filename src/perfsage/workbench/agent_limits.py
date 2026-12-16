"""Shared wall-clock limits for the isolated dialogue and its parent owner."""

MODEL_CALL_LIMIT = 4
TOOL_CALL_LIMIT = 6
WINDOW_MODEL_LIMIT = 10
WINDOW_TOOL_LIMIT = 18
MODEL_TIMEOUT_MAX = 120
# Extra evidence rounds share the original wall-clock deadline.
TURN_SECONDS = 600

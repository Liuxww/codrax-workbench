"""Startup target exclusions, distinct from desktop/context evidence."""
import re


def is_shell_assistant(value):
    # Linux comm may be truncated, while lifecycle markers carry the bundle.
    return bool(re.search(r'(?:^|[.\s#])shell_assistan(?:t)?(?:$|[:\s])',
                          str(value), re.I))

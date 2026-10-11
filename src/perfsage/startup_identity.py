"""Startup target exclusions, distinct from desktop/context evidence."""
import re


def is_shell_assistant(value):
    # Linux comm may be truncated, while lifecycle markers carry the bundle.
    return bool(re.search(r'(?:^|[.\s#])shell_assistan(?:t)?(?:$|[:\s])',
                          str(value), re.I))


def is_guest_desktop(value, exclusions=()):
    """Exclude desktop targets, not their useful input/context evidence."""
    name=str(value).strip().lower()
    if any(name==str(item).strip().lower() for item in exclusions):return True
    return bool(re.search(r'(?:^|[.\s_])(?:launcher\d*|desktop|sceneboard)(?:$|[.\s_:])',name))


def is_binder_worker(value):
    return bool(re.match(r'^(?:binder[:_\s]|hwBinder[:_\s]|hwbinder[:_\s]|binder$)',str(value),re.I))


def is_container_infrastructure(value, exclusions=()):
    """Known desktop/shell identities, not a substring guess about all shells."""
    return is_shell_assistant(value) or is_guest_desktop(value, exclusions)

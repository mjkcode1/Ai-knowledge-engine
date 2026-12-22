"""
Hierarchical Configuration System

Ported from IncidentFox config-service. Provides:
1. Deep merging configurations with inheritance (org -> team -> channel)
2. Computing effective configs from the hierarchy
"""

from __future__ import annotations

import copy
from typing import Any, Dict, Optional


def deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    """
    Deep merge two dictionaries with override taking precedence.

    Rules:
    - Primitives (str, int, bool, None): override replaces base
    - Dicts: recursive merge at key level
    - Lists: override replaces base entirely
    """
    if not isinstance(base, dict) or not isinstance(override, dict):
        return override if override is not None else base

    result = copy.deepcopy(base)

    for key, value in override.items():
        if key not in result:
            result[key] = copy.deepcopy(value)
        elif isinstance(value, dict) and isinstance(result[key], dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)

    return result


def compute_effective_config(
    org_config: Dict[str, Any],
    team_config: Optional[Dict[str, Any]] = None,
    channel_config: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Compute the effective configuration by merging the hierarchy.

    Order: org_config -> team_config -> channel_config
    Each level can override the previous.
    """
    result = copy.deepcopy(org_config or {})

    if team_config:
        result = deep_merge(result, team_config)

    if channel_config:
        result = deep_merge(result, channel_config)

    return result

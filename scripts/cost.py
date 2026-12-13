"""Cost computation + pre-call projection + cap enforcement for Fuel iX calls.

Two functions for two timings:
    compute_cost(usage, model)               → post-call USD from response.usage
    project_cost(prompt_chars, model, max)   → pre-call USD estimate (heuristic + safety buffer)

Rates are data, not code: config/model-pricing.yaml, keyed by concrete model ID
(USD per million tokens: input, output, cache_read, cache_create, and an optional
long_context block that applies when prompt_tokens exceeds its threshold).

A model missing from the file is not an error: a warning is logged and the most
expensive known entry of the same family (haiku/sonnet/opus) is used, else the most
expensive entry overall. The cost cap stays conservative when the registry moves to
a model that has not been priced yet.
"""

from __future__ import annotations

import functools
import logging
from pathlib import Path
from typing import Any

import yaml

logger = logging.getLogger(__name__)

_PRICING_PATH = Path(__file__).resolve().parent.parent / "config" / "model-pricing.yaml"
_FAMILIES = ("haiku", "sonnet", "opus")


@functools.lru_cache(maxsize=1)
def _load_pricing() -> dict[str, dict[str, Any]]:
    with open(_PRICING_PATH, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


# Conservative chars-per-token heuristic for English. Real tokenization is
# closer to 3.5-4 chars/token for English prose; we err high for safety.
_CHARS_PER_TOKEN = 3.5
# Safety buffer applied to projected prompt tokens before cost calc.
_PROJECTION_SAFETY = 1.20


class CostCapExceeded(Exception):
    """Raised when a projected or actual cost exceeds the configured cap."""


def _rates_for(model: str) -> dict[str, Any]:
    table = _load_pricing()
    if model in table:
        return table[model]
    family = next((f for f in _FAMILIES if f in model), None)
    pool = {k: v for k, v in table.items() if family and family in k} or table
    fallback = max(pool, key=lambda k: pool[k]["input"] + pool[k]["output"])
    logger.warning(
        "no pricing for model %r in %s; using %r rates (most expensive %s match)",
        model,
        _PRICING_PATH.name,
        fallback,
        family or "overall",
    )
    return table[fallback]


def _effective_rates(rates: dict[str, Any], prompt_tokens: float) -> dict[str, Any]:
    long_ctx = rates.get("long_context")
    if long_ctx and prompt_tokens > long_ctx["threshold_prompt_tokens"]:
        return long_ctx
    return rates


def compute_cost(usage: dict[str, Any], model: str) -> float:
    """Compute USD cost from a Fuel iX response.usage dict.

    Reads `prompt_tokens`, `completion_tokens`, `cache_read_input_tokens`,
    `cache_creation_input_tokens`. The cached/creation token counts are subtracted
    from `prompt_tokens` to avoid double-counting.

    Returns 0.0 on empty usage.
    """
    prompt = usage.get("prompt_tokens", 0) or 0
    r = _effective_rates(_rates_for(model), prompt)
    completion = usage.get("completion_tokens", 0) or 0
    cache_read = usage.get("cache_read_input_tokens", 0) or 0
    cache_create = usage.get("cache_creation_input_tokens", 0) or 0

    # Uncached prompt tokens = total prompt - cached portions
    raw_uncached = prompt - cache_read - cache_create
    if raw_uncached < 0:
        logger.warning(
            "cache tokens (%d read + %d create) exceed prompt_tokens (%d) — response may be malformed; "
            "clamping uncached to 0",
            cache_read,
            cache_create,
            prompt,
        )
    uncached = max(raw_uncached, 0)

    cost = (
        uncached * r["input"]
        + cache_read * r["cache_read"]
        + cache_create * r["cache_create"]
        + completion * r["output"]
    ) / 1_000_000

    return round(cost, 6)


def project_cost(*, prompt_chars: int, model: str, max_output_tokens: int) -> float:
    """Pre-call cost estimate using char-to-token heuristic with safety buffer.

    Returns USD as an upper-bound estimate. Errs HIGH so the cap halts before
    a runaway-cost call rather than after.

    Assumes no cache hit (first-call worst case). Cache-aware projection happens
    in the runner layer where it knows the recipe's cache_transcript flag and
    whether the transcript was seen earlier in this run.
    """
    estimated_tokens = (prompt_chars / _CHARS_PER_TOKEN) * _PROJECTION_SAFETY
    r = _effective_rates(_rates_for(model), estimated_tokens)
    cost = (estimated_tokens * r["input"] + max_output_tokens * r["output"]) / 1_000_000
    return round(cost, 6)


def check_cap(*, projected: float, cap: float | None, label: str) -> None:
    """Raise CostCapExceeded if projected > cap. Pass-through if cap is None or projected <= cap."""
    if cap is None:
        return
    if projected > cap:
        raise CostCapExceeded(f"projected cost ${projected:.4f} exceeds cap ${cap:.2f} for {label}")

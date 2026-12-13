"""Resolve model class names (`haiku`, `sonnet`) to concrete model IDs.

Recipes name a class. `LLM_MODEL_<CLASS>` (e.g. LLM_MODEL_HAIKU) names the model
directly and needs nothing else. Otherwise the owner's global registry
(~/.claude/bin/model_registry.py, refreshed weekly from Fuel iX /v1/models) maps the
class to today's ID. No model
IDs live in this repo's code; pricing lives in config/model-pricing.yaml.
"""

from __future__ import annotations

import functools
import importlib.util
import os
import re
from pathlib import Path

_REGISTRY_ENV = "YT_NOTES_MODEL_REGISTRY_BIN"
_DEFAULT_REGISTRY = Path.home() / ".claude" / "bin" / "model_registry.py"
_CONCRETE_PREFIXES = ("claude-", "gemini-", "whisper", "gpt-")


class ModelResolutionError(RuntimeError):
    """A model class could not be resolved to a concrete ID."""


def _is_concrete(name: str) -> bool:
    return "-" in name and name.startswith(_CONCRETE_PREFIXES)


def _load_registry():
    path = Path(os.environ.get(_REGISTRY_ENV) or _DEFAULT_REGISTRY).expanduser()
    if not path.is_file():
        raise FileNotFoundError(path)
    spec = importlib.util.spec_from_file_location("_yt_notes_model_registry", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@functools.cache
def resolve_model(name: str) -> str:
    """Return a concrete model ID. Literal IDs pass through; classes go to the registry."""
    if _is_concrete(name):
        return name
    cls = name.strip().lower()
    own = os.environ.get(f"LLM_MODEL_{cls.upper()}", "").strip()
    if own:  # bring-your-own model: no registry needed
        return own
    try:
        registry = _load_registry()
        env_var = registry.load().get("env_overrides", {}).get(cls)
        if env_var and os.environ.get(env_var, "").strip():
            return os.environ[env_var].strip()
        return registry.resolve(cls, provider="fuelix")
    except Exception as exc:  # registry script, JSON, or class missing
        raise ModelResolutionError(
            f"cannot resolve model class {name!r}: {exc}. Install the model registry at "
            f"{_DEFAULT_REGISTRY} or set {_REGISTRY_ENV} to its path, or name the model "
            f'directly with LLM_MODEL_{cls.upper()} (see README, "Use your own LLM").'
        ) from exc


_DISPLAY_RE = re.compile(r"^claude-([a-z]+)-(\d+)-(\d+)(?:-\d{8})?$")


def display_name(model_id: str) -> str:
    """a dated ID becomes `Family X.Y`, e.g. `Sonnet 5.5`. Unknown shapes pass through."""
    m = _DISPLAY_RE.match(model_id)
    if not m:
        return model_id
    family, major, minor = m.groups()
    return f"{family.capitalize()} {major}.{minor}"


def class_label(model_class: str) -> str:
    """UI label for a class: `sonnet` -> `Sonnet 5.5`; `Sonnet` if it cannot be resolved."""
    try:
        return display_name(resolve_model(model_class))
    except ModelResolutionError:
        return model_class.capitalize()

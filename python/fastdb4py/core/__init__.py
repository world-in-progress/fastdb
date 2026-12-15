"""Lazy facade for the native SWIG core bindings.

Importing ``fastdb4py.core`` (including ``from fastdb4py.core import _payload_ext``)
does not import NumPy, ``_swig``, or ``_fastdb4py``. SWIG symbols are resolved
on first attribute access and require ``fastdb4py[numpy]``.
"""

from __future__ import annotations

import importlib
from types import ModuleType
from typing import Any

_NUMPY_INSTALL_ERROR = (
    "fastdb4py's SWIG core requires numpy. "
    "Install it with: pip install 'fastdb4py[numpy]'"
)

_SWIG_MODULE: ModuleType | None = None


def _require_numpy() -> None:
    try:
        import numpy  # noqa: F401
    except ImportError as exc:
        raise ImportError(_NUMPY_INSTALL_ERROR) from exc


def _load_swig() -> ModuleType:
    global _SWIG_MODULE
    if _SWIG_MODULE is None:
        _require_numpy()
        _SWIG_MODULE = importlib.import_module("._swig", __name__)
    return _SWIG_MODULE


def __getattr__(name: str) -> Any:
    if name == "__all__":
        module = _load_swig()
        exports = [attr for attr in vars(module) if not attr.startswith("_")]
        globals()["__all__"] = exports
        return exports
    if name == "_payload_ext" or (name.startswith("__") and name.endswith("__")):
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    if name == "_fastdb4py":
        _require_numpy()
        module = importlib.import_module("._fastdb4py", __name__)
        globals()[name] = module
        return module
    if name == "_swig":
        module = _load_swig()
        globals()[name] = module
        return module
    module = _load_swig()
    try:
        value = getattr(module, name)
    except AttributeError as exc:
        raise AttributeError(
            f"module {__name__!r} has no attribute {name!r}"
        ) from exc
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    names = set(globals())
    try:
        names.update(dir(_load_swig()))
    except ImportError:
        pass
    return sorted(names)

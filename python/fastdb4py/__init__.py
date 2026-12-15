"""fastdb4py — compact AoS record and object-graph storage."""

from __future__ import annotations

import importlib
from typing import Any

# Bind function exports that share names with submodules (feature/,
# materialize.py) eagerly so importing those submodules cannot shadow the
# callables on the package namespace. Both modules defer NumPy/SWIG imports
# until called.
from .decorator import feature
from .materialize import materialize

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    'BOOL': ('.type', 'BOOL'),
    'U8': ('.type', 'U8'),
    'U16': ('.type', 'U16'),
    'U32': ('.type', 'U32'),
    'I32': ('.type', 'I32'),
    'U8N': ('.type', 'U8N'),
    'U16N': ('.type', 'U16N'),
    'F32': ('.type', 'F32'),
    'F64': ('.type', 'F64'),
    'STR': ('.type', 'STR'),
    'WSTR': ('.type', 'WSTR'),
    'REF': ('.type', 'REF'),
    'BYTES': ('.type', 'BYTES'),
    'is_feature': ('.registry', 'is_feature'),
    'get_schema': ('.registry', 'get_schema'),
    'lookup_class': ('.registry', 'lookup_class'),
    'Layout': ('.layout', 'Layout'),
    'RecordEngine': ('.record_engine', 'RecordEngine'),
    'ObjectEngine': ('.object_engine', 'ObjectEngine'),
    'Table': ('.orm.table', 'Table'),
    'FastSerializer': ('.serializer', 'FastSerializer'),
    'FdbViewInvalidatedError': ('.view_owner', 'FdbViewInvalidatedError'),
    'FdbViewOwner': ('.view_owner', 'FdbViewOwner'),
    'FdbViewWriteError': ('.view_owner', 'FdbViewWriteError'),
    'invalidate': ('.view_owner', 'invalidate'),
    'StringColumn': ('.string_column', 'StringColumn'),
    'pack_utf8_column': ('.string_column', 'pack_utf8_column'),
}

__all__ = [
    'feature', 'is_feature', 'get_schema', 'lookup_class',
    'Layout', 'RecordEngine', 'ObjectEngine', 'Table', 'StringColumn',
    'FastSerializer', 'materialize', 'pack_utf8_column',
    'FdbViewInvalidatedError', 'FdbViewOwner', 'FdbViewWriteError', 'invalidate',
    'BOOL', 'U8', 'U16', 'U32', 'I32', 'U8N', 'U16N',
    'F32', 'F64', 'STR', 'WSTR', 'REF', 'BYTES',
]


def __getattr__(name: str) -> Any:
    if name == 'core':
        module = importlib.import_module('.core', __name__)
        globals()[name] = module
        return module
    target = _LAZY_EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attr_name = target
    try:
        module = importlib.import_module(module_name, __name__)
    except ModuleNotFoundError as exc:
        if exc.name == "numpy" or (exc.name or "").startswith("numpy."):
            raise ImportError(
                f"fastdb4py.{name} requires numpy. "
                "Install it with: pip install 'fastdb4py[numpy]'"
            ) from exc
        raise
    value = getattr(module, attr_name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))

"""Verify bare fastdb4py.payload and CLI run without NumPy or SWIG core."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

import pytest

try:
    import numpy as np
except ModuleNotFoundError:
    np = None


SPEC_DOCUMENT = {
    "schema": "fastdb.payload.v1",
    "profile": "record.v1",
    "entries": [
        {"id": "count", "cardinality": "one", "type": {"kind": "u32"}},
        {"id": "raw", "cardinality": "one", "type": {"kind": "bytes"}},
    ],
    "components": [],
}


def _run_python(script: str, *args: str) -> subprocess.CompletedProcess[str]:
    completed = subprocess.run(
        [sys.executable, "-c", script, *args],
        check=False,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert completed.returncode == 0, (
        f"subprocess exited with {completed.returncode}\n"
        f"stdout:\n{completed.stdout}\n"
        f"stderr:\n{completed.stderr}"
    )
    return completed


def test_payload_roundtrip_does_not_import_numpy_or_swig_core() -> None:
    script = """
import json
import sys

import fastdb4py
import fastdb4py.payload as payload_mod

spec_bytes = json.dumps(json.loads(sys.argv[1])).encode()
with payload_mod.CompiledSpec.compile(spec_bytes) as spec:
    with payload_mod.Builder.create(spec) as builder:
        builder.entry_begin(0, 1).value_u32(42)
        builder.entry_begin(1, 1).value_external_bytes(
            payload_mod.ExternalBytes(b"hello")
        )
        plan = builder.freeze()
    with plan, plan.execute(payload_mod.BuildPolicy.REQUIRE_DIRECT).payload as built:
        binary = built.binary_bytes()
    with payload_mod.Payload.open_copy(spec, binary) as copied:
        assert copied.entry_view(0).at(0).get_u32() == 42
        with copied.entry_view(1).at(0).acquire() as access:
            assert access.bytes() == b"hello"
    external = payload_mod.ExternalBytes(binary)
    with payload_mod.Payload.open_external(spec, external) as opened:
        with opened.memoryview() as view:
            assert bytes(view) == binary
        assert opened.entry_view(0).at(0).get_u32() == 42

assert "numpy" not in sys.modules
assert "fastdb4py.core._swig" not in sys.modules
assert "fastdb4py.core._fastdb4py" not in sys.modules
assert "fastdb4py.core._payload_ext" in sys.modules
"""
    _run_python(script, json.dumps(SPEC_DOCUMENT))


def test_payload_cli_and_numpy_errors_when_numpy_is_absent(tmp_path: Path) -> None:
    spec_path = tmp_path / "spec.json"
    spec_path.write_text(json.dumps(SPEC_DOCUMENT), encoding="utf-8")
    out_dir = tmp_path / "generated"

    script = """
import sys
from pathlib import Path

sys.modules["numpy"] = None

import fastdb4py
import fastdb4py.cli
import fastdb4py.core
import fastdb4py.payload as payload_mod

spec_path = Path(sys.argv[1])
out_dir = Path(sys.argv[2])

with payload_mod.CompiledSpec.compile(spec_path.read_bytes()) as spec:
    with payload_mod.Builder.create(spec) as builder:
        builder.entry_begin(0, 1).value_u32(7)
        builder.entry_begin(1, 1).value_bytes(b"bare")
        plan = builder.freeze()
    with plan, plan.execute(payload_mod.BuildPolicy.REQUIRE_DIRECT).payload as built:
        binary = built.binary_bytes()
    with payload_mod.Payload.open_external(spec, payload_mod.ExternalBytes(binary)) as opened:
        with opened.memoryview() as view:
            assert bytes(view) == binary
        assert opened.entry_view(0).at(0).get_u32() == 7

exit_code = fastdb4py.cli.main([
    "codegen",
    str(spec_path),
    "--target",
    "python",
    "--output",
    str(out_dir),
])
assert exit_code == 0
generated_files = [path for path in out_dir.rglob("*") if path.is_file()]
assert generated_files

for accessor in (
    lambda: fastdb4py.RecordEngine,
    lambda: fastdb4py.Table,
    lambda: fastdb4py.FastSerializer,
    lambda: fastdb4py.core.WxDatabase,
):
    try:
        accessor()
    except ImportError as exc:
        assert "fastdb4py[numpy]" in str(exc), str(exc)
    else:
        raise AssertionError("expected ImportError when numpy is unavailable")

assert "fastdb4py.core._swig" not in sys.modules
assert "fastdb4py.core._fastdb4py" not in sys.modules
"""
    _run_python(script, str(spec_path), str(out_dir))


def test_pure_python_exports_work_without_numpy() -> None:
    script = """
import sys

sys.modules["numpy"] = None

import fastdb4py

assert fastdb4py.U32 is not None
owner = fastdb4py.FdbViewOwner(checked=True, writeable=False)
assert owner.alive is True
assert fastdb4py.invalidate(owner) is None
assert owner.alive is False
assert "fastdb4py.core._swig" not in sys.modules
assert "fastdb4py.core._fastdb4py" not in sys.modules
"""
    _run_python(script)


def test_cold_core_attribute_and_star_import_without_numpy() -> None:
    script = """
import sys

sys.modules["numpy"] = None

import fastdb4py as fdb

core_mod = fdb.core
assert core_mod.__name__ == "fastdb4py.core"
assert "fastdb4py.core._swig" not in sys.modules
assert "fastdb4py.core._fastdb4py" not in sys.modules

try:
    exec("from fastdb4py.core import *", {})
except ImportError as exc:
    assert "fastdb4py[numpy]" in str(exc), str(exc)
else:
    raise AssertionError("expected ImportError on star import without numpy")
"""
    _run_python(script)


@pytest.mark.skipif(np is None, reason="numpy is not installed")
def test_materialize_and_feature_not_shadowed_and_core_star_import_with_numpy() -> None:
    script = """
import fastdb4py as fdb

@fdb.feature
class Point:
    x: fdb.F64

engine = fdb.RecordEngine.create()
engine.push(Point(x=3.5))
engine.combine()
table = engine.table(Point)

# Calling table.to_owned() imports fastdb4py.materialize internally before
# fdb.materialize is accessed; fdb.materialize must remain callable.
owned_via_table = table.to_owned()
assert len(owned_via_table) == 1 and owned_via_table[0].x == 3.5

owned_via_root = fdb.materialize(table)
assert len(owned_via_root) == 1 and owned_via_root[0].x == 3.5

# Cold fdb.core attribute and wildcard import expose SWIG symbols cleanly.
assert fdb.core.WxDatabase is not None
ns = {}
exec("from fastdb4py.core import *", ns)
assert "WxDatabase" in ns
assert "ftU8" in ns
assert "importlib" not in ns
assert "Any" not in ns
"""
    _run_python(script)

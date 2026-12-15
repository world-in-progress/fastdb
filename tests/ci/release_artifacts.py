#!/usr/bin/env python3
"""Build and verify immutable FastDB release inventories (no publication)."""

from __future__ import annotations

import argparse
from email.parser import BytesParser
import hashlib
import importlib.util
import json
import os
from pathlib import Path, PurePosixPath
import platform
import re
import shutil
import struct
import subprocess
import tarfile
import tempfile
import tomllib
import xml.etree.ElementTree as ET
import zipfile


ROOT = Path(os.environ.get("FASTDB_RELEASE_SOURCE", Path(__file__).resolve().parents[2])).resolve()
SCHEMA = "fastdb.release-manifest.v1"
FRAGMENT_SCHEMA = "fastdb.release-fragment.v1"
TARGETS = (
    "x86_64-unknown-linux-gnu",
    "aarch64-apple-darwin",
    "x86_64-pc-windows-msvc",
    "aarch64-pc-windows-msvc",
)
MACOS_TARGET = TARGETS[1]
WINDOWS_TARGET = TARGETS[2]
WINDOWS_ARM64_TARGET = TARGETS[3]
WINDOWS_TARGETS = {WINDOWS_TARGET, WINDOWS_ARM64_TARGET}
TARGET_MACHINES = {
    "x86_64-unknown-linux-gnu": frozenset({"x86_64"}),
    "aarch64-apple-darwin": frozenset({"arm64"}),
    # Windows reports AMD64 for the x86_64 MSVC target.
    "x86_64-pc-windows-msvc": frozenset({"amd64", "x86_64"}),
    "aarch64-pc-windows-msvc": frozenset({"arm64", "aarch64"}),
}
PYTHON_ABIS = ("cp310", "cp311", "cp312", "cp313", "cp314", "cp314t")
WHEEL_TARGETS = (*TARGETS, "aarch64-unknown-linux-gnu", "x86_64-apple-darwin")
PARTS = (
    "core-linux",
    "core-macos",
    "core-windows",
    "core-windows-arm64",
    "python",
    "typescript",
    "java",
)
MAVEN_GROUP = "io.github.world-in-progress"
MAVEN_ARTIFACT = "fastdb-java"
MAVEN_KINDS = {
    ".jar": "maven-jar",
    "-sources.jar": "maven-sources",
    "-javadoc.jar": "maven-javadoc",
    ".pom": "maven-pom",
}
JAVA_NATIVE_LIBRARIES = (
    "META-INF/native/linux-x86_64/libfastdb_java.so",
    "META-INF/native/macos-arm64/libfastdb_java.dylib",
    "META-INF/native/windows-x86_64/fastdb_java.dll",
)
# Wheel platform -> the release target it must be recorded under.
WHEEL_PLATFORM_TARGETS = {
    "manylinux_x86_64": "x86_64-unknown-linux-gnu",
    "manylinux_aarch64": "aarch64-unknown-linux-gnu",
    "macosx_arm64": "aarch64-apple-darwin",
    "macosx_x86_64": "x86_64-apple-darwin",
    "win_amd64": "x86_64-pc-windows-msvc",
    "win_arm64": "aarch64-pc-windows-msvc",
}
# NumPy's Windows ARM64 wheels start in the Python 3.11+ release line.
WHEEL_PYTHON_ABIS = {target: PYTHON_ABIS[1:] if target == WINDOWS_ARM64_TARGET else PYTHON_ABIS
                     for target in WHEEL_TARGETS}


class ReleaseError(RuntimeError):
    pass


def wheel_identity(name: str, version: str) -> tuple[str, str]:
    match = re.fullmatch(rf"fastdb4py-{re.escape(version)}-(cp\d+)-(cp\d+t?)-(.+)\.whl", name)
    if match is None:
        raise ReleaseError(f"Unexpected wheel name/version: {name}")
    python, abi, platforms = match.groups()
    if abi not in {python, python + "t"}:
        raise ReleaseError(f"Unexpected Python/ABI pair: {name}")
    identities = set()
    for tag in platforms.split("."):
        if tag in {"win_amd64", "win_arm64"}:
            identities.add(tag)
        elif linux := re.fullmatch(r"manylinux_2_(\d+)_(x86_64|aarch64)", tag):
            if int(linux[1]) > 28:
                raise ReleaseError(f"Wheel exceeds the manylinux 2_28 baseline: {name}")
            identities.add("manylinux_" + linux[2])
        elif macos := re.fullmatch(r"macosx_(\d+)_(\d+)_(arm64|x86_64)", tag):
            if (int(macos[1]), int(macos[2])) > (11, 0):
                raise ReleaseError(f"Wheel exceeds the macOS 11 deployment target: {name}")
            identities.add("macosx_" + macos[3])
        else:
            raise ReleaseError(f"Unexpected wheel platform (manylinux must be 2_28): {name}")
    if len(identities) != 1:
        raise ReleaseError(f"Mixed wheel architectures/platforms: {name}")
    identity = identities.pop()
    if identity.startswith("manylinux_") and f"manylinux_2_28_{identity[10:]}" not in platforms.split("."):
        raise ReleaseError(f"Wheel omits the manylinux 2_28 tag: {name}")
    return abi, identity


def digest(path: Path) -> str:
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def check_windows_binary(data: bytes, target: str, name: str) -> None:
    machine = {WINDOWS_TARGET: 0x8664, WINDOWS_ARM64_TARGET: 0xAA64}[target]
    if len(data) >= 64 and data[:2] == b"MZ":
        offset = struct.unpack_from("<I", data, 0x3C)[0]
        if (offset + 6 <= len(data) and data[offset:offset + 4] == b"PE\0\0"
                and struct.unpack_from("<H", data, offset + 4)[0] == machine):
            return
    raise ReleaseError(f"Windows binary architecture does not match {target}: {name}")


def source_sha() -> str:
    tracked = subprocess.check_output(["git", "diff", "--name-only", "HEAD", "-z"], cwd=ROOT).split(b"\0")
    untracked = subprocess.check_output(["git", "ls-files", "--others", "--exclude-standard", "-z"], cwd=ROOT).split(b"\0")
    output_roots = {"build", "dist", "wheelhouse", "release-parts", "release", "stage"}
    unexpected = [path.decode("utf-8") for path in untracked if path and Path(path.decode("utf-8")).parts[0] not in output_roots]
    if any(tracked) or unexpected:
        raise ReleaseError("Release source must be committed and clean; generated output directories do not permit tracked source changes")
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()


def java_version() -> str | None:
    namespaces = {"pom": "http://maven.apache.org/POM/4.0.0"}
    try:
        pom = ET.parse(ROOT / "bindings/java/pom.xml")
    except ET.ParseError as error:
        raise ReleaseError(f"Invalid Java POM: {error}") from error
    group = pom.findtext("pom:groupId", namespaces=namespaces)
    artifact = pom.findtext("pom:artifactId", namespaces=namespaces)
    if (group, artifact) != (MAVEN_GROUP, MAVEN_ARTIFACT):
        raise ReleaseError(f"Java POM coordinates must be {MAVEN_GROUP}:{MAVEN_ARTIFACT}")
    return pom.findtext("pom:version", namespaces=namespaces)


def version(*, include_java: bool = True) -> str:
    python = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    versions = [python, json.loads((ROOT / "ts/fastdb4ts/package.json").read_text())["version"]]
    versions.extend(tomllib.loads((ROOT / f"bindings/rust/{name}/Cargo.toml").read_text())["package"]["version"] for name in ("fastdb", "fastdb-sys"))
    if include_java:
        versions.append(java_version())
    if any(value != python for value in versions) or re.fullmatch(r"\d+\.\d+\.\d+", python) is None:
        raise ReleaseError(f"Release package versions must match: {versions}")
    return python


def write_json(path: Path, document: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, sort_keys=True, indent=2) + "\n", encoding="utf-8")


def file_record(path: Path, *, kind: str, target: str | None = None) -> dict:
    return {"name": path.name, "kind": kind, "target": target, "bytes": path.stat().st_size, "sha256": digest(path)}


def compiler_identity(build_dir: Path, *, msvc: bool = False) -> str:
    if not msvc:
        return subprocess.check_output(["c++", "--version"], text=True).strip()
    # MSVC cl has no --version flag; use the compiler identity CMake recorded
    # during configure instead of inventing or approximating one.
    caches = sorted(build_dir.glob("CMakeFiles/*/CMakeCXXCompiler.cmake"))
    if len(caches) != 1:
        raise ReleaseError(
            f"Windows Core bundle requires exactly one CMakeCXXCompiler.cmake record, found {len(caches)}"
        )
    contents = caches[0].read_text(encoding="utf-8")
    fields = {}
    for key in ("CMAKE_CXX_COMPILER", "CMAKE_CXX_COMPILER_ID", "CMAKE_CXX_COMPILER_VERSION"):
        match = re.search(rf'set\({key} "([^"]+)"\)', contents)
        if match is None:
            raise ReleaseError(f"Windows CMake compiler record omits {key}")
        fields[key] = match.group(1)
    return f"{fields['CMAKE_CXX_COMPILER_ID']} {fields['CMAKE_CXX_COMPILER_VERSION']} {fields['CMAKE_CXX_COMPILER']}"


def make_core(build_dir: Path, output: Path, target: str) -> None:
    from check_rust_payload_package import locate_system_library

    if platform.machine().lower() not in TARGET_MACHINES[target]:
        raise ReleaseError(
            f"Target {target} requires a native {sorted(TARGET_MACHINES[target])} builder; found {platform.machine()!r}"
        )
    commit = source_sha()
    marker = json.loads((build_dir / "release-build-source.json").read_text())
    if marker != {"source_sha": commit, "source_root": str(ROOT.resolve())}:
        raise ReleaseError("Core build directory was not initialized from this exact committed source")
    output.mkdir(parents=True, exist_ok=True)
    library = locate_system_library(build_dir)
    release_version = version()
    runtime_library = None
    if target in WINDOWS_TARGETS:
        # Rust system linkage consumes fastdb.lib while the process loads
        # fastdb.dll; a Windows Core bundle without both halves is unusable.
        runtime_library = library.with_suffix(".dll")
        if not runtime_library.is_file():
            raise ReleaseError(
                f"Windows Core bundle requires {runtime_library.name} beside the import library {library.name}"
            )
        check_windows_binary(runtime_library.read_bytes(), target, runtime_library.name)
    with tempfile.TemporaryDirectory(prefix="fastdb-core-release-") as directory:
        bundle = Path(directory)
        (bundle / "include").mkdir()
        (bundle / "lib").mkdir()
        for header in ("fastdb_payload.h", "fastdb_payload.hpp"):
            shutil.copy2(ROOT / "fastcarto/fastdb/include" / header, bundle / "include" / header)
        shutil.copy2(library, bundle / "lib" / library.name)
        if runtime_library is not None:
            shutil.copy2(runtime_library, bundle / "lib" / runtime_library.name)
        shutil.copy2(ROOT / "LICENSE", bundle / "LICENSE")
        shutil.copy2(ROOT / "THIRD_PARTY_NOTICES.txt", bundle / "THIRD_PARTY_NOTICES.txt")
        for dependency in ("yyjson", "double-conversion", "picosha2"):
            destination = bundle / "licenses" / dependency
            destination.mkdir(parents=True)
            for filename in ("LICENSE", "UPSTREAM.md"):
                shutil.copy2(ROOT / "fastcarto/lib" / dependency / filename, destination / filename)
        # Preserve the original embedded notices of the legacy libraries linked
        # into libfastdb, with exact source paths and an immutable source URL.
        for dependency in ("gaiageo", "clipper"):
            source_root = ROOT / "fastcarto/lib" / dependency
            notices = []
            for source in sorted(source_root.rglob("*")):
                if source.is_file() and source.suffix in {".c", ".cpp", ".h", ".hpp", ".inl"}:
                    contents = source.read_text(encoding="utf-8", errors="replace")
                    comment = re.search(r"/\*.*?\*/", contents, re.DOTALL)
                    if comment and re.search(r"copyright|license", comment.group(), re.IGNORECASE):
                        notices.append(source.relative_to(ROOT).as_posix() + "\n" + comment.group())
            if not notices:
                raise ReleaseError(f"Missing vendored license notices: {dependency}")
            destination = bundle / "licenses" / dependency
            destination.mkdir(parents=True)
            (destination / "NOTICES.txt").write_text("\n\n".join(notices) + "\n", encoding="utf-8")
            (destination / "UPSTREAM.txt").write_text(f"Retained source: https://github.com/world-in-progress/fastdb/tree/{source_sha()}/fastcarto/lib/{dependency}\n", encoding="utf-8")
        members = [file for file in sorted(bundle.rglob("*")) if file.is_file()]
        manifest = {
            "schema": "fastdb.core-bundle.v1", "version": release_version,
            "source_sha": source_sha(), "target": target,
            "platform": platform.platform(), "libc": list(platform.libc_ver()),
            "macos_deployment_target": os.environ.get("MACOSX_DEPLOYMENT_TARGET") if target == MACOS_TARGET else None,
            "compiler": compiler_identity(build_dir, msvc=target in WINDOWS_TARGETS),
            "link_mode": "system", "system_lib_dir": "<absolute bundle path>/lib",
            "abi": "fdb_payload_v1", "abi_symbol_count": 118,
            "files": [{"path": file.relative_to(bundle).as_posix(), "bytes": file.stat().st_size, "sha256": digest(file)} for file in members],
        }
        if runtime_library is not None:
            manifest["windows_import_library"] = (bundle / "lib" / library.name).relative_to(bundle).as_posix()
            manifest["windows_runtime_dll"] = (bundle / "lib" / runtime_library.name).relative_to(bundle).as_posix()
        write_json(bundle / "manifest.json", manifest)
        destination = output / f"fastdb-core-{release_version}-{target}.tar.gz"
        with tarfile.open(destination, "w:gz") as archive:
            for member in sorted(bundle.rglob("*")):
                archive.add(member, arcname=member.relative_to(bundle).as_posix(), recursive=False)


def required_wheel_extensions(source: Path | None = None) -> tuple[str, ...]:
    root = ROOT if source is None else source
    if (root / "fastcarto/fastdb/python/payload_py_ext.cpp").is_file():
        return ("_fastdb4py", "_payload_ext")
    return ("_fastdb4py",)


def requires_optional_numpy_layout(source: Path | None = None) -> bool:
    root = ROOT if source is None else source
    return (root / "python/fastdb4py/core/__init__.py").is_file()


_PACKAGE_INVENTORY_MODULE = None


def _package_inventory_module():
    global _PACKAGE_INVENTORY_MODULE
    if _PACKAGE_INVENTORY_MODULE is None:
        module_path = Path(__file__).resolve().parents[2] / "tools/check_python_package_inventory.py"
        spec = importlib.util.spec_from_file_location("_fastdb_package_inventory", module_path)
        if spec is None or spec.loader is None:
            raise ReleaseError(f"Unable to load package inventory checker: {module_path}")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _PACKAGE_INVENTORY_MODULE = module
    return _PACKAGE_INVENTORY_MODULE


def check_optional_numpy_distribution_metadata(
    data: bytes,
    name: str,
    source: Path | None = None,
) -> None:
    if not requires_optional_numpy_layout(source):
        return
    inventory = _package_inventory_module()
    try:
        inventory.check_optional_numpy_metadata(data, name)
    except inventory.CheckError as error:
        raise ReleaseError(str(error)) from error


def check_wheel_extensions(
    archive: zipfile.ZipFile,
    wheel_platform: str,
    name: str,
    source: Path | None = None,
) -> None:
    is_windows = wheel_platform.startswith("win_")
    suffix = ".pyd" if is_windows else ".so"
    raw_names = set(archive.namelist())
    members = [PurePosixPath(member) for member in raw_names]
    for module in required_wheel_extensions(source):
        matches = [
            member.as_posix()
            for member in members
            if member.parent.as_posix() == "fastdb4py/core"
            and member.name.startswith(f"{module}.")
            and member.name.endswith(suffix)
        ]
        if len(matches) != 1:
            raise ReleaseError(
                f"Wheel requires exactly one native extension fastdb4py/core/{module}.*{suffix}: {name}"
            )
        if is_windows:
            check_windows_binary(archive.read(matches[0]), WHEEL_PLATFORM_TARGETS[wheel_platform], name)
    if requires_optional_numpy_layout(source):
        for required_py in ("fastdb4py/core/__init__.py", "fastdb4py/core/_swig.py"):
            if required_py not in raw_names:
                raise ReleaseError(f"Wheel omits required lazy core module {required_py}: {name}")


def inspect_wheel(path: Path, release_version: str) -> str:
    # Check repaired wheel identity separately from the source-wheel inventory gate.
    # auditwheel/delocate may legitimately add dependency libraries to this archive.
    with zipfile.ZipFile(path) as archive:
        metadata = [name for name in archive.namelist() if name.endswith(".dist-info/METADATA")]
        if len(metadata) != 1:
            raise ReleaseError(f"Invalid wheel metadata: {path.name}")
        metadata_bytes = archive.read(metadata[0])
        info = BytesParser().parsebytes(metadata_bytes)
        if info["Name"] != "fastdb4py" or info["Version"] != release_version:
            raise ReleaseError(f"Unexpected wheel identity: {path.name}")
        license_directory = str(PurePosixPath(metadata[0]).parent / "licenses")
        for filename in ("LICENSE", "THIRD_PARTY_NOTICES.txt"):
            member = f"{license_directory}/{filename}"
            if member not in archive.namelist() or archive.read(member) != (ROOT / filename).read_bytes():
                raise ReleaseError(f"Wheel does not retain original {filename}: {path.name}")
        if not any(name.startswith("fastdb4py/payload/") for name in archive.namelist()):
            raise ReleaseError(f"Wheel omits the portable payload API: {path.name}")
        wheel_platform = path.stem.rsplit("-", 1)[-1]
        check_wheel_extensions(archive, wheel_platform, path.name)
        check_optional_numpy_distribution_metadata(metadata_bytes, path.name)
    pieces = path.stem.split("-")
    return "cp314t" if pieces[-2] == "cp314t" else pieces[-3]


def maven_files(release_version: str) -> dict[str, str]:
    return {f"{MAVEN_ARTIFACT}-{release_version}{suffix}": kind for suffix, kind in MAVEN_KINDS.items()}


def check_elf_x86_64_binary(data: bytes, label: str) -> None:
    if len(data) < 20 or data[:4] != b"\x7fELF" or data[4] != 2 or data[5] != 1:
        raise ReleaseError(f"Expected a 64-bit little-endian ELF binary: {label}")
    machine = struct.unpack_from("<H", data, 18)[0]
    if machine != 62:
        raise ReleaseError(f"Unexpected ELF binary architecture 0x{machine:04x} for Linux x86_64: {label}")


def check_macho_arm64_binary(data: bytes, label: str) -> None:
    if len(data) < 8 or data[:4] != b"\xcf\xfa\xed\xfe":
        raise ReleaseError(f"Expected a 64-bit little-endian Mach-O binary: {label}")
    cputype = struct.unpack_from("<I", data, 4)[0]
    if cputype != 0x0100000C:
        raise ReleaseError(f"Unexpected Mach-O binary architecture 0x{cputype:08x} for macOS arm64: {label}")


def inspect_java_jar(path: Path, release_version: str) -> None:
    if path.name != f"{MAVEN_ARTIFACT}-{release_version}.jar":
        raise ReleaseError(f"Unexpected main JAR name/version: {path.name}")
    required = (
        "io/fastdb/payload/CompiledSpec.class",
        "META-INF/LICENSE",
        "META-INF/THIRD_PARTY_NOTICES.txt",
        *JAVA_NATIVE_LIBRARIES,
    )
    try:
        with zipfile.ZipFile(path) as archive:
            members = archive.namelist()
            for member in required:
                if members.count(member) != 1 or not archive.getinfo(member).file_size:
                    raise ReleaseError(f"JAR requires exactly one nonempty {member}: {path.name}")
            for filename in ("LICENSE", "THIRD_PARTY_NOTICES.txt"):
                if archive.read(f"META-INF/{filename}") != (ROOT / filename).read_bytes():
                    raise ReleaseError(f"JAR does not retain original {filename}: {path.name}")
            linux_so, macos_dylib, windows_dll = JAVA_NATIVE_LIBRARIES
            check_elf_x86_64_binary(archive.read(linux_so), f"{path.name}/{linux_so}")
            check_macho_arm64_binary(archive.read(macos_dylib), f"{path.name}/{macos_dylib}")
            check_windows_binary(archive.read(windows_dll), WINDOWS_TARGET, f"{path.name}/{windows_dll}")
    except zipfile.BadZipFile as error:
        raise ReleaseError(f"Invalid JAR: {path.name}") from error


def inspect_java_companion_jar(path: Path, release_version: str, kind: str) -> None:
    suffix = "-sources.jar" if kind == "maven-sources" else "-javadoc.jar"
    if path.name != f"{MAVEN_ARTIFACT}-{release_version}{suffix}":
        raise ReleaseError(f"Unexpected {kind} JAR name/version: {path.name}")
    required = (
        ("io/fastdb/payload/CompiledSpec.java", "META-INF/LICENSE", "META-INF/THIRD_PARTY_NOTICES.txt")
        if kind == "maven-sources"
        else ("index.html",)
    )
    try:
        with zipfile.ZipFile(path) as archive:
            members = archive.namelist()
            if any(member.startswith("META-INF/native/") for member in members):
                raise ReleaseError(f"Companion JAR must not bundle native libraries: {path.name}")
            for member in required:
                if members.count(member) != 1 or not archive.getinfo(member).file_size:
                    raise ReleaseError(f"JAR requires exactly one nonempty {member}: {path.name}")
            if kind == "maven-sources":
                for filename in ("LICENSE", "THIRD_PARTY_NOTICES.txt"):
                    if archive.read(f"META-INF/{filename}") != (ROOT / filename).read_bytes():
                        raise ReleaseError(f"Sources JAR does not retain original {filename}: {path.name}")
    except zipfile.BadZipFile as error:
        raise ReleaseError(f"Invalid JAR: {path.name}") from error


def record_part(output: Path, part: str, target: str | None) -> None:
    # Python-only artifact reuse can target releases that predate the POM.
    # Candidate assembly still checks the version of every ecosystem.
    release_version = version(include_java=part != "python")
    java_files = maven_files(release_version)
    records = []
    for path in sorted(output.iterdir()):
        if not path.is_file() or path.suffix == ".json":
            continue
        if part == "java":
            kind = java_files.get(path.name)
            if kind is None:
                raise ReleaseError(f"Unexpected Java release artifact: {path.name}")
            if kind == "maven-jar":
                inspect_java_jar(path, release_version)
            elif kind in ("maven-sources", "maven-javadoc"):
                inspect_java_companion_jar(path, release_version, kind)
            if kind == "maven-pom" and path.read_bytes() != (ROOT / "bindings/java/pom.xml").read_bytes():
                raise ReleaseError(f"Release POM differs from the source POM: {path.name}")
            item = file_record(path, kind=kind)
        elif path.name.endswith(".whl"):
            abi = inspect_wheel(path, release_version)
            if part == "python":
                target = wheel_platform_target(path.name)
            item = file_record(path, kind="python-wheel", target=target)
            item["python_abi"] = abi
        elif path.name.startswith("fastdb-core-") and path.name.endswith(".tar.gz"):
            if path.name != f"fastdb-core-{release_version}-{target}.tar.gz":
                raise ReleaseError(f"Core bundle name does not match its recorded target {target}: {path.name}")
            item = file_record(path, kind="core-bundle", target=target)
        elif path.name.endswith(".crate"):
            item = file_record(path, kind="rust-crate")
        elif path.name == f"fastdb4py-{release_version}.tar.gz":
            item = file_record(path, kind="python-sdist")
        elif path.name == f"fastdb4ts-{release_version}.tgz":
            item = file_record(path, kind="typescript-package", target="wasm32")
        else:
            raise ReleaseError(f"Unexpected release artifact: {path.name}")
        records.append(item)
    if not records:
        raise ReleaseError(f"Release part is empty: {part}")
    write_json(output / f"{part}.json", {
        "schema": FRAGMENT_SCHEMA, "part": part, "version": release_version,
        "source_sha": source_sha(), "artifacts": records,
    })


def wheel_platform_target(name: str) -> str:
    _, platform = wheel_identity(name, name.split("-")[1])
    return WHEEL_PLATFORM_TARGETS[platform]


def check_complete(records: list[dict], release_version: str) -> None:
    java_files = maven_files(release_version)
    expected_fixed = {
        *(f"fastdb-core-{release_version}-{target}.tar.gz" for target in TARGETS),
        f"fastdb-sys-{release_version}.crate", f"fastdb-{release_version}.crate",
        f"fastdb4py-{release_version}.tar.gz", f"fastdb4ts-{release_version}.tgz",
        *java_files,
    }
    fixed = {item["name"] for item in records if item["kind"] != "python-wheel"}
    if fixed != expected_fixed:
        raise ReleaseError(f"Incomplete fixed release artifacts: {fixed ^ expected_fixed}")
    actual_java = {item["name"]: item["kind"] for item in records if item["kind"] in MAVEN_KINDS.values()}
    if actual_java != java_files:
        raise ReleaseError("Maven artifact names and kinds must match the release inventory")
    for item in records:
        if item["kind"] != "python-wheel":
            continue
        # Do not trust the fragment's version/ABI declaration over its filename.
        abi, _ = wheel_identity(item["name"], release_version)
        if item["python_abi"] != abi:
            raise ReleaseError(f"Python ABI differs from the wheel filename: {item['name']}")
        if item["target"] != wheel_platform_target(item["name"]):
            raise ReleaseError(
                f"Mistagged Python wheel recorded under {item['target']}: {item['name']}"
            )
    for target in WHEEL_TARGETS:
        wheels = [item for item in records if item["kind"] == "python-wheel" and item["target"] == target]
        if sorted(item["python_abi"] for item in wheels) != sorted(WHEEL_PYTHON_ABIS[target]):
            raise ReleaseError(f"Incomplete Python ABI wheel set for {target}")


def assemble(input_dir: Path, output: Path) -> None:
    release_version = version()
    commit = source_sha()
    output.mkdir(parents=True, exist_ok=True)
    parts = {}
    records = []
    for path in sorted(input_dir.rglob("*.json")):
        document = json.loads(path.read_text())
        if document.get("schema") != FRAGMENT_SCHEMA:
            raise ReleaseError(f"Unknown fragment: {path}")
        part = document["part"]
        if part in parts or part not in PARTS:
            raise ReleaseError(f"Duplicate or unknown release part: {part}")
        if document["source_sha"] != commit or document["version"] != release_version:
            raise ReleaseError(f"Mixed source/version release part: {part}")
        parts[part] = digest(path)
        for item in document["artifacts"]:
            filename = item["name"]
            if PurePosixPath(filename).name != filename or "\\" in filename:
                raise ReleaseError("Artifact name must be a filename")
            source = path.parent / filename
            if source.is_symlink() or digest(source) != item["sha256"] or source.stat().st_size != item["bytes"]:
                raise ReleaseError(f"Artifact content mismatch: {filename}")
            if (output / filename).exists():
                raise ReleaseError(f"Duplicate artifact: {filename}")
            shutil.copy2(source, output / filename)
            records.append(item)
    if set(parts) != set(PARTS):
        raise ReleaseError(f"Incomplete release parts: {set(parts) ^ set(PARTS)}")
    check_complete(records, release_version)
    write_json(output / "release-manifest.json", {
        "schema": SCHEMA, "version": release_version, "source_sha": commit,
        "repository": os.environ.get("GITHUB_REPOSITORY", "world-in-progress/fastdb"),
        "build_run_id": os.environ.get("GITHUB_RUN_ID"),
        "build_run_attempt": os.environ.get("GITHUB_RUN_ATTEMPT"),
        "parts": parts, "artifacts": sorted(records, key=lambda item: item["name"]),
        "reproducibility": "Artifact identity is exact; independent native byte reproducibility is not claimed.",
    })


def verify(directory: Path, commit: str) -> dict:
    document = json.loads((directory / "release-manifest.json").read_text())
    if document.get("schema") != SCHEMA or document.get("source_sha") != commit:
        raise ReleaseError("Release manifest schema or source SHA mismatch")
    records = document["artifacts"]
    names = [item["name"] for item in records]
    if len(set(names)) != len(names):
        raise ReleaseError("Release manifest contains duplicate artifacts")
    for item in records:
        filename = item["name"]
        if PurePosixPath(filename).name != filename or "\\" in filename:
            raise ReleaseError("Artifact name must be a filename")
        artifact = directory / filename
        if artifact.is_symlink() or digest(artifact) != item["sha256"] or artifact.stat().st_size != item["bytes"]:
            raise ReleaseError(f"Release artifact mismatch: {filename}")
    check_complete(records, document["version"])
    if {path.name for path in directory.iterdir()} != {*names, "release-manifest.json"}:
        raise ReleaseError("Release directory contains unrecorded files")
    return document


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("version")
    start = sub.add_parser("start-native")
    start.add_argument("--build-dir", type=Path, required=True)
    core = sub.add_parser("core")
    core.add_argument("--build-dir", type=Path, required=True)
    core.add_argument("--output", type=Path, required=True)
    core.add_argument("--target", choices=TARGETS, required=True)
    part = sub.add_parser("record")
    part.add_argument("--output", type=Path, required=True)
    part.add_argument("--part", choices=PARTS, required=True)
    part.add_argument("--target", choices=TARGETS)
    assembly = sub.add_parser("assemble")
    assembly.add_argument("--input", type=Path, required=True)
    assembly.add_argument("--output", type=Path, required=True)
    check = sub.add_parser("verify")
    check.add_argument("--directory", type=Path, required=True)
    check.add_argument("--source-sha", required=True)
    args = parser.parse_args()
    if args.command == "version":
        source_sha()
        print(version())
    elif args.command == "start-native":
        commit = source_sha()
        args.build_dir.mkdir(parents=True, exist_ok=False)
        write_json(args.build_dir / "release-build-source.json", {"source_sha": commit, "source_root": str(ROOT.resolve())})
    elif args.command == "core":
        make_core(args.build_dir, args.output, args.target)
    elif args.command == "record":
        record_part(args.output, args.part, args.target)
    elif args.command == "assemble":
        assemble(args.input, args.output)
    else:
        verify(args.directory, args.source_sha)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ReleaseError, OSError, ValueError) as error:
        raise SystemExit(str(error)) from error

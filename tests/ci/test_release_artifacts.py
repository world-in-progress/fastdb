#!/usr/bin/env python3
from __future__ import annotations

import json
import shutil
import struct
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile
from unittest.mock import patch

import release_artifacts as release


def elf_x86_64_image(machine=62):
    header = bytearray(64)
    header[:4] = b"\x7fELF"
    header[4] = 2
    header[5] = 1
    struct.pack_into("<H", header, 18, machine)
    return bytes(header)


def macho_arm64_image(cputype=0x0100000C):
    header = bytearray(32)
    header[:4] = b"\xcf\xfa\xed\xfe"
    struct.pack_into("<I", header, 4, cputype)
    return bytes(header)


def windows_image(machine=0x8664):
    header = bytearray(134)
    header[:2] = b"MZ"
    struct.pack_into("<I", header, 0x3C, 128)
    header[128:132] = b"PE\0\0"
    struct.pack_into("<H", header, 132, machine)
    return bytes(header)


class ReleaseInventoryTests(unittest.TestCase):
    def test_release_version_requires_the_java_coordinates_and_version(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ("pyproject.toml", "ts/fastdb4ts/package.json", "bindings/rust/fastdb/Cargo.toml",
                         "bindings/rust/fastdb-sys/Cargo.toml"):
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(release.ROOT / name, path)
            pom = root / "bindings/java/pom.xml"
            pom.parent.mkdir(parents=True)
            original = (release.ROOT / "bindings/java/pom.xml").read_text()
            with patch.object(release, "ROOT", root):
                self.assertEqual(release.version(include_java=False), "0.4.1")
                pom.write_text(original)
                self.assertEqual(release.version(), "0.4.1")
                for bad, message in (
                    (original.replace("io.github.world-in-progress", "example"), "POM coordinates"),
                    (original.replace("<artifactId>fastdb-java", "<artifactId>other"), "POM coordinates"),
                    (original.replace("<version>0.4.1", "<version>0.4.2"), "versions must match"),
                    ("<invalid", "Invalid Java POM"),
                ):
                    pom.write_text(bad)
                    with self.subTest(message=message), self.assertRaisesRegex(release.ReleaseError, message):
                        release.version()

    def java_members(self):
        return {
            "io/fastdb/payload/CompiledSpec.class": b"java class",
            "META-INF/LICENSE": (release.ROOT / "LICENSE").read_bytes(),
            "META-INF/THIRD_PARTY_NOTICES.txt": (release.ROOT / "THIRD_PARTY_NOTICES.txt").read_bytes(),
            "META-INF/native/linux-x86_64/libfastdb_java.so": elf_x86_64_image(),
            "META-INF/native/macos-arm64/libfastdb_java.dylib": macho_arm64_image(),
            "META-INF/native/windows-x86_64/fastdb_java.dll": windows_image(),
        }

    def java_sources_members(self):
        return {
            "io/fastdb/payload/CompiledSpec.java": b"package io.fastdb.payload;",
            "META-INF/LICENSE": (release.ROOT / "LICENSE").read_bytes(),
            "META-INF/THIRD_PARTY_NOTICES.txt": (release.ROOT / "THIRD_PARTY_NOTICES.txt").read_bytes(),
        }

    def java_javadoc_members(self):
        return {
            "index.html": b"<!doctype html><title>FastDB Java</title>",
        }

    def test_main_jar_requires_class_notices_and_all_native_libraries(self):
        with tempfile.TemporaryDirectory() as directory:
            jar = Path(directory) / "fastdb-java-0.4.1.jar"
            members = self.java_members()
            for missing in (None, *members):
                with zipfile.ZipFile(jar, "w") as archive:
                    for name, contents in members.items():
                        if name != missing:
                            archive.writestr(name, contents)
                if missing is None:
                    release.inspect_java_jar(jar, "0.4.1")
                    with self.assertRaisesRegex(release.ReleaseError, "JAR name/version"):
                        release.inspect_java_jar(jar, "0.4.2")
                else:
                    with self.subTest(missing=missing), self.assertRaisesRegex(release.ReleaseError, missing):
                        release.inspect_java_jar(jar, "0.4.1")
            for name, contents, message in (
                ("META-INF/LICENSE", b"rewritten", "original LICENSE"),
                ("META-INF/THIRD_PARTY_NOTICES.txt", b"rewritten", "original THIRD_PARTY_NOTICES"),
                ("META-INF/native/linux-x86_64/libfastdb_java.so", b"not elf", "ELF binary"),
                ("META-INF/native/linux-x86_64/libfastdb_java.so", elf_x86_64_image(183), "ELF binary architecture"),
                ("META-INF/native/macos-arm64/libfastdb_java.dylib", b"not macho", "Mach-O binary"),
                ("META-INF/native/macos-arm64/libfastdb_java.dylib", macho_arm64_image(0x01000007), "Mach-O binary architecture"),
                ("META-INF/native/windows-x86_64/fastdb_java.dll", windows_image(0xAA64), "binary architecture"),
            ):
                with zipfile.ZipFile(jar, "w") as archive:
                    for member, value in {**members, name: contents}.items():
                        archive.writestr(member, value)
                with self.subTest(member=name), self.assertRaisesRegex(release.ReleaseError, message):
                    release.inspect_java_jar(jar, "0.4.1")

    def test_java_fragment_preserves_original_pom_and_package_hashes(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            names = {
                "fastdb-java-0.4.1.jar": "maven-jar",
                "fastdb-java-0.4.1-sources.jar": "maven-sources",
                "fastdb-java-0.4.1-javadoc.jar": "maven-javadoc",
                "fastdb-java-0.4.1.pom": "maven-pom",
            }
            contents_by_kind = {
                "maven-jar": self.java_members(),
                "maven-sources": self.java_sources_members(),
                "maven-javadoc": self.java_javadoc_members(),
            }
            for name, kind in names.items():
                path = output / name
                if path.suffix == ".pom":
                    shutil.copyfile(release.ROOT / "bindings/java/pom.xml", path)
                else:
                    with zipfile.ZipFile(path, "w") as archive:
                        for member, contents in contents_by_kind[kind].items():
                            archive.writestr(member, contents)
            with patch.object(release, "source_sha", return_value="a" * 40):
                release.record_part(output, "java", None)
                fragment = json.loads((output / "java.json").read_text())
                self.assertEqual(fragment["source_sha"], "a" * 40)
                self.assertIn("java", release.PARTS)
                self.assertEqual({item["name"]: item["kind"] for item in fragment["artifacts"]}, names)
                self.assertTrue(all(item["sha256"] == release.digest(output / item["name"])
                                    for item in fragment["artifacts"]))
                with zipfile.ZipFile(output / "fastdb-java-0.4.1-sources.jar", "w") as archive:
                    for member, contents in {**self.java_sources_members(),
                                             "META-INF/native/linux-x86_64/libfastdb_java.so": elf_x86_64_image()}.items():
                        archive.writestr(member, contents)
                with self.assertRaisesRegex(release.ReleaseError, "must not bundle native"):
                    release.record_part(output, "java", None)
                with zipfile.ZipFile(output / "fastdb-java-0.4.1-sources.jar", "w") as archive:
                    archive.writestr("io/fastdb/payload/CompiledSpec.java", b"package io.fastdb.payload;")
                with self.assertRaisesRegex(release.ReleaseError, "META-INF/LICENSE"):
                    release.record_part(output, "java", None)
                with zipfile.ZipFile(output / "fastdb-java-0.4.1-sources.jar", "w") as archive:
                    for member, contents in self.java_sources_members().items():
                        archive.writestr(member, contents)
                with zipfile.ZipFile(output / "fastdb-java-0.4.1-javadoc.jar", "w") as archive:
                    archive.writestr("index.html", b"docs")
                    archive.writestr("META-INF/native/macos-arm64/libfastdb_java.dylib", macho_arm64_image())
                with self.assertRaisesRegex(release.ReleaseError, "must not bundle native"):
                    release.record_part(output, "java", None)
                with zipfile.ZipFile(output / "fastdb-java-0.4.1-javadoc.jar", "w") as archive:
                    for member, contents in self.java_javadoc_members().items():
                        archive.writestr(member, contents)
                (output / "fastdb-java-0.4.1.pom").write_text("<project/>")
                with self.assertRaisesRegex(release.ReleaseError, "differs from the source POM"):
                    release.record_part(output, "java", None)

    def test_repaired_wheel_preserves_license_texts(self):
        with tempfile.TemporaryDirectory() as directory:
            wheel = Path(directory) / "fastdb4py-0.2.0-cp312-cp312-manylinux_2_17_x86_64.whl"
            metadata = (
                "Name: fastdb4py\n"
                "Version: 0.2.0\n"
                "Provides-Extra: numpy\n"
                'Requires-Dist: numpy; extra == "numpy"\n'
            )
            for notice in (None, b"replaced original text", (release.ROOT / "THIRD_PARTY_NOTICES.txt").read_bytes()):
                with zipfile.ZipFile(wheel, "w") as archive:
                    archive.writestr("fastdb4py-0.2.0.dist-info/METADATA", metadata)
                    archive.writestr("fastdb4py/payload/__init__.py", "")
                    archive.writestr("fastdb4py/core/__init__.py", "")
                    archive.writestr("fastdb4py/core/_swig.py", "")
                    archive.writestr("fastdb4py/core/_fastdb4py.so", b"native fixture")
                    archive.writestr("fastdb4py/core/_payload_ext.so", b"native payload fixture")
                    archive.writestr("fastdb4py-0.2.0.dist-info/licenses/LICENSE", (release.ROOT / "LICENSE").read_bytes())
                    if notice is not None:
                        archive.writestr("fastdb4py-0.2.0.dist-info/licenses/THIRD_PARTY_NOTICES.txt", notice)
                if notice is None or notice == b"replaced original text":
                    with self.assertRaisesRegex(release.ReleaseError, "original THIRD_PARTY_NOTICES"):
                        release.inspect_wheel(wheel, "0.2.0")
                else:
                    self.assertEqual(release.inspect_wheel(wheel, "0.2.0"), "cp312")

            # Current 0.4.1+ source rejects wheels missing _swig.py or requiring numpy unconditionally.
            with zipfile.ZipFile(wheel, "w") as archive:
                archive.writestr("fastdb4py-0.2.0.dist-info/METADATA", metadata)
                archive.writestr("fastdb4py/payload/__init__.py", "")
                archive.writestr("fastdb4py/core/__init__.py", "")
                archive.writestr("fastdb4py/core/_fastdb4py.so", b"native fixture")
                archive.writestr("fastdb4py/core/_payload_ext.so", b"native payload fixture")
                archive.writestr("fastdb4py-0.2.0.dist-info/licenses/LICENSE", (release.ROOT / "LICENSE").read_bytes())
                archive.writestr("fastdb4py-0.2.0.dist-info/licenses/THIRD_PARTY_NOTICES.txt", (release.ROOT / "THIRD_PARTY_NOTICES.txt").read_bytes())
            with self.assertRaisesRegex(release.ReleaseError, "fastdb4py/core/_swig.py"):
                release.inspect_wheel(wheel, "0.2.0")

            with zipfile.ZipFile(wheel, "w") as archive:
                archive.writestr("fastdb4py-0.2.0.dist-info/METADATA", "Name: fastdb4py\nVersion: 0.2.0\nRequires-Dist: numpy\n")
                archive.writestr("fastdb4py/payload/__init__.py", "")
                archive.writestr("fastdb4py/core/__init__.py", "")
                archive.writestr("fastdb4py/core/_swig.py", "")
                archive.writestr("fastdb4py/core/_fastdb4py.so", b"native fixture")
                archive.writestr("fastdb4py/core/_payload_ext.so", b"native payload fixture")
                archive.writestr("fastdb4py-0.2.0.dist-info/licenses/LICENSE", (release.ROOT / "LICENSE").read_bytes())
                archive.writestr("fastdb4py-0.2.0.dist-info/licenses/THIRD_PARTY_NOTICES.txt", (release.ROOT / "THIRD_PARTY_NOTICES.txt").read_bytes())
            with self.assertRaisesRegex(release.ReleaseError, "Provides-Extra: numpy"):
                release.inspect_wheel(wheel, "0.2.0")

    def test_third_party_notice_matches_repository_originals(self):
        subprocess.run([
            sys.executable,
            str(release.ROOT / "tools/generate_third_party_notices.py"),
            "--check",
        ], check=True)

    def test_source_provenance_rejects_dirty_tracked_files_but_allows_wheelhouse(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            subprocess.run(["git", "init", "--quiet", str(root)], check=True)
            source = root / "source.cpp"
            source.write_text("tested source")
            subprocess.run(["git", "add", "source.cpp"], cwd=root, check=True)
            subprocess.run(["git", "-c", "user.name=Release Test", "-c", "user.email=release@example.invalid", "commit", "--quiet", "-m", "source"], cwd=root, check=True)
            (root / "wheelhouse").mkdir()
            (root / "wheelhouse/test.whl").write_bytes(b"build output")
            with patch.object(release, "ROOT", root):
                self.assertEqual(len(release.source_sha()), 40)
                source.write_text("uncommitted change")
                with self.assertRaisesRegex(release.ReleaseError, "committed and clean"):
                    release.source_sha()

    def test_core_bundle_retains_headers_licenses_and_hashed_inventory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            build = root / "build"
            build.mkdir()
            library = build / "libfastdb.so"
            library.write_bytes(b"tested native library")
            release.write_json(build / "release-build-source.json", {"source_sha": "a" * 40, "source_root": str(release.ROOT.resolve())})
            with patch.object(release, "source_sha", return_value="a" * 40), patch.object(release, "version", return_value="0.2.0"), patch.object(release.platform, "machine", return_value="x86_64"), patch.object(release.platform, "platform", return_value="Linux"), patch.object(release.platform, "libc_ver", return_value=("glibc", "2.39")), patch.object(release.subprocess, "check_output", return_value="compiler version"), patch("check_rust_payload_package.locate_system_library", return_value=library):
                release.make_core(build, root / "dist", release.TARGETS[0])
            with tarfile.open(root / "dist/fastdb-core-0.2.0-x86_64-unknown-linux-gnu.tar.gz") as archive:
                members = set(archive.getnames())
                for expected in ("LICENSE", "THIRD_PARTY_NOTICES.txt", "include/fastdb_payload.h", "include/fastdb_payload.hpp", "licenses/double-conversion/LICENSE", "licenses/yyjson/UPSTREAM.md", "licenses/picosha2/LICENSE", "licenses/clipper/NOTICES.txt", "licenses/gaiageo/NOTICES.txt"):
                    self.assertIn(expected, members)
                manifest = json.load(archive.extractfile("manifest.json"))
                self.assertEqual(manifest["abi_symbol_count"], 118)
                inventory = {item["path"] for item in manifest["files"]}
                self.assertIn("licenses/double-conversion/LICENSE", inventory)
                self.assertIn("include/fastdb_payload.hpp", inventory)

    def candidate(self, root: Path) -> dict:
        records = []
        platform_tags = {
            "x86_64-unknown-linux-gnu": "manylinux_2_28_x86_64",
            "aarch64-apple-darwin": "macosx_11_0_arm64",
            "x86_64-pc-windows-msvc": "win_amd64",
            "aarch64-pc-windows-msvc": "win_arm64",
            "aarch64-unknown-linux-gnu": "manylinux_2_28_aarch64",
            "x86_64-apple-darwin": "macosx_11_0_x86_64",
        }
        for target in release.TARGETS:
            core = root / f"fastdb-core-0.2.0-{target}.tar.gz"
            core.write_bytes(b"tested core")
            records.append(release.file_record(core, kind="core-bundle", target=target))
        for target in release.WHEEL_TARGETS:
            for abi in release.WHEEL_PYTHON_ABIS[target]:
                python = abi.removesuffix("t")
                wheel = root / f"fastdb4py-0.2.0-{python}-{abi}-{platform_tags[target]}.whl"
                wheel.write_bytes(b"tested wheel")
                record = release.file_record(wheel, kind="python-wheel", target=target)
                record["python_abi"] = abi
                records.append(record)
        for name, kind in (("fastdb-0.2.0.crate", "rust-crate"), ("fastdb-sys-0.2.0.crate", "rust-crate"), ("fastdb4py-0.2.0.tar.gz", "python-sdist"), ("fastdb4ts-0.2.0.tgz", "typescript-package"), *release.maven_files("0.2.0").items()):
            path = root / name
            path.write_bytes(b"tested package")
            records.append(release.file_record(path, kind=kind))
        document = {"schema": release.SCHEMA, "version": "0.2.0", "source_sha": "a" * 40, "artifacts": records}
        release.write_json(root / "release-manifest.json", document)
        return document

    def test_each_maven_file_and_kind_is_required_in_candidate(self):
        with tempfile.TemporaryDirectory() as directory:
            records = self.candidate(Path(directory))["artifacts"]
            for item in records:
                if item["kind"].startswith("maven-"):
                    others = [record for record in records if record is not item]
                    with self.subTest(item=item["name"]):
                        with self.assertRaisesRegex(release.ReleaseError, "Incomplete fixed"):
                            release.check_complete(others, "0.2.0")
                        with self.assertRaisesRegex(release.ReleaseError, "Maven artifact names and kinds"):
                            release.check_complete([*others, {**item, "kind": "rust-crate"}], "0.2.0")

    def test_verification_rejects_changed_source_or_artifact(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = self.candidate(root)
            self.assertEqual(release.verify(root, "a" * 40), manifest)
            with self.assertRaisesRegex(release.ReleaseError, "source SHA"):
                release.verify(root, "b" * 40)
            (root / "fastdb-0.2.0.crate").write_bytes(b"repacked after testing")
            with self.assertRaisesRegex(release.ReleaseError, "artifact mismatch"):
                release.verify(root, "a" * 40)

    def test_incomplete_abi_matrix_cannot_be_published(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for abi in release.PYTHON_ABIS:
                document = self.candidate(root)
                document["artifacts"] = [record for record in document["artifacts"] if record.get("python_abi") != abi]
                release.write_json(root / "release-manifest.json", document)
                with self.subTest(missing=abi), self.assertRaisesRegex(release.ReleaseError, "Incomplete Python ABI"):
                    release.verify(root, "a" * 40)

    def test_manifest_cannot_override_a_wheel_filename_version_or_abi(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for wrong in ("version", "abi"):
                document = self.candidate(root)
                record = next(item for item in document["artifacts"] if item["kind"] == "python-wheel")
                if wrong == "version":
                    record["name"] = record["name"].replace("-0.2.0-", "-0.2.1-")
                else:
                    record["python_abi"] = "cp314t"
                with self.subTest(wrong=wrong), self.assertRaises(release.ReleaseError):
                    release.check_complete(document["artifacts"], "0.2.0")

    def test_duplicate_and_escaping_artifact_names_fail_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            document = self.candidate(root)
            document["artifacts"].append(document["artifacts"][0])
            release.write_json(root / "release-manifest.json", document)
            with self.assertRaisesRegex(release.ReleaseError, "duplicate"):
                release.verify(root, "a" * 40)
            document["artifacts"].pop()
            document["artifacts"][0]["name"] = "../outside.tar.gz"
            release.write_json(root / "release-manifest.json", document)
            with self.assertRaisesRegex(release.ReleaseError, "filename"):
                release.verify(root, "a" * 40)


    def test_windows_core_bundle_pairs_import_library_with_runtime_dll(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            build = root / "build"
            (build / "fastcarto" / "fastdb").mkdir(parents=True)
            library = build / "fastcarto" / "fastdb" / "fastdb.lib"
            library.write_bytes(b"import library")
            runtime = build / "fastcarto" / "fastdb" / "fastdb.dll"
            runtime.write_bytes(windows_image())
            release.write_json(build / "release-build-source.json", {"source_sha": "a" * 40, "source_root": str(release.ROOT.resolve())})
            cache = build / "CMakeFiles" / "3.30" / "CMakeCXXCompiler.cmake"
            cache.parent.mkdir(parents=True)
            cache.write_text(
                'set(CMAKE_CXX_COMPILER "C:/VS/VC/Tools/MSVC/bin/Hostx64/x64/cl.exe")\n'
                'set(CMAKE_CXX_COMPILER_ID "MSVC")\n'
                'set(CMAKE_CXX_COMPILER_VERSION "19.42.34435.0")\n'
            )
            with patch.object(release, "source_sha", return_value="a" * 40), patch.object(release, "version", return_value="0.2.0"), patch.object(release.platform, "machine", return_value="AMD64"), patch.object(release.platform, "platform", return_value="Windows-10"), patch.object(release.platform, "libc_ver", return_value=("", "")), patch("check_rust_payload_package.locate_system_library", return_value=library):
                release.make_core(build, root / "dist", release.WINDOWS_TARGET)
            with tarfile.open(root / "dist/fastdb-core-0.2.0-x86_64-pc-windows-msvc.tar.gz") as archive:
                members = set(archive.getnames())
                self.assertIn("lib/fastdb.lib", members)
                self.assertIn("lib/fastdb.dll", members)
                for expected in ("LICENSE", "THIRD_PARTY_NOTICES.txt", "licenses/clipper/NOTICES.txt", "licenses/gaiageo/NOTICES.txt"):
                    self.assertIn(expected, members)
                manifest = json.load(archive.extractfile("manifest.json"))
                self.assertEqual(manifest["windows_import_library"], "lib/fastdb.lib")
                self.assertEqual(manifest["windows_runtime_dll"], "lib/fastdb.dll")
                self.assertIn("MSVC 19.42.34435.0", manifest["compiler"])
                inventory = {item["path"] for item in manifest["files"]}
                self.assertIn("lib/fastdb.dll", inventory)

    def test_windows_core_bundle_requires_runtime_dll_and_msvc_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            build = root / "build" / "fastcarto" / "fastdb"
            build.mkdir(parents=True)
            library = build / "fastdb.lib"
            library.write_bytes(b"import library")
            release.write_json(build.parent.parent / "release-build-source.json", {"source_sha": "a" * 40, "source_root": str(release.ROOT.resolve())})
            patches = (
                patch.object(release, "source_sha", return_value="a" * 40),
                patch.object(release, "version", return_value="0.2.0"),
                patch.object(release.platform, "machine", return_value="AMD64"),
                patch.object(release.platform, "platform", return_value="Windows-10"),
                patch.object(release.platform, "libc_ver", return_value=("", "")),
                patch("check_rust_payload_package.locate_system_library", return_value=library),
            )
            with patches[0], patches[1], patches[2], patches[3], patches[4], patches[5]:
                with self.assertRaisesRegex(release.ReleaseError, "fastdb.dll"):
                    release.make_core(build.parent.parent, root / "dist", release.WINDOWS_TARGET)
                (build / "fastdb.dll").write_bytes(windows_image())
                with self.assertRaisesRegex(release.ReleaseError, "CMakeCXXCompiler.cmake"):
                    release.make_core(build.parent.parent, root / "dist2", release.WINDOWS_TARGET)
            with patch.object(release, "source_sha", return_value="a" * 40), patch.object(release, "version", return_value="0.2.0"), patch.object(release.platform, "machine", return_value="arm64"), patch.object(release.platform, "platform", return_value="Windows-10"), patch.object(release.platform, "libc_ver", return_value=("", "")):
                with self.assertRaisesRegex(release.ReleaseError, "native"):
                    release.make_core(build.parent.parent, root / "dist3", release.WINDOWS_TARGET)

    def test_windows_binary_machine_is_checked_independently_of_filename(self):
        for target, machine in ((release.WINDOWS_TARGET, 0x8664), (release.WINDOWS_ARM64_TARGET, 0xAA64)):
            with self.subTest(target=target):
                release.check_windows_binary(windows_image(machine), target, "fastdb.dll")
                for bad in (windows_image(0x8664 if machine == 0xAA64 else 0xAA64), b"not a PE binary"):
                    with self.assertRaisesRegex(release.ReleaseError, "binary architecture"):
                        release.check_windows_binary(bad, target, "fastdb.dll")

    def test_windows_arm64_core_and_each_wheel_are_required(self):
        with tempfile.TemporaryDirectory() as directory:
            document = self.candidate(Path(directory))
            records = document["artifacts"]
            arm = [item for item in records if item.get("target") == release.WINDOWS_ARM64_TARGET]
            self.assertEqual(len(arm), 6)  # One Core archive plus five Python ABIs.
            for missing in arm:
                with self.subTest(missing=missing["name"]), self.assertRaises(release.ReleaseError):
                    release.check_complete([item for item in records if item != missing], "0.2.0")

    def test_python_part_records_platform_and_real_freethreaded_abi(self):
        def write_wheel(directory: Path, name: str) -> None:
            with zipfile.ZipFile(directory / name, "w") as archive:
                archive.writestr(
                    "fastdb4py-0.2.0.dist-info/METADATA",
                    "Name: fastdb4py\nVersion: 0.2.0\nProvides-Extra: numpy\nRequires-Dist: numpy; extra == \"numpy\"\n",
                )
                archive.writestr("fastdb4py/payload/__init__.py", "")
                archive.writestr("fastdb4py/core/__init__.py", "")
                archive.writestr("fastdb4py/core/_swig.py", "")
                if "win_" in name:
                    machine = 0xAA64 if "win_arm64" in name else 0x8664
                    archive.writestr("fastdb4py/core/_fastdb4py.pyd", windows_image(machine))
                    archive.writestr("fastdb4py/core/_payload_ext.pyd", windows_image(machine))
                else:
                    archive.writestr("fastdb4py/core/_fastdb4py.so", b"native fixture")
                    archive.writestr("fastdb4py/core/_payload_ext.so", b"native payload fixture")
                archive.writestr("fastdb4py-0.2.0.dist-info/licenses/LICENSE", (release.ROOT / "LICENSE").read_bytes())
                archive.writestr("fastdb4py-0.2.0.dist-info/licenses/THIRD_PARTY_NOTICES.txt", (release.ROOT / "THIRD_PARTY_NOTICES.txt").read_bytes())
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            write_wheel(output, "fastdb4py-0.2.0-cp314-cp314t-win_amd64.whl")
            with patch.object(release, "source_sha", return_value="a" * 40), patch.object(release, "version", return_value="0.2.0"):
                release.record_part(output, "python", None)
            document = json.loads((output / "python.json").read_text())
            self.assertEqual(document["artifacts"][0]["python_abi"], "cp314t")
            self.assertEqual(document["artifacts"][0]["target"], release.WINDOWS_TARGET)
            (output / "python.json").unlink()
            (output / "fastdb4py-0.2.0-cp314-cp314t-win_amd64.whl").unlink()
            write_wheel(output, "fastdb4py-0.2.0-cp312-cp312-manylinux_2_28_aarch64.whl")
            with patch.object(release, "source_sha", return_value="a" * 40), patch.object(release, "version", return_value="0.2.0"):
                release.record_part(output, "python", None)
            document = json.loads((output / "python.json").read_text())
            self.assertEqual(document["artifacts"][0]["target"], "aarch64-unknown-linux-gnu")

            # Legacy backfill source without payload_py_ext.cpp accepts legacy wheel layout in record_part().
            legacy_source = Path(directory) / "legacy-source"
            legacy_source.mkdir()
            (legacy_source / "LICENSE").write_bytes((release.ROOT / "LICENSE").read_bytes())
            (legacy_source / "THIRD_PARTY_NOTICES.txt").write_bytes((release.ROOT / "THIRD_PARTY_NOTICES.txt").read_bytes())
            legacy_output = Path(directory) / "legacy-out"
            legacy_output.mkdir()
            legacy_wheel = legacy_output / "fastdb4py-0.2.0-cp312-cp312-win_arm64.whl"
            with zipfile.ZipFile(legacy_wheel, "w") as archive:
                archive.writestr("fastdb4py-0.2.0.dist-info/METADATA", "Name: fastdb4py\nVersion: 0.2.0\n")
                archive.writestr("fastdb4py/payload/__init__.py", "")
                archive.writestr("fastdb4py/core/_fastdb4py.pyd", windows_image(0xAA64))
                archive.writestr("fastdb4py-0.2.0.dist-info/licenses/LICENSE", (release.ROOT / "LICENSE").read_bytes())
                archive.writestr("fastdb4py-0.2.0.dist-info/licenses/THIRD_PARTY_NOTICES.txt", (release.ROOT / "THIRD_PARTY_NOTICES.txt").read_bytes())
            with patch.object(release, "ROOT", legacy_source), patch.object(release, "source_sha", return_value="a" * 40), patch.object(release, "version", return_value="0.2.0"):
                release.record_part(legacy_output, "python", None)
            legacy_doc = json.loads((legacy_output / "python.json").read_text())
            self.assertEqual(legacy_doc["artifacts"][0]["target"], release.WINDOWS_ARM64_TARGET)
            # Current source rejects the same wheel without _payload_ext.
            with patch.object(release, "source_sha", return_value="a" * 40), patch.object(release, "version", return_value="0.2.0"):
                with self.assertRaisesRegex(release.ReleaseError, "requires exactly one native extension"):
                    release.record_part(legacy_output, "python", None)

    def test_manifest_rejects_mistagged_or_missing_windows_artifacts(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            document = self.candidate(root)
            wheels = [record for record in document["artifacts"] if record["kind"] == "python-wheel"]
            wheels[0]["target"] = release.TARGETS[1]
            release.write_json(root / "release-manifest.json", document)
            with self.assertRaisesRegex(release.ReleaseError, "Mistagged"):
                release.verify(root, "a" * 40)
            document = self.candidate(root)
            document["artifacts"] = [
                record
                for record in document["artifacts"]
                if not (record["kind"] == "core-bundle" and record["target"] == release.WINDOWS_TARGET)
            ]
            release.write_json(root / "release-manifest.json", document)
            with self.assertRaisesRegex(release.ReleaseError, "Incomplete fixed"):
                release.verify(root, "a" * 40)
            document = self.candidate(root)
            document["artifacts"] = [
                record
                for record in document["artifacts"]
                if record["kind"] != "python-wheel" or record["target"] != release.WINDOWS_TARGET or record["python_abi"] != "cp314t"
            ]
            release.write_json(root / "release-manifest.json", document)
            with self.assertRaisesRegex(release.ReleaseError, "Incomplete Python ABI"):
                release.verify(root, "a" * 40)


if __name__ == "__main__":
    unittest.main()

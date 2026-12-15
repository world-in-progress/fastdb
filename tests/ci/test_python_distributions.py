#!/usr/bin/env python3
from __future__ import annotations

from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
import io
import json
import os
from pathlib import Path
import re
import shlex
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import python_distributions as distributions
import release_artifacts as release
from release_artifacts import ReleaseError
from test_release_artifacts import windows_image


BUILD = "cp310-* cp311-* cp312-* cp313-* cp314-* cp314t-*"
PLATFORMS = "macosx_arm64 macosx_x86_64 manylinux_x86_64 manylinux_aarch64 win_amd64 win_arm64"


class PythonDistributionTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.source = self.root / "source"
        self.source.mkdir()
        (self.source / "pyproject.toml").write_text('[project]\nname="fastdb4py"\nversion="0.2.1"\n')
        self.dist = self.root / "dist"
        self.dist.mkdir()
        for platform in PLATFORMS.split():
            tag = platform
            if platform.startswith("macosx_"):
                tag = platform.replace("macosx_", "macosx_11_0_", 1)
            elif platform.startswith("manylinux_"):
                tag = platform.replace("manylinux_", "manylinux_2_28_", 1)
            for abi in ("cp310", "cp311", "cp312", "cp313", "cp314", "cp314t"):
                if platform == "win_arm64" and abi == "cp310":
                    continue
                name = f"fastdb4py-0.2.1-{abi.removesuffix('t')}-{abi}-{tag}.whl"
                self.wheel(self.dist / name)
        (self.source / "fastcarto/fastdb/python").mkdir(parents=True, exist_ok=True)
        (self.source / "fastcarto/fastdb/python/payload_py_ext.cpp").write_text("// fixture\n")
        self.sdist = self.dist / "fastdb4py-0.2.1.tar.gz"
        self.archive({"PKG-INFO": b"Name: fastdb4py\nVersion: 0.2.1\n"})

    def wheel(self, path, *, metadata_version="0.2.1", binary_machine=None, payload_machine=None, omit_payload_ext=False):
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("fastdb4py-0.2.1.dist-info/METADATA", f"Name: fastdb4py\nVersion: {metadata_version}\n")
            if "win_" in path.name:
                default_machine = 0xAA64 if "win_arm64" in path.name else 0x8664
                machine = binary_machine if binary_machine is not None else default_machine
                ext_machine = payload_machine if payload_machine is not None else machine
                archive.writestr("fastdb4py/core/_fastdb4py.pyd", windows_image(machine))
                if not omit_payload_ext:
                    archive.writestr("fastdb4py/core/_payload_ext.pyd", windows_image(ext_machine))
            else:
                archive.writestr("fastdb4py/core/_fastdb4py.so", b"native fixture")
                if not omit_payload_ext:
                    archive.writestr("fastdb4py/core/_payload_ext.so", b"native payload fixture")

    def archive(self, members):
        with tarfile.open(self.sdist, "w:gz") as archive:
            for name, contents in members.items():
                info = tarfile.TarInfo("fastdb4py-0.2.1/" + name)
                info.size = len(contents)
                archive.addfile(info, io.BytesIO(contents))

    def inventory(self):
        with redirect_stdout(io.StringIO()):
            return distributions.inventory(self.dist, self.source, BUILD, PLATFORMS)

    def test_complete_inventory_and_every_missing_wheel_slot(self):
        self.assertEqual(len(self.inventory()), 36)
        for path in sorted(self.dist.glob("*.whl")):
            with self.subTest(missing=path.name):
                data = path.read_bytes()
                path.unlink()
                with self.assertRaisesRegex(ReleaseError, "Incomplete Python distributions"):
                    self.inventory()
                path.write_bytes(data)

    def test_workflow_and_release_manifest_require_the_same_python_versions(self):
        root = Path(__file__).resolve().parents[2]
        workflow = (root / ".github/workflows/python-distributions.yml").read_text()
        build = re.search(r'^  CIBW_BUILD: "([^"]+)"$', workflow, re.MULTILINE)
        self.assertIsNotNone(build)
        self.assertEqual(build[1], BUILD)
        self.assertEqual(tuple(selector[:-2] for selector in BUILD.split()), release.PYTHON_ABIS)

    def test_missing_sdist_blocks_publication(self):
        self.sdist.unlink()
        with self.assertRaisesRegex(ReleaseError, "missing sdist: True"):
            self.inventory()

    def test_windows_arm64_wheel_cannot_contain_an_x64_extension(self):
        path = self.dist / "fastdb4py-0.2.1-cp312-cp312-win_arm64.whl"
        self.wheel(path, binary_machine=0x8664)
        with self.assertRaisesRegex(ReleaseError, "binary architecture"):
            self.inventory()
        self.wheel(path, binary_machine=0xAA64, payload_machine=0x8664)
        with self.assertRaisesRegex(ReleaseError, "binary architecture"):
            self.inventory()
        self.wheel(path, omit_payload_ext=True)
        with self.assertRaisesRegex(ReleaseError, "requires exactly one native extension"):
            self.inventory()
        # Reject prefix collision and wrong-platform suffix on POSIX wheels.
        posix_path = self.dist / "fastdb4py-0.2.1-cp312-cp312-manylinux_2_28_x86_64.whl"
        posix_backup = posix_path.read_bytes()
        for bad_member in ("fastdb4py/core/_payload_ext_helper.so", "fastdb4py/core/_payload_ext.pyd", "other/_payload_ext.so"):
            with zipfile.ZipFile(posix_path, "w") as archive:
                archive.writestr("fastdb4py-0.2.1.dist-info/METADATA", "Name: fastdb4py\nVersion: 0.2.1\n")
                archive.writestr("fastdb4py/core/_fastdb4py.so", b"native fixture")
                archive.writestr(bad_member, b"bad fixture")
            with self.subTest(bad_member=bad_member), self.assertRaisesRegex(ReleaseError, "requires exactly one native extension"):
                self.inventory()
        posix_path.write_bytes(posix_backup)
        # Legacy tags without payload_py_ext.cpp remain backfill-compatible.
        (self.source / "fastcarto/fastdb/python/payload_py_ext.cpp").unlink()
        self.assertEqual(len(self.inventory()), 36)

    def test_windows_arm64_has_no_unsupported_cpython_310_slot(self):
        slots = distributions.expected_slots(BUILD, PLATFORMS)
        self.assertEqual(len(slots), 35)
        self.assertNotIn(("cp310", "win_arm64"), slots)
        self.assertIn(("cp310", "win_amd64"), slots)
        with self.assertRaisesRegex(ReleaseError, "No supported"):
            distributions.expected_slots("cp310-*", "win_arm64")

    def test_compressed_auditwheel_tags_keep_one_slot(self):
        path = self.dist / "fastdb4py-0.2.1-cp312-cp312-manylinux_2_28_aarch64.whl"
        path.rename(path.with_name(path.name.replace("manylinux_2_28_", "manylinux_2_24_aarch64.manylinux_2_28_")))
        self.assertEqual(len(self.inventory()), 36)

    def test_wrong_abi_platform_version_and_duplicate_slot_are_rejected(self):
        for name in (
            "fastdb4py-0.2.1-cp314t-cp314t-win_amd64.whl",
            "fastdb4py-0.2.1-cp314-cp313-win_amd64.whl",
            "fastdb4py-0.2.1-cp312-cp312-manylinux_2_35_aarch64.whl",
            "fastdb4py-0.2.1-cp312-cp312-manylinux_2_24_aarch64.whl",
            "fastdb4py-0.2.1-cp312-cp312-macosx_27_0_x86_64.whl",
            "fastdb4py-0.2.1-cp312-cp312-macosx_11_0_arm64.macosx_11_0_x86_64.whl",
            "fastdb4py-0.2.2-cp312-cp312-win_amd64.whl",
            "fastdb4py-0.2.1-cp312-cp312-macosx_10_15_x86_64.whl",
            "fastdb4py-0.2.1-cp39-cp39-win_amd64.whl",
            "fastdb4py-0.2.1-cp310-cp310-win_arm64.whl",
        ):
            with self.subTest(name=name):
                path = self.dist / name
                self.wheel(path)
                with self.assertRaises(ReleaseError):
                    self.inventory()
                path.unlink()

    def test_metadata_and_unknown_files_fail_closed(self):
        path = self.dist / "fastdb4py-0.2.1-cp312-cp312-win_amd64.whl"
        self.wheel(path, metadata_version="0.2.2")
        with self.assertRaisesRegex(ReleaseError, "metadata"):
            self.inventory()
        self.wheel(path)
        (self.dist / "unexpected.txt").write_text("unreviewed")
        with self.assertRaisesRegex(ReleaseError, "Unexpected distribution"):
            self.inventory()

    def test_backfill_stages_only_missing_platforms_and_leaves_existing_bytes(self):
        records = self.inventory()
        missing = [item for item in records if item.get("platform") in {"manylinux_aarch64", "macosx_x86_64"}]
        missing_names = {item["name"] for item in missing}
        existing = [{"filename": item["name"], "digests": {"sha256": "old, independently built bytes"}, "upload_time_iso_8601": datetime.now(timezone.utc).isoformat()} for item in records if item["name"] not in missing_names]
        # Historical files outside the current matrix remain published.
        existing.append({"filename": "fastdb4py-0.2.1-cp39-cp39-win_amd64.whl", "upload_time_iso_8601": datetime.now(timezone.utc).isoformat()})
        with patch("publish_release.request_json", return_value={"urls": existing}):
            pending = distributions.stage(records, self.dist, self.root / "upload", "0.2.1", True)
        self.assertEqual(len(pending), 12)
        self.assertEqual({path.name for path in (self.root / "upload").iterdir()}, missing_names)
        for item in pending:
            self.assertEqual((self.root / "upload" / item["name"]).read_bytes(), (self.dist / item["name"]).read_bytes())
        with patch("publish_release.request_json") as registry:
            self.assertEqual(len(distributions.stage(records, self.dist, self.root / "normal", "0.2.1", False)), 36)
            registry.assert_not_called()

    def test_backfill_stages_only_missing_python_310_and_311_wheels(self):
        records = self.inventory()
        missing = {item["name"] for item in records if item.get("python_abi") in {"cp310", "cp311"}}
        existing = [{"filename": item["name"], "upload_time_iso_8601": datetime.now(timezone.utc).isoformat()}
                    for item in records if item["name"] not in missing]
        with patch("publish_release.request_json", return_value={"urls": existing}):
            pending = distributions.stage(records, self.dist, self.root / "old-python", "0.2.1", True)
        self.assertEqual(len(pending), 11)
        self.assertEqual({path.name for path in (self.root / "old-python").iterdir()}, missing)

    def test_published_source_comparison_rejects_changed_source_and_extra_code(self):
        required = ("setup.py", "MANIFEST.in", "fastcarto/CMakeLists.txt", "LICENSE", "THIRD_PARTY_NOTICES.txt")
        for name in required:
            path = self.source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"original source")
        members = {path.relative_to(self.source).as_posix(): path.read_bytes() for path in self.source.rglob("*") if path.is_file()}
        members["PKG-INFO"] = b"Name: fastdb4py\nVersion: 0.2.1\n"
        self.archive(members)
        self.assertEqual(distributions.compare_sdist(self.source, self.sdist)["matched_source_files"], 7)
        self.archive({**members, "setup.py": b"changed source"})
        with self.assertRaisesRegex(ReleaseError, "differs from the tag"):
            distributions.compare_sdist(self.source, self.sdist)
        self.archive({**members, "extra.py": b"unexpected source"})
        with self.assertRaisesRegex(ReleaseError, "absent from the tag"):
            distributions.compare_sdist(self.source, self.sdist)

    def test_empty_matrix_is_rejected(self):
        for build, platforms in (("", PLATFORMS), (BUILD, ""), ("cp3*", PLATFORMS)):
            with self.assertRaises(ReleaseError):
                distributions.inventory(self.dist, self.source, build, platforms)

    def test_new_controller_checks_old_source_proofs_without_changing_default_policy(self):
        commit = "a" * 40
        with patch("publish_release.github", return_value={"workflow_runs": [{"id": 123}]}), patch("publish_release.check_ci", return_value={"source_sha": commit}) as proof:
            with patch.dict(os.environ, {"GITHUB_SHA": "b" * 40}):
                self.assertEqual(distributions.check_ci_source(commit), {"source_sha": commit})
            proof.assert_called_once_with("123", commit, require_workflow_source=False)

    def test_tag_resolution_rejects_branches_and_does_not_run_them(self):
        for tag in ("main", "v0.2.1; echo unsafe", "v0.2.1/other", "v0.2.1-rc1", ""):
            with self.subTest(tag=tag), patch.object(distributions.subprocess, "check_output") as git:
                with self.assertRaises(ReleaseError):
                    distributions.resolve_tag(tag, self.source)
                git.assert_not_called()

    def test_wheel_tests_use_the_selected_package_checkout(self):
        # cibuildwheel's {project} is the caller cwd. In a two-checkout build
        # only {package} points at the selected tag and contains its tests.
        workflow = Path(__file__).resolve().parents[2] / ".github/workflows/python-distributions.yml"
        template = re.search(r"CIBW_TEST_COMMAND: >-\n(.*?)\n  FASTDB_WHEEL_PLATFORMS:", workflow.read_text(), re.DOTALL)[1]
        command = " ".join(line.strip() for line in template.splitlines())
        command = command.replace("{project}", str(self.root)).replace("{package}", str(self.source))
        arguments = shlex.split(command)
        actual = Path(arguments[arguments.index("pytest") + 1])
        selected_tests = self.source / "tests/python/payload"
        selected_tests.mkdir(parents=True)
        self.assertEqual(actual, selected_tests)
        self.assertTrue(actual.is_dir())

    def test_optional_numpy_source_requires_lazy_core_and_extra_metadata(self):
        (self.source / "python/fastdb4py/core").mkdir(parents=True, exist_ok=True)
        (self.source / "python/fastdb4py/core/__init__.py").write_text("# lazy facade\n")
        # Existing 0.2.1 fixture lacks Provides-Extra: numpy and core/_swig.py.
        with self.assertRaisesRegex(ReleaseError, "Provides-Extra: numpy"):
            self.inventory()

        valid_meta = (
            "Name: fastdb4py\n"
            "Version: 0.2.1\n"
            "Provides-Extra: numpy\n"
            'Requires-Dist: numpy; extra == "numpy"\n'
        )
        self.archive({"PKG-INFO": valid_meta.encode("utf-8")})
        for path in sorted(self.dist.glob("*.whl")):
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("fastdb4py-0.2.1.dist-info/METADATA", valid_meta)
                archive.writestr("fastdb4py/core/__init__.py", "")
                archive.writestr("fastdb4py/core/_swig.py", "")
                if "win_" in path.name:
                    machine = 0xAA64 if "win_arm64" in path.name else 0x8664
                    archive.writestr("fastdb4py/core/_fastdb4py.pyd", windows_image(machine))
                    archive.writestr("fastdb4py/core/_payload_ext.pyd", windows_image(machine))
                else:
                    archive.writestr("fastdb4py/core/_fastdb4py.so", b"native fixture")
                    archive.writestr("fastdb4py/core/_payload_ext.so", b"native payload fixture")
        self.assertEqual(len(self.inventory()), 36)

        # Removing _swig.py from one wheel must fail the distribution inventory.
        victim = self.dist / "fastdb4py-0.2.1-cp312-cp312-manylinux_2_28_x86_64.whl"
        with zipfile.ZipFile(victim, "w") as archive:
            archive.writestr("fastdb4py-0.2.1.dist-info/METADATA", valid_meta)
            archive.writestr("fastdb4py/core/__init__.py", "")
            archive.writestr("fastdb4py/core/_fastdb4py.so", b"native fixture")
            archive.writestr("fastdb4py/core/_payload_ext.so", b"native payload fixture")
        with self.assertRaisesRegex(ReleaseError, "fastdb4py/core/_swig.py"):
            self.inventory()


class PyPIBackfillWindowTests(unittest.TestCase):
    def test_expired_release_is_rejected_before_staging_missing_files(self):
        registry = {"urls": [{"filename": "existing.whl", "upload_time_iso_8601": "2000-01-01T00:00:00Z"}]}
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "missing.whl").write_bytes(b"new wheel")
            with patch("publish_release.request_json", return_value=registry):
                with self.assertRaisesRegex(ReleaseError, "14-day upload window"):
                    distributions.stage([{"name": "missing.whl"}], root, root / "upload", "0.2.1", True)
            self.assertFalse((root / "upload").exists())

    def test_old_release_without_missing_files_remains_a_noop(self):
        registry = {"urls": [{"filename": "existing.whl", "upload_time_iso_8601": "2000-01-01T00:00:00Z"}]}
        with tempfile.TemporaryDirectory() as temporary, patch("publish_release.request_json", return_value=registry):
            root = Path(temporary)
            self.assertEqual(distributions.stage([{"name": "existing.whl"}], root, root / "upload", "0.2.1", True), [])

    def test_window_boundary_and_oldest_surviving_upload(self):
        first = datetime(2026, 9, 25, 3, 21, 33, 33058, tzinfo=timezone.utc)
        registry = {"urls": [{"upload_time_iso_8601": (first + timedelta(days=13)).isoformat()}, {"upload_time_iso_8601": first.isoformat()}]}
        for age in (timedelta(days=13), timedelta(days=14)):
            with self.subTest(age=age):
                result = distributions.check_backfill_window("0.2.1", now=first + age, registry=registry)
                self.assertEqual(result["first_existing_upload"], first.isoformat())
        with self.assertRaisesRegex(ReleaseError, "14-day upload window"):
            distributions.check_backfill_window("0.2.1", now=first + timedelta(days=14, seconds=1), registry=registry)

    def test_missing_or_invalid_timestamps_fail_clearly(self):
        for urls in ([], [{}], [{"upload_time_iso_8601": "invalid"}], [{"upload_time_iso_8601": "2026-10-16T00:00:00"}]):
            with self.subTest(urls=urls), self.assertRaisesRegex(ReleaseError, "upload timestamps"):
                distributions.check_backfill_window("0.2.1", registry={"urls": urls})


if __name__ == "__main__":
    unittest.main()

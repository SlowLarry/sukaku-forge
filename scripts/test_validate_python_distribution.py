#!/usr/bin/env python3
"""Tests for validate-python-distribution.py."""

from __future__ import annotations

from io import BytesIO
import importlib.util
from pathlib import Path
import tarfile
import tempfile
import unittest
import zipfile


SCRIPT = Path(__file__).with_name("validate-python-distribution.py")
SPEC = importlib.util.spec_from_file_location("validate_python_distribution", SCRIPT)
if SPEC is None or SPEC.loader is None:
    raise RuntimeError(f"cannot load {SCRIPT}")
VALIDATOR = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(VALIDATOR)

VERSION = "0.7.0"
DIST_INFO = f"sukaku_forge-{VERSION}.dist-info"


def core_metadata(version: str = VERSION) -> bytes:
    return (
        "Metadata-Version: 2.4\n"
        "Name: sukaku-forge\n"
        f"Version: {version}\n"
        "Requires-Python: >=3.11\n"
        "License-Expression: LGPL-2.1-or-later\n"
        "License-File: LICENSE\n"
        "\n"
    ).encode()


def wheel_members(platform: str = "win_amd64") -> dict[str, bytes]:
    native = "sukaku_forge/_native.pyd"
    if platform != "win_amd64":
        native = "sukaku_forge/_native.abi3.so"
    tags = "".join(
        f"Tag: cp311-abi3-{expanded_platform}\n"
        for expanded_platform in platform.split(".")
    )
    return {
        "sukaku_forge/__init__.py": b"from ._api import rate\n",
        "sukaku_forge/_api.py": b"def rate(puzzle): ...\n",
        "sukaku_forge/_native.pyi": b"def rate(puzzle: str): ...\n",
        "sukaku_forge/py.typed": b"\n",
        native: b"native-library",
        f"{DIST_INFO}/METADATA": core_metadata(),
        f"{DIST_INFO}/WHEEL": (
            "Wheel-Version: 1.0\n"
            "Generator: fixture\n"
            "Root-Is-Purelib: false\n"
            f"{tags}"
            "\n"
        ).encode(),
        f"{DIST_INFO}/licenses/LICENSE": b"GNU LESSER GENERAL PUBLIC LICENSE\n",
        f"{DIST_INFO}/RECORD": b"sukaku_forge/__init__.py,,\n",
    }


def write_wheel(path: Path, members: dict[str, bytes]) -> None:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, contents in members.items():
            archive.writestr(name, contents)


def sdist_members(root: str = f"sukaku_forge-{VERSION}") -> dict[str, bytes]:
    members = {
        "PKG-INFO": core_metadata(),
        "Cargo.lock": b"# lock fixture\n",
        "Cargo.toml": b"[workspace]\n",
        "LICENSE": b"GNU LESSER GENERAL PUBLIC LICENSE\n",
        "pyproject.toml": b"[build-system]\nrequires = []\n",
        "python/sukaku_forge/__init__.py": b"from ._api import rate\n",
        "python/sukaku_forge/_api.py": b"def rate(puzzle): ...\n",
        "python/sukaku_forge/_native.pyi": b"def rate(puzzle: str): ...\n",
        "python/sukaku_forge/py.typed": b"\n",
    }
    for crate in ("classic-rater", "core", "engine", "python-rater"):
        members[f"crates/{crate}/Cargo.toml"] = b"[package]\nname = 'fixture'\n"
        members[f"crates/{crate}/src/lib.rs"] = b"pub fn fixture() {}\n"
    return {f"{root}/{name}": contents for name, contents in members.items()}


def write_sdist(path: Path, members: dict[str, bytes]) -> None:
    with tarfile.open(path, "w:gz") as archive:
        for name, contents in members.items():
            item = tarfile.TarInfo(name)
            item.size = len(contents)
            item.mode = 0o644
            archive.addfile(item, BytesIO(contents))


class WheelValidationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)

    def test_workspace_version_normalization_matches_release_policy(self) -> None:
        self.assertEqual(
            VALIDATOR.normalize_workspace_version("v0.8.0-rc.1+Build-5"),
            "0.8.0rc1+build.5",
        )
        with self.assertRaisesRegex(VALIDATOR.ValidationError, "alpha/beta/rc"):
            VALIDATOR.normalize_workspace_version("0.8.0-preview.1")

    def test_valid_windows_and_manylinux_wheels(self) -> None:
        cases = (
            ("win_amd64", "windows"),
            (
                "manylinux_2_17_x86_64.manylinux2014_x86_64",
                "linux",
            ),
        )
        for platform, expected in cases:
            with self.subTest(platform=platform):
                wheel = self.directory / (
                    f"sukaku_forge-{VERSION}-cp311-abi3-{platform}.whl"
                )
                write_wheel(wheel, wheel_members(platform))
                result = VALIDATOR.validate_distribution(
                    wheel, VERSION, platform=expected
                )
                self.assertEqual(result, ("wheel", expected))

    def test_wrong_python_or_abi_tag_is_rejected(self) -> None:
        wheel = self.directory / f"sukaku_forge-{VERSION}-cp311-cp311-win_amd64.whl"
        members = wheel_members()
        members[f"{DIST_INFO}/WHEEL"] = members[f"{DIST_INFO}/WHEEL"].replace(
            b"cp311-abi3", b"cp311-cp311"
        )
        write_wheel(wheel, members)
        with self.assertRaisesRegex(VALIDATOR.ValidationError, "cp311-abi3"):
            VALIDATOR.validate_distribution(wheel, VERSION)

    def test_compressed_platform_tag_must_be_expanded_in_wheel_metadata(self) -> None:
        platform = "manylinux_2_17_x86_64.manylinux2014_x86_64"
        wheel = self.directory / (
            f"sukaku_forge-{VERSION}-cp311-abi3-{platform}.whl"
        )
        members = wheel_members(platform)
        members[f"{DIST_INFO}/WHEEL"] = (
            "Wheel-Version: 1.0\n"
            "Generator: fixture\n"
            "Root-Is-Purelib: false\n"
            f"Tag: cp311-abi3-{platform}\n\n"
        ).encode()
        write_wheel(wheel, members)
        with self.assertRaisesRegex(VALIDATOR.ValidationError, "exactly expand"):
            VALIDATOR.validate_distribution(wheel, VERSION)

    def test_wrong_version_is_rejected(self) -> None:
        wheel = self.directory / "sukaku_forge-0.8.0-cp311-abi3-win_amd64.whl"
        write_wheel(wheel, wheel_members())
        with self.assertRaisesRegex(VALIDATOR.ValidationError, "wheel filename version"):
            VALIDATOR.validate_distribution(wheel, VERSION)

    def test_missing_declared_license_file_is_rejected(self) -> None:
        wheel = self.directory / f"sukaku_forge-{VERSION}-cp311-abi3-win_amd64.whl"
        members = wheel_members()
        del members[f"{DIST_INFO}/licenses/LICENSE"]
        write_wheel(wheel, members)
        with self.assertRaisesRegex(VALIDATOR.ValidationError, "License-File"):
            VALIDATOR.validate_distribution(wheel, VERSION)

    def test_unsafe_archive_path_is_rejected(self) -> None:
        wheel = self.directory / f"sukaku_forge-{VERSION}-cp311-abi3-win_amd64.whl"
        members = wheel_members()
        members["../escaped.txt"] = b"must not escape\n"
        write_wheel(wheel, members)
        with self.assertRaisesRegex(VALIDATOR.ValidationError, "not safe"):
            VALIDATOR.validate_distribution(wheel, VERSION)


class SourceDistributionValidationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)

    def test_valid_sdist_includes_all_native_build_sources(self) -> None:
        sdist = self.directory / f"sukaku_forge-{VERSION}.tar.gz"
        write_sdist(sdist, sdist_members())
        result = VALIDATOR.validate_distribution(sdist, VERSION)
        self.assertEqual(result, ("sdist", None))

    def test_sdist_missing_path_dependency_source_is_rejected(self) -> None:
        sdist = self.directory / f"sukaku_forge-{VERSION}.tar.gz"
        members = sdist_members()
        del members[f"sukaku_forge-{VERSION}/crates/engine/src/lib.rs"]
        write_sdist(sdist, members)
        with self.assertRaisesRegex(VALIDATOR.ValidationError, "path dependency"):
            VALIDATOR.validate_distribution(sdist, VERSION)

    def test_sdist_unsafe_archive_path_is_rejected(self) -> None:
        sdist = self.directory / f"sukaku_forge-{VERSION}.tar.gz"
        members = sdist_members()
        members["../escaped.txt"] = b"must not escape\n"
        write_sdist(sdist, members)
        with self.assertRaisesRegex(VALIDATOR.ValidationError, "not safe"):
            VALIDATOR.validate_distribution(sdist, VERSION)


if __name__ == "__main__":
    unittest.main()

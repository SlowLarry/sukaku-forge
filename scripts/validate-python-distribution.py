#!/usr/bin/env python3
"""Validate Sukaku Forge wheel and source-distribution release artifacts.

This script intentionally uses only the Python standard library so release
jobs can inspect an artifact before installing it or trusting its contents.
"""

from __future__ import annotations

import argparse
from email import policy
from email.parser import BytesParser
import ntpath
from pathlib import Path
import re
import stat
import sys
import tarfile
from typing import NamedTuple, Sequence
import zipfile


PACKAGE_NAME = "sukaku-forge"
LICENSE_EXPRESSION = "LGPL-2.1-or-later"
PYTHON_TAG = "cp311"
ABI_TAG = "abi3"
WINDOWS_PLATFORM = "win_amd64"
LINUX_PLATFORM = "manylinux2014_x86_64"

PACKAGE_FILES = (
    "sukaku_forge/__init__.py",
    "sukaku_forge/_api.py",
    "sukaku_forge/_native.pyi",
    "sukaku_forge/py.typed",
)
SDIST_FILES = (
    "Cargo.lock",
    "Cargo.toml",
    "LICENSE",
    "pyproject.toml",
    *(f"python/{name}" for name in PACKAGE_FILES),
)
RUST_PATH_DEPENDENCIES = (
    "classic-rater",
    "core",
    "engine",
    "python-rater",
)


class ValidationError(RuntimeError):
    """A distribution artifact violates the release contract."""


class ValidationResult(NamedTuple):
    kind: str
    platform: str | None


def canonicalize_name(value: str) -> str:
    """Return the PEP 503 normalized form of a distribution name."""

    return re.sub(r"[-_.]+", "-", value).lower()


def normalize_workspace_version(value: str) -> str:
    """Normalize the Cargo workspace version to the wheel metadata spelling."""

    candidate = value.strip().lower()
    if candidate.startswith("v"):
        candidate = candidate[1:]
    parsed = re.fullmatch(
        r"(?P<release>[0-9]+(?:\.[0-9]+)*)"
        r"(?:-(?P<label>alpha|beta|rc)[.-]?(?P<number>[0-9]+))?"
        r"(?:\+(?P<local>[a-z0-9]+(?:[._-][a-z0-9]+)*))?",
        candidate,
    )
    if parsed is None:
        raise ValidationError(
            "expected workspace version must be a final or numbered alpha/beta/rc "
            f"PEP 440-compatible Cargo version: {value!r}"
        )
    normalized = parsed.group("release")
    label = parsed.group("label")
    if label is not None:
        normalized += {"alpha": "a", "beta": "b", "rc": "rc"}[label]
        normalized += parsed.group("number")
    local = parsed.group("local")
    if local is not None:
        normalized += "+" + re.sub(r"[._-]+", ".", local)
    return normalized


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValidationError(message)


def _safe_archive_name(raw_name: str) -> str:
    """Validate an archive member name without extracting it."""

    _require(bool(raw_name), "archive contains an empty member name")
    _require("\x00" not in raw_name, f"archive path contains NUL: {raw_name!r}")
    _require("\\" not in raw_name, f"archive path uses a backslash: {raw_name!r}")
    _require(not raw_name.startswith("/"), f"archive path is absolute: {raw_name!r}")
    drive, _ = ntpath.splitdrive(raw_name)
    _require(not drive, f"archive path has a Windows drive or UNC root: {raw_name!r}")

    trimmed = raw_name[:-1] if raw_name.endswith("/") else raw_name
    _require(bool(trimmed), f"archive path has no relative components: {raw_name!r}")
    parts = trimmed.split("/")
    _require(
        all(part not in ("", ".", "..") for part in parts),
        f"archive path is not safe and normalized: {raw_name!r}",
    )
    _require(
        all(":" not in part and not part.endswith((" ", ".")) for part in parts),
        f"archive path is unsafe on Windows: {raw_name!r}",
    )
    return "/".join(parts)


def _store_member(
    files: dict[str, bytes], seen: dict[str, str], name: str, data: bytes
) -> None:
    folded = name.casefold()
    if folded in seen:
        raise ValidationError(
            f"archive contains duplicate or case-colliding paths: "
            f"{seen[folded]!r} and {name!r}"
        )
    _require(bool(data), f"archive file is empty: {name}")
    seen[folded] = name
    files[name] = data


def _read_wheel(path: Path) -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    seen: dict[str, str] = {}
    try:
        with zipfile.ZipFile(path) as archive:
            for item in archive.infolist():
                name = _safe_archive_name(item.filename)
                folded = name.casefold()
                unix_type = stat.S_IFMT(item.external_attr >> 16)
                if item.is_dir():
                    if unix_type not in (0, stat.S_IFDIR):
                        raise ValidationError(
                            f"wheel directory entry has a non-directory type: "
                            f"{item.filename!r}"
                        )
                    if folded in seen:
                        raise ValidationError(
                            f"archive contains duplicate or case-colliding path: {name!r}"
                        )
                    seen[folded] = name
                    continue

                if unix_type not in (0, stat.S_IFREG):
                    raise ValidationError(
                        f"wheel contains a non-regular file: {item.filename!r}"
                    )
                data = archive.read(item)
                _require(
                    len(data) == item.file_size,
                    f"wheel member size does not match its header: {name}",
                )
                _store_member(files, seen, name, data)
    except (OSError, RuntimeError, zipfile.BadZipFile) as error:
        raise ValidationError(f"cannot read wheel ZIP archive: {error}") from error
    return files


def _read_sdist(path: Path) -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    seen: dict[str, str] = {}
    try:
        with tarfile.open(path, mode="r:*") as archive:
            for item in archive.getmembers():
                name = _safe_archive_name(item.name)
                folded = name.casefold()
                if item.isdir():
                    if folded in seen:
                        raise ValidationError(
                            f"archive contains duplicate or case-colliding path: {name!r}"
                        )
                    seen[folded] = name
                    continue
                if not item.isreg():
                    raise ValidationError(
                        f"sdist contains a link or non-regular file: {item.name!r}"
                    )
                extracted = archive.extractfile(item)
                _require(extracted is not None, f"cannot read sdist member: {name}")
                data = extracted.read()
                _require(
                    len(data) == item.size,
                    f"sdist member size does not match its header: {name}",
                )
                _store_member(files, seen, name, data)
    except (OSError, tarfile.TarError) as error:
        raise ValidationError(f"cannot read sdist tar archive: {error}") from error
    return files


def _parse_metadata(data: bytes, label: str):
    try:
        return BytesParser(policy=policy.default).parsebytes(data)
    except (TypeError, ValueError) as error:
        raise ValidationError(f"cannot parse {label}: {error}") from error


def _metadata_license_files(
    data: bytes, expected_version: str, label: str
) -> tuple[str, ...]:
    metadata = _parse_metadata(data, label)
    name = str(metadata.get("Name", "")).strip()
    version = str(metadata.get("Version", "")).strip()
    requires_python = str(metadata.get("Requires-Python", "")).strip()
    license_expression = str(metadata.get("License-Expression", "")).strip()

    _require(
        canonicalize_name(name) == PACKAGE_NAME,
        f"{label} Name must normalize to {PACKAGE_NAME!r}, found {name!r}",
    )
    _require(
        version == expected_version,
        f"{label} Version must be {expected_version!r}, found {version!r}",
    )
    clauses = [clause.strip().replace(" ", "") for clause in requires_python.split(",")]
    _require(
        any(re.fullmatch(r">=3\.11(?:\.0+)?", clause) for clause in clauses),
        f"{label} Requires-Python must include a >=3.11 lower bound, "
        f"found {requires_python!r}",
    )
    _require(
        license_expression == LICENSE_EXPRESSION,
        f"{label} License-Expression must be {LICENSE_EXPRESSION!r}, "
        f"found {license_expression!r}",
    )

    raw_license_files = metadata.get_all("License-File", [])
    license_files = tuple(_safe_archive_name(str(value).strip()) for value in raw_license_files)
    _require(bool(license_files), f"{label} must declare at least one License-File")
    _require(
        any(Path(value).name.casefold() == "license" for value in license_files),
        f"{label} must declare LICENSE as a License-File",
    )
    return license_files


def _wheel_filename(path: Path, expected_version: str) -> tuple[str, str]:
    _require(path.name.endswith(".whl"), "wheel artifact must end in .whl")
    fields = path.name[:-4].split("-")
    _require(
        len(fields) == 5,
        "wheel filename must contain distribution, version, Python, ABI, and platform tags",
    )
    distribution, version, python_tag, abi_tag, platform_tag = fields
    _require(
        canonicalize_name(distribution) == PACKAGE_NAME,
        f"wheel filename distribution must normalize to {PACKAGE_NAME!r}",
    )
    _require(
        version == expected_version,
        f"wheel filename version must be {expected_version!r}, found {version!r}",
    )
    _require(
        python_tag == PYTHON_TAG and abi_tag == ABI_TAG,
        f"wheel tag must be {PYTHON_TAG}-{ABI_TAG}, "
        f"found {python_tag}-{abi_tag}",
    )

    if platform_tag == WINDOWS_PLATFORM:
        platform_name = "windows"
    elif LINUX_PLATFORM in platform_tag.split("."):
        platform_name = "linux"
    else:
        raise ValidationError(
            f"wheel platform must be {WINDOWS_PLATFORM!r} or contain "
            f"{LINUX_PLATFORM!r}, found {platform_tag!r}"
        )
    return platform_tag, platform_name


def _validate_wheel(
    path: Path, expected_version: str, expected_platform: str | None
) -> ValidationResult:
    platform_tag, platform_name = _wheel_filename(path, expected_version)
    if expected_platform is not None:
        _require(
            platform_name == expected_platform,
            f"wheel platform is {platform_name}, expected {expected_platform}",
        )

    files = _read_wheel(path)
    metadata_names = [name for name in files if name.endswith(".dist-info/METADATA")]
    _require(
        len(metadata_names) == 1,
        f"wheel must contain exactly one .dist-info/METADATA, found {len(metadata_names)}",
    )
    metadata_name = metadata_names[0]
    dist_info = metadata_name.removesuffix("/METADATA")
    dist_info_stem = dist_info.removesuffix(".dist-info")
    _require("-" in dist_info_stem, f"invalid dist-info directory: {dist_info!r}")
    info_distribution, info_version = dist_info_stem.rsplit("-", 1)
    _require(
        canonicalize_name(info_distribution) == PACKAGE_NAME,
        f"dist-info name must normalize to {PACKAGE_NAME!r}",
    )
    _require(
        info_version == expected_version,
        f"dist-info version must be {expected_version!r}, found {info_version!r}",
    )

    license_files = _metadata_license_files(
        files[metadata_name], expected_version, "wheel METADATA"
    )
    for license_file in license_files:
        candidates = (
            f"{dist_info}/licenses/{license_file}",
            f"{dist_info}/{license_file}",
            license_file,
        )
        _require(
            any(candidate in files for candidate in candidates),
            f"wheel is missing declared License-File {license_file!r}",
        )

    wheel_name = f"{dist_info}/WHEEL"
    record_name = f"{dist_info}/RECORD"
    _require(wheel_name in files, "wheel is missing its WHEEL metadata file")
    _require(record_name in files, "wheel is missing its RECORD file")
    wheel_metadata = _parse_metadata(files[wheel_name], "WHEEL metadata")
    tags = tuple(str(value).strip() for value in wheel_metadata.get_all("Tag", []))
    expected_tags = {
        f"{python}-{abi}-{platform}"
        for python in PYTHON_TAG.split(".")
        for abi in ABI_TAG.split(".")
        for platform in platform_tag.split(".")
    }
    _require(
        len(tags) == len(expected_tags) and set(tags) == expected_tags,
        "WHEEL metadata Tags must exactly expand the filename's compressed "
        f"tag to {sorted(expected_tags)!r}, found {tags!r}",
    )
    _require(
        str(wheel_metadata.get("Root-Is-Purelib", "")).strip().lower() == "false",
        "WHEEL metadata must declare Root-Is-Purelib: false",
    )

    for package_file in PACKAGE_FILES:
        _require(package_file in files, f"wheel is missing package file {package_file}")
    if platform_name == "windows":
        native_names = [
            name
            for name in files
            if name.startswith("sukaku_forge/_native") and name.endswith(".pyd")
        ]
    else:
        native_names = [
            name
            for name in files
            if name.startswith("sukaku_forge/_native") and name.endswith(".so")
        ]
    _require(
        len(native_names) == 1,
        f"wheel must contain exactly one platform-native _native library, found {native_names!r}",
    )
    return ValidationResult("wheel", platform_name)


def _sdist_filename(path: Path, expected_version: str) -> str:
    _require(path.name.endswith(".tar.gz"), "sdist artifact must end in .tar.gz")
    stem = path.name.removesuffix(".tar.gz")
    suffix = f"-{expected_version}"
    _require(
        stem.endswith(suffix),
        f"sdist filename version must be {expected_version!r}",
    )
    distribution = stem[: -len(suffix)]
    _require(
        canonicalize_name(distribution) == PACKAGE_NAME,
        f"sdist filename distribution must normalize to {PACKAGE_NAME!r}",
    )
    return stem


def _validate_sdist(path: Path, expected_version: str) -> ValidationResult:
    expected_root = _sdist_filename(path, expected_version)
    files = _read_sdist(path)
    _require(bool(files), "sdist contains no files")
    roots = {name.split("/", 1)[0] for name in files}
    _require(
        len(roots) == 1,
        f"sdist members must share one top-level directory, found {sorted(roots)!r}",
    )
    root = next(iter(roots))
    root_suffix = f"-{expected_version}"
    _require(
        root.endswith(root_suffix)
        and canonicalize_name(root[: -len(root_suffix)]) == PACKAGE_NAME,
        f"sdist top-level directory must identify {PACKAGE_NAME} {expected_version}, "
        f"found {root!r}",
    )
    _require(
        canonicalize_name(root) == canonicalize_name(expected_root),
        f"sdist top-level directory {root!r} does not match filename {expected_root!r}",
    )

    def member(relative: str) -> str:
        return f"{root}/{relative}"

    metadata_name = member("PKG-INFO")
    _require(metadata_name in files, "sdist is missing PKG-INFO")
    license_files = _metadata_license_files(
        files[metadata_name], expected_version, "sdist PKG-INFO"
    )
    for license_file in license_files:
        _require(
            member(license_file) in files,
            f"sdist is missing declared License-File {license_file!r}",
        )

    for relative in SDIST_FILES:
        _require(member(relative) in files, f"sdist is missing required file {relative}")
    for crate in RUST_PATH_DEPENDENCIES:
        crate_root = f"crates/{crate}"
        _require(
            member(f"{crate_root}/Cargo.toml") in files,
            f"sdist is missing {crate_root}/Cargo.toml",
        )
        source_prefix = member(f"{crate_root}/src/")
        rust_sources = [
            name
            for name in files
            if name.startswith(source_prefix) and name.endswith(".rs")
        ]
        _require(
            bool(rust_sources),
            f"sdist is missing Rust sources for path dependency {crate_root}",
        )
    return ValidationResult("sdist", None)


def _kind_for_path(path: Path, explicit_kind: str) -> str:
    if explicit_kind != "auto":
        return explicit_kind
    if path.name.endswith(".whl"):
        return "wheel"
    if path.name.endswith(".tar.gz"):
        return "sdist"
    raise ValidationError(
        "cannot infer artifact kind; use a .whl or .tar.gz filename or pass --kind"
    )


def _platform_choice(value: str) -> str | None:
    if value == "auto":
        return None
    if value in ("windows", WINDOWS_PLATFORM):
        return "windows"
    if value in ("linux", LINUX_PLATFORM):
        return "linux"
    raise ValidationError(f"unknown expected platform: {value!r}")


def validate_distribution(
    artifact: str | Path,
    expected_workspace_version: str,
    *,
    kind: str = "auto",
    platform: str = "auto",
) -> ValidationResult:
    """Validate one artifact and return its detected kind and platform."""

    path = Path(artifact)
    expected_version = normalize_workspace_version(expected_workspace_version)
    _require(path.is_file(), f"artifact does not exist or is not a file: {path}")
    try:
        _require(path.stat().st_size > 0, f"artifact is empty: {path}")
    except OSError as error:
        raise ValidationError(f"cannot stat artifact {path}: {error}") from error

    artifact_kind = _kind_for_path(path, kind)
    expected_platform = _platform_choice(platform)
    if artifact_kind == "wheel":
        return _validate_wheel(path, expected_version, expected_platform)
    if artifact_kind == "sdist":
        _require(
            expected_platform is None,
            "--platform applies only to wheel artifacts",
        )
        return _validate_sdist(path, expected_version)
    raise ValidationError(f"unknown artifact kind: {artifact_kind!r}")


def parse_arguments(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "expected_workspace_version",
        help="Cargo workspace version expected in artifact filenames and metadata",
    )
    parser.add_argument("artifacts", nargs="+", type=Path)
    parser.add_argument(
        "--kind",
        choices=("auto", "wheel", "sdist"),
        default="auto",
        help="artifact kind (default: infer independently from each filename)",
    )
    parser.add_argument(
        "--platform",
        choices=("auto", "windows", "linux", WINDOWS_PLATFORM, LINUX_PLATFORM),
        default="auto",
        help="expected wheel platform (default: infer and allow either release platform)",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    arguments = parse_arguments(argv)
    failed = False
    for artifact in arguments.artifacts:
        try:
            result = validate_distribution(
                artifact,
                arguments.expected_workspace_version,
                kind=arguments.kind,
                platform=arguments.platform,
            )
        except ValidationError as error:
            failed = True
            print(f"ERROR {artifact}: {error}", file=sys.stderr)
        else:
            detail = f"/{result.platform}" if result.platform else ""
            print(f"validated {result.kind}{detail}: {artifact}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())

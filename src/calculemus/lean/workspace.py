"""Inspecting the Lean workspace.

A certificate is worthless without knowing *what* checked it. Mathlib changes
daily; a proof that compiled against one revision may not against another. So
every certificate records the Lean toolchain and the exact Mathlib commit, read
from the workspace at the moment of verification.
"""

from __future__ import annotations

import json
import shutil
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from ..config import Config


@dataclass(frozen=True)
class Toolchain:
    """Identity of the checker, recorded into every certificate."""

    lean_toolchain: str = ""
    lean_version: str = ""
    mathlib_rev: str = ""
    mathlib_url: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def is_known(self) -> bool:
        return bool(self.lean_toolchain or self.lean_version)


@dataclass(frozen=True)
class WorkspaceStatus:
    path: Path
    exists: bool
    is_lake_project: bool
    has_manifest: bool
    mathlib_present: bool
    mathlib_built: bool
    lake_on_path: bool
    lake_executable: str = ""
    toolchain: Toolchain = Toolchain()

    @property
    def ready(self) -> bool:
        """Can we actually verify a proof right now?"""
        return (
            self.exists
            and self.is_lake_project
            and self.mathlib_present
            and self.mathlib_built
            and self.lake_on_path
        )

    def problems(self) -> list[str]:
        """Human-readable reasons `ready` is False, most fundamental first."""
        issues: list[str] = []
        if not self.lake_on_path:
            issues.append(
                "`lake` is not on PATH — install the Lean toolchain via elan "
                "(see `calculemus bootstrap`)"
            )
        if not self.exists:
            issues.append(f"workspace directory does not exist: {self.path}")
        elif not self.is_lake_project:
            issues.append(f"no lakefile.toml/lakefile.lean in {self.path}")
        elif not self.has_manifest:
            issues.append("no lake-manifest.json — run `lake update` in the workspace")
        if self.exists and self.is_lake_project and not self.mathlib_present:
            issues.append("Mathlib is not a dependency of this workspace")
        elif self.mathlib_present and not self.mathlib_built:
            issues.append(
                "Mathlib is present but not built — run `lake exe cache get` "
                "in the workspace (downloads prebuilt olean files)"
            )
        return issues


def _read_toolchain(workspace: Path) -> Toolchain:
    lean_toolchain = ""
    toolchain_file = workspace / "lean-toolchain"
    if toolchain_file.is_file():
        lean_toolchain = toolchain_file.read_text(encoding="utf-8").strip()

    mathlib_rev = ""
    mathlib_url = ""
    manifest = workspace / "lake-manifest.json"
    if manifest.is_file():
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            data = {}
        for package in data.get("packages", []):
            if package.get("name") == "mathlib":
                mathlib_rev = package.get("rev", "") or package.get("inputRev", "")
                mathlib_url = package.get("url", "")
                break

    return Toolchain(
        lean_toolchain=lean_toolchain,
        mathlib_rev=mathlib_rev,
        mathlib_url=mathlib_url,
    )


def workspace_status(config: Config) -> WorkspaceStatus:
    """Describe the workspace without running anything expensive."""
    path = config.workspace
    exists = path.is_dir()
    is_lake_project = exists and (
        (path / "lakefile.toml").is_file() or (path / "lakefile.lean").is_file()
    )
    has_manifest = exists and (path / "lake-manifest.json").is_file()

    mathlib_dir = path / ".lake" / "packages" / "mathlib"
    mathlib_present = mathlib_dir.is_dir()
    # `lake exe cache get` populates .lake/build/lib inside the mathlib package.
    build_lib = mathlib_dir / ".lake" / "build" / "lib"
    mathlib_built = build_lib.is_dir() and any(build_lib.rglob("*.olean"))

    lake_executable = shutil.which(config.lake) or ""

    return WorkspaceStatus(
        path=path,
        exists=exists,
        is_lake_project=is_lake_project,
        has_manifest=has_manifest,
        mathlib_present=mathlib_present,
        mathlib_built=mathlib_built,
        lake_on_path=bool(lake_executable),
        lake_executable=lake_executable,
        toolchain=_read_toolchain(path) if exists else Toolchain(),
    )


def bootstrap_commands(config: Config) -> list[tuple[str, str]]:
    """The commands that turn an empty machine into a working verifier.

    Returned as (description, command) rather than executed, because these
    download several gigabytes and that should be a decision the operator
    makes explicitly.
    """
    workspace = config.workspace
    parent = workspace.parent
    name = workspace.name
    return [
        (
            "Install the Lean version manager (elan)",
            "curl -sSf https://elan.lean-lang.org/elan-init.sh | sh -s -- -y",
        ),
        ("Create the parent directory", f'mkdir -p "{parent}"'),
        (
            "Create a Lake project preconfigured for Mathlib",
            f'cd "{parent}" && lake +leanprover-community/mathlib4:lts new {name} math',
        ),
        (
            "Download prebuilt Mathlib (~5 GB; building from source takes hours)",
            f'cd "{workspace}" && lake exe cache get',
        ),
        ("Build the workspace", f'cd "{workspace}" && lake build'),
    ]

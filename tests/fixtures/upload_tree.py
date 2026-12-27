"""A small upload root on disk and stored paths that point inside or outside it.

The same stored paths are used against every place that turns a stored path into
a file: the files config, the media route, the overwrite helper, the purge
service and the YouTube download cleanup.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest

WINDOWS_ONLY = pytest.mark.skipif(
    os.name != "nt",
    reason=(
        "drive letters, backslash separators and case-insensitive names are "
        "Windows path rules"
    ),
)


@dataclass(frozen=True)
class UploadTree:
    """Paths of the files that :func:`build_upload_tree` creates."""

    base: Path
    root: Path
    inside: Path
    directory: Path
    outside: Path
    outside_directory: Path
    sibling: Path

    def files(self) -> dict[str, bytes | None]:
        """Every file below ``base`` with its content, and every directory.

        A directory is listed with a trailing ``/`` and ``None`` as its content.
        Links are neither listed nor followed.
        """
        found: dict[str, bytes | None] = {}
        pending = [self.base]
        while pending:
            for entry in os.scandir(pending.pop()):
                if entry.is_symlink() or getattr(entry, "is_junction", lambda: False)():
                    continue
                relative = Path(entry.path).relative_to(self.base).as_posix()
                if entry.is_dir(follow_symlinks=False):
                    found[relative + "/"] = None
                    pending.append(Path(entry.path))
                else:
                    found[relative] = Path(entry.path).read_bytes()
        return found


def build_upload_tree(base: Path) -> UploadTree:
    """Create ``base/uploads`` with one stored file, and files next to it.

    ``uploads2`` is a sibling whose name starts with the root's name.
    """
    root = base / "uploads"
    tree = UploadTree(
        base=base,
        root=root,
        inside=root / "assets" / "youtube" / "inside.mp4",
        directory=root / "assets" / "folder",
        outside=base / "outside.mp4",
        outside_directory=base / "elsewhere",
        sibling=base / "uploads2" / "sibling.mp4",
    )
    tree.inside.parent.mkdir(parents=True)
    tree.inside.write_bytes(b"inside")
    tree.directory.mkdir()
    (tree.directory / "keep.mp4").write_bytes(b"keep")
    tree.outside.write_bytes(b"outside")
    tree.outside_directory.mkdir()
    (tree.outside_directory / "secret.mp4").write_bytes(b"secret")
    tree.sibling.parent.mkdir()
    tree.sibling.write_bytes(b"sibling")
    return tree


def link_directory(target: Path, link: Path) -> None:
    """Make ``link`` a directory link to ``target``, or skip the test.

    A symlink is used where the account may create one; on Windows a junction
    is used otherwise, which needs no privilege.
    """
    try:
        link.symlink_to(target, target_is_directory=True)
        return
    except (OSError, NotImplementedError):
        pass
    if os.name != "nt":
        pytest.skip("directory links are not available")
    import _winapi

    _winapi.CreateJunction(str(target), str(link))


def fail_resolving(monkeypatch: pytest.MonkeyPatch, path: Path) -> None:
    """Make ``Path.resolve`` raise ``OSError`` for ``path``; other paths resolve."""
    resolve = Path.resolve

    def resolve_or_fail(self: Path, strict: bool = False) -> Path:
        if self == path:
            raise OSError("the path cannot be resolved")
        return resolve(self, strict=strict)

    monkeypatch.setattr(Path, "resolve", resolve_or_fail)


def link_file(target: Path, link: Path) -> None:
    """Make ``link`` a symlink to the file ``target``, or skip the test."""
    try:
        link.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("file symlinks are not available")


def _other_drive(tree: UploadTree) -> str:
    return "Q:" if tree.root.drive.upper() != "Q:" else "R:"


def _unc(path: Path) -> str:
    return f"\\\\localhost\\{path.drive[0]}$" + str(path)[2:]


StoredPath = Callable[[UploadTree], str]


def _rows(rows: list[tuple[str, StoredPath, bool]]) -> list:
    return [
        pytest.param(build, id=name, marks=[WINDOWS_ONLY] if windows_only else [])
        for name, build, windows_only in rows
    ]


# Stored paths that name ``tree.inside``.
STORED_PATHS_OF_THE_INSIDE_FILE = _rows(
    [
        ("relative", lambda tree: "assets/youtube/inside.mp4", False),
        ("dot-segments", lambda tree: "assets/./folder/../youtube/inside.mp4", False),
        (
            "leaves-and-re-enters",
            lambda tree: "../uploads/assets/youtube/inside.mp4",
            False,
        ),
        ("absolute", lambda tree: str(tree.inside), False),
        ("trailing-separator", lambda tree: "assets/youtube/inside.mp4/", False),
        ("backslashes", lambda tree: "assets\\youtube\\inside.mp4", True),
        ("mixed-separators", lambda tree: "assets\\youtube/inside.mp4", True),
        ("other-letter-case", lambda tree: "ASSETS/YouTube/INSIDE.MP4", True),
        ("absolute-other-letter-case", lambda tree: str(tree.inside).upper(), True),
        (
            "drive-relative",
            lambda tree: f"{tree.root.drive}assets\\youtube\\inside.mp4",
            True,
        ),
        ("device-path", lambda tree: "\\\\.\\" + str(tree.inside), True),
    ]
)

# Stored paths that every place refuses. None of them may change a file.
# The rows ``filesystem-root``, ``another-drive`` and ``drive-root`` name a path at
# the root of a drive, outside pytest's ``tmp_path``. Every place only resolves
# such a path and refuses it, and no test creates or writes a file there.
STORED_PATHS_OUTSIDE_THE_ROOT = _rows(
    [
        ("parent-directory", lambda tree: "../outside.mp4", False),
        ("parent-directory-deeper", lambda tree: "assets/../../outside.mp4", False),
        ("parent-directory-missing-file", lambda tree: "../missing.mp4", False),
        ("absolute", lambda tree: str(tree.outside), False),
        ("sibling-name-prefix", lambda tree: "../uploads2/sibling.mp4", False),
        ("sibling-name-prefix-absolute", lambda tree: str(tree.sibling), False),
        ("filesystem-root", lambda tree: "/outside.mp4", False),
        ("backslash-parent-directory", lambda tree: "..\\outside.mp4", True),
        (
            "drive-relative-parent-directory",
            lambda tree: f"{tree.root.drive}..\\outside.mp4",
            True,
        ),
        ("another-drive", lambda tree: _other_drive(tree) + "\\outside.mp4", True),
        ("drive-root", lambda tree: "\\outside.mp4", True),
        ("absolute-other-letter-case", lambda tree: str(tree.outside).upper(), True),
        ("unc-path-to-the-inside-file", lambda tree: _unc(tree.inside), True),
        (
            "extended-length-path-to-the-inside-file",
            lambda tree: "\\\\?\\" + str(tree.inside),
            True,
        ),
    ]
)

# A NUL character cannot be part of a file name on any supported platform.
STORED_PATHS_WITH_NUL = [
    pytest.param("assets/youtube/in\x00side.mp4", id="nul-inside-a-name"),
    pytest.param("assets/youtube/inside.mp4\x00", id="nul-at-the-end"),
]

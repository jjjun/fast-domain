"""The rule that keeps a stored path inside the upload root."""

from __future__ import annotations

from pathlib import Path

import pytest

from fast_domain.files.paths import resolve_within_root
from tests.fixtures.upload_tree import (
    STORED_PATHS_OF_THE_INSIDE_FILE,
    STORED_PATHS_OUTSIDE_THE_ROOT,
    STORED_PATHS_WITH_NUL,
    build_upload_tree,
    link_directory,
    link_file,
)

OUTSIDE = "^storage_path resolves outside upload root$"


def _joined(root: Path, stored_path: str) -> Path:
    path = Path(stored_path)
    return path if path.is_absolute() else root / path


@pytest.mark.parametrize("stored_path", STORED_PATHS_OF_THE_INSIDE_FILE)
def test_resolve_within_root_returns_the_resolved_path_inside_the_root(
    tmp_path, stored_path
):
    tree = build_upload_tree(tmp_path)
    root = tree.root.resolve()

    resolved = resolve_within_root(root, _joined(root, stored_path(tree)))

    assert str(resolved) == str(tree.inside.resolve())


@pytest.mark.parametrize("stored_path", STORED_PATHS_OUTSIDE_THE_ROOT)
def test_resolve_within_root_rejects_every_path_outside_the_root(tmp_path, stored_path):
    tree = build_upload_tree(tmp_path)
    root = tree.root.resolve()
    before = tree.files()

    with pytest.raises(ValueError, match=OUTSIDE):
        resolve_within_root(root, _joined(root, stored_path(tree)))

    assert tree.files() == before


@pytest.mark.parametrize(
    ("relative", "expected"),
    [
        pytest.param(".", "", id="root"),
        pytest.param("", "", id="empty"),
        pytest.param("assets/..", "", id="back-to-the-root"),
        pytest.param("assets/folder", "assets/folder", id="directory"),
        pytest.param(
            "assets/youtube/missing.mp4", "assets/youtube/missing.mp4", id="missing-file"
        ),
        pytest.param(
            "missing/deeper/file.mp4", "missing/deeper/file.mp4", id="missing-directory"
        ),
    ],
)
def test_resolve_within_root_accepts_the_root_and_paths_that_do_not_name_a_file(
    tmp_path, relative, expected
):
    tree = build_upload_tree(tmp_path)
    root = tree.root.resolve()
    before = tree.files()

    assert resolve_within_root(root, root / relative) == root / expected
    assert tree.files() == before


def test_resolve_within_root_compares_whole_path_segments(tmp_path):
    tree = build_upload_tree(tmp_path)
    root = tree.root.resolve()

    with pytest.raises(ValueError, match=OUTSIDE):
        resolve_within_root(root, tree.sibling)
    with pytest.raises(ValueError, match=OUTSIDE):
        resolve_within_root(root, Path(str(root) + "2"))
    with pytest.raises(ValueError, match=OUTSIDE):
        resolve_within_root(root, root.parent)


@pytest.mark.parametrize("stored_path", STORED_PATHS_WITH_NUL)
def test_resolve_within_root_does_not_convert_the_error_for_a_nul_character(
    tmp_path, stored_path
):
    tree = build_upload_tree(tmp_path)
    root = tree.root.resolve()

    with pytest.raises(ValueError, match="null"):
        resolve_within_root(root, root / stored_path)


def test_resolve_within_root_rejects_a_directory_link_that_leaves_the_root(tmp_path):
    tree = build_upload_tree(tmp_path)
    root = tree.root.resolve()
    link_directory(tree.outside_directory, tree.root / "assets" / "linked")

    for relative in (
        "assets/linked/secret.mp4",
        "assets/linked/missing.mp4",
        "assets/linked",
    ):
        with pytest.raises(ValueError, match=OUTSIDE):
            resolve_within_root(root, root / relative)


def test_resolve_within_root_rejects_a_file_symlink_that_leaves_the_root(tmp_path):
    tree = build_upload_tree(tmp_path)
    root = tree.root.resolve()
    link_file(tree.outside, tree.root / "assets" / "youtube" / "linked.mp4")

    with pytest.raises(ValueError, match=OUTSIDE):
        resolve_within_root(root, root / "assets" / "youtube" / "linked.mp4")


def test_resolve_within_root_follows_a_directory_link_that_stays_inside(tmp_path):
    tree = build_upload_tree(tmp_path)
    root = tree.root.resolve()
    link_directory(tree.inside.parent, tree.root / "assets" / "alias")

    resolved = resolve_within_root(root, root / "assets" / "alias" / "inside.mp4")

    assert resolved == tree.inside.resolve()


def test_resolve_within_root_expects_the_caller_to_resolve_the_root(tmp_path):
    # The root is compared as it is given. A caller that passes a link to the
    # root gets every path refused, because paths are resolved and the root is not.
    tree = build_upload_tree(tmp_path)
    linked_root = tmp_path / "linked_uploads"
    link_directory(tree.root, linked_root)
    inside = linked_root / "assets" / "youtube" / "inside.mp4"

    with pytest.raises(ValueError, match=OUTSIDE):
        resolve_within_root(linked_root, inside)

    assert resolve_within_root(linked_root.resolve(), inside) == tree.inside.resolve()


def test_resolve_within_root_resolves_a_relative_path_from_the_working_directory(
    tmp_path, monkeypatch
):
    tree = build_upload_tree(tmp_path)
    root = tree.root.resolve()
    monkeypatch.chdir(tmp_path)

    resolved = resolve_within_root(root, Path("uploads/assets/youtube/inside.mp4"))

    assert resolved == tree.inside.resolve()
    with pytest.raises(ValueError, match=OUTSIDE):
        resolve_within_root(root, Path("outside.mp4"))

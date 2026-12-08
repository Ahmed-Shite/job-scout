"""Tests for the profile loader and ``init_profile``."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
import yaml

from job_scout.interfaces import ProfileError
from job_scout.profile_loader import (
    LIVE_SOURCES,
    PROFILE_NAME_RE,
    enable_live_sources,
    init_profile,
    list_profiles,
    load_profile,
    resolve_profiles_root,
    validate_profile_name,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def root(tmp_path: Path) -> Path:
    """A profiles root containing a copy of ``_example``."""
    shutil.copytree(REPO_ROOT / "profiles" / "_example", tmp_path / "_example")
    return tmp_path


def _write_profile(root: Path, name: str, yaml_text: str, cv: str = "My CV") -> Path:
    directory = root / name
    directory.mkdir()
    (directory / "profile.yaml").write_text(yaml_text, encoding="utf-8")
    (directory / "cv.md").write_text(cv, encoding="utf-8")
    return directory


# --------------------------------------------------------------------------- names


@pytest.mark.parametrize("name", ["alice", "a", "bob-2", "x_y", "_example", "0abc", "a" * 40])
def test_valid_names(name: str) -> None:
    assert validate_profile_name(name) == name


@pytest.mark.parametrize(
    "name",
    ["", "..", "../etc", "a/b", "a\\b", "Alice", "-a", "_other", "a b", "a" * 41, "a\n", "ä"],
)
def test_invalid_names_raise_profile_error(name: str) -> None:
    with pytest.raises(ProfileError) as info:
        validate_profile_name(name)
    assert info.value.hint is not None


def test_name_pattern_is_exported() -> None:
    assert PROFILE_NAME_RE.match("alice")


def test_resolve_root_prefers_cli_then_env_then_default(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("JOB_SCOUT_PROFILES_DIR", str(tmp_path / "env"))
    assert resolve_profiles_root(tmp_path / "cli") == tmp_path / "cli"
    assert resolve_profiles_root() == tmp_path / "env"
    monkeypatch.delenv("JOB_SCOUT_PROFILES_DIR")
    assert resolve_profiles_root() == Path("profiles")
    monkeypatch.setenv("JOB_SCOUT_PROFILES_DIR", "   ")
    assert resolve_profiles_root() == Path("profiles")


def test_list_profiles_skips_example_and_files(root: Path) -> None:
    (root / "zed").mkdir()
    (root / "amy").mkdir()
    (root / "notes.txt").write_text("x", encoding="utf-8")
    (root / "Bad Name").mkdir()
    assert list_profiles(root) == ["amy", "zed"]
    assert list_profiles(root / "missing") == []


# --------------------------------------------------------------------------- load


def test_load_example_profile(root: Path) -> None:
    loaded = load_profile("_example", root)
    assert loaded.profile.name == "_example"
    assert "Backend Engineer" in loaded.profile.target_titles
    assert loaded.cv_text.strip()
    assert loaded.paths.db == root / "_example" / "data" / "jobs.db"


def test_load_unknown_profile_lists_existing(root: Path) -> None:
    (root / "amy").mkdir()
    with pytest.raises(ProfileError) as info:
        load_profile("nope", root)
    assert "not found" in info.value.message
    assert info.value.hint is not None
    assert "amy" in info.value.hint
    assert "job-scout init nope" in info.value.hint


def test_load_rejects_path_traversal(root: Path) -> None:
    with pytest.raises(ProfileError):
        load_profile("../_example", root)


def test_missing_profile_yaml(root: Path) -> None:
    (root / "amy").mkdir()
    with pytest.raises(ProfileError, match=r"profile\.yaml not found"):
        load_profile("amy", root)


def test_invalid_yaml_syntax(root: Path) -> None:
    _write_profile(root, "amy", "target_titles: [unclosed")
    with pytest.raises(ProfileError, match="not valid YAML"):
        load_profile("amy", root)


def test_yaml_must_be_a_mapping(root: Path) -> None:
    _write_profile(root, "amy", "- just\n- a list\n")
    with pytest.raises(ProfileError, match="key: value"):
        load_profile("amy", root)


def test_unreadable_yaml_bytes(root: Path) -> None:
    directory = _write_profile(root, "amy", "target_titles: [Dev]\n")
    (directory / "profile.yaml").write_bytes(b"\xff\xfe\x00bad")
    with pytest.raises(ProfileError, match="Cannot read"):
        load_profile("amy", root)


def test_validation_errors_name_each_bad_field(root: Path) -> None:
    text = "target_titles: []\nskills:\n  must_have: nope\nbogus_key: 1\n"
    _write_profile(root, "amy", text)
    with pytest.raises(ProfileError) as info:
        load_profile("amy", root)
    message = info.value.message
    assert "target_titles" in message
    assert "skills.must_have" in message
    assert "bogus_key" in message


def test_missing_cv(root: Path) -> None:
    directory = _write_profile(root, "amy", "target_titles: [Dev]\n")
    (directory / "cv.md").unlink()
    with pytest.raises(ProfileError, match=r"cv\.md not found"):
        load_profile("amy", root)


def test_empty_cv(root: Path) -> None:
    _write_profile(root, "amy", "target_titles: [Dev]\n", cv="  \n\n")
    with pytest.raises(ProfileError, match="empty"):
        load_profile("amy", root)


def test_undecodable_cv(root: Path) -> None:
    directory = _write_profile(root, "amy", "target_titles: [Dev]\n")
    (directory / "cv.md").write_bytes(b"\xff\xfe\x00bad")
    with pytest.raises(ProfileError, match="Cannot read"):
        load_profile("amy", root)


def test_yaml_name_key_cannot_override_directory_name(root: Path) -> None:
    _write_profile(root, "amy", "name: someone-else\ntarget_titles: [Dev]\n")
    assert load_profile("amy", root).profile.name == "amy"


# --------------------------------------------------------------------------- init


def test_init_copies_files_and_flips_sources(root: Path) -> None:
    path = init_profile("friend", root)
    assert path == root / "friend"
    assert (path / "cv.md").read_text() == (root / "_example" / "cv.md").read_text()
    assert (path / ".env").read_text() == (root / "_example" / ".env.example").read_text()
    assert not (path / "data").exists()
    sources = load_profile("friend", root).profile.sources
    assert sources["demo"].enabled is False
    for name in LIVE_SOURCES:
        assert sources[name].enabled is True, name
    assert sources["jobspy"].enabled is False


def test_init_preserves_comments_and_other_lines(root: Path) -> None:
    original = (root / "_example" / "profile.yaml").read_text(encoding="utf-8")
    path = init_profile("friend", root)
    new = (path / "profile.yaml").read_text(encoding="utf-8")
    changed = [
        (a, b) for a, b in zip(original.splitlines(), new.splitlines(), strict=True) if a != b
    ]
    assert len(changed) == 1 + len(LIVE_SOURCES)
    assert all("enabled:" in a and "enabled:" in b for a, b in changed)
    assert "# Per-source settings." in new
    assert yaml.safe_load(new)["max_job_age_days"] == 14


def test_init_refuses_to_overwrite(root: Path) -> None:
    init_profile("friend", root)
    with pytest.raises(ProfileError, match="already exists"):
        init_profile("friend", root)


def test_init_rejects_bad_and_reserved_names(root: Path) -> None:
    with pytest.raises(ProfileError):
        init_profile("../evil", root)
    with pytest.raises(ProfileError, match="reserved"):
        init_profile("_example", root)
    assert not (root.parent / "evil").exists()


def test_init_needs_the_example_folder(tmp_path: Path) -> None:
    with pytest.raises(ProfileError, match="example profile files"):
        init_profile("friend", tmp_path)


def test_init_cleans_up_when_copy_fails(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(src: object, dst: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(shutil, "copyfile", boom)
    with pytest.raises(ProfileError, match="disk full"):
        init_profile("friend", root)
    assert not (root / "friend").exists()


def test_enable_live_sources_handles_odd_layouts() -> None:
    text = (
        "# top comment\n"
        "sources:\n"
        "  # comment inside\n"
        "  demo:   # trailing\n"
        "    enabled: true   # keep me\n"
        "    max_results: 5\n"
        "\n"
        "  remotive:\r\n"
        "    enabled: false\r\n"
        "  jobspy:\n"
        "    enabled: false\n"
        "notify:\n"
        "  remoteok:\n"
        "    enabled: false\n"
    )
    out = enable_live_sources(text)
    assert "    enabled: false   # keep me\n" in out
    assert "    enabled: true\r\n" in out
    assert "  jobspy:\n    enabled: false\n" in out
    assert out.endswith("  remoteok:\n    enabled: false\n")  # outside sources: untouched

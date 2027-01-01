import json
from datetime import date
from pathlib import Path

import pytest

from ofxkit import __version__
from scripts.release import compare, finalize_changelog, release_notes, release_tag


def test_release_manifest_matches_public_version() -> None:
    version = json.loads(Path(".release-please-manifest.json").read_text())["."]
    assert release_tag(__version__, version, "", "") == f"v{__version__}"
    assert release_tag("1.10.0", "1.10.0", "v1.10.0", "1.9.9") == "v1.10.0"


@pytest.mark.parametrize(
    "version,manifest,tag,previous",
    [
        ("0.2.1", "0.2.0", "", ""),
        ("0.2.1", "0.2.1", "v0.2.2", ""),
        ("0.2.1", "0.2.1", "", "0.2.1"),
        ("0.2.1", "0.2.1", "", "0.3.0"),
        ("0.2.1rc1", "0.2.1rc1", "", ""),
        ("0.2.01", "0.2.01", "", ""),
    ],
)
def test_reject_invalid_release(
    version: str, manifest: str, tag: str, previous: str
) -> None:
    with pytest.raises(SystemExit):
        release_tag(version, manifest, tag, previous)


def test_retry_requires_matching_distributions() -> None:
    expected = {"wheel": "first", "source": "second"}
    assert not compare(expected, {})
    assert not compare(expected, {"wheel": "first"})
    assert compare(expected, expected.copy())
    with pytest.raises(SystemExit, match="Conflicting"):
        compare(expected, {"source": "different"})
    with pytest.raises(SystemExit, match="Conflicting"):
        compare(expected, {"extra": "first"})


HISTORY = "## 0.1.0 (2026-12-31)\n\n- Original notes.\n"
DRAFT = "### Breaking changes\n\n- **Recovery** — Check `issue.action`."
BASE = f"# Changelog\n\n## Unreleased\n\n{DRAFT}\n\n{HISTORY}"
GENERATED = "# Changelog\n\n## [0.2.0](https://example.org/compare) (2027-01-03)\n\n- Generated.\n"
RELEASE_DAY = date(2027, 1, 3)


def test_only_preflight_previews_unreleased_changes() -> None:
    assert release_notes(BASE, "0.1.0", preview=True) == DRAFT
    assert release_notes(BASE, "0.1.0") == "- Original notes."
    assert (
        release_notes(BASE.replace(DRAFT, ""), "0.1.0", preview=True)
        == "- Original notes."
    )


def test_release_promotes_draft_once_and_preserves_history() -> None:
    result = finalize_changelog(BASE, GENERATED, "0.2.0", RELEASE_DAY)
    assert (
        result
        == f"# Changelog\n\n## Unreleased\n\n## 0.2.0 (2027-01-03)\n\n{DRAFT}\n\n{HISTORY}"
    )
    assert release_notes(result, "0.2.0") == DRAFT
    assert finalize_changelog(BASE, result, "0.2.0", RELEASE_DAY) == result
    with pytest.raises(SystemExit, match="must increase"):
        finalize_changelog(result, GENERATED, "0.2.0", RELEASE_DAY)


def test_empty_draft_uses_only_current_generated_notes() -> None:
    empty = BASE.replace(DRAFT, "")
    result = finalize_changelog(
        empty, GENERATED + empty.removeprefix("# Changelog"), "0.2.0", RELEASE_DAY
    )
    assert release_notes(result, "0.2.0") == "- Generated."
    assert result.endswith(HISTORY)


@pytest.mark.parametrize("preview", [True, False])
@pytest.mark.parametrize(
    "text",
    [
        BASE,
        GENERATED.replace("0.2.0", "0.2.01"),
        GENERATED.replace("- Generated.", "") + HISTORY,
        GENERATED.replace("0.2.0", "0.3.0") + GENERATED.removeprefix("# Changelog"),
    ],
)
def test_release_rejects_missing_or_stale_notes(text: str, preview: bool) -> None:
    with pytest.raises(SystemExit, match="Missing release notes"):
        release_notes(text, "0.2.0", preview=preview)

import json
from pathlib import Path

import pytest

from ofxkit import __version__
from scripts.release import compare, release_tag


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

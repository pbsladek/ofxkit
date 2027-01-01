"""Prepare release evidence and compare the tested files with PyPI."""

import argparse
import hashlib
import json
import re
import sys
import time
import tomllib
from datetime import UTC, date, datetime
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import urlopen

from ofxkit import __version__

from .check_dist import check_dist

ROOT = Path("build/release")
DIST = ROOT / "dist"
CHANGELOG = Path("CHANGELOG.md")


def version_number(value: str) -> tuple[int, ...]:
    if not re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", value):
        raise SystemExit("Expected a stable major.minor.patch version")
    return tuple(map(int, value.split(".")))


def release_tag(version: str, manifest: str, requested: str, previous: str) -> str:
    current = version_number(version)
    tag = f"v{version}"
    if manifest != version or (requested and requested != tag):
        raise SystemExit("Release tag, manifest and package version must agree")
    if previous and current <= version_number(previous):
        raise SystemExit("The release version must increase")
    return tag


def checksums() -> dict[str, str]:
    check_dist(DIST, __version__)
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(DIST.glob("ofxkit-*"))
    }


def split_changelog(text: str) -> tuple[str, str | None, str]:
    preamble, _, sections = text.partition("\n## ")
    if not sections.startswith("Unreleased\n"):
        return preamble.rstrip(), None, sections
    draft, _, sections = sections.removeprefix("Unreleased\n").partition("\n## ")
    return preamble.rstrip(), draft.strip(), sections


def release_notes(text: str, version: str, *, preview: bool = False) -> str:
    _, draft, sections = split_changelog(text)
    header, _, body = sections.partition("\n## ")[0].partition("\n")
    if not re.match(rf"\[?{re.escape(version)}(?:\]| |$)", header) or not body.strip():
        raise SystemExit("Missing release notes for this version")
    return draft if preview and draft else body.strip()


def finalize_changelog(base: str, generated: str, version: str, today: date) -> str:
    preamble, draft, history = split_changelog(base)
    previous = history.partition(" ")[0]
    if draft is None or not previous:
        raise SystemExit("Expected Unreleased followed by the previous release")
    if version_number(version) <= version_number(previous):
        raise SystemExit("The release version must increase")
    notes = draft or release_notes(generated, version)
    return (
        f"{preamble}\n\n## Unreleased\n\n## {version} ({today})\n\n"
        f"{notes}\n\n## {history}"
    )


def prepare(requested: str, previous: str, *, preview: bool = False) -> None:
    project = tomllib.loads(Path("pyproject.toml").read_text())["project"]
    manifest = json.loads(Path(".release-please-manifest.json").read_text())
    if project["name"] != "ofxkit" or project["version"] != __version__:
        raise SystemExit("Package metadata and Python version disagree")
    tag = release_tag(__version__, manifest["."], requested, previous)
    notes = release_notes(CHANGELOG.read_text(), __version__, preview=preview)
    hashes = checksums()
    (ROOT / "notes.md").write_text(notes + "\n")
    (ROOT / "SHA256SUMS").write_text(
        "".join(f"{digest}  {name}\n" for name, digest in hashes.items())
    )
    print(tag)


def compare(expected: dict[str, str], remote: dict[str, str]) -> bool:
    if not remote.items() <= expected.items():
        raise SystemExit("Conflicting files already published on PyPI")
    return remote == expected


def check_pypi(*, verify: bool) -> None:
    expected = checksums()
    for attempt in range(12 if verify else 1):
        if attempt:
            time.sleep(5)
        try:
            with urlopen(
                f"https://pypi.org/pypi/ofxkit/{__version__}/json", timeout=15
            ) as response:
                files = json.load(response)["urls"]
        except HTTPError as error:
            if error.code != 404:
                raise
            files = []
        remote = {item["filename"]: item["digests"]["sha256"] for item in files}
        if compare(expected, remote):
            print("complete")
            return
    if verify:
        raise SystemExit("PyPI did not return the tested distributions")
    print("pending")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command",
        choices=("prepare", "finalize-changelog", "check-pypi", "verify-pypi"),
    )
    parser.add_argument("--preview", action="store_true")
    parser.add_argument("--tag", default="")
    parser.add_argument("--previous", default="")
    args = parser.parse_args()
    if args.command == "prepare":
        prepare(args.tag, args.previous, preview=args.preview)
    elif args.command == "finalize-changelog":
        notes = finalize_changelog(
            sys.stdin.read(),
            CHANGELOG.read_text(),
            __version__,
            datetime.now(UTC).date(),
        )
        CHANGELOG.write_text(notes)
    else:
        check_pypi(verify=args.command == "verify-pypi")


if __name__ == "__main__":
    main()

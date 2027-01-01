import tarfile
import zipfile
from pathlib import Path


def check_contents(names: list[str]) -> None:
    if any("references/ofx/" in name for name in names):
        raise SystemExit("OFX reference material found in distribution")
    if any(name.lower().endswith((".ofx", ".qfx")) for name in names):
        raise SystemExit("Statement fixture found in distribution")
    for required in (
        "ofxkit/py.typed",
        "ofxkit/_validation/statement_rules.json",
        "LICENSE",
    ):
        if not any(name.endswith(required) for name in names):
            raise SystemExit(f"Missing {required} in distribution")


def check_dist(dist: Path, version: str) -> None:
    wheel = dist / f"ofxkit-{version}-py3-none-any.whl"
    source = dist / f"ofxkit-{version}.tar.gz"
    if {p for p in dist.iterdir() if p.name != ".gitignore"} != {wheel, source}:
        raise SystemExit(
            f"Expected only the ofxkit {version} wheel and source distribution"
        )
    with zipfile.ZipFile(wheel) as archive:
        check_contents(archive.namelist())
    with tarfile.open(source) as tar:
        check_contents(tar.getnames())


if __name__ == "__main__":
    from ofxkit import __version__

    check_dist(Path("dist"), __version__)

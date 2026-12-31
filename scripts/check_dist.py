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


dist = Path("dist")
(wheel,) = dist.glob("*.whl")
(source,) = dist.glob("*.tar.gz")
with zipfile.ZipFile(wheel) as archive:
    check_contents(archive.namelist())
with tarfile.open(source) as tar:
    check_contents(tar.getnames())

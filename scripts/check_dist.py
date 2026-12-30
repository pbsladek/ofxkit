import tarfile
import zipfile
from pathlib import Path


def check_contents(names: list[str]) -> None:
    if any(name.lower().endswith((".ofx", ".qfx")) for name in names):
        raise SystemExit("Statement fixture found in distribution")
    for required in ("ofxkit/py.typed", "LICENSE", "AUTHORS"):
        if not any(name.endswith(required) for name in names):
            raise SystemExit(f"Missing {required} in distribution")


dist = Path("dist")
(wheel,) = dist.glob("*.whl")
(source,) = dist.glob("*.tar.gz")
with zipfile.ZipFile(wheel) as archive:
    check_contents(archive.namelist())
with tarfile.open(source) as tar:
    check_contents(tar.getnames())

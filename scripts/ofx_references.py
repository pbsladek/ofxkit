"""Verify the OFX reference downloads and optionally unpack schemas offline."""

import argparse
import hashlib
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1] / "references" / "ofx"


def verify() -> list[Path]:
    files = []
    for line in (ROOT / "SHA256SUMS").read_text(encoding="ascii").splitlines():
        digest, name = line.split("  ", 1)
        path = ROOT / name
        if not path.is_file() or not path.resolve().is_relative_to(ROOT):
            raise SystemExit(f"Missing or invalid OFX reference {name}")
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                raise SystemExit(f"Checksum mismatch for {name}")
        files.append(path)
    downloads = {p for p in ROOT.glob("*/*") if p.name != ".DS_Store"}
    if not files or len(files) != len(downloads) or set(files) != downloads:
        raise SystemExit("OFX reference inventory does not match SHA256SUMS")
    return files


def unpack(archive: ZipFile, directory: Path, *, nested: bool = False) -> None:
    for item in archive.infolist():
        name = Path(item.filename)
        if name.name != item.filename or "\\" in item.filename:
            raise SystemExit("Unexpected path in OFX reference archive")
        if name.suffix.lower() == ".zip" and not nested:
            with ZipFile(BytesIO(archive.read(item))) as schemas:
                unpack(schemas, directory, nested=True)
        elif name.suffix.lower() in {".xsd", ".dtd", ".pdf"}:
            with (directory / name).open("xb") as stream:
                stream.write(archive.read(item))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--extract", type=Path, help="New directory for DTDs, XSDs and archived PDFs"
    )
    destination = parser.parse_args().extract
    files = verify()
    print(f"Verified {len(files)} OFX downloads")
    if destination is None:
        return
    if destination.exists():
        raise SystemExit("Choose a new extraction directory")
    destination.mkdir(parents=True)
    for path in files:
        if path.suffix == ".zip":
            directory = destination / path.parent.name
            directory.mkdir()
            with ZipFile(path) as archive:
                unpack(archive, directory)
    print(f"Extracted references to {destination}")


if __name__ == "__main__":
    main()

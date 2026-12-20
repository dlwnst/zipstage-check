"""Show a passing build, package drift and repeated payloads using temporary files."""

from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from zipstage_check import main


def demo(root: Path) -> None:
    stage = root / "dist"
    stage.mkdir()
    files = {"LICENSE": "MIT", "app.txt": "new", "a.txt": "shared", "b.txt": "shared"}
    for name, text in files.items():
        (stage / name).write_text(text, encoding="utf-8")
    output = root / "release.zip"
    for broken in (False, True):
        if broken:
            del files["LICENSE"]
            files.update({"app.txt": "old", "debug.log": "debug"})
        with ZipFile(output, "w", ZIP_DEFLATED) as archive:
            for name, text in files.items():
                archive.writestr(name, text)
        status = main(["verify", str(output), str(stage), "--json"])
        if status != int(broken):
            raise RuntimeError("Unexpected verification result")
    if main(["duplicates", str(output)]) != 0:
        raise RuntimeError("Duplicate scan failed")


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        demo(Path(directory))

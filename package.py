"""Make a portable Python zipapp and use the checker on its own output."""

import tempfile
import zipfile
from pathlib import Path

from zipstage_check import __version__, main


def build() -> Path:
    here = Path(__file__).resolve().parent
    target = here / "dist" / f"zipstage-check-{__version__}.pyz"
    target.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as directory:
        stage = Path(directory)
        for name in ("zipstage_check.py", "LICENSE"):
            (stage / name).write_bytes((here / name).read_bytes())
        (stage / "__main__.py").write_bytes(
            b"from zipstage_check import main\nraise SystemExit(main())\n"
        )
        with zipfile.ZipFile(target, "w") as archive:
            for path in sorted(stage.iterdir()):
                info = zipfile.ZipInfo(path.name, date_time=(1980, 1, 1, 0, 0, 0))
                info.create_system = 3
                info.external_attr = 0o100644 << 16
                archive.writestr(info, path.read_bytes())
        if main(["verify", str(target), str(stage)]) != 0:
            raise RuntimeError("Portable package check failed")
    return target


if __name__ == "__main__":
    print(build().name)

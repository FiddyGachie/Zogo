from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.zogo_release.scaffold.archive import write_archive


def main() -> int:
    template = ROOT / "domains/_template"
    files = {
        path.relative_to(template).as_posix(): path.read_bytes()
        for path in sorted(template.rglob("*"))
        if path.is_file()
    }
    version = (template / "TEMPLATE_VERSION").read_text(encoding="utf-8").strip()
    write_archive(ROOT / "build", "zogo-app-template.zip", files, version)
    print("TEMPLATE_ARCHIVE_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

from __future__ import annotations

import hashlib
import io
import zipfile
from pathlib import Path


def build_archive(files: dict[str, bytes], version: str) -> bytes:
    buffer = io.BytesIO()
    timestamp = (1980, 1, 1, 0, 0, 0)
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        archive.comment = b""
        for name in sorted(files):
            info = zipfile.ZipInfo(name, date_time=timestamp)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            archive.writestr(info, files[name])
    return buffer.getvalue()


def write_archive(
    out_dir: Path, archive_name: str, files: dict[str, bytes], version: str
) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    archive = out_dir / archive_name
    payload = build_archive(files, version)
    archive.write_bytes(payload)
    digest = archive.with_suffix(archive.suffix + ".sha256")
    digest.write_text(hashlib.sha256(payload).hexdigest() + "\n", encoding="ascii", newline="\n")
    return archive, digest

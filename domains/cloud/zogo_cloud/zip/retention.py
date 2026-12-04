"""Sweeps for stale run directories (R33.12 c) and expired uploaded objects (R32.10).

Neither sweep follows a link. Neither puts a name, path or key in an error: results are counts.
The expiry sweep works on the rows it is given (the in-memory ``CloudStore`` has no Zip_Upload
table yet) and reports each state change through ``mark_expired`` so the caller persists it.
"""

from __future__ import annotations

import os
import stat
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import UUID

from platform_core.repositories.errors import NotFound
from platform_core.storage.adapter import InvalidStorageKeyError, StorageUnavailable

from zogo_cloud.zip.workdir import is_link_or_reparse, is_run_dir_name, remove_run_dir

if TYPE_CHECKING:
    from platform_core.request_context import RequestContext
    from platform_core.storage.adapter import StorageAdapter

    from zogo_cloud.store import CloudStore

DIR_SWEEP_INTERVAL_SECONDS = 600
EXPIRY_SWEEP_INTERVAL_SECONDS = 3600


@dataclass(frozen=True)
class DirSweepResult:
    removed: int
    failed: int
    kept_fresh: int


def sweep_stale_run_dirs(
    work_dir: Path,
    *,
    max_age_minutes: int,
    now_epoch: Callable[[], float] = time.time,
    is_active: Callable[[str], bool] = lambda _name: False,
) -> DirSweepResult:
    """Remove ``run-*`` entries older than the maximum age whose Mission is terminal or unknown.

    ``is_active(name)`` answers whether the Mission that owns the run directory is still
    running; the default treats every Mission as unknown. Only entries named like a run
    directory are touched. A link or junction with such a name is removed itself, never entered.
    """
    removed = failed = fresh = 0
    cutoff = now_epoch() - max_age_minutes * 60
    try:
        with os.scandir(work_dir) as scan:
            names = [entry.name for entry in scan]
    except OSError:
        return DirSweepResult(0, 0, 0)
    for name in sorted(names):
        if not is_run_dir_name(name):
            continue
        path = work_dir / name
        try:
            info = os.lstat(path)
        except OSError:
            continue
        if not (stat.S_ISDIR(info.st_mode) or is_link_or_reparse(path)):
            continue
        if info.st_mtime > cutoff or is_active(name):
            fresh += 1
            continue
        if remove_run_dir(path):
            removed += 1
        else:
            failed += 1
    return DirSweepResult(removed, failed, fresh)


@dataclass(frozen=True)
class StoredZipUpload:
    """The fields of a Zip_Upload row that the expiry sweep needs."""

    tenant_id: UUID
    upload_id: UUID
    object_key: str  # relative key under the platform storage prefix
    object_state: str
    retention_until: datetime


@dataclass(frozen=True)
class ExpirySweepResult:
    expired: int
    failed: int


def sweep_expired_uploads(
    uploads: Iterable[StoredZipUpload],
    *,
    now: datetime,
    storage: StorageAdapter,
    ctx_for_tenant: Callable[[UUID], RequestContext],
    store: CloudStore,
    mark_expired: Callable[[StoredZipUpload], None],
    correlation_id: str,
) -> ExpirySweepResult:
    """Delete each stored object whose ``retention_until`` has passed (R32.10).

    The tenant of the row picks the storage context, so the key is always built from it. An
    object that is already gone still counts as expired. An unavailable storage backend leaves
    the row ``stored`` for the next sweep. Each expiry writes the Audit_Event ``cloud_zip_expired``.
    """
    expired = failed = 0
    for upload in uploads:
        if upload.object_state != "stored" or upload.retention_until > now:
            continue
        try:
            storage.delete(ctx_for_tenant(upload.tenant_id), upload.object_key)
        except NotFound:
            pass
        except (StorageUnavailable, InvalidStorageKeyError):
            failed += 1
            continue
        mark_expired(upload)
        store.record_audit_event(
            upload.tenant_id,
            {
                "action": "cloud_zip_expired",
                "app_id": "cloud",
                "upload_id": str(upload.upload_id),
                "retention_until": upload.retention_until.isoformat(),
            },
            correlation_id=correlation_id,
        )
        expired += 1
    return ExpirySweepResult(expired, failed)


class SweepScheduler:
    """Directory sweep every 10 minutes, expiry sweep every hour; the first tick runs both."""

    def __init__(
        self,
        directory_sweep: Callable[[], object],
        expiry_sweep: Callable[[], object],
        *,
        directory_interval: float = DIR_SWEEP_INTERVAL_SECONDS,
        expiry_interval: float = EXPIRY_SWEEP_INTERVAL_SECONDS,
    ) -> None:
        self._jobs: list[tuple[Callable[[], object], float]] = [
            (directory_sweep, directory_interval),
            (expiry_sweep, expiry_interval),
        ]
        self._last: list[float | None] = [None, None]

    def tick(self, now: float) -> int:
        """Run each due job once and return how many ran. A raising job does not block the other."""
        ran = 0
        for index, (job, interval) in enumerate(self._jobs):
            last = self._last[index]
            if last is not None and now - last < interval:
                continue
            self._last[index] = now
            try:
                job()
            except Exception:  # noqa: S110, BLE001 - a failed sweep retries at the next interval
                pass
            ran += 1
        return ran

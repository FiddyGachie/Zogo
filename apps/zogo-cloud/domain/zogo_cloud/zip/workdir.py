"""Work directory, per-run Unpack_Directory and the non-following delete (R33.8, R33.12).

Permissions: the run directory is created with mode ``0o700`` on POSIX. Windows ignores the mode
argument of ``os.mkdir``; the closest equivalent there is the access control list that the
directory inherits from its parent, which for the default (a directory below the user's own
temporary directory) already limits access to the user, SYSTEM and administrators. No ACL is
rewritten and no external command is run. Read-only marking uses the read-only attribute for
files on Windows and the permission bits on POSIX; a directory read-only attribute has no effect
on Windows and is not set there.
"""

from __future__ import annotations

import contextlib
import os
import re
import stat
import uuid
from pathlib import Path

from zogo_cloud.settings import _zip_work_dir_is_allowed, effective_zip_work_dir

_REPARSE_FLAG = 0x400
RUN_DIR_PREFIX = "run-"
_RUN_NAME_RE = re.compile(r"^run-[0-9a-f]{32}$")
_FILE_READ_ONLY = stat.S_IRUSR
_DIR_READ_ONLY = stat.S_IRUSR | stat.S_IXUSR
_DIR_WRITABLE = stat.S_IRWXU


class WorkDirInvalid(ValueError):
    """The work directory is not acceptable. Names the setting, never its value."""

    def __init__(self) -> None:
        super().__init__("invalid ZIP work directory: ZOGO_CLOUD_ZIP_WORK_DIR")


def is_link_or_reparse(path: str | os.PathLike[str]) -> bool:
    """True for a symbolic link, a junction or any Windows reparse point, without following it."""
    try:
        info = os.lstat(path)
    except OSError:
        return False
    if stat.S_ISLNK(info.st_mode):
        return True
    if getattr(info, "st_file_attributes", 0) & _REPARSE_FLAG:
        return True
    return os.path.isjunction(path)


def is_run_dir_name(name: str) -> bool:
    return _RUN_NAME_RE.match(name) is not None


def validate_work_dir(configured: str, local_checkout_root: str | None = None) -> Path:
    """Apply the settings rules (R33.8) and create the directory when it is missing.

    Raises ``WorkDirInvalid`` for a relative path, a path inside a Git working tree or the
    Local_Checkout_Root, a world-writable directory without the sticky bit, a path that is not a
    directory, or a path that is itself a link or reparse point.
    """
    if not _zip_work_dir_is_allowed(configured, local_checkout_root):
        raise WorkDirInvalid
    target = effective_zip_work_dir(configured)
    if is_link_or_reparse(target):
        raise WorkDirInvalid
    try:
        target.mkdir(mode=_DIR_WRITABLE, parents=True, exist_ok=True)
    except OSError:
        raise WorkDirInvalid from None
    if not target.is_dir() or is_link_or_reparse(target):
        raise WorkDirInvalid
    # Re-run the rules now that the directory exists (the mode check needs the real directory).
    if not _zip_work_dir_is_allowed(configured, local_checkout_root):
        raise WorkDirInvalid
    return target.resolve(strict=True)


def create_run_dir(work_dir: Path) -> Path:
    """Create ``run-{32 hex}`` below the work directory (mode ``0o700``); return its real path."""
    base = work_dir.resolve(strict=True)
    path = base / f"{RUN_DIR_PREFIX}{uuid.uuid4().hex}"
    os.mkdir(path, _DIR_WRITABLE)
    return path.resolve(strict=True)


def _remove_link(path: str) -> None:
    """Remove a link or junction itself. ``rmdir`` is the call that removes a junction."""
    if os.path.isjunction(path):
        os.rmdir(path)
        return
    try:
        os.unlink(path)
    except OSError:
        os.rmdir(path)


def _make_writable(path: str, *, directory: bool) -> None:
    with contextlib.suppress(OSError):
        os.chmod(path, _DIR_WRITABLE if directory else stat.S_IRUSR | stat.S_IWUSR)


def remove_tree_no_follow(path: str | os.PathLike[str]) -> None:
    """Delete ``path`` without following any link or junction (R33.12).

    A link found at any level is removed itself and never entered. ``shutil.rmtree`` is not used.
    Raises ``OSError`` when something cannot be removed.
    """
    text = os.fspath(path)
    try:
        info = os.lstat(text)
    except FileNotFoundError:
        return
    if is_link_or_reparse(text):
        _remove_link(text)
        return
    if not stat.S_ISDIR(info.st_mode):
        _make_writable(text, directory=False)
        os.unlink(text)
        return
    _make_writable(text, directory=True)
    with os.scandir(text) as scan:
        children = [entry.path for entry in scan]
    for child in children:
        remove_tree_no_follow(child)
    os.rmdir(text)


def remove_run_dir(path: str | os.PathLike[str]) -> bool:
    """Delete a run directory; return ``False`` (never raise) when deletion failed."""
    try:
        remove_tree_no_follow(path)
    except OSError:
        return False
    return not os.path.lexists(path)


def make_tree_read_only(root: Path) -> None:
    """Make every file read-only and, on POSIX, every directory ``r-x`` (R33.7), root last."""
    posix = os.name == "posix"
    directories: list[str] = []
    for current, names, files in os.walk(root, topdown=True, followlinks=False):
        names[:] = [name for name in names if not is_link_or_reparse(os.path.join(current, name))]
        directories.append(current)
        for name in files:
            full = os.path.join(current, name)
            if not is_link_or_reparse(full):
                os.chmod(full, _FILE_READ_ONLY)
    if posix:
        for current in reversed(directories):
            os.chmod(current, _DIR_READ_ONLY)

"""Windows workstation only. Hand paste targets a file, preserving all GIF frames."""
import os
import shutil
import struct
import tempfile
import time
from contextlib import suppress
from itertools import chain
from pathlib import Path

try:
    import win32clipboard as clipboard
    import win32con
    import win32gui
except ImportError:
    clipboard = None


def available():
    return os.name == "nt" and clipboard is not None


def put_file(path: Path):
    # DROPFILES followed by one double-NUL-terminated, Unicode file list.
    data = struct.pack("<IiiII", 20, 0, 0, 0, 1) + (str(path) + "\0\0").encode("utf-16le")
    owner = win32gui.CreateWindowEx(0, "STATIC", "", 0, 0, 0, 0, 0, win32con.HWND_MESSAGE, 0, 0, None)
    try:
        for attempt in range(8):
            try:
                clipboard.OpenClipboard(owner)
                break
            except clipboard.error:
                if attempt == 7:
                    raise
                time.sleep(.025)
        try:
            clipboard.EmptyClipboard()
            clipboard.SetClipboardData(win32con.CF_HDROP, data)
            if tuple(clipboard.GetClipboardData(win32con.CF_HDROP)) != (str(path),):
                raise OSError("Windows did not accept the file.")
        finally:
            clipboard.CloseClipboard()
    finally:
        win32gui.DestroyWindow(owner)


def clean(folder: Path, *, keep=None, removed=None):
    """Release our own staged files on replacement, original deletion or expiry."""
    for path in chain(folder.glob("pg-*.gif"), folder.glob("pg-*.mp4")):
        with suppress(OSError):
            if path == keep or path.is_symlink():
                continue
            if (keep or (removed and path.name.startswith(f"pg-{removed}-"))
                    or time.time() - path.stat().st_mtime > 86400):
                path.unlink()


def copy(folder: Path, key: str, source: Path):
    # Paste recipients can move a file. Never offer the gallery's only copy.
    folder.mkdir(exist_ok=True)
    suffix = ".mp4" if source.suffix.lower() == ".mp4" else ".gif"
    with tempfile.NamedTemporaryFile(dir=folder, prefix=f"pg-{key}-", suffix=suffix, delete=False) as out:
        path = Path(out.name)
    try:
        shutil.copyfile(source, path)
        put_file(path)
    except Exception:
        path.unlink(missing_ok=True)
        raise
    clean(folder, keep=path)

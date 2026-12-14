"""Deliver short-lived recovery codes to the requesting account alone."""
import os
from pathlib import Path
import re
import socket
import stat
import struct
import tempfile
import time

folder = Path.home() / "@TITLE@"
target = folder / "Sign in.txt"
info = folder.lstat()
if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077
        or not os.getuid() or os.environ.get("LISTEN_PID") != str(os.getpid())):
    raise SystemExit("Expected a private home folder and a systemd socket")
with socket.socket(fileno=3) as server:
    expiry = time.monotonic()+10
    inode = None
    while time.monotonic() < expiry:
        server.settimeout(max(.01, expiry-time.monotonic()))
        try:
            conn, _ = server.accept()
        except TimeoutError:
            break
        with conn:
            conn.settimeout(3)
            if struct.unpack("3i", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[1] != int("@AUTH_UID@"):
                continue
            code = conn.recv(19, socket.MSG_WAITALL).decode("ascii")
            if not re.fullmatch(r"[A-Z2-9]{4}(?:-[A-Z2-9]{4}){3}", code):
                continue
            with tempfile.NamedTemporaryFile(dir=folder, mode="w", delete=False) as out:
                out.write(f"@TITLE@\n\n{code}\n\nUse only at @ORIGIN@ within two minutes. Do not share this code.\n")
            os.replace(out.name, target)
            inode = target.lstat().st_ino
            expiry = time.monotonic()+120
            conn.sendall(b"1")
    if inode and target.exists() and target.lstat().st_ino == inode:
        target.unlink()

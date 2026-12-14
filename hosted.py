"""Unix-socket entry point. Only the authenticating proxy can reach this socket."""
import json
import os
import re
import socket
from pathlib import Path

import uvicorn
from fastapi import Request, Response

import server

SOCKET = Path("/run/app/app.sock")


def configure(config):
    if server.WORKSTATION or not server.ORIGIN.startswith("https://") or config["origin"] != server.ORIGIN:
        raise ValueError("Hosted mode requires its own HTTPS origin")
    members = {}
    for key, item in config["members"].items():
        if not re.fullmatch("[a-z0-9][a-z0-9_-]{0,47}", key):
            raise ValueError("Invalid member")
        members[key] = dict(uid="nas_" + key, name=item["name"], owner=item["owner"] is True)
    if not members or not any(u["owner"] for u in members.values()):
        raise ValueError("Missing owner")
    server.HOSTED = True
    server.WARM_LIBRARY = True
    server.setup()
    with server.db() as con:
        if con.execute("SELECT 1 FROM users WHERE substr(uid,1,4)!='nas_'").fetchone():
            raise ValueError("Do not use a workstation or development database")
        con.execute("UPDATE users SET owner=0")
        for u in members.values():
            con.execute("""INSERT INTO users VALUES(?,?,X'',X'',?)
                ON CONFLICT(uid) DO UPDATE SET owner=excluded.owner, name=excluded.name""",
                (u["uid"], u["name"], u["owner"]))
    active = 0

    @server.app.middleware("http")
    async def identity(req: Request, call_next):
        nonlocal active
        if req.url.path == "/_house/health":
            return server.JSONResponse({"active":active > 0 or server.reels.work.locked()
                                        or server.pitch_lock.locked(), "ready":True})
        names = req.headers.getlist("x-house-user")
        if len(names) != 1 or names[0] not in members:
            return Response(status_code=401)
        if req.url.path.rstrip("/") in {"/api/login", "/api/logout", "/api/invite"}:
            return Response(status_code=404)
        req.state.member = members[names[0]]
        active += 1
        try:
            return await call_next(req)
        finally:
            active -= 1
    return server.app


if __name__ == "__main__":
    if os.getuid() == 0:
        raise SystemExit("Use the app account")
    for kind in ("Movies", "TV"):
        root = server.reels.media_root(kind)
        if not root or not root.is_dir() or not os.access(root, os.R_OK) or os.access(root, os.W_OK):
            raise SystemExit(f"Expected a read-only {kind} mount")
    app = configure(json.loads(Path("/etc/app.json").read_text()))
    if SOCKET.is_socket():
        SOCKET.unlink()
    with socket.socket(socket.AF_UNIX) as listener:
        listener.bind(str(SOCKET))
        SOCKET.chmod(0o660)
        listener.listen(128)
        uvicorn.Server(uvicorn.Config(app, proxy_headers=False, access_log=False)).run(sockets=[listener])

"""Local GIF gallery and Outtake editor."""
import argparse
import asyncio
import hashlib
import hmac
import json
import os
import secrets
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import asynccontextmanager, contextmanager, suppress
from io import BytesIO
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from outtake import OuttakeError
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, StrictBool, ValidationError

import file_clipboard
import ideas
import gallery_tools
import reels
import scenes
import versions
import vision

DATA = reels.DATA
ORIGIN = os.getenv("TROOP_ORIGIN", "").rstrip("/")
COOKIE = "loop_troop"
SESSION = 30 * 86400
WORKSTATION = False
HOSTED = False
HOSTED_MEMBERS = set()
CODEX_IDEAS = False
WARM_LIBRARY = False
OPERATOR = {"uid": "workstation", "name": "You", "owner": True}


def workstation():
    """Only the local launcher can opt into direct operator access."""
    global WORKSTATION, DATA
    if ORIGIN:
        raise ValueError("Workstation access requires a direct loopback connection.")
    WORKSTATION = True
    DATA = reels.DATA = DATA / "workstation"


def deployment_root():
    return DATA.parent if WORKSTATION else DATA


def examples():
    return reels.examples(deployment_root() / "examples")


@contextmanager
def db():
    connection = sqlite3.connect(DATA / "gallery.db", timeout=10)
    connection.row_factory = sqlite3.Row
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def searchable_text(plan):
    lines = [(plan.get("overlay") or {}).get("text", "")]
    if plan.get("surface_text"):
        lines.append(plan["surface_text"]["text"])
    lines.extend(c["text"] for c in plan.get("cues", []) if c.get("enabled", True)
                 and (c.get("origin") != "caption" or plan.get("captions_enabled")))
    return " ".join(" ".join(lines).split())


def setup():
    (DATA / "examples").mkdir(parents=True, exist_ok=True)
    with db() as con:
        con.executescript("""
        CREATE TABLE IF NOT EXISTS users(
          uid TEXT PRIMARY KEY, name TEXT UNIQUE COLLATE NOCASE, salt BLOB, digest BLOB, owner INTEGER);
        CREATE TABLE IF NOT EXISTS invites(hash TEXT PRIMARY KEY, expires REAL);
        CREATE TABLE IF NOT EXISTS sessions(hash TEXT PRIMARY KEY, uid TEXT, expires REAL);
        CREATE TABLE IF NOT EXISTS gifs(
          id TEXT PRIMARY KEY, uid TEXT, title TEXT, caption TEXT, shared INTEGER, created REAL,
          request TEXT, UNIQUE(uid, request));
        CREATE TABLE IF NOT EXISTS hearts(uid TEXT, id TEXT, PRIMARY KEY(uid,id));
        CREATE INDEX IF NOT EXISTS hearts_by_gif ON hearts(id);
        CREATE TABLE IF NOT EXISTS hidden(id TEXT, uid TEXT, PRIMARY KEY(id,uid));
        CREATE TABLE IF NOT EXISTS removed_examples(id TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS versions(id TEXT PRIMARY KEY, parent TEXT, settings TEXT);
        CREATE TABLE IF NOT EXISTS attempts(t REAL);
        CREATE TABLE IF NOT EXISTS drafts(uid TEXT, id TEXT, revision INTEGER, snapshot TEXT, clip TEXT,
                                          PRIMARY KEY(uid,id));
        """)
        con.execute("DELETE FROM sessions WHERE expires < ?", (time.time(),))
        con.execute("DELETE FROM invites WHERE expires < ?", (time.time(),))
        # Repair an interrupted publication from actual Outtake receipts, always private.
        people = [OPERATOR] if WORKSTATION else con.execute("SELECT uid FROM users").fetchall()
        for row in people:
            uid = row["uid"]
            for r in reels.library(uid, "archive").saved_outputs():
                plan = r["plan"]
                if plan["format"] == "gif":
                    con.execute("INSERT OR IGNORE INTO gifs VALUES (?,?,?,?,0,?,NULL)",
                                (r["artifact_id"], uid, plan["title"],
                                 searchable_text(plan),
                                 Path(r["artifact"]).stat().st_mtime))
    reels.expire()
    if WORKSTATION:
        file_clipboard.clean(DATA / "clipboard")


def maintenance():
    with reels.work:
        reels.expire()
        prune_previews()
        if WORKSTATION:
            file_clipboard.clean(DATA / "clipboard")


@asynccontextmanager
async def lifespan(app):
    setup()
    async def sweeper():
        while True:
            await asyncio.sleep(3600)
            with suppress(OSError):
                await asyncio.to_thread(maintenance)
    async def warm_library():
        while True:
            with suppress(OSError, HTTPException):
                await asyncio.to_thread(scenes.library, 1500)
                await asyncio.to_thread(scenes.refresh_dialogue)
            await asyncio.sleep(1500)
    tasks = [asyncio.create_task(sweeper())]
    async def embedded_index():
        while True:
            proc = await asyncio.create_subprocess_exec(sys.executable, str(Path(__file__).with_name("embedded.py")))
            try:
                await proc.wait()
            finally:
                if proc.returncode is None:
                    proc.terminate()
                    await proc.wait()
            await asyncio.sleep(1500)
    if WARM_LIBRARY:
        tasks.append(asyncio.create_task(warm_library()))
        tasks.append(asyncio.create_task(embedded_index()))
    try:
        yield
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)


@app.middleware("http")
async def boundary(req: Request, call_next):
    host = req.headers.get("host", "")
    local = host.split(":")[0] in ("localhost", "127.0.0.1")
    if WORKSTATION:
        allowed = (not ORIGIN and local and req.client and req.client.host in ("127.0.0.1", "::1")
                   and not any(h in ("forwarded", "x-real-ip") or h.startswith("x-forwarded-")
                               for h in req.headers)
                   and req.headers.get("origin", "http://" + host) == "http://" + host
                   and (req.headers.get("sec-fetch-site", "none") in ("none", "same-origin")
                        or (req.method == "GET" and req.url.path == "/")))
        if req.url.path in {"/api/login", "/api/logout", "/api/invite"} or req.url.path.startswith("/api/share/"):
            return Response(status_code=404)
    elif ORIGIN:
        allowed = host == ORIGIN.removeprefix("https://") and ORIGIN.startswith("https://")
    else:
        allowed = local
    if not allowed:
        return Response(status_code=403)
    if req.method != "GET":
        if (req.headers.get("x-troop") != "1"
                or req.headers.get("origin", ORIGIN or "http://" + host) != (ORIGIN or "http://" + host)):
            return Response(status_code=403)
        size = req.headers.get("content-length", "")
        limit = 1024*1024+4096 if req.url.path in ("/api/drafts","/api/clip-transcript") else 16000
        if not size.isdigit() or int(size) > limit:
            return Response(status_code=413)
    res = await call_next(req)
    res.headers["Cache-Control"] = "private, no-store"
    res.headers["X-Content-Type-Options"] = "nosniff"
    res.headers["Referrer-Policy"] = "no-referrer"
    res.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    res.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' blob:; object-src 'none'; base-uri 'none'; "
        "frame-ancestors 'none'; form-action 'self'")
    return res


@app.exception_handler(OuttakeError)
async def outtake_error(req, exc):
    return JSONResponse({"detail": f"Outtake couldn't finish ({exc.code}). "
                         "Check the source, cut or provider settings."}, 422)


@app.exception_handler(ValidationError)
@app.exception_handler(RequestValidationError)
async def invalid(req, exc):
    return JSONResponse({"detail": "Check the fields and try again."}, 422)


@app.exception_handler(OSError)
async def offline(req, exc):
    return JSONResponse({"detail": "The file is unavailable. Check the drive or fetch the clip again."}, 503)


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def password(text, salt):
    return hashlib.scrypt(text.encode(), salt=salt, n=2**15, r=8, p=2, maxmem=64 * 1024**2)


def current(req: Request):
    if HOSTED:
        return req.state.member
    if WORKSTATION:
        return OPERATOR
    with db() as con:
        return con.execute("""SELECT uid,name,owner FROM users JOIN sessions USING(uid)
            WHERE hash=? AND expires>?""", (sha(req.cookies.get(COOKIE, "")), time.time())).fetchone()


def member(req: Request):
    user = current(req)
    if not user:
        raise HTTPException(401, "Sign in to the local preview.")
    return user


User = Annotated[sqlite3.Row | dict, Depends(member)]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, str_strip_whitespace=True)


class Login(Model):
    name: str = Field(min_length=1, max_length=32)
    password: str = Field(min_length=8, max_length=160)
    join: bool = False
    invite: str = Field(default="", max_length=100)

    model_config = ConfigDict(str_strip_whitespace=False)


@app.post("/api/login")
def login(data: Login, res: Response, req: Request):
    data.name = data.name.strip()
    if not data.name:
        raise HTTPException(422, "Choose a name.")
    with db() as con:
        con.execute("DELETE FROM attempts WHERE t < ?", (time.time()-60,))
        if con.execute("SELECT count(*) FROM attempts").fetchone()[0] >= 25:
            raise HTTPException(429, "Take a breather. Try again in a minute.")
        con.execute("INSERT INTO attempts VALUES (?)", (time.time(),))
    with db() as con:
        con.execute("BEGIN IMMEDIATE")
        if data.join:
            owner = not con.execute("SELECT 1 FROM users").fetchone()
            if owner:
                if ORIGIN or req.client.host not in ("127.0.0.1", "::1"):
                    raise HTTPException(403, "Set up the owner on the host first.")
            elif not con.execute("DELETE FROM invites WHERE hash=? AND expires>?",
                                 (sha(data.invite.strip()), time.time())).rowcount:
                raise HTTPException(403, "Ask the owner for a fresh invite code.")
            uid, salt = secrets.token_hex(16), secrets.token_bytes(16)
            try:
                con.execute("INSERT INTO users VALUES (?,?,?,?,?)",
                            (uid, data.name, salt, password(data.password, salt), int(owner)))
            except sqlite3.IntegrityError:
                raise HTTPException(409, "That name is already taken.") from None
        else:
            row = con.execute("SELECT * FROM users WHERE name=?", (data.name,)).fetchone()
            if not row or not hmac.compare_digest(row["digest"], password(data.password, row["salt"])):
                raise HTTPException(403, "That name and password didn't match.")
            uid = row["uid"]
        token = secrets.token_urlsafe(32)
        con.execute("INSERT INTO sessions VALUES (?,?,?)", (sha(token), uid, time.time()+SESSION))
    res.set_cookie(COOKIE, token, httponly=True, secure=bool(ORIGIN), samesite="strict", max_age=SESSION)
    return {"ok": True}


@app.post("/api/logout")
def logout(req: Request, res: Response):
    with db() as con:
        con.execute("DELETE FROM sessions WHERE hash=?", (sha(req.cookies.get(COOKIE, "")),))
    res.delete_cookie(COOKIE)
    return {"ok": True}


@app.post("/api/invite")
def invite(user: User):
    if not user["owner"]:
        raise HTTPException(403, "Only the owner can invite people.")
    code = secrets.token_urlsafe(12)
    with db() as con:
        con.execute("INSERT INTO invites VALUES (?,?)", (sha(code), time.time()+86400))
    return {"code": code}


def visible_sql():
    if WORKSTATION:
        return "SELECT gifs.*, 'You' AS name FROM gifs WHERE gifs.uid=?"
    return """SELECT gifs.*,users.name FROM gifs JOIN users USING(uid)
              WHERE (gifs.uid=? OR shared=1)"""


def flags(con, key, row, user):
    """An empty uid shelves a cut globally. A personal hide affects only that viewer."""
    uid = user["uid"]
    example = row is None
    mine = not example and row["uid"] == uid
    family = example or bool(row["shared"])
    manager = mine or bool(user["owner"])
    hidden = {r[0] for r in con.execute("SELECT uid FROM hidden WHERE id=? AND uid IN ('',?)", (key, uid))}
    archived = "" in hidden
    hearts = con.execute("SELECT count(*),max(uid=?) FROM hearts WHERE id=?", (uid, key)).fetchone()
    favorite = bool(hearts[1])
    if example and con.execute("SELECT 1 FROM removed_examples WHERE id=?", (key,)).fetchone():
        return None
    if archived and not manager and not favorite:
        return None
    return dict(favorite=favorite, hidden=archived or uid in hidden, archived=archived,
                manage=manager, review=bool(user["owner"] and family and archived and not hearts[0]),
                protected=bool(manager and family and archived and hearts[0]))


def lookup(con, key, user):
    row = None
    if not key.startswith("example_") or key not in examples():
        row = con.execute(visible_sql() + " AND gifs.id=?", (user["uid"], key)).fetchone()
        if row is None:
            raise HTTPException(404, "That GIF isn't available.")
    status = flags(con, key, row, user)
    if status is None:
        raise HTTPException(404, "That GIF isn't available.")
    return row, status


@app.get("/api/gallery")
def gallery(req: Request):
    user = current(req)
    items = []
    with db() as con:
        first = not WORKSTATION and not con.execute("SELECT 1 FROM users").fetchone()
        if user:
            uid = user["uid"]
            for r in con.execute(visible_sql() + " ORDER BY created DESC", (uid,)):
                status = flags(con, r["id"], r, user)
                if status:
                    items.append(dict(id=r["id"], title=r["title"], caption=r["caption"],
                                      mine=r["uid"] == uid, shared=bool(r["shared"]), by=r["name"], **status))
            for key, path in examples().items():
                status = flags(con, key, None, user)
                if status:
                    info = reels.example_info(path)
                    items.append(dict(id=key, title=path.stem, by=info.get("film") or "Example",
                                      example=True, shared=not WORKSTATION, caption=info.get("caption", ""),
                                      keywords=info.get("keywords", ""), **status))
            ids = {i["id"] for i in items}
            saved = {r["id"]: r for r in con.execute("SELECT id,parent,settings FROM versions") if r["id"] in ids}
            for item in items:
                version = saved.get(item["id"])
                if version and version["parent"] in ids:
                    item["parent"] = version["parent"]
                if WORKSTATION and version:
                    item["mine_only"] = json.loads(version["settings"]).get("mine_only", False)
    config = reels.provider(user) if user else None
    return dict(workstation=WORKSTATION, hosted=HOSTED, file_copy=WORKSTATION and file_clipboard.available(),
                first=first, draft_owner=user and user["uid"], name=user and user["name"], owner=bool(user and user["owner"]),
                ideas=idea_provider(user) if user else None,
                provider=config and config[0], items=items)


def accessible(key, user):
    if user:
        with db() as con:
            return lookup(con, key, user)[0]
    raise HTTPException(404, "That GIF isn't available.")


def gif_path(key, user):
    row = accessible(key, user)
    if row:
        receipt = reels.library(row["uid"], "archive").artifact(key)
        return Path(receipt["artifact"])
    return examples()[key]


@app.get("/g/{key}")
def media(key: str, req: Request, download: bool = False):
    path = gif_path(key, current(req))
    return FileResponse(path, media_type="image/gif", filename=path.name if download else None)


@app.get("/g/{key}/small")
def smaller_download(key: str, user: User):
    with transfer_file(key, user, "gif") as source, tempfile.TemporaryDirectory(dir=DATA) as folder:
        output = Path(folder) / "smaller.gif"
        graph = ("fps=12,scale='min(iw,480)':-1:flags=lanczos,split[a][b];"
                 "[a]palettegen[p];[b][p]paletteuse")
        try:
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-protocol_whitelist", "file",
                            "-ignore_loop", "1", "-i", str(source), "-filter_complex_threads", "1",
                            "-filter_complex", graph, "-loop", "0", str(output)],
                           check=True, timeout=120, stderr=subprocess.DEVNULL)
        except (subprocess.SubprocessError, OSError):
            raise HTTPException(503, "Couldn't make a smaller copy. The original is available.") from None
        smaller = min((source, output), key=lambda path: path.stat().st_size)
        return Response(smaller.read_bytes(), media_type="image/gif",
                        headers={"Content-Disposition": 'attachment; filename="smaller.gif"'})


@contextmanager
def transfer_file(key, user, fmt):
    # Resolve access under the same lock as deletion. Don't queue a delayed clipboard write.
    if not reels.work.acquire(timeout=1):
        raise HTTPException(409, "Try again when rendering finishes or save the GIF.")
    try:
        source = gif_path(key, user)
        if fmt == "gif":
            yield source
            return
        # Encode one pass of the finished GIF, including all edits, without reopening the movie.
        with tempfile.TemporaryDirectory(dir=DATA) as folder:
            path = Path(folder) / "loop.mp4"
            try:
                subprocess.run([
                    "ffmpeg", "-nostdin", "-v", "error", "-protocol_whitelist", "file",
                    "-f", "gif", "-ignore_loop", "1", "-i", str(source), "-an",
                    "-vf", "fps=30,pad=ceil(iw/2)*2:ceil(ih/2)*2,setsar=1,format=yuv420p",
                    "-c:v", "libx264", "-threads", "2", "-preset", "veryfast", "-crf", "16",
                    "-movflags", "+faststart", str(path)
                ], timeout=25, check=True, stderr=subprocess.DEVNULL)
            except (subprocess.SubprocessError, OSError):
                raise HTTPException(503, "Couldn’t make an MP4. Save the original GIF instead.") from None
            yield path
    finally:
        reels.work.release()


@app.post("/api/video/{key}")
def download_video(key: str, user: User):
    with transfer_file(key, user, "mp4") as path:
        return Response(path.read_bytes(), media_type="video/mp4")


@app.post("/api/copy/{key}")
def copy_file(key: str, req: Request, user: User, format: Literal["gif", "mp4"] = "gif"):
    if not WORKSTATION or user is not OPERATOR or not file_clipboard.available():
        raise HTTPException(404)
    if req.headers.get("origin") != "http://" + req.headers["host"]:
        raise HTTPException(403)
    with transfer_file(key, user, format) as path:
        try:
            file_clipboard.copy(DATA / "clipboard", key, path)
        except Exception:
            raise HTTPException(503, "Windows couldn’t copy the file. Save it and attach it instead.") from None
    return {"copied": True}


class Switch(Model):
    enabled: bool


class Rename(Model):
    title: str = Field(min_length=1, max_length=70, pattern=r"^[^\x00-\x1f\x7f]+$")


@app.post("/api/rename/{key}")
def rename(key: str, data: Rename, user: User):
    with db() as con:
        con.execute("BEGIN IMMEDIATE")
        row, _ = lookup(con, key, user)
        if not row or row["uid"] != user["uid"]:
            raise HTTPException(403, "You can only rename your own GIFs.")
        con.execute("UPDATE gifs SET title=? WHERE id=?", (data.title, key))
    return {"title": data.title}


@app.post("/api/mine-only/{key}")
def mine_only(key: str, data: Switch, user: User):
    """Workstation collection placement only. No accounts or network sharing."""
    if not WORKSTATION:
        raise HTTPException(404)
    with reels.work, db() as con:
        con.execute("BEGIN IMMEDIATE")
        row, _ = lookup(con, key, user)
        if not row or row["uid"] != user["uid"]:
            raise HTTPException(403, "Only your own GIFs can be moved.")
        saved = con.execute("SELECT settings FROM versions WHERE id=?", (key,)).fetchone()
        settings = json.loads(saved["settings"]) if saved else {}
        settings["mine_only"] = data.enabled
        con.execute("INSERT INTO versions(id,settings) VALUES (?,?) "
                    "ON CONFLICT(id) DO UPDATE SET settings=excluded.settings", (key, json.dumps(settings)))
    return {"ok": True}


@app.post("/api/heart/{key}")
def favorite(key: str, data: Switch, user: User):
    with db() as con:
        con.execute("BEGIN IMMEDIATE")
        lookup(con, key, user)
        con.execute("INSERT OR IGNORE INTO hearts VALUES (?,?)" if data.enabled else
                    "DELETE FROM hearts WHERE uid=? AND id=?", (user["uid"], key))
    return {"ok": True}


@app.post("/api/share/{key}")
def share(key: str, data: Switch, user: User):
    with reels.work, db() as con:
        con.execute("BEGIN IMMEDIATE")
        _, status = lookup(con, key, user)
        if status["archived"]:
            raise HTTPException(409, "Restore this GIF before changing its visibility.")
        if not con.execute("UPDATE gifs SET shared=? WHERE uid=? AND id=?",
                           (data.enabled, user["uid"], key)).rowcount:
            raise HTTPException(404, "That GIF isn't yours.")
    return {"ok": True}


def shelve(con, key, user, status, enabled, scope):
    if scope == "gallery" and not status["manage"]:
        raise HTTPException(403, "Only the creator or an admin can hide this for everyone.")
    uid = "" if scope == "gallery" else user["uid"]
    con.execute("INSERT OR IGNORE INTO hidden VALUES (?,?)" if enabled else
                "DELETE FROM hidden WHERE id=? AND uid=?", (key, uid))
    if not enabled and scope == "gallery":
        con.execute("DELETE FROM hidden WHERE id=? AND uid=?", (key, user["uid"]))


class Hide(Switch):
    scope: Literal["gallery", "me"]


@app.post("/api/hide/{key}")
def hide(key: str, data: Hide, user: User):
    with db() as con:
        con.execute("BEGIN IMMEDIATE")
        _, status = lookup(con, key, user)
        shelve(con, key, user, status, data.enabled, data.scope)
    return {"ok": True}


class Delete(Model):
    scope: Literal["private", "review"]
    confirm: StrictBool


@app.post("/api/delete/{key}")
def delete(key: str, data: Delete, user: User):
    if not data.confirm:
        raise HTTPException(400, "Confirm deletion first.")
    with reels.work, db() as con:
        # Serialize the final favorite check with visibility changes and new hearts.
        con.execute("BEGIN IMMEDIATE")
        row, status = lookup(con, key, user)
        if data.scope == "private":
            if not row or row["shared"] or row["uid"] != user["uid"]:
                raise HTTPException(403, "Only your own private GIFs can be deleted here.")
        elif not status["review"]:
            raise HTTPException(409, "Only admins can remove hidden family GIFs with no favorites.")
        if row:
            archive = reels.library(row["uid"], "archive")
            plan = archive.artifact(key)["plan"]
            archive.delete_output(key, expected_plan_id=plan["id"])
            con.execute("DELETE FROM gifs WHERE id=?", (key,))
            con.execute("DELETE FROM versions WHERE id=?", (key,))
        else:
            # Curated seeds can be common to several deployments. Never unlink the master.
            con.execute("INSERT INTO removed_examples VALUES (?)", (key,))
        con.execute("DELETE FROM hidden WHERE id=?", (key,))
        con.execute("DELETE FROM hearts WHERE id=?", (key,))
        if WORKSTATION:
            file_clipboard.clean(DATA / "clipboard", removed=key)
    return {"ok": True}


@app.post("/api/remix/{key}")
def remix(key: str, user: User):
    with reels.work:
        row = accessible(key, user)
        settings = {}
        if row:
            receipt = reels.library(row["uid"], "archive").artifact(key)
            plan, path = receipt["plan"], Path(receipt["artifact"])
            with db() as con:
                saved = con.execute("SELECT settings FROM versions WHERE id=?", (key,)).fetchone()
                if saved:
                    settings = json.loads(saved["settings"])
        else:
            path = examples()[key]
            plan = reels.example_plan(path, deployment_root() / "recipes")
        return reels.reopen(user["uid"], path, plan, settings)


@app.get("/api/recipients")
def recipients(user: User):
    if WORKSTATION:
        return []
    with db() as con:
        return [dict(r) for r in con.execute("SELECT uid,name FROM users WHERE uid!=? ORDER BY name COLLATE NOCASE",(user["uid"],))
                if not HOSTED or r["uid"] in HOSTED_MEMBERS]


class Delivery(Model):
    recipient: str = Field(min_length=1,max_length=100)
    request_id: str = Field(pattern=r"^[a-f0-9-]{32,40}$")


@app.post("/api/send-copy/{key}")
def send_copy(key: str,data: Delivery,user: User):
    if WORKSTATION or data.recipient==user["uid"] or (HOSTED and data.recipient not in HOSTED_MEMBERS):
        raise HTTPException(422,"Choose another member.")
    with reels.work, db() as con:
        row,_=lookup(con,key,user)
        if not row or row["uid"]!=user["uid"]:
            raise HTTPException(403,"Send a GIF from Mine.")
        recipient=con.execute("SELECT uid,owner FROM users WHERE uid=?",(data.recipient,)).fetchone()
        if not recipient:
            raise HTTPException(404,"That member is unavailable.")
        token=sha(json.dumps([user["uid"],key,data.recipient,data.request_id]))
        request_id=token[:32]
        existing=con.execute("SELECT id FROM gifs WHERE request=? AND uid=?",(request_id,data.recipient)).fetchone()
        if existing:
            return {"id":existing["id"]}
        receipt=reels.library(user["uid"],"archive").artifact(key)
        plan=receipt["plan"]
        source=Path(plan["source"]["path"])
        for cache in ("imports","recuts"):
            root=DATA/"people"/user["uid"]/cache
            if source.is_relative_to(root):
                if not source.is_file() or not source.resolve().is_relative_to(root.resolve()):
                    raise HTTPException(422,"The editable footage is unavailable.")
                dest=DATA/"people"/data.recipient/cache/sha(str(source)+plan["source"]["sha256"])[:32]
                dest.mkdir(parents=True,exist_ok=True)
                if not (dest/"clip.mp4").exists():
                    with tempfile.TemporaryDirectory(dir=dest) as temp:
                        staged=Path(temp)/"clip.mp4"
                        shutil.copyfile(source,staged)
                        staged.replace(dest/"clip.mp4")
                plan["source"]["path"]=str(dest/"clip.mp4")
                (dest/"saved-source").touch()
                break
        saved=con.execute("SELECT settings FROM versions WHERE id=?",(key,)).fetchone()
        settings=json.loads(saved["settings"]) if saved else {}
        opened=reels.reopen(data.recipient,Path(receipt["artifact"]),plan,settings)
        if opened["flattened"] and not source.is_relative_to(DATA/"people"/user["uid"]/"recuts"):
            raise HTTPException(422,"The original footage is needed to send an editable copy.")
        edit=Edit(**{k:v for k,v in opened.items() if k in Edit.model_fields},
                  title=row["title"],request_id=request_id)
    return {"id": render(edit,dict(recipient))["id"]}

def idea_provider(user):
    if HOSTED and ideas.WORKER.is_socket():
        return "codex"
    if WORKSTATION and CODEX_IDEAS and user is OPERATOR and shutil.which("codex.exe"):
        return "codex"
    config = reels.provider(user)
    return config and config[0]


chat_slots = threading.BoundedSemaphore(4)


class Selection(Model):
    kind: Literal["Movies", "TV", "youtube", "gif"]
    source: str = Field(pattern=r"^source_[a-f0-9]{64}$")


class ClipTranscript(Model):
    source: str = Field(pattern=r"^source_[a-f0-9]{64}$")
    transcript: str = Field(min_length=1,max_length=500000)


@app.post("/api/clip-transcript")
def attach_transcript(data: ClipTranscript,user: User):
    return reels.clip_transcript(user["uid"],data.source,upload=data.transcript)


class Turn(Model):
    query: str = Field(min_length=1, max_length=600)
    history: list[Annotated[str, Field(max_length=620)]] = Field(default_factory=list, max_length=10)
    options: list[versions.NumberedOption] = Field(default_factory=list,max_length=3)
    scenes: list[Annotated[str, Field(max_length=260)]] = Field(default_factory=list, max_length=5)
    unresolved: str = Field(default="", max_length=180)
    provider: Literal["codex", "openai-chatgpt", "gemini"] | None = None
    cut: versions.Cut | None = None
    media: Selection | None = None
    duration: float = Field(default=0, ge=0)
    flattened: bool = False


@app.post("/api/chat")
@app.post("/api/chat/{key}")
def chat(data: Turn, user: User, key: str | None = None):
    if key:
        accessible(key, user)
    if data.cut:
        reels.validate_cut(data.cut, data.duration)
    if not data.provider:
        raise HTTPException(503,"Chat is offline. Check the agent service.")
    if data.provider != idea_provider(user):
        raise HTTPException(403,"Refresh the gallery to reconnect chat.")
    context = versions.context(data)
    tools = gallery_tools.GalleryTools(data,user)
    if not chat_slots.acquire(timeout=2):
        return JSONResponse({"waiting": True}, status_code=202)
    tools.trace("turn_start",editing=bool(data.cut))
    try:
        if HOSTED:
            if not ideas.WORKER.is_socket():
                raise HTTPException(503,"Chat is offline. Check the agent service.")
            run_turn=gallery_tools.request
        else:
            def run_turn(context,tools):
                return asyncio.run(gallery_tools.local(context,tools))
        result=run_turn(context,tools)
        if tools.edit_recovery and not tools.result and len(tools.calls)<15:
            tools.trace("edit_recovery")
            recovery=dict(context,edit_error=tools.edit_recovery,last_inspection=tools.last_inspection,
                          recovery_instruction="Continue the original edit. Correct the rejected arguments and apply it. Use inspected times for a continuous cut. If the footage cannot support it, explain the specific missing beat.")
            result=run_turn(recovery,tools)
        tools.trace("turn_end",changed=bool(result.get("cut") or result.get("matches")),calls=len(tools.calls))
        return {**result,"trace_id":tools.trace_id}
    except HTTPException as exc:
        tools.trace("turn_error",status=exc.status_code)
        raise
    except Exception as exc:
        tools.trace("turn_error",error=type(exc).__name__)
        raise HTTPException(503,"Chat could not finish. Your draft is still here. Try again.") from None
    finally:
        chat_slots.release()


class DraftWrite(Model):
    owner: str = Field(min_length=1,max_length=200)
    id: str = Field(pattern=r"^[a-f0-9-]{36}$")
    revision: int = Field(ge=0)
    snapshot: dict | None


@app.get("/api/drafts")
def list_drafts(user: User):
    with db() as con:
        return [dict(id=r["id"],revision=r["revision"],snapshot=json.loads(r["snapshot"]))
                for r in con.execute("SELECT * FROM drafts WHERE uid=? AND snapshot IS NOT NULL",(user["uid"],))]


@app.post("/api/drafts")
def write_draft(data: DraftWrite,user: User):
    if data.owner!=user["uid"]:
        raise HTTPException(403,"Sign in again to sync this draft.")
    snapshot=None
    clip=None
    if data.snapshot is not None:
        draft=data.snapshot.get("draft")
        if not isinstance(draft,dict) or draft.get("id")!=data.id:
            raise HTTPException(422,"Invalid draft.")
        snapshot=json.dumps(data.snapshot,ensure_ascii=False)
        if len(snapshot.encode())>1024*1024:
            raise HTTPException(413,"This conversation is too large to sync.")
        preview=data.snapshot.get("preview")
        source=preview.get("source") if isinstance(preview,dict) else None
        if isinstance(source,dict) and source.get("kind") in ("gif","youtube"):
            from outtake.discovery import source_path
            tool=reels.library(user["uid"],source["kind"])
            clip=str(source_path(tool,source.get("source")))
    with db() as con:
        con.execute("BEGIN IMMEDIATE")
        row=con.execute("SELECT revision FROM drafts WHERE uid=? AND id=?",(user["uid"],data.id)).fetchone()
        revision=row["revision"] if row else 0
        if revision!=data.revision:
            return JSONResponse({"conflict":True},status_code=409)
        con.execute("INSERT OR REPLACE INTO drafts VALUES (?,?,?,?,?)",(user["uid"],data.id,revision+1,snapshot,clip))
    return {"revision":revision+1}


class PreviewStatus(Model):
    trace_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    outcome: Literal["displayed","preview_error","identical"]


@app.post("/api/preview-status")
def preview_status(data: PreviewStatus, user: User):
    print(json.dumps(dict(event="browser_preview",edit_trace=data.trace_id,outcome=data.outcome)),flush=True)
    return {"ok":True}


class Still(Model):
    kind: Literal["Movies", "TV"]
    source: str = Field(pattern=r"^source_[a-f0-9]{64}$")
    at: float = Field(ge=0, le=86400)


stills = threading.BoundedSemaphore(2)


@app.post("/api/still")
def still(data: Still, user: User):
    with stills:
        tool = reels.library(user["uid"], data.kind)
        source = tool.source_details(data.source, fingerprint_source=False)["source"]
        try:
            frame = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-protocol_whitelist", "file",
                                    "-ss", str(data.at), "-i", source["path"], "-frames:v", "1",
                                    "-vf", "scale=320:-2", "-f", "image2pipe", "-c:v", "mjpeg", "-"],
                                   check=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=15)
        except (OSError, subprocess.SubprocessError):
            raise HTTPException(422, "Still unavailable.") from None
        return Response(frame.stdout, media_type="image/jpeg")


class Search(Model):
    kind: Literal["Movies", "TV"]
    query: str = Field(min_length=1, max_length=150)


@app.post("/api/search")
def search(data: Search, user: User):
    return reels.search(reels.library(user["uid"], data.kind), data.kind, data.query)


class YouTube(Model):
    url: str = Field(max_length=500)
    start: int = Field(ge=0, le=86400)
    permitted: StrictBool | None = None  # Older tabs still send this field.


@app.post("/api/import")
def youtube(data: YouTube, user: User):
    with reels.work:
        reels.expire()
        folder, label = reels.fetch(user["uid"], data.url, data.start)
        tool = reels.library(user["uid"], "youtube")
        return {"id": reels.resolve(tool, folder, "clip.mp4"), "label": label}


@app.get("/api/imports")
def imports(user: User):
    with reels.work:
        reels.expire()
        tool = reels.library(user["uid"], "youtube")
        return reels.recent(user["uid"], tool)


@app.post("/api/details")
def details(data: Selection, user: User):
    tool = reels.library(user["uid"], data.kind)
    sid = data.source
    info = tool.source_details(sid, fingerprint_source=False)
    return {"source": sid, "duration": info["source"]["duration"], "tracks": info["caption_tracks"]}


class Quote(Selection):
    query: str = Field(min_length=1, max_length=200)
    track: str = Field(pattern=r"^(sidecar|stream:\d+)$")


@app.post("/api/quote")
def quote(data: Quote, user: User):
    tool = reels.library(user["uid"], data.kind)
    result = tool.captions(data.source, data.query, data.track, limit=15)
    return {"hits": result["hits"], "hint": "No matches in that track. Try a shorter phrase."}


RequestId = Annotated[str, Field(pattern="^[a-f0-9-]{32,40}$")]


class Clue(Selection):
    query: str = Field(min_length=1, max_length=600)
    request_id: RequestId
    frames: bool = False
    consent: StrictBool


@app.post("/api/find")
def find(data: Clue, user: User):
    if not data.consent:
        raise HTTPException(403, "Confirm smart search first.")
    with reels.work:
        return reels.suggest(reels.library(user["uid"], data.kind), user, data)


class Edit(Selection, versions.Cut):
    title: str = Field(min_length=1, max_length=70)
    track: str | None = Field(None, pattern=r"^(sidecar|stream:\d+)$")
    shared: bool = False
    save_as_new: StrictBool = False
    mine_only: StrictBool = False
    parent: str | None = Field(None, pattern=r"^(export_[a-f0-9]{32}|example_[a-f0-9]{64})$")
    hide_parent: Literal["gallery", "me"] | None = None
    request_id: RequestId
    finding: str | None = Field(None, pattern="^finding_[a-f0-9]{64}$")
    candidate: str | None = Field(None, pattern="^candidate_[a-f0-9]{32}$")


# Staged outputs are private, outside the gallery and startup receipt scan.
# All access is serialized by reels.work. Keep multiple takes for undo.
_previews = {}


def preview_key(uid, data):
    return (DATA, uid, data.model_dump_json(exclude={
        # Save retries use request_id, but a fresh ID does not change the pixels.
        "request_id", "shared", "mine_only", "save_as_new", "hide_parent"
    }), data.request_id)


def prune_previews():
    cutoff = time.monotonic() - 3600
    size = 0
    for index, key in enumerate(reversed(list(_previews))):
        created, folder, receipt = _previews[key]
        size += receipt["bytes"]
        if created < cutoff or size > 512 * 1024**2 or index >= 32:
            del _previews[key]
            folder.cleanup()


@app.post("/api/preview")
def preview(data: Edit, user: User):
    with reels.work:
        folder = tempfile.TemporaryDirectory(dir=DATA, prefix=".preview-")
        try:
            tool = reels.library(user["uid"], data.kind, folder.name)
            result = tool.render(reels.make_plan(tool, data))
            body = Path(result["artifact"]).read_bytes()
        except Exception:
            folder.cleanup()
            raise
        key = preview_key(user["uid"], data)
        previous = _previews.pop(key, None)
        if previous:
            previous[1].cleanup()
        _previews[key] = (time.monotonic(), folder, result)
        prune_previews()
        return Response(body, media_type="image/gif",
                        headers={"X-Captions": result["plan"]["caption_status"],
                                 "X-Preview-Id": result["artifact_id"]})


def save_output(uid, data):
    cache_key = preview_key(uid, data)
    if cache_key not in _previews:
        # Older tabs and resumed drafts can send a new request ID for the same take.
        cache_key = next((k for k in reversed(_previews) if k[:-1] == cache_key[:-1]), None)
    staged = _previews.pop(cache_key, None)
    if staged:
        _, folder, receipt = staged
        with folder:
            artifact = Path(receipt["artifact"])
            if artifact.is_file() and artifact.stat().st_size == receipt["bytes"]:
                # Publish the exact bytes and their editable receipt together.
                output = reels.library(uid, "archive").output
                dest = output / receipt["artifact_id"]
                receipt.update(artifact=str(dest / artifact.name), receipt=str(dest / "receipt.json"))
                (artifact.parent / "receipt.json").write_text(json.dumps(receipt), encoding="utf8")
                artifact.parent.rename(dest)
                return receipt, True
    tool = reels.library(uid, data.kind)
    return tool.render(reels.make_plan(tool, data)), False


@app.post("/api/render")
def render(data: Edit, user: User):
    if WORKSTATION and data.shared:
        raise HTTPException(400, "Sharing is unavailable on this workstation.")
    if data.save_as_new and data.hide_parent:
        raise HTTPException(422, "A separate GIF keeps the original.")
    if data.mine_only and not WORKSTATION:
        raise HTTPException(422, "Choose private or family.")
    uid = user["uid"]
    with reels.work:
        with db() as con:
            existing = con.execute("SELECT id FROM gifs WHERE uid=? AND request=?",
                                   (uid, data.request_id)).fetchone()
            if existing:
                return {"id": existing["id"]}
            if data.hide_parent and not data.parent:
                raise HTTPException(422, "Select an original to hide.")
            if data.parent:
                row, status = lookup(con, data.parent, user)
                if data.hide_parent == "gallery" and not status["manage"]:
                    raise HTTPException(403, "You can only hide this GIF for yourself.")
                if not data.save_as_new:
                    # The saved source is authoritative. A stale private edit must never
                    # silently become visible to the family while the editor is open.
                    shared = not WORKSTATION and (row is None or bool(row["shared"]))
                    if "shared" in data.model_fields_set and data.shared != shared:
                        raise HTTPException(409, "Sharing changed. Reopen the GIF before saving this edit.")
                    data.shared = shared
                    if WORKSTATION:
                        parent = con.execute("SELECT settings FROM versions WHERE id=?", (data.parent,)).fetchone()
                        data.mine_only = bool(parent and json.loads(parent["settings"]).get("mine_only"))
                    if not status["archived"]:
                        own = row is None or row["uid"] == uid
                        data.hide_parent = "gallery" if own and status["manage"] else "me"
        receipt, reused = save_output(uid, data)
        if data.kind == "gif" or (data.kind == "youtube" and data.surface_plan):
            (Path(receipt["plan"]["source"]["path"]).parent / "saved-source").touch()
        key = receipt["artifact_id"]
        with db() as con:
            con.execute("BEGIN IMMEDIATE")
            con.execute("INSERT INTO gifs VALUES (?,?,?,?,?,?,?)",
                        (key, uid, data.title, searchable_text(receipt["plan"]),
                         data.shared, time.time(), data.request_id))
            settings = data.model_dump(include={"lines", "caption", "position", "placement", "track"})
            if WORKSTATION:
                settings["mine_only"] = data.mine_only
            settings["media"] = reels.media_ref(data.kind, Path(receipt["plan"]["source"]["path"]))
            con.execute("INSERT INTO versions VALUES (?,?,?)", (key, data.parent, json.dumps(settings)))
            if data.hide_parent:
                shelve(con, data.parent, user, status, True, data.hide_parent)
            saved, saved_flags = lookup(con, key, user)
            item = dict(id=key, title=saved["title"], caption=saved["caption"], mine=True,
                        shared=bool(saved["shared"]), by=saved["name"], **saved_flags)
            if WORKSTATION:
                item["mine_only"] = data.mine_only
            parent_flags = None
            if data.parent:
                item["parent"] = data.parent
                parent_flags = flags(con, data.parent, row, user)
        print(json.dumps(dict(event="gif_saved", reused_preview=reused)), flush=True)
        return {"id": key, "item": item, "parent_flags": parent_flags}


@app.get("/brand")
def brand():
    """One public, deployment-owned PNG. Never mount the data directory."""
    path = deployment_root() / "branding" / "logo.png"
    try:
        if path.is_file() and not path.is_symlink():
            with path.open("rb") as stream:
                data = stream.read(2 * 1024 * 1024 + 1)
            if len(data) <= 2 * 1024 * 1024:
                with Image.open(BytesIO(data), formats=["PNG"]) as img:
                    if max(img.size) <= 2048:
                        img.verify()
                        return Response(data, media_type="image/png")
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        pass
    return FileResponse(reels.HOME / "public" / "mark.svg", media_type="image/svg+xml")


app.mount("/", StaticFiles(directory=reels.HOME / "public", html=True))


def amplifier_model():
    """Read the configured model name only. The Agent resolver owns all OAuth handling."""
    import yaml
    try:
        settings = Path.home() / ".amplifier" / "settings.yaml"
        prefs = yaml.safe_load(settings.read_text(encoding="utf-8"))
        providers = prefs["config"]["providers"]
        return next(p["config"]["default_model"] for p in providers
                    if p["module"] == "provider-openai-chatgpt")
    except (OSError, KeyError, TypeError, StopIteration, yaml.YAMLError):
        return ""


def existing_login(tool):
    from amplifier_agent_cli.provider_sources import resolve_credential_detailed
    # This is Amplifier's normal one-time legacy sign-in migration. Outtake reads
    # only the current provider cache, so check both resolution and visibility.
    return (resolve_credential_detailed("openai-chatgpt").resolved
            and tool.preferences()["credentials"]["openai-chatgpt"])


if __name__ == "__main__":
    import uvicorn
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--workstation", action="store_true", help="Direct operator access on loopback only")
    parser.add_argument("--codex-ideas", action="store_true", help="Use the local Codex sign-in for operator ideas")
    parser.add_argument("--warm-library", action="store_true", help="Index configured media in the background")
    parser.add_argument("--chatgpt-login", action="store_true")
    parser.add_argument("--use-amplifier", action="store_true")
    args = parser.parse_args()
    if args.codex_ideas and not args.workstation:
        parser.error("Codex ideas require the direct workstation.")
    CODEX_IDEAS = args.codex_ideas
    WARM_LIBRARY = args.warm_library
    if args.workstation:
        if ORIGIN:
            parser.error("Workstation mode cannot be used with TROOP_ORIGIN.")
        workstation()
    if args.chatgpt_login or args.use_amplifier:
        if not WORKSTATION:
            parser.error("Use --workstation for personal model access.")
        DATA.mkdir(parents=True, exist_ok=True)
        model = os.getenv("TROOP_CHATGPT_MODEL") or amplifier_model()
        if not isinstance(model, str) or not 1 <= len(model) <= 200:
            parser.error("Set TROOP_CHATGPT_MODEL to an available model ID.")
        tool = reels.library("host", "archive")
        if args.chatgpt_login:
            tool.provider_login("openai-chatgpt", progress=print)
        elif not existing_login(tool):
            parser.error("Amplifier has no usable sign-in here. Check the host configuration.")
        (DATA / "owner-model.txt").write_text(model, encoding="utf-8")
        print("Owner smart search configured. Refresh the local preview to see it.")
    else:
        uvicorn.run(app, host="127.0.0.1", port=args.port, proxy_headers=False, access_log=False)

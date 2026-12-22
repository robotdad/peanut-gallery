"""The media boundary. Only server-selected roots and retained source IDs enter Outtake."""
import base64
from email import message_from_bytes
import io
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import tomllib
from pathlib import Path, PureWindowsPath
from fractions import Fraction
from urllib.parse import parse_qs, urlsplit

from fastapi import HTTPException
import av
from outtake import Outtake, OuttakeError, Settings
from outtake.media import FORMATS
from PIL import Image, ImageDraw, ImageFont

HOME = Path(__file__).resolve().parent
DATA = Path(os.getenv("TROOP_DATA", HOME.parent / "projects" / "loop-troop")).resolve()
WEEK = 7 * 86400
work = threading.Lock()


def media_config(folder, env):
    """Read deployment settings before the workstation chooses its separate data directory."""
    file = folder / "library.toml"
    values = {}
    if file.is_file() and "TROOP_NAS" not in env:
        with file.open("rb") as stream:
            values = tomllib.load(stream)
        if values.keys() - {"root", "movies", "tv"}:
            raise ValueError("library.toml accepts root, movies and tv.")

    def location(key, default=None):
        value = env.get(key, default)
        if value is None:
            return None
        if not isinstance(value, str) or not Path(value).is_absolute() or ".." in Path(value).parts:
            raise ValueError(f"Use an absolute directory for {key}.")
        return Path(value)

    root = location("TROOP_NAS", values.get("root"))
    overrides = {kind: location("TROOP_"+kind.upper(), values.get(kind.lower())) for kind in ("Movies","TV")}
    return root, overrides


NAS, MEDIA_DIRS = media_config(DATA, os.environ)


def media_root(kind):
    if kind not in MEDIA_DIRS:
        raise HTTPException(400, "Choose Movies or TV.")
    return MEDIA_DIRS[kind] or (NAS / kind if NAS is not None else None)


def media_ref(kind, path):
    """Only server-chosen library sources get a portable identity. Never remap an import."""
    if kind not in MEDIA_DIRS:
        return None
    root = media_root(kind)
    if root is not None and path.is_relative_to(root):
        return {"kind": kind, "relative": path.relative_to(root).as_posix()}
    return None


def from_ref(ref):
    kind, relative = ref.get("kind"), ref.get("relative")
    if kind not in MEDIA_DIRS or not isinstance(relative, str):
        return None
    root = media_root(kind)
    if (not root or not relative or PureWindowsPath(relative).anchor or "\\" in relative
            or any(part in ("", ".", "..") for part in relative.split("/"))):
        return None
    return root / relative


def library(uid, kind, output=None):
    base = DATA / "people" / uid
    if kind in ("Movies", "TV"):
        root = media_root(kind)
        if not root:
            raise HTTPException(503, f"Set the {kind} directory in library.toml or TROOP_NAS.")
        if not root.is_dir():
            raise HTTPException(503, "The family library is offline. Check the NAS drive.")
    elif kind == "archive":
        # Receipt access does not need the NAS. Never expose this root for discovery.
        root = DATA / "empty-root"
        root.mkdir(parents=True, exist_ok=True)
    elif kind in ("youtube", "gif"):
        root = base / ("imports" if kind == "youtube" else "recuts")
        root.mkdir(parents=True, exist_ok=True)
    else:
        raise HTTPException(400, "Choose a source.")
    return Outtake(Settings(source_roots=(str(root),), output_root=str(output or base / "exports"),
                            state_root=str(base / "state" / kind),
                            limits={"timeout_seconds": 600}))


def examples(folder):
    """Only deliberately curated local GIFs."""
    if not folder.is_dir():
        return {}
    items = {}
    files = (p for p in folder.glob("*.gif") if not p.is_symlink() and p.is_file())
    for path in sorted(files, key=lambda p: p.stat().st_mtime_ns, reverse=True):
        if not path.is_file() or path.is_symlink() or path.resolve().parent != folder.resolve():
            continue
        with path.open("rb") as stream:
            if stream.read(6) not in (b"GIF87a", b"GIF89a"):
                continue
        items["example_" + hashlib.sha256(path.name.encode()).hexdigest()] = path
    return items


def example_info(path):
    """Optional public-facing film and dialogue only, never an Outtake receipt."""
    meta = path.with_suffix(".json")
    if not meta.is_file() or meta.is_symlink() or meta.stat().st_size > 8192:
        return {}
    try:
        info = json.loads(meta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: info[k] for k in ("film", "caption", "keywords")
            if isinstance(info, dict) and isinstance(info.get(k), str)}


def search(tool, kind, query):
    """Prioritize title folders so a large TV series cannot crowd out later titles."""
    root = media_root(kind)
    folders, items, partial = [], [], False
    words = re.findall(r"\w+", query.casefold())
    if not words:
        raise HTTPException(400, "Type a title or part of one.")
    with os.scandir(root) as entries:
        for index, entry in enumerate(entries):
            if index >= 5000:
                partial = True
                break
            if (not entry.name.startswith(".") and entry.is_dir(follow_symlinks=False)
                    and not entry.is_symlink() and not entry.is_junction()
                    and all(w in entry.name.casefold() for w in words)):
                folders.append(entry.path)
    # Also handles flat libraries and searches containing a season/episode number.
    scopes = sorted(folders)[:8] if folders else [str(root)]
    partial |= len(folders) > 8
    for scope in scopes:
        result = tool.catalog(title="" if folders else query, scope=scope,
                              limit=100, scan_limit=2500 if folders else 20000)
        partial |= not result["scope_complete"]
        items.extend(dict(id=r["id"], label=r["label"]) for r in result["sources"])
        if len(items) >= 100:
            partial = True
            break
    return {"items": sorted(items[:100], key=lambda x: x["label"]), "partial": partial}


def youtube_id(link):
    try:
        u = urlsplit(link.strip())
        if u.scheme == "https" and u.netloc.lower() in (
            "youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"
        ):
            if u.netloc.lower() == "youtu.be":
                key = u.path[1:]
            elif u.path == "/watch":
                key = parse_qs(u.query).get("v", [""])[0]
            elif u.path.startswith(("/shorts/", "/live/", "/embed/")):
                key = u.path.split("/")[-1]
            else:
                key = ""
            if re.fullmatch(r"[A-Za-z0-9_-]{11}", key):
                return key
    except ValueError:
        pass
    raise HTTPException(400, "Paste an HTTPS YouTube video, Shorts or youtu.be link.")


def expire():
    referenced = {}
    draft_clips=None
    for cache in ("imports", "recuts"):
        for clip in (DATA / "people").glob(f"*/{cache}/*/clip.mp4"):
            if (re.fullmatch("[a-f0-9]{32}", clip.parent.name)
                    and not clip.is_symlink() and clip.stat().st_mtime < time.time() - WEEK):
                if draft_clips is None:
                    import server
                    with server.db() as con:
                        draft_clips={Path(r["clip"]) for r in con.execute("SELECT clip FROM drafts WHERE clip IS NOT NULL")}
                if clip in draft_clips:
                    continue
                if (clip.parent / "saved-source").exists():
                    owner = clip.parents[2]
                    if owner not in referenced:
                        receipts = library(owner.name, "archive").saved_outputs()
                        referenced[owner] = {Path(r["plan"]["source"]["path"]) for r in receipts}
                    if clip in referenced[owner]:
                        continue
                    (clip.parent / "saved-source").unlink(missing_ok=True)
                clip.unlink(missing_ok=True)


def youtube_storyboard(key):
    """Read only the public thumbnail track, with bounds on time, size and tile count."""
    url = "https://www.youtube.com/watch?v=" + key
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "board.mhtml"
        try:
            result = subprocess.run(["yt-dlp", "--ignore-config", "--no-playlist", "--no-progress",
                "--match-filter", "!is_live & !was_live & duration<=14400", "--max-filesize", "16M",
                "--socket-timeout", "10", "--retries", "1", "-f", "sb0",
                "--print", "%(rows)d %(columns)d %(fps)f %(duration)d", "--no-simulate",
                "-o", str(path), url], capture_output=True, timeout=50, check=True)
            rows, cols, fps, duration = map(float,result.stdout.split())
            if not (0<rows*cols<=400 and 0<fps<=10 and 0<duration<=14400 and path.stat().st_size<=16*1024**2):
                raise ValueError()
            parts = [part.get_payload(decode=True) for part in message_from_bytes(path.read_bytes()).walk()
                     if part.get_content_maintype()=="image"]
            if not parts:
                raise ValueError()
            return parts,int(rows),int(cols),fps,duration
        except (ValueError,OSError,subprocess.SubprocessError):
            raise HTTPException(422,"No usable storyboard for this video. Try an excerpt around a known scene.") from None


def labelled_sheet(frames):
    if not frames:
        raise HTTPException(422,"No pictures in that range.")
    sheet=Image.new("RGB",(6*160,((len(frames)+5)//6)*110))
    draw=ImageDraw.Draw(sheet)
    for i,(seconds,frame) in enumerate(frames):
        x,y=i%6*160,i//6*110
        sheet.paste(frame.resize((160,90)),(x,y))
        draw.text((x+2,y+91),f"{seconds:.1f}s",fill="white")
    buffer=io.BytesIO()
    sheet.save(buffer,format="JPEG",quality=72)
    return {"jpeg":base64.b64encode(buffer.getvalue()).decode(),"first_seconds":frames[0][0],
            "last_seconds":frames[-1][0]}


def storyboard_page(board,page):
    import math
    parts,rows,cols,fps,duration=board
    total=min(len(parts)*rows*cols,math.ceil(duration*fps))
    frames=[]
    for i in range(page*36,min((page+1)*36,total)):
        tile=i%(rows*cols)
        if not frames or tile==0:
            image=Image.open(io.BytesIO(parts[i//(rows*cols)]))
            if image.width*image.height>24000000:
                raise HTTPException(422,"Storyboard image is too large.")
            w,h=image.width//cols,image.height//rows
        x,y=tile%cols*w,tile//cols*h
        frames.append((round(i/fps,1),image.crop((x,y,x+w,y+h))))
    return {**labelled_sheet(frames),"pages":math.ceil(total/36),"approximate_timestamps":True}


def excerpt_sheet(path,offset,*,seek=0,duration=20,fps=2):
    w,h=160,90
    raw=subprocess.run(["ffmpeg","-nostdin","-v","error","-protocol_whitelist","file","-ss",str(seek),"-i",str(path),
        "-t",str(duration),"-an","-vf",f"fps={fps},scale={w}:{h}","-threads","1","-pix_fmt","rgb24",
        "-f","rawvideo","-"],capture_output=True,timeout=30,check=True).stdout
    size=w*h*3
    return labelled_sheet([(offset+i/fps,Image.frombytes("RGB",(w,h),raw[i*size:(i+1)*size]))
                           for i in range(len(raw)//size)])


def transcript_rows(raw, video):
    """Read a timestamped YouTube transcript exported by a browser."""
    if not re.search(r"^Video ID: "+re.escape(video)+r"\s*$",raw,re.M):
        raise HTTPException(422,"Choose the transcript exported for this video.")
    entries=[]
    for stamp,words in re.findall(r"^\[(\d+(?::\d{1,2}){1,2})\]\s+([^\r\n]+)",raw,re.M):
        seconds=0
        for field in stamp.split(":"):
            seconds=seconds*60+int(field)
        entries.append((seconds,words.strip()))
    return [(t,entries[i+1][0] if i+1<len(entries) else t+3,line)
            for i,(t,line) in enumerate(entries)]


def clip_transcript(uid,sid,cut=None,upload=None):
    tool=library(uid,"youtube")
    info=tool.source_details(sid,fingerprint_source=False)["source"]
    folder=Path(info["path"]).parent
    meta=folder/"source.json"
    if not meta.is_file():
        raise HTTPException(422,"The original video link is unavailable for this clip.")
    record=json.loads(meta.read_text())
    key=record["video"]
    if not re.fullmatch(r"[a-zA-Z0-9_-]{11}",key):
        raise HTTPException(422,"Invalid video reference.")
    offset=record["start"]
    cache=folder/"dialogue.json"
    if upload is not None:
        rows=transcript_rows(upload,key)
        origin="Imported YouTube transcript"
    elif cache.is_file():
        saved=json.loads(cache.read_text())
        rows,origin=saved["rows"],saved["origin"]
    else:
        with tempfile.TemporaryDirectory() as tmp:
            try:
                subprocess.run(["yt-dlp","--ignore-config","--no-playlist","--no-cache-dir",
                    "--skip-download","--write-subs","--write-auto-subs","--sub-langs","en",
                    "--sub-format","json3","--socket-timeout","8","--retries","1","-o","video.%(ext)s",
                    "https://www.youtube.com/watch?v="+key],cwd=tmp,timeout=35,check=True,
                    stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                track=Path(tmp)/"video.en.json3"
                if not track.is_file() or track.stat().st_size>4*1024**2:
                    raise ValueError()
                rows=[]
                for event in json.loads(track.read_text(encoding="utf8"))["events"]:
                    line="".join(s.get("utf8","") for s in event.get("segs",[])).strip()
                    if line and "dDurationMs" in event:
                        t=event["tStartMs"]/1000
                        rows.append((t,t+event["dDurationMs"]/1000,line))
                origin="YouTube English captions"
            except (OSError,ValueError,KeyError,subprocess.SubprocessError):
                raise HTTPException(422,"Couldn’t retrieve the video’s timed captions. You can attach its exported transcript to this draft.") from None
    rows=[(a,b,line) for a,b,line in rows if b>a and b>offset and a<offset+info["duration"]]
    if not rows:
        raise HTTPException(422,"No subtitle cues overlap this excerpt.")
    if upload is not None or not cache.exists():
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            staged=Path(tmp)/"dialogue.json"
            staged.write_text(json.dumps(dict(rows=rows,origin=origin)),encoding="utf8")
            staged.replace(cache)
    if cut is None:
        return {"cues":len(rows)}
    begin=offset+cut.start
    end=offset+cut.end
    return {"source":origin,"clock":"seconds relative to this GIF",
            "cues":[dict(start=round(max(a,begin)-begin,3),end=round(min(b,end)-begin,3),text=line)
                    for a,b,line in rows if b>begin and a<end][:40]}


def fetch(uid, link, start):
    """Reuse a private 20s excerpt. Never use arbitrary URLs, filenames, cookies or config."""
    key = youtube_id(link)
    token = hashlib.sha256(f"native:{key}:{start}".encode()).hexdigest()[:32]
    imports = DATA / "people" / uid / "imports"
    folder = imports / token
    folder.mkdir(parents=True, exist_ok=True)
    clip = folder / "clip.mp4"
    if not clip.exists():
        if sum(not (p.parent / "saved-source").exists() for p in imports.glob("*/clip.mp4")) >= 30:
            raise HTTPException(429, "You already have 30 clips this week. Reuse one or try later.")
        if not shutil.which("yt-dlp"):
            raise HTTPException(503, "YouTube imports need yt-dlp on the host.")
        with tempfile.TemporaryDirectory(dir=imports) as tmp:
            # Public progressive video only. yt-dlp delegates section seeking to FFmpeg.
            url = "https://www.youtube.com/watch?v=" + key
            try:
                subprocess.run(["yt-dlp", "--ignore-config", "--no-playlist", "--no-cache-dir",
                                "--no-progress", "--no-part", "--no-overwrites",
                                "--match-filter", "!is_live & !was_live",
                                "--socket-timeout", "10", "--retries", "1",
                                "--max-filesize", "500M", "-f",
                                "bv[vcodec^=avc][protocol=https]/b[ext=mp4][protocol=https]/bv[protocol^=m3u8]",
                                "--download-sections", f"*{start}-{start + 20}",
                                "--force-keyframes-at-cuts", "-o", "part.mp4", url],
                               cwd=tmp, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               check=True, timeout=150)
                subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-protocol_whitelist", "file",
                                "-i", "part.mp4", "-t", "20", "-map", "0:v:0", "-an", "-sn", "-dn",
                                "-map_metadata", "-1", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                                "-preset", "veryfast", "-crf", "21", "clip.mp4"],
                               cwd=tmp, check=True, timeout=60, stderr=subprocess.DEVNULL)
                result = Path(tmp) / "clip.mp4"
                if not 0 < result.stat().st_size <= 256 * 1024**2:
                    raise ValueError()
                (folder / "source.json").write_text(json.dumps(
                    {"video": key, "start": start, "imported": time.time()}), encoding="utf-8")
                result.replace(clip)
            except (subprocess.SubprocessError, OSError, ValueError):
                raise HTTPException(422, "Couldn't fetch that segment. Check the time and public "
                                    "availability, or update yt-dlp on the host.") from None
    return folder, f"YouTube {key} at {start}s"


def recent(uid, tool):
    items = []
    for clip in (DATA / "people" / uid / "imports").glob("*/clip.mp4"):
        meta = clip.parent / "source.json"
        if not meta.is_file():
            continue
        record = json.loads(meta.read_text(encoding="utf-8"))
        items.append({"id": resolve(tool, clip.parent, "clip.mp4"),
                      "label": f"YouTube {record['video']} at {record['start']}s",
                      "expires": None if (clip.parent / "saved-source").exists() else record["imported"] + WEEK})
    return sorted(items, key=lambda item: item["expires"], reverse=True)


def resolve(tool, folder, name):
    matches = tool.catalog(scope=str(folder), limit=40, scan_limit=100)["sources"]
    for row in matches:
        if Path(row["path"]).name == name:
            return row["id"]
    raise HTTPException(404, "This source isn't available.")


def joined_source(uid, path, beats):
    """Cache caption-free footage so later edits can still change every line."""
    root = DATA / "people" / uid / "recuts"
    tool = library(uid, "gif")
    key = hashlib.sha256(json.dumps(["native",str(path),path.stat().st_mtime_ns,beats]).encode()).hexdigest()[:32]
    clip = root / key / "clip.mp4"
    if not clip.exists():
        expire()
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            args = ["ffmpeg","-nostdin","-v","error"]
            filters = []
            for i,(start,frames) in enumerate(beats):
                args.extend(["-protocol_whitelist","file","-ss",str(start),"-t",str(frames/20+.15),"-i",str(path)])
                filters.append(f"[{i}:v]fps=20,trim=end_frame={frames},setpts=PTS-STARTPTS,pad=ceil(iw/2)*2:ceil(ih/2)*2[v{i}]")
            inputs = "".join(f"[v{i}]" for i in range(len(beats)))
            filters.append(f"{inputs}concat=n={len(beats)}:v=1:a=0[out]")
            temp = Path(tmp)/"clip.mp4"
            subprocess.run([*args,"-filter_complex_threads","1","-filter_complex",";".join(filters),
                            "-map","[out]","-r","20","-threads","2","-c:v","libx264","-crf","15","-pix_fmt","yuv420p",str(temp)],
                           timeout=60,check=True,stderr=subprocess.DEVNULL)
            clip.parent.mkdir(exist_ok=True)
            temp.replace(clip)
    return resolve(tool,clip.parent,clip.name)


def gif_source(uid, path):
    """Outtake accepts video. Give it only the visible GIF if the source is unavailable."""
    if path.stat().st_size > 256 * 1024**2:
        raise HTTPException(422, "This GIF is too large to edit without its source.")
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256")
        digest.update(b":native")
        key = digest.hexdigest()[:32]
    tool = library(uid, "gif")
    root = DATA / "people" / uid / "recuts"
    clip = root / key / "clip.mp4"
    if not clip.exists():
        with tempfile.TemporaryDirectory(dir=root) as folder:
            temp = Path(folder) / "clip.mp4"
            try:
                subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-protocol_whitelist", "file",
                                "-f", "gif", "-ignore_loop", "1", "-i", str(path), "-t", "12",
                                "-an", "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2",
                                "-c:v", "libx264", "-crf", "12", "-pix_fmt", "yuv420p", str(temp)],
                               timeout=45, check=True, stderr=subprocess.DEVNULL)
            except (subprocess.SubprocessError, OSError):
                raise HTTPException(422, "Could not open the saved animation for editing.") from None
            clip.parent.mkdir(exist_ok=True)
            temp.replace(clip)
    return tool, resolve(tool, clip.parent, clip.name)


def example_plan(path, folder):
    # The private recipe is keyed to the exact bytes, never to a client-provided path.
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    record = folder / (digest + ".json")
    if record.is_file() and not record.is_symlink():
        return json.loads(record.read_text(encoding="utf-8"))
    return {}


def reopen(uid, path, plan, settings):
    """Re-discover only within this editor's roots. Never hand out another user's import."""
    source = plan.get("source", {})
    ref = settings.get("media") or plan.get("media")
    original = from_ref(ref) if ref else Path(source["path"]) if source else None
    roots = {"Movies": media_root("Movies"), "TV": media_root("TV"),
             "youtube": DATA / "people" / uid / "imports",
             "gif": DATA / "people" / uid / "recuts"}
    for kind, root in roots.items():
        if not original or not root or not original.is_relative_to(root) or (ref and kind != ref["kind"]):
            continue
        try:
            if (not original.is_file() or not original.resolve().is_relative_to(root.resolve())
                    or original.stat().st_size != source["bytes"]):
                break
            tool = library(uid, kind)
            matches = tool.catalog(scope=str(original.parent), title=original.name[:200],
                                   limit=100, scan_limit=20000)["sources"]
            sid = next(item["id"] for item in matches if Path(item["path"]) == original)
            info = tool.source_details(sid, fingerprint_source=False)
        except (OSError, OuttakeError, StopIteration, HTTPException):
            break
        overlay = plan.get("overlay") or {}
        cues = [c for c in plan.get("cues", []) if c.get("enabled", True)
                and (c["origin"] != "caption" or plan["captions_enabled"])]
        y = (overlay or (cues[0] if cues else {})).get("y", .9)
        position = settings.get("position") or ("top" if y < .2 else "middle" if y < .6 else "bottom")
        lines = []
        # Convert imported subtitle cues to editable, cut-relative lines when possible.
        for c in cues:
            start = round(max(c["start"], plan["start"]) - plan["start"], 3)
            end = round(min(c["end"], plan["end"]) - plan["start"], 3)
            if start < end:
                lines.append(dict(start=start, end=end, text=c["text"]))
        if (overlay or len(lines) > 12 or any(len(line["text"]) > 120 for line in lines)
                or any(a["end"] > b["start"] for a, b in zip(lines, lines[1:]))):
            lines = []
        surface_plan = None
        if plan.get("surface_text"):
            base = tool.plan(str(original), plan["start"], plan["end"], format="gif")
            if base.source.sha256 != plan["surface_text"]["source_sha256"]:
                break
            surface_plan = tool.revise(base, {"surface_text": plan["surface_text"]}).id
        return dict(kind=kind, source=sid, surface_plan=surface_plan, duration=info["source"]["duration"],
                    tracks=info["caption_tracks"], start=plan["start"], end=plan["end"],
                    lines=settings.get("lines") or lines, position=position, placement=settings.get("placement"),
                    caption=settings.get("caption", overlay.get("text", "")),
                    subtitles=bool(plan["captions_enabled"] and not lines),
                    track=settings.get("track"), flattened=kind == "gif")
    tool, sid = gif_source(uid, path)
    duration = tool.source_details(sid, fingerprint_source=False)["source"]["duration"]
    return dict(kind="gif", source=sid, duration=duration, tracks=[], start=0, end=min(12,duration),
                lines=[], position="top", caption="", subtitles=False, track=None, flattened=True)


def provider(user):
    # Personal OAuth is restricted to the first, local owner. Gemini is a separate opt-in.
    if user["owner"]:
        model = os.getenv("TROOP_CHATGPT_MODEL")
        saved = DATA / "owner-model.txt"
        if model is None and saved.exists():
            model = saved.read_text(encoding="utf-8").strip()
        if model:
            return "openai-chatgpt", model
    if (model := os.getenv("TROOP_GEMINI_MODEL")) and (
            os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")):
        return "gemini", model
    return None


def suggest(tool, user, request):
    config = provider(user)
    if not config:
        raise HTTPException(403, "Smart search isn't connected for this account.")
    name, model = config
    details = tool.source_details(request.source, fingerprint_source=False)
    result = tool.find(
        {"request_id": request.request_id, "title": Path(details["source"]["path"]).stem[:200],
         "description": request.query, "source_ids": [request.source]},
        {"provider": name, "model": model, "allow_request": True, "allow_metadata": True,
         "allow_captions": True, "allow_frames": request.frames, "vision": request.frames,
         "max_frames": 12 if request.frames else 0, "max_model_calls": 6,
         "max_tool_calls": 16, "max_text_bytes": 80000, "max_image_bytes": 4000000})
    candidates = [{"id": x["id"], "start": x["start"], "end": x["end"],
                   "text": x["explanation"], "uncertainty": x["uncertainty"]}
                  for x in result.get("candidates", []) if x["source_id"] == request.source]
    code = result.get("error", {}).get("code")
    hint = "No supported cut yet. Try a line of dialogue or add a more specific clue."
    if code and code != "INSUFFICIENT_EVIDENCE":
        hint = f"Smart search couldn't finish ({code}). Check the host login and model settings."
    return {"finding": result["id"], "hits": candidates, "hint": hint}


SHARE_BYTES = 50 * 1024**2


def display_width(source):
    try:
        aspect = float(Fraction(source.get("sample_aspect_ratio", "1:1").replace(":", "/")))
    except (ValueError, ZeroDivisionError):
        aspect = 1
    return max(1, round(source["width"] * aspect))


def share_width(source, duration, profile):
    # Plan the single original encode. Allow for 12-bit GIF codes, sub-block
    # lengths, clear codes, palettes and one extra frame at the cut boundary.
    frames = math.ceil(duration * profile["gif_fps"]) + 1
    pixels = (SHARE_BYTES - 4096 - frames * 1024) // frames * 100 // 152
    width = display_width(source)
    if min(width, profile["max_width"]) ** 2 * source["height"] <= pixels * width:
        return None
    return max(160, math.isqrt(pixels * width // source["height"]) // 2 * 2)


def merged_placement(default, local):
    if not default or not local:
        return local or default
    values = local.model_dump(exclude_none=True)
    if local.alignment and local.x is None:
        values["x"] = None
    if local.position and local.y is None:
        values["y"] = None
    return default.model_copy(update=values)


def caption_overlay(source, text, position, max_width, placement=None):
    # Outtake draws captions in output pixels, after correcting aspect and scaling.
    width = display_width(source)
    scale = min(1, max_width / width)
    width = max(2, int(width * scale) // 2 * 2)
    height = max(2, int(source["height"] * scale) // 2 * 2)
    alignment = placement and placement.alignment or "center"
    x = {"left": .045, "center": .5, "right": .955}[alignment]
    if placement:
        position = placement.position or position
        if placement.x is not None:
            x = placement.x
    # Wrap within the space on the correct side of an explicit anchor.
    space = {"left": 1-x, "right": x, "center": 2*min(x,1-x)}[alignment]
    available = width * min(.91, max(.25, space - .045))
    fallback = None
    for size in range(int(min(256, max(12, height * .098), width / 12)), 9, -1):
        if fallback and size < fallback["size"] * .96:
            return fallback
        font = ImageFont.load_default(size=size)
        lines = []
        for paragraph in text.splitlines():
            line = ""
            for word in paragraph.split():
                joined = (line + " " + word).strip()
                if line and font.getlength(joined) > available:
                    lines.append(line)
                    line = word
                else:
                    line = joined
            lines.append(line)
        ratio = len(lines) * (size + 7) / height
        if ratio <= .52 and len(lines) <= 4 and all(font.getlength(v) <= available for v in lines):
            y = {"top": .05, "middle": (1 - ratio) / 2, "bottom": .96 - ratio}
            overlay = {"text": "\n".join(lines), "size": size,
                       "outline_width": min(12, max(1, size//12)), "y": y[position]}
            if placement:
                anchor = {"left": "la", "center": "ma", "right": "ra"}[alignment]
                box = ImageDraw.Draw(Image.new("L", (1, 1))).multiline_textbbox(
                    (0, 0), overlay["text"], font=font, anchor=anchor, align=alignment,
                    stroke_width=overlay["outline_width"])
                if box[2]-box[0] > width or box[3]-box[1] > height:
                    continue
                top = placement.y if placement.y is not None else overlay["y"]
                overlay.update(alignment=alignment,
                               x=max(0, -box[0]/width, min(x, 1-box[2]/width)),
                               y=max(0, -box[1]/height, min(top, 1-box[3]/height)))
            # Try a slightly smaller font before stranding one word on a third line.
            if len(lines) > 2 and len(lines[-1].split()) == 1 and len(text.splitlines()) == 1:
                fallback = fallback or overlay
                continue
            return overlay
    if fallback:
        return fallback
    raise HTTPException(422, "That caption won't fit. Shorten it or break up long words.")


def validate_cut(edit, duration):
    if edit.start < 0 or edit.end <= edit.start or edit.end - edit.start > 12.0001 or edit.end > duration + .001:
        raise HTTPException(422, "Choose a cut up to 12 seconds inside the clip.")
    if edit.lines and (edit.subtitles or edit.caption):
        raise HTTPException(422, "Use timed dialogue on its own so the captions don't overlap.")
    last = 0
    for index, line in enumerate(edit.lines, 1):
        if line.start < last or line.start >= line.end or line.end > edit.end - edit.start + .0001:
            raise HTTPException(422, f"Line {index} ({line.start:g}–{line.end:g}s) must start at or after "
                                f"{last:g}s. End after its start, no later than {edit.end-edit.start:.3f}s. "
                                "Use seconds from the start of the GIF. Retry with non-overlapping lines.")
        last = line.end


def make_plan(tool, edit):
    source = tool.source_details(edit.source, fingerprint_source=False)["source"]
    validate_cut(edit, source["duration"])
    # The editor displays milliseconds, while the final frame can end between them.
    end = min(edit.end, source["duration"])
    if edit.start >= end:
        raise HTTPException(422, "Start the cut before the end of the video.")
    values = dict(start=edit.start, end=end, title=edit.title, overlay=None,
                  captions_enabled=False)
    profile = "editing" if edit.surface_plan else "share"
    if edit.finding and edit.candidate:
        finding = tool.get_finding(edit.finding)
        if not any(c["id"] == edit.candidate and c["source_id"] == edit.source
                   for c in finding["candidates"]):
            raise HTTPException(400, "Pick a proposal from this video.")
        base = tool.select(edit.finding, edit.candidate, format="gif", profile=profile)
        plan = tool.revise(base, values)
    else:
        plan = tool.plan(source["path"], format="gif", profile=profile, **values)
    if edit.subtitles:
        plan = tool.import_captions(plan, track=edit.track)
        if plan.caption_status == "needs_selection":
            raise HTTPException(422, "Choose the subtitle track for this clip.")
    # Use the inspected pixel aspect ratio, including anamorphic DVD sources.
    shape = plan.source.model_dump()
    defaults = tool.output_profiles()[profile]
    max_width = defaults["max_width"]
    changes = {}
    if profile == "share":
        limit = share_width(shape, end - edit.start, defaults)
        if limit:
            max_width = changes["max_width"] = limit
    if edit.surface_plan:
        surface = tool.get_plan(edit.surface_plan).surface_text
        if not surface or surface.source_sha256 != plan.source.sha256:
            raise HTTPException(422, "That moving word belongs to another clip.")
        changes["surface_text"] = surface
        # Keep tracked lettering sharp and synchronized with the source.
        with av.open(source["path"], options={"protocol_whitelist": "file", "format_whitelist": FORMATS}) as video:
            rate = video.streams.video[0].average_rate
        if rate:
            changes["fps"] = min(60, max(1, round(rate)))
    if edit.caption:
        changes["overlay"] = caption_overlay(shape, edit.caption, edit.position, max_width, edit.placement)
    if edit.lines:
        changes["cues"] = [dict(id=f"cue_line{i}", start=edit.start + line.start,
                                end=min(end, edit.start + line.end),
                                **caption_overlay(shape, line.text, edit.position, max_width,
                                                  merged_placement(edit.placement, line.placement)))
                           for i, line in enumerate(edit.lines)]
    elif edit.subtitles and plan.cues:
        # Retain original times, IDs and evidence, wrapping each line for the GIF.
        cues = []
        for cue in plan.cues:
            entry = cue.model_dump()
            if cue.origin == "caption" and cue.text.strip():
                position = "top" if edit.caption and edit.position == "bottom" else "bottom"
                entry.update(caption_overlay(shape, cue.text, position, max_width, edit.placement if not edit.caption else None))
            cues.append(entry)
        changes["cues"] = cues
    return tool.revise(plan, changes) if changes else plan

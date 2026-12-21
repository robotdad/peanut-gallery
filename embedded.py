"""Build reusable, timed English transcripts from the configured read-only video roots."""
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import time
from contextlib import closing

import av
from PIL import Image, ImageOps, ImageStat
from outtake.subtitles import IMAGE_CODECS, TEXT_CODECS
import reels


def cache_path(path, kind):
    stat = path.stat()
    identity = f"v1\0{path}\0{stat.st_size}\0{stat.st_mtime_ns}"
    key = hashlib.sha256(os.fsencode(identity)).hexdigest()
    return reels.DATA / "embedded" / kind / (key + ".srt")


def run(args, timeout):
    return subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True,
                          timeout=timeout, env={**os.environ, "OMP_THREAD_LIMIT": "1"}).stdout


def select_track(path):
    raw = run(["ffprobe", "-v", "error", "-protocol_whitelist", "file", "-select_streams", "s",
               "-show_streams", "-of", "json", str(path)], 45)
    tracks = [t for t in json.loads(raw)["streams"] if t.get("codec_name") in TEXT_CODECS | IMAGE_CODECS]
    english = [t for t in tracks if t.get("tags", {}).get("language", "").lower() in ("en", "eng", "english")]
    if not english and len(tracks) == 1 and tracks[0].get("tags", {}).get("language", "und") in ("", "und"):
        english = tracks
    return min(english, key=lambda t: (t["disposition"].get("comment", 0), t["disposition"].get("forced", 0),
                                       t["codec_name"] in IMAGE_CODECS, -t["disposition"].get("default", 0),
                                       t["index"]), default=None)


def stamp(ms):
    seconds, fraction = divmod(ms, 1000)
    minutes, second = divmod(seconds, 60)
    hour, minute = divmod(minutes, 60)
    return f"{hour:02}:{minute:02}:{second:02},{fraction:03}"


def ocr_batch(folder, batch):
    listing = folder / "pages.txt"
    listing.write_text("\n".join(str(p) for _, _, p in batch), encoding="utf-8")
    raw = run(["tesseract", str(listing), "stdout", "-l", "eng", "--psm", "6"], 120)
    pages = raw.decode("utf-8").split("\f")
    if len(pages) not in (len(batch), len(batch)+1):
        raise ValueError("OCR page count mismatch")
    for (start, end, image), text in zip(batch, pages):
        image.unlink()
        line = " ".join(text.split())
        if line:
            yield start, end, line


def bitmap_lines(path, track, folder):
    # FFmpeg applies the actual DVD/PGS palette, canvas and clear events.
    # PNG with alpha in a timestamped stream avoids decoding the movie picture.
    movie = folder / "captions.nut"
    run(["ffmpeg", "-nostdin", "-v", "error", "-protocol_whitelist", "file", "-i", str(path),
         "-filter_complex", f"[0:{track}]format=rgba[out]", "-map", "[out]", "-fps_mode", "passthrough",
         "-enc_time_base", "1:1000", "-threads", "1", "-c:v", "png", "-fs", "128M", "-f", "nut", str(movie)], 900)
    if movie.stat().st_size >= 127 * 1024**2:
        raise ValueError("Bitmap track exceeds working size")
    if movie.stat().st_size < 256:
        raise ValueError("Empty bitmap stream")
    batch = []
    pending = None
    with av.open(str(movie)) as container:
        for n, frame in enumerate(container.decode(video=0)):
            ms = max(0, round(frame.pts * frame.time_base * 1000))
            if pending:
                start, image = pending
                if ms > start:
                    batch.append((start, min(ms, start+12000), image))
                else:
                    image.unlink()
                pending = None
            if len(batch) >= 24:
                yield from ocr_batch(folder, batch)
                batch.clear()
            rgba = Image.fromarray(frame.to_ndarray(format="rgba"))
            box = rgba.getbbox()
            if box:
                crop = rgba.crop(box)
                gray = Image.new("L", crop.size, 0)
                gray.paste(crop.convert("L"), mask=crop.getchannel("A"))
                if ImageStat.Stat(gray).mean[0] < 128:
                    gray = ImageOps.invert(gray)
                image = folder / f"cue-{n}.png"
                gray.thumbnail((1500, 600))
                ImageOps.expand(gray.resize((gray.width*2,gray.height*2)), 12, "white").save(image)
                pending = ms, image
    if pending:
        start, image = pending
        batch.append((start, start+3000, image))
    if batch:
        yield from ocr_batch(folder, batch)


def extract(path, target):
    track = select_track(path)
    if track is None:
        return "no-track"
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        folder = Path(tmp)
        output = folder / "timed.srt"
        if track["codec_name"] in TEXT_CODECS:
            run(["ffmpeg", "-nostdin", "-v", "error", "-protocol_whitelist", "file", "-i", str(path),
                 "-map", f"0:{track['index']}", "-c:s", "srt", "-fs", "5M", str(output)], 600)
            method = "text"
        else:
            with output.open("w", encoding="utf-8") as f:
                for i, (a, b, line) in enumerate(bitmap_lines(path, track["index"], folder), 1):
                    f.write(f"{i}\n{stamp(a)} --> {stamp(b)}\n{line}\n\n")
            method = "ocr"
        if not 0 < output.stat().st_size <= 4_000_000:
            raise ValueError("No usable transcript or track exceeds index size")
        output.replace(target)
        return method


def build_one(db, path, kind):
    target = cache_path(path, kind)
    if target.is_file():
        return "cached"
    # Separate from the search database. Serialize concurrent background/manual builds.
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT status, tried FROM jobs WHERE id=?", (target.stem,)).fetchone()
        if target.is_file() or (row and (row[0]=="no-track" or
                (row[0]=="error" and time.time()-row[1]<86400))):
            return "cached"
        try:
            status = extract(path, target)
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            print(f"Embedded subtitles: {path.name}: {type(exc).__name__}", flush=True)
            status = "error"
        db.execute("INSERT OR REPLACE INTO jobs VALUES (?,?,?)",(target.stem,status,int(time.time())))
        return status


def sweep(only=None):
    import scenes
    reels.DATA.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(reels.DATA/"embedded-jobs.sqlite",timeout=1200)) as db:
        db.execute("CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,status TEXT,tried INTEGER)")
        for kind in ("Movies", "TV"):
            root = reels.media_root(kind)
            if not root or not root.is_dir():
                continue
            root = root.resolve()
            for directory, dirs, names in os.walk(root):
                folder = Path(directory)
                dirs[:] = [d for d in dirs if not d.startswith(".") and not (folder/d).is_symlink()
                           and not (folder/d).is_junction()]
                videos = [folder/n for n in names if not n.startswith(".") and Path(n).suffix.lower()
                          in {".mkv",".mp4",".mov",".ts",".avi",".webm",".m4v"}]
                siblings = {n.casefold():folder/n for n in names if n.lower().endswith(".srt")}
                for path in videos:
                    if only and only != path:
                        continue
                    try:
                        if path.is_symlink() or not path.resolve().is_relative_to(root):
                            continue
                        if scenes.caption_source(path,siblings,len(videos)==1,root,kind):
                            if only: print("Existing cached or sidecar subtitles",flush=True)
                            continue
                        status = build_one(db,path,kind)
                        if only: print(status,flush=True)
                    except OSError:
                        continue
    if only:
        scenes.refresh_dialogue()


if __name__ == "__main__":
    import sys
    if hasattr(os, "nice"):
        os.nice(10)
    sweep(Path(sys.argv[1]).resolve() if len(sys.argv)>1 else None)

"""Bounded, in-memory search of the shared Movies and TV roots only."""
import os
import re
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from fastapi import HTTPException
from outtake import OuttakeError

import reels
from embedded import cache_path
from ideas import Pitch


def words(text):
    return " ".join(re.findall(r"\w+", text.casefold().replace("’", "").replace("'", "").replace("_", " ")))


def title(text):
    return words(re.sub(r"\((?:19|20)\d\d\)", "", text)).removeprefix("the ")


def seconds(stamp):
    h, m, s, ms = map(int, re.split(r"[:,.]", stamp))
    return h*3600 + m*60 + s + ms/1000


STAMP = r"(\d{1,2}:\d\d:\d\d[,.]\d{3})"
TIMING = re.compile(STAMP + r"\s*-->\s*" + STAMP)


def subtitles(raw):
    for block in re.split(r"\n[ \t]*\n", raw.decode("utf-8-sig", "replace").replace("\r", ""))[:5000]:
        match = TIMING.search(block)
        if match:
            a, b = map(seconds, match.groups())
            line = " ".join(block[match.end():].splitlines()[1:])
            line = " ".join(re.sub(r"<[^>]*>|\{[^}]*\}", "", line).split())
            if 0 < b-a <= 12 and 0 < len(line) <= 180:
                yield a, b, line, " " + words(line) + " "


@dataclass
class Video:
    kind: str
    path: Path
    folder: str
    lines: list = field(default_factory=list)

    @property
    def label(self):
        return f"{self.folder} · {self.path.stem}" if self.kind == "TV" and self.folder else self.path.stem


@dataclass
class Index:
    roots: tuple[Path | None, Path | None]
    made: float = field(default_factory=time.monotonic)
    videos: list = field(default_factory=list)
    partial: bool = False


_cache = None
_lock = threading.Lock()


def listing(folder, limit):
    """Pool directory reads on slow SMB links. Do not follow reparse points."""
    files, children, tracks = [], [], {}
    count, skipped = 0, False
    try:
        with os.scandir(folder) as entries:
            for entry in entries:
                if count >= limit:
                    skipped = True
                    break
                count += 1
                if entry.name.startswith(".") or entry.is_symlink() or entry.is_junction():
                    continue
                path = Path(entry.path)
                if entry.is_dir(follow_symlinks=False):
                    children.append(path)
                elif entry.is_file(follow_symlinks=False):
                    ext = path.suffix.casefold()
                    if ext == ".srt":
                        tracks[path.stem.casefold()] = entry
                    elif ext in {".mkv", ".mp4", ".mov", ".webm", ".avi", ".ts", ".m4v"}:
                        files.append(path)
    except OSError:
        skipped = True
    return files, children, tracks, count, skipped


def read_track(track, base, size):
    try:
        if not track.resolve().is_relative_to(base):
            return None
        with track.open("rb") as stream:
            return list(subtitles(stream.read(size)))
    except OSError:
        return None


def scan(roots):
    index = Index(roots)
    remaining, folders, budget = 25000, 1500, 32*1024**2
    with ThreadPoolExecutor(max_workers=4) as pool:
        for kind, base in zip(("Movies", "TV"), roots):
            if base is None:
                continue
            pending = deque([(base, 0)])
            tracks_to_read = []
            try:
                real_base = base.resolve()
            except OSError:
                index.partial = True
                continue
            while pending and remaining and folders:
                batch = []
                # Divide the remaining allowance between in-flight directory reads.
                n = min(4, len(pending), folders, max(1, remaining // 1000))
                for _ in range(n):
                    folder, depth = pending.popleft()
                    batch.append((depth, pool.submit(listing, folder, remaining // n)))
                folders -= n
                for depth, future in batch:
                    videos, children, tracks, count, skipped = future.result()
                    remaining -= count
                    index.partial |= skipped
                    if depth < 3:
                        pending.extend((child, depth+1) for child in children)
                    elif children:
                        index.partial = True
                    siblings = {k+".srt":Path(v) for k,v in tracks.items()}
                    for path in videos:
                        video = Video(kind, path, path.relative_to(base).parts[0] if depth else "")
                        index.videos.append(video)
                        try:
                            entry = caption_source(path,siblings,len(videos)==1,real_base,kind)
                            if entry is None:
                                continue
                            caption_base = real_base if entry.is_relative_to(real_base) else reels.DATA
                            size = entry.stat(follow_symlinks=False).st_size
                        except OSError:
                            index.partial = True
                            continue
                        if size > min(budget, 512000):
                            index.partial = True
                            continue
                        budget -= size
                        tracks_to_read.append((video, pool.submit(read_track, Path(entry), caption_base, size)))
            index.partial |= bool(pending)
            for video, future in tracks_to_read:
                lines = future.result()
                if lines is None:
                    index.partial = True
                else:
                    video.lines = lines
    index.made = time.monotonic()
    return index


def library(max_age=1800):
    global _cache
    roots = tuple(reels.media_root(k) for k in ("Movies", "TV"))
    if not any(roots):
        raise HTTPException(503, "Configure your media folders in library.toml or set TROOP_NAS.")
    current = _cache
    if current and current.roots == roots and time.monotonic()-current.made <= max_age:
        return current
    with _lock:
        if not _cache or _cache.roots != roots or time.monotonic()-_cache.made > max_age:
            _cache = scan(roots)
        if not _cache.videos:
            _cache = None
            raise HTTPException(503, "No videos found. Check the family library connection.")
        return _cache


def search_catalog():
    """Use warm source metadata without waiting on a media-tree scan during a chat."""
    db, roots = caption_database()
    if _cache and _cache.roots == roots:
        return _cache
    if not db.is_file():
        return library()
    import sqlite3
    from contextlib import closing
    index = Index(roots, partial=True)
    with closing(sqlite3.connect(db, timeout=3)) as con:
        for kind, stored in con.execute("SELECT kind,path FROM sources"):
            root = roots[0 if kind == "Movies" else 1]
            path = Path(stored)
            if root and path.is_relative_to(root):
                index.videos.append(Video(kind, path, path.relative_to(root).parts[0]))
    return index


def candidates(index, pitch):
    """A folder match alone must not select an arbitrary episode or sequel."""
    name, episode = title(pitch.title), words(pitch.episode)
    if not name:
        return []
    exact, related = [], []
    for v in index.videos:
        stem = title(v.path.stem)
        if episode and episode not in stem:
            continue
        if name == stem:
            exact.append(v)
        elif title(v.folder) == name or (" " + name + " ") in (" " + stem + " "):
            related.append(v)
    return exact or related


def dialogue(videos, phrases, used, limit):
    terms = [" "+words(q)+" " for q in phrases if 2 <= len(words(q)) <= 160]
    if not terms:
        return []
    matches = []
    for v in videos:
        if not v.lines or v.path in used:
            continue
        best = None
        for start, end, line, normal in v.lines:
            for n, term in enumerate(terms):
                if term in normal:
                    # Prefer a self-contained reaction over a fragment of a long exchange.
                    score = (normal == term, len(term)/len(normal), -n, min(2, end-start))
                    if best is None or score > best[0]:
                        best = (score, v, (start, end, line))
        if best:
            matches.append(best)
    return [(v, hit) for _, v, hit in sorted(matches, key=lambda m:m[0], reverse=True)[:limit]]


def source_id(uid, video):
    tool = reels.library(uid, video.kind)
    found = tool.catalog(scope=str(video.path.parent), title=video.path.name[:200],
                         limit=100, scan_limit=20000)["sources"]
    return next(item["id"] for item in found if Path(item["path"]) == video.path)


def arrange(uid, brief, index):
    """Keep grounded cuts, possible scenes and missing sources distinguishable."""
    ready, leads, missing, used = [], [], [], set()

    def add(pitch, video=None, hit=None):
        card = dict(title=pitch.title, scene=pitch.scene, episode=pitch.episode,
                    clue=next((q.strip()[:200] for q in pitch.quotes if q.strip()), ""),
                    captions=[c.strip() for c in pitch.captions if c.strip() and len(c) <= 100])
        if brief.quote:
            card["captions"] = []
        if not video:
            missing.append(card)
            return
        if video.path in used:
            return
        try:
            sid = source_id(uid, video)
        except (OSError, OuttakeError, StopIteration, HTTPException):
            return
        used.add(video.path)
        card.update(kind=video.kind, source=sid, label=video.label)
        if hit:
            a, b, line = hit
            card.update(start=round(max(0, a-.35), 3), end=round(min(b+.55, a+11.6), 3), quote=line)
            ready.append(card)
        else:
            leads.append(card)

    for pitch in brief.pitches:
        choices = candidates(index, pitch) if pitch.title else index.videos
        match = dialogue(choices, [brief.quote] if brief.quote else pitch.quotes, used, 1)
        if match:
            add(pitch, *match[0])
        elif pitch.title and len(choices) == 1:
            add(pitch, choices[0])
        elif brief.specific:
            add(pitch)
            if pitch.title and choices:
                missing[-1]["ambiguous"] = True
    if not brief.specific and not brief.quote:
        for reaction in brief.reactions:
            match = dialogue(index.videos, reaction.quotes, used, 1)
            if match:
                add(reaction, *match[0])
            if len(ready) >= 5:
                break
    if not ready and not leads and not missing:
        for pitch in brief.pitches[:3]:
            add(pitch)
    return dict(ready=ready[:5], leads=leads[:4], missing=missing,
                indexed=sum(bool(v.lines) for v in index.videos), partial=index.partial)


def evidence(index, messages):
    """Return real subtitle hits for literal message text, without interpreting intent."""
    found, used = [], set()
    for message in messages:
        for video, (_, _, line) in dialogue(index.videos, [message], used, 3):
            found.append(dict(title=video.label, quote=line))
            used.add(video.path)
            if len(found) >= 5:
                return found
    return found

# Disk-backed dialogue search keeps the full English collection out of worker RAM.
def caption_source(video, siblings, singles, root, kind):
    stem = video.stem.casefold()
    candidates = [siblings.get(stem + suffix) for suffix in
                  (".en.srt", ".eng.srt", ".srt", ".en.sdh.srt", ".en.hi.srt", ".eng.sdh.srt")]
    if singles:
        for folder in (video.parent, video.parent / "Subs", video.parent / "Subtitles"):
            if folder.is_dir() and not folder.is_symlink() and folder.resolve().is_relative_to(root):
                candidates.extend(folder / name for name in ("English.srt", "English.SDH.srt"))
    supplement = reels.DATA / "captions" / kind
    for candidate, allowed in [(p, root) for p in candidates if p] + [
            (supplement / video.relative_to(root).with_suffix(".srt"), supplement)]:
        if candidate.is_file() and candidate.resolve().is_relative_to(allowed.resolve()):
            return candidate
    cached = cache_path(video, kind)
    if cached.is_file() and cached.resolve().is_relative_to((reels.DATA/"embedded"/kind).resolve()):
        return cached
    return None


_caption_lock = threading.Lock()
_caption_refresh = {}


def caption_database():
    import hashlib
    roots = tuple(reels.media_root(k) for k in ("Movies", "TV"))
    key = hashlib.sha256(str(roots).encode()).hexdigest()[:16]
    return reels.DATA / ("dialogue-" + key + ".sqlite"), roots


def refresh_dialogue():
    import sqlite3
    from contextlib import closing
    db, roots = caption_database()
    with _caption_lock:
        if db.exists() and time.monotonic() - _caption_refresh.get(db, -1e9) < 1500:
            return
        db.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(db,timeout=30)) as con:
            con.execute("PRAGMA journal_mode=WAL")
            con.execute("PRAGMA synchronous=NORMAL")
            con.executescript("""
                CREATE TABLE IF NOT EXISTS sources(id INTEGER PRIMARY KEY,kind TEXT,path TEXT UNIQUE,
                    track TEXT,stamp TEXT,first_row INTEGER,last_row INTEGER);
                CREATE VIRTUAL TABLE IF NOT EXISTS dialogue USING fts5(line,start UNINDEXED,end UNINDEXED,
                    source UNINDEXED,tokenize='unicode61');
            """)
            seen = set()
            complete = True
            entries = 0
            def unreadable(_):
                nonlocal complete
                complete = False
            for kind, root in zip(("Movies","TV"), roots):
                if root is None or not root.is_dir():
                    complete = False
                    continue
                root = root.resolve()
                for folder, dirs, names in os.walk(root,onerror=unreadable):
                    folder = Path(folder)
                    dirs[:] = [d for d in dirs if not d.startswith(".") and not (folder/d).is_symlink()
                               and not (folder/d).is_junction()]
                    entries += len(names) + len(dirs)
                    if entries > 100000:
                        complete = False
                        break
                    videos = [folder/n for n in names if Path(n).suffix.lower() in
                              {".mkv",".mp4",".mov",".ts",".avi",".webm",".m4v"} and not n.startswith(".")]
                    siblings = {n.casefold():folder/n for n in names if n.lower().endswith(".srt")}
                    for path in videos:
                        if path.is_symlink() or not path.resolve().is_relative_to(root):
                            continue
                        try:
                            track = caption_source(path,siblings,len(videos)==1,root,kind)
                            if track is None:
                                continue
                            stat = track.stat()
                            if stat.st_size > 4_000_000:
                                continue
                            stamp = f"{stat.st_mtime_ns}:{stat.st_size}:{path.stat().st_mtime_ns}"
                            row = con.execute("SELECT id,track,stamp,first_row,last_row FROM sources WHERE path=?",
                                              (str(path),)).fetchone()
                            if row and (str(track),stamp)==row[1:3]:
                                seen.add(row[0])
                                continue
                            lines = read_track(track,root if track.resolve().is_relative_to(root) else reels.DATA,stat.st_size)
                            if lines is None:
                                complete=False
                                continue
                            with con:
                                if row:
                                    con.execute("DELETE FROM dialogue WHERE rowid BETWEEN ? AND ?",row[3:])
                                    sid = row[0]
                                else:
                                    sid = con.execute("INSERT INTO sources(kind,path) VALUES (?,?)",
                                                      (kind,str(path))).lastrowid
                                first = con.execute("SELECT coalesce(max(rowid),0)+1 FROM dialogue").fetchone()[0]
                                con.executemany("INSERT INTO dialogue(rowid,line,start,end,source) VALUES (?,?,?,?,?)",
                                    ((first+n,line,a,b,sid) for n,(a,b,line,_) in enumerate(lines)))
                                con.execute("UPDATE sources SET track=?,stamp=?,first_row=?,last_row=? WHERE id=?",
                                            (str(track),stamp,first,first+len(lines)-1,sid))
                                seen.add(sid)
                        except OSError:
                            complete=False
            if complete:
                with con:
                    for sid,first,last in con.execute("SELECT id,first_row,last_row FROM sources").fetchall():
                        if sid not in seen:
                            con.execute("DELETE FROM dialogue WHERE rowid BETWEEN ? AND ?",(first,last))
                            con.execute("DELETE FROM sources WHERE id=?",(sid,))
            con.execute("PRAGMA user_version=1")
            _caption_refresh[db] = time.monotonic()


def reaction_hits(phrases, limit=6, *, within_title="", occurrences=False):
    import sqlite3
    from contextlib import closing
    db,_ = caption_database()
    ready = False
    if db.is_file():
        with closing(sqlite3.connect(db,timeout=30)) as con:
            ready = con.execute("PRAGMA user_version").fetchone()[0] == 1
    if not ready:
        refresh_dialogue()
    # Agent supplies alternative bits of dialogue or captioned action for one comic premise.
    terms = [" ".join(re.findall(r"[^\W_]+",p.casefold())) for p in phrases if isinstance(p,str) and 0 < len(p) <= 80]
    terms = list(dict.fromkeys(t for t in terms if t))[:8]
    if not terms:
        return []
    matches = {}
    with closing(sqlite3.connect(db,timeout=30)) as con:
        con.execute("BEGIN")
        ranges=[None]
        if within_title:
            roots={kind:reels.media_root(kind) for kind in ("Movies","TV")}
            indexed=Index(tuple(roots.values()))
            by_path={}
            for kind,stored,first,last in con.execute("SELECT kind,path,first_row,last_row FROM sources"):
                path=Path(stored)
                root=roots.get(kind)
                if root and path.is_relative_to(root):
                    indexed.videos.append(Video(kind,path,path.relative_to(root).parts[0]))
                    by_path[path]=(first,last)
            pitch=Pitch(title=within_title,scene="Search",captions=[""])
            ranges=[by_path[v.path] for v in candidates(indexed,pitch)]
            if not ranges:
                return []
        for term in terms:
            query = '"' + term + '"'
            significant = [w for w in term.split() if len(w)>2 and w not in
                           {"the","and","for","are","you","that","this","with","have","was"}]
            if len(significant)>1:
                query += " OR NEAR(" + " ".join('"'+w+'"' for w in significant) + ", 5)"
            # FTS5 can restrict its scan to a file's contiguous rowids.
            # Filtering an UNINDEXED source after ranking scans the whole corpus.
            for bounds in ranges:
                scope = " AND rowid BETWEEN ? AND ?" if bounds else ""
                rows = con.execute("SELECT rowid,line,start,end,source,rank FROM dialogue "
                                   "WHERE dialogue MATCH ?"+scope+" ORDER BY rank LIMIT 24",
                                   (query, *(bounds or ())))
                for rowid,line,a,b,sid,rank in rows:
                    score = (-rank, -abs(len(line)-36))
                    key = (sid, rowid if occurrences else 0)
                    if key not in matches or score > matches[key][0]:
                        matches[key]=(score,rowid,line,a,b)
        out = []
        for (sid,_),(_,rowid,line,a,b) in sorted(matches.items(),key=lambda pair:pair[1][0],reverse=True):
            kind,path,track,stamp = con.execute("SELECT kind,path,track,stamp FROM sources WHERE id=?",(sid,)).fetchone()
            path,track = Path(path),Path(track)
            try:
                root = reels.media_root(kind).resolve()
                if not path.resolve().is_relative_to(root) or not any(track.resolve().is_relative_to(base)
                        for base in (root,(reels.DATA/"captions"/kind).resolve(),(reels.DATA/"embedded"/kind).resolve())):
                    continue
                st=track.stat()
                if stamp!=f"{st.st_mtime_ns}:{st.st_size}:{path.stat().st_mtime_ns}":
                    continue
            except OSError:
                continue
            context=[r[0] for r in con.execute("SELECT line FROM dialogue WHERE rowid BETWEEN ? AND ? AND source=? AND end>=? AND start<=? ORDER BY rowid",
                      (rowid-1,rowid+1,sid,a-4,b+4))]
            video=Video(kind,path,path.relative_to(root).parts[0])
            out.append((video,(a,b,line),context))
            if len(out)>=limit:
                break
    return out

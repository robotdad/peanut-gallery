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
                    for path in videos:
                        video = Video(kind, path, path.relative_to(base).parts[0] if depth else "")
                        index.videos.append(video)
                        entry = tracks.get(path.stem.casefold())
                        # Optional supplemental captions live with gallery data.
                        # Movie collections can stay mounted read-only.
                        caption_base = real_base
                        if entry is None:
                            caption_base = reels.DATA / "captions" / kind
                            entry = caption_base / path.relative_to(base).with_suffix(".srt")
                            if not entry.is_file():
                                continue
                        try:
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

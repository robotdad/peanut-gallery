"""User-scoped tools for Amplifier Agent. Never interpret the user's message."""
import asyncio
import json
import uuid
import difflib

import ideas
import reels
import scenes
import versions
import vision
from fastapi import HTTPException


class GalleryTools:
    def __init__(self,data,user):
        self.data,self.user=data,user
        self.hits=[]
        self.result={}
        self.calls=[]

    def invoke(self,name,args):
        self.calls.append(name)
        if len(self.calls)>16:
            raise ValueError("Tool budget exceeded")
        if name == "offer_youtube":
            key = reels.youtube_id(str(args["url"]))
            start, duration = int(args["start"]), float(args["duration"])
            if not 0 <= start <= 86400 or not 0 < duration <= 12:
                raise ValueError("Invalid clip range")
            self.result = {"youtube": dict(url=f"https://www.youtube.com/watch?v={key}",
                                          start=start, duration=duration)}
            return {"awaiting_attachment": True}
        if name == "replace_printed_word":
            import server
            cut, media = self.data.cut, self.data.media
            if not cut or not media:
                raise HTTPException(422, "Select or attach footage first.")
            if self.data.flattened:
                raise HTTPException(422, "Reopen the original footage to change the printed word.")
            text = str(args["text"]).strip()
            original = args.get("original")
            if not 0 < len(text) <= 80 or (original and len(original) > 80):
                raise HTTPException(422, "Use a short printed word or phrase.")
            tool = reels.library(self.user["uid"], media.kind)
            with reels.work:
                edit = server.Edit(**cut.model_dump(), **media.model_dump(), title="Moving word",
                                   request_id=uuid.uuid4().hex)
                base = reels.make_plan(tool, edit)
                try:
                    plan = tool.replace_surface_text(base, text, original)
                except reels.OuttakeError as exc:
                    raise HTTPException(422, str(exc)) from exc
            cut.surface_plan = plan.id
            if "matches" in self.result:
                self.result["matches"]["ready"][0]["surface_plan"] = plan.id
            else:
                self.result = {"cut": cut.model_dump()}
            previous = base.surface_text.text if base.surface_text else plan.surface_text.original
            return {"previous": previous, "replacement": text,
                    "tracked_from": plan.surface_text.samples[0].time,
                    "tracked_through": plan.surface_text.samples[-1].time}
        if name=="find_scenes":
            quote=str(args.get("quote","")).strip()[:200]
            title=str(args.get("title","")).strip()[:120]
            if not quote:
                raise ValueError("Provide remembered dialogue")
            index=scenes.library()
            videos=scenes.candidates(index,ideas.Pitch(title=title,scene="Search",captions=[""])) if title else index.videos
            found=scenes.dialogue(videos,[quote],set(),5)
            if not found:
                # Approximate subtitle retrieval handles imperfect remembered wording.
                target=scenes.words(quote)
                scored=[]
                for v in videos:
                    for a,b,line,normal in v.lines:
                        score=difflib.SequenceMatcher(None,target,scenes.words(line)).ratio()
                        if score>=.78:
                            scored.append((score,v,(a,b,line)))
                used=set()
                for score,v,hit in sorted(scored,key=lambda r:r[0],reverse=True):
                    if v.path not in used:
                        found.append((v,hit));used.add(v.path)
                    if len(found)==5:break
            # Check embedded subtitles only after narrowing the search to a title.
            if title and not found:
                for video in videos[:3]:
                    tool = reels.library(self.user["uid"], video.kind)
                    sid = scenes.source_id(self.user["uid"], video)
                    tracks = tool.source_details(sid, fingerprint_source=False)["caption_tracks"]
                    tracks = [t for t in tracks if t["kind"] == "text" and t["id"] != "sidecar"]
                    tracks.sort(key=lambda t: t.get("language") not in ("eng", "en"))
                    for track in tracks[:3]:
                        hits = tool.captions(sid, quote, track["id"], limit=1)["hits"]
                        if hits:
                            hit = hits[0]
                            found.append((video, (hit["start"], hit["end"], hit["text"])))
                            break
            self.hits=[]
            for video,(a,b,line) in found:
                sid=scenes.source_id(self.user["uid"],video)
                self.hits.append(dict(kind=video.kind,source=sid,label=video.label,
                    title=video.label,scene="Verified dialogue",quote=line,
                    captions=[],start=round(max(0,a-.35),3),end=round(min(b+.55,a+11.6),3)))
            return {"matches":[dict(index=i+1,title=h["label"],quote=h["quote"],
                        start=h["start"],end=h["end"]) for i,h in enumerate(self.hits)],
                    "matching_titles":[v.label for v in videos[:8]] if title else [],
                    "partial":index.partial, "indexed":sum(bool(v.lines) for v in videos)}
        if name=="choose_scene":
            index=int(args["index"])-1
            if index<0 or index>=len(self.hits):
                raise ValueError("Choose from the verified search results")
            pick=dict(self.hits[index])
            if args.get("caption"):
                pick["captions"]=[str(args["caption"])[:100]]
            import server
            media=server.Selection(kind=pick["kind"],source=pick["source"])
            tool=reels.library(self.user["uid"],media.kind)
            details=tool.source_details(media.source,fingerprint_source=False)["source"]
            self.data.media=media
            self.data.duration=details["duration"]
            self.data.flattened=False
            self.data.cut=versions.Cut(start=pick["start"],end=pick["end"],
                caption=pick["captions"][0] if pick["captions"] else pick["quote"][:100])
            self.result={"matches":dict(ready=[pick],leads=[],missing=[],indexed=0,partial=False)}
            return {"selected":pick["label"],"actual_dialogue":pick["quote"],
                    "caption":pick["captions"][0] if pick["captions"] else pick["quote"],
                    "start":pick["start"],"end":pick["end"]}
        if name=="edit_current":
            if not self.data.cut:
                raise ValueError("No current GIF")
            change=versions.Change.model_validate(args["change"])
            if change.keep_shot or change.remove_shot:
                if not self.data.media or (change.keep_shot and change.remove_shot):
                    raise ValueError("One shot edit at a time")
                tool=reels.library(self.user["uid"],self.data.media.kind)
                source=tool.source_details(self.data.media.source,fingerprint_source=False)["source"]
                change.start_shift,change.end_shift=vision.locate(source["path"],self.data.cut,
                    change.keep_shot or change.remove_shot,bool(change.remove_shot),edge=change.shot_edge)
            cut=versions.apply(self.data,change)
            self.data.cut=cut
            if "matches" in self.result:
                pick=self.result["matches"]["ready"][0]
                pick.update(start=cut.start,end=cut.end,position=cut.position,lines=[l.model_dump() for l in cut.lines])
                pick["captions"]=[cut.caption] if cut.caption else []
            else:
                self.result={"cut":cut.model_dump()}
            return {"preview":cut.model_dump(),"seconds":round(cut.end-cut.start,3)}
        if name=="draft_action":
            self.result[args["action"]]=True
            return {"draft_action":args["action"]}
        raise ValueError("Unknown tool")


def request(context,tools):
    import socket
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as sock:
        sock.settimeout(180)
        sock.connect(str(ideas.WORKER))
        stream=sock.makefile("rwb")
        def send(value):
            stream.write(json.dumps(value).encode()+b"\n");stream.flush()
        send(context)
        for _ in range(20):
            raw=stream.readline(262144)
            if not raw:raise RuntimeError("Agent connection closed")
            message=json.loads(raw)
            if "reply" in message:
                return dict(**tools.result,reply=message["reply"])
            try:
                value=tools.invoke(message["tool"],message["arguments"])
                send({"output":value})
            except Exception as e:
                detail=e.detail if isinstance(e,HTTPException) else "The operation did not complete."
                send({"error":detail})
        raise RuntimeError("Agent tool limit exceeded")


async def local(context,tools):
    import gallery_agent
    async def call(name,args):
        try:
            return await asyncio.to_thread(tools.invoke,name,args)
        except HTTPException as exc:
            return {"error": exc.detail}
    reply=await asyncio.wait_for(gallery_agent.run(context,call),timeout=180)
    return dict(**tools.result,reply=reply)

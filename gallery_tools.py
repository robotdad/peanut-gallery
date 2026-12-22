"""User-scoped tools for Amplifier Agent. Never interpret the user's message."""
import asyncio
from copy import deepcopy
import json
import uuid
import difflib
import time
from pydantic import ValidationError

import ideas
import reels
import scenes
import versions
import vision
from fastapi import HTTPException


CUT_EDITS = {"edit_current", "trim_preview", "set_dialogue", "trim_edge"}


def reaction_cut(hit):
    start, end, _ = hit
    start = round(max(0, start - .35), 3)
    end = round(min(end + .55, start + 12), 3)
    # Leave a beat for the viewer to register the picture before reading.
    return start, end, max(0, min(100, int((end - start - .4) * 13)))


class GalleryTools:
    def __init__(self,data,user):
        self.data,self.user=data,user
        self.hits=[]
        self.selected_delivery=None
        self.reactions=[]
        self.inspected={}
        self.group_shots={}
        self.youtube_excerpt=None
        self.youtube_board=None
        self.room_hits=None
        self.result={}
        self.calls=[]
        self.pending_edits=[]
        self.edit_recovery=None
        self.last_inspection=None
        self.trace_id=uuid.uuid4().hex

    def trace(self,event,**fields):
        print(json.dumps(dict(event=event,edit_trace=self.trace_id,**fields)),flush=True)

    def invoke(self,name,args):
        started=time.monotonic()
        failure={}
        try:
            value=self._invoke(name,args)
            if name=="inspect_cut":
                self.last_inspection=value
            if name in CUT_EDITS:
                self.edit_recovery=None
            return value
        except Exception as exc:
            if name in CUT_EDITS and (isinstance(exc,ValidationError) or isinstance(exc,HTTPException) and exc.status_code==422):
                self.edit_recovery=tool_error(exc)
            frame=exc.__traceback__
            while frame.tb_next:
                frame=frame.tb_next
            failure=dict(error=type(exc).__name__,site=frame.tb_frame.f_code.co_name,line=frame.tb_lineno)
            if isinstance(exc,HTTPException):
                failure["status"]=exc.status_code
            if isinstance(exc,ValidationError):
                failure["validation"]=[issue["type"] for issue in exc.errors(include_input=False)][:8]
            raise
        finally:
            self.trace("tool_end",tool=name if isinstance(name,str) and name.isidentifier() and len(name)<40 else "unknown",
                       elapsed_ms=round((time.monotonic()-started)*1000),**failure)

    def _invoke(self,name,args):
        self.calls.append(name)
        if len(self.calls)>16:
            raise ValueError("Tool budget exceeded")
        if name=="inspect_youtube":
            key=reels.youtube_id(args["url"])
            if args["mode"]=="storyboard":
                if self.youtube_board is None or self.youtube_board[0]!=key:
                    self.youtube_board=(key,reels.youtube_storyboard(key))
                return reels.storyboard_page(self.youtube_board[1],int(args.get("page",0)))
            offset=int(args.get("start",0))
            if not 0<=offset<=86400:
                raise ValueError("Invalid excerpt start")
            with reels.work:
                reels.expire()
                folder,label=reels.fetch(self.user["uid"],args["url"],offset)
            tool=reels.library(self.user["uid"],"youtube")
            source=reels.resolve(tool,folder,"clip.mp4")
            duration=tool.source_details(source,fingerprint_source=False)["source"]["duration"]
            result=reels.excerpt_sheet(folder/"clip.mp4",offset)
            result["available_range"]=[offset,round(offset+duration,3)]
            self.youtube_excerpt=(source,label,offset,duration)
            return result
        if name=="choose_youtube":
            if not self.youtube_excerpt:
                raise HTTPException(422,"Inspect a video excerpt before selecting a cut.")
            source,label,offset,duration=self.youtube_excerpt
            start,end=float(args["start"])-offset,float(args["end"])-offset
            if not 0<=start<end<=duration+.001 or end-start>12:
                raise HTTPException(422,"Choose up to twelve seconds inside the inspected excerpt.")
            caption=str(args.get("caption",""))[:100]
            pick=dict(kind="youtube",source=source,label=label,title=label,scene="Video excerpt",quote="",
                      start=start,end=min(end,duration),captions=[caption],silent=not caption)
            import server
            self.data.media=server.Selection(kind="youtube",source=source)
            self.data.duration=duration
            self.data.flattened=False
            self.data.cut=versions.Cut(start=start,end=pick["end"],caption=caption)
            self.result={"matches":dict(ready=[pick],leads=[],missing=[],indexed=0,partial=False)}
            return {"selected":label,"video_start":start+offset,"video_end":end+offset}
        if name in ("read_clip_subtitles","apply_clip_subtitle"):
            if not self.data.media or self.data.media.kind!="youtube" or not self.data.cut:
                raise HTTPException(422,"Select a YouTube excerpt first.")
            transcript=reels.clip_transcript(self.user["uid"],self.data.media.source,self.data.cut)
            if name=="read_clip_subtitles":
                return transcript
            import re
            cut=self.data.cut
            start,end=round(float(args["start"]),3),round(float(args["end"]),3)
            text=str(args["text"]).strip()
            def words(s):
                return " ".join(re.findall(r"\w+",s.casefold()))
            quote=words(text)
            if not quote or not any(c["start"]<end and c["end"]>start and
                    (" "+quote+" ") in (" "+words(c["text"])+" ") for c in transcript["cues"]):
                raise HTTPException(422,"Use words from a subtitle cue overlapping the selected time.")
            line=versions.Line(start=start,end=end,text=text,placement=args.get("placement"))
            cut=versions.apply(self.data,versions.Change(lines=[line]))
            self.data.cut=cut
            if "matches" in self.result:
                self.result["matches"]["ready"][0].update(lines=[cut.lines[0].model_dump()],captions=[],silent=False)
            else:
                self.result={"cut":cut.model_dump()}
            return {"applied":line.model_dump(),"seconds":round(cut.end-cut.start,3)}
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
        if name == "search_reactions":
            phrases = args["phrases"]
            if not isinstance(phrases,list) or not 1 <= len(phrases) <= 8:
                raise HTTPException(422, "Use one to eight short search phrases.")
            options = []
            for video, hit, context in scenes.reaction_hits(phrases):
                candidate = (video,hit)
                if candidate not in self.reactions:
                    self.reactions.append(candidate)
                start,end,budget=reaction_cut(hit)
                options.append(dict(hit=self.reactions.index(candidate)+1,title=video.label,
                                    quote=hit[2],nearby=context,seconds=round(end-start,2),
                                    max_caption_characters=budget))
            return {"matches":options}
        if name == "preview_group_reaction":
            hits,caption=args["hits"],args["caption"].strip()
            quiet=args.get("quiet",True)
            if not 1<=len(hits)<=6 or not 0<len(caption)<=100:
                raise HTTPException(422,"Choose up to six candidates and a short speaker caption.")
            if not all(type(i) is int and 1<=i<=len(self.reactions) for i in hits):
                raise HTTPException(422,"Choose a candidate from the search.")
            candidates=list(dict.fromkeys(hits))
            if args.get("other_sources",False):
                if self.room_hits is None:
                    self.room_hits=[]
                    for phrase in ("any questions","show of hands","good morning everyone","any volunteers"):
                        for video,hit,_ in scenes.reaction_hits([phrase]):
                            if (video,hit) not in self.reactions:self.reactions.append((video,hit))
                            self.room_hits.append(self.reactions.index((video,hit))+1)
                unseen=(i for i in self.room_hits if (i,quiet) not in self.group_shots and i not in candidates)
                from itertools import islice
                candidates.extend(islice(unseen,6))
            for index in candidates:
                video,(a,b,line)=self.reactions[index-1]
                key=(index,quiet)
                if key not in self.group_shots:
                    self.group_shots[key]=vision.group_exchange(video.path,a,b,quiet)
                timing=self.group_shots[key]
                if not timing:continue
                start,boundary,end=timing
                if len(caption)>max(12,int(16*(boundary-start))):continue
                import server
                media=server.Selection(kind=video.kind,source=scenes.source_id(self.user["uid"],video))
                details=reels.library(self.user["uid"],media.kind).source_details(media.source,fingerprint_source=False)["source"]
                timed=[dict(start=0,end=round(boundary-start,3),text=caption)]
                cut=versions.Cut(start=start,end=end,lines=timed)
                self.data.media,self.data.cut,self.data.duration=media,cut,details["duration"]
                pick=dict(**media.model_dump(),label=video.label,title=video.label,quote=line,
                          scene="Speaker followed by a group",captions=[],**cut.model_dump())
                self.result={"matches":dict(ready=[pick],leads=[],missing=[],creative=False)}
                return dict(selected=video.label,speaker_caption=caption,group_seconds=round(end-boundary,2),
                    evidence="Multiple faces in the following shot; expression and gaze are approximate.")
            return {"selected":None,"checked":candidates,"next":"Try different scenes. No speaker-to-group cut verified in these candidates."}
        if name == "inspect_cut":
            media,cut=self.data.media,self.data.cut
            if not media or not cut:
                raise HTTPException(422,"Choose a clip first.")
            descriptions=args["descriptions"]
            if not 1<=len(descriptions)<=4 or not all(isinstance(d,str) and 0<len(d)<=100 for d in descriptions):
                raise HTTPException(422,"Describe up to four visible subjects or actions.")
            source=reels.library(self.user["uid"],media.kind).source_details(media.source,fingerprint_source=False)["source"]
            start,end=cut.start-1.5,cut.end+1.5
            if args.get("window")=="before":
                start,end=cut.start-14,cut.start+.5
            elif args.get("window")=="after":
                start,end=cut.end-.5,cut.end+14
            focus = "focus_start" in args or "focus_end" in args
            if focus:
                a,b = args.get("focus_start"),args.get("focus_end")
                if (type(a) not in (int,float) or type(b) not in (int,float) or
                        not max(0,start)<=a<b<=min(source["duration"],end) or b-a>3.001):
                    raise HTTPException(422,"Choose up to three seconds within this window using absolute source times.")
                start,end=a,b
            return dict(current_start=cut.start,current_end=cut.end,
                evidence_limit="Ranked visual descriptions estimate composition. They do not verify character identity, change the selected footage, or confirm browser playback.",
                **vision.audition(source["path"],max(0,start),min(source["duration"],end),descriptions,focus=focus))
        if name=="join_beats":
            import server
            from pathlib import Path
            cut,media=self.data.cut,self.data.media
            if not cut or not media:
                raise HTTPException(422,"Select the footage first.")
            beats=args["beats"]
            if not isinstance(beats,list) or not 2<=len(beats)<=4:
                raise HTTPException(422,"Choose two to four short beats.")
            timeline=[]
            lines=[]
            total=0
            previous=max(0,cut.start-14)
            for beat in beats:
                start,end=float(beat["start"]),float(beat["end"])
                if not previous<=start<end<=min(self.data.duration,cut.end+14):
                    raise HTTPException(422,"Choose ordered, nonoverlapping source times near this cut.")
                frames=round((end-start)*20)
                if frames<1 or total+frames>240:
                    raise HTTPException(422,"Keep the joined loop within twelve seconds.")
                if beat.get("caption"):
                    lines.append(versions.Line(start=total/20,end=(total+frames)/20,text=beat["caption"],
                                               placement=beat.get("placement")))
                timeline.append((start,frames))
                total+=frames
                previous=end
            uid=self.user["uid"]
            source=reels.library(uid,media.kind).source_details(media.source,fingerprint_source=False)["source"]
            with reels.work:
                sid=reels.joined_source(uid,Path(source["path"]),timeline)
            self.data.media=server.Selection(kind="gif",source=sid)
            self.data.duration=total/20
            self.data.cut=versions.Cut(start=0,end=total/20,lines=lines,position=cut.position,placement=cut.placement)
            label=Path(source["path"]).stem[:100]
            pick=dict(kind="gif",source=sid,label=label,title=label,scene="Edited sequence",quote="",
                      captions=[],silent=not lines,**self.data.cut.model_dump(exclude={"caption"}))
            self.result={"matches":dict(ready=[pick],leads=[],missing=[],indexed=0,partial=False)}
            self.trace("joined",ranges=timeline,frames=total)
            return {"seconds":total/20,"caption_ranges":[[l.start,l.end] for l in lines]}
        if name == "inspect_reactions":
            hits=args["hits"]
            descriptions=args["descriptions"]
            if not 1<=len(hits)<=3 or not 1<=len(descriptions)<=4 or not all(isinstance(d,str) and 0<len(d)<=100 for d in descriptions):
                raise HTTPException(422,"Inspect up to three hits against one to four visual descriptions.")
            pictures=[]
            for i in dict.fromkeys(hits):
                if type(i) is not int or not 1<=i<=len(self.reactions):
                    raise HTTPException(422,"Inspect a hit from this search.")
                video,hit=self.reactions[i-1]
                start,end,_=reaction_cut(hit)
                picture=vision.audition(video.path,max(0,start-1),end+1,descriptions)
                if picture.get("shots"):
                    self.inspected[i]=(picture["shots"][0]["start"],picture["shots"][-1]["end"])
                pictures.append(dict(hit=i,proposed_start=start,proposed_end=end,**picture))
            return {"visual_comparisons":pictures}
        if name == "offer_scenes":
            choices=args["choices"]
            if not isinstance(choices,list) or not 1 <= len(choices) <= 3:
                raise HTTPException(422, "Offer up to three scenes.")
            ready, used = [], set()
            for choice in choices:
                index=choice["hit"]
                if type(index) is not int or not 1 <= index <= len(self.reactions):
                    raise HTTPException(422, "Choose from this turn's reaction searches.")
                video,hit=self.reactions[index-1]
                start,end,budget=reaction_cut(hit)
                if "start" in choice or "end" in choice:
                    bounds=self.inspected.get(index)
                    start,end=choice.get("start",start),choice.get("end",end)
                    if not bounds or not bounds[0]<=start<end<=bounds[1] or not .3<=end-start<=12:
                        raise HTTPException(422,"Choose a cut inside the inspected footage.")
                start,end=vision.loop_bounds(video.path,start,end)
                budget=max(0,min(100,int((end-start-.4)*13)))
                line=hit[2]
                caption,reason=choice["caption"].strip(),choice["reason"].strip()
                silent=choice.get("silent",False)
                if silent and caption:
                    raise HTTPException(422, "Choose a silent reaction or a caption.")
                text="" if silent else caption or line
                if len(text)>100 or (text!=line and len(text)>budget):
                    raise HTTPException(422, f"Hit {index} allows {budget} characters. Shorten the caption or find a different moment.")
                if video.path in used or not 0 < len(reason) <= 220:
                    raise HTTPException(422, "Use different sources, a short caption and a brief reason.")
                used.add(video.path)
                ready.append(dict(kind=video.kind, source=scenes.source_id(self.user["uid"],video),
                    label=video.label,title=video.label,quote=line,scene=reason,captions=[text],
                    start=start,end=end))
            self.result={"matches":dict(ready=ready,leads=[],missing=[],creative=True)}
            return {"numbered_options":[dict(number=i+1,title=p["label"],actual_line=p["quote"],
                    suggested_caption=p["captions"][0]) for i,p in enumerate(ready)]}
        if name == "mix_scene":
            scene,caption=args["scene"],args["caption"]
            count=len(self.data.options)
            if type(scene) is not int or type(caption) is not int or not (1<=scene<=count and 0<=caption<=count):
                raise HTTPException(422, "Choose a scene and caption from the displayed options.")
            self.result={"mix":{"scene":scene,"caption":caption}}
            return {"scene":scene,"caption":caption,"title":self.data.options[scene-1].label,
                    "text":self.data.options[caption-1].caption if caption else self.data.options[scene-1].quote}
        if name=="find_scenes":
            quote=str(args.get("quote","")).strip()[:200]
            title=str(args.get("title","")).strip()[:120]
            if not quote:
                raise ValueError("Provide remembered dialogue")
            # The durable index is already warm on the NAS. A hit must not wait
            # for a full directory scan or for OCR of unrelated episodes.
            nearby = {}
            found = []
            for video, hit, context in scenes.reaction_hits([quote], limit=8 if title else 5,
                                                           within_title=title, occurrences=bool(title)):
                found.append((video, hit))
                nearby[(video.path, hit[0])] = context
            index = None
            if found:
                videos = [v for v, _ in found]
            elif title:
                index = scenes.search_catalog()
                videos = scenes.candidates(index, ideas.Pitch(title=title,scene="Search",captions=[""]))
            else:
                videos = []
            if not found and videos:
                found = scenes.dialogue(videos,[quote],set(),5)
            if not found and 0 < len(videos) <= 3:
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
            pending_images = []
            if title and not found and len(videos) <= 3:
                for video in videos:
                    tool = reels.library(self.user["uid"], video.kind)
                    sid = scenes.source_id(self.user["uid"], video)
                    tracks = tool.source_details(sid, fingerprint_source=False)["caption_tracks"]
                    if any(t["kind"]=="image" and t.get("language") in ("en","eng") for t in tracks):
                        root = reels.media_root(video.kind)
                        if not scenes.caption_source(video.path,
                                {p.name.casefold():p for p in video.path.parent.glob("*.srt")},
                                False,root,video.kind):
                            pending_images.append(video.label)
                    tracks = [t for t in tracks if t["kind"] == "text" and t["id"] != "sidecar"]
                    tracks.sort(key=lambda t: t.get("language") not in ("eng", "en"))
                    for track in tracks[:3]:
                        hits = tool.captions(sid, quote, track["id"], limit=1)["hits"]
                        if hits:
                            hit = hits[0]
                            found.append((video, (hit["start"], hit["end"], hit["text"])))
                            break
            self.hits=[]
            contexts=[]
            for video,(a,b,line) in found:
                contexts.append(nearby.get((video.path,a), []))
                sid=scenes.source_id(self.user["uid"],video)
                self.hits.append(dict(kind=video.kind,source=sid,label=video.label,
                    title=video.label,scene="Verified dialogue",quote=line,
                    captions=[],start=round(max(0,a-.35),3),end=round(min(b+.55,a+11.6),3)))
            return {"matches":[dict(index=i+1,title=h["label"],quote=h["quote"],
                        start=h["start"],end=h["end"],nearby=contexts[i]) for i,h in enumerate(self.hits)],
                    "selection_guidance":"For an echo or correction compare the occurrences and neighboring dialogue against the current take. Choose the distinct delivery before describing a replacement.",
                    "matching_titles":[v.label for v in videos[:8]] if title else [],
                    "english_image_tracks_without_indexed_text":pending_images,
                    "partial":index.partial if index else True, "matching_sources":len(videos)}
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
            subtitle_end=pick["end"]
            pick["start"],pick["end"]=vision.loop_bounds(details["path"],pick["start"],subtitle_end)
            if not pick["captions"]:
                pick["lines"]=vision.paced_words(details["path"],pick["start"],pick["end"],pick["quote"])
            self.selected_delivery=(pick["start"],pick["end"])
            timed=pick.get("lines",[])
            self.data.media=media
            self.data.duration=details["duration"]
            self.data.flattened=False
            self.data.cut=versions.Cut(start=pick["start"],end=pick["end"],
                lines=timed,caption="" if timed else (pick["captions"][0] if pick["captions"] else pick["quote"][:100]))
            self.result={"matches":dict(ready=[pick],leads=[],missing=[],indexed=0,partial=False)}
            return {"selected":pick["label"],"actual_dialogue":pick["quote"],
                    "caption":pick["captions"][0] if pick["captions"] else pick["quote"],
                    "start":pick["start"],"end":pick["end"],"original_window_end":subtitle_end,"timed_lines":timed}
        if name=="inspect_preview_frames":
            media,cut=self.data.media,self.data.cut
            if not cut or not media or media.kind!="youtube":
                raise HTTPException(422,"Frame sheets are available for an attached YouTube clip.")
            tool=reels.library(self.user["uid"],media.kind)
            source=tool.source_details(media.source,fingerprint_source=False)["source"]
            duration=cut.end-cut.start
            rate=max(1,min(10,int(40/duration)))
            return dict(preview_seconds=round(duration,3),
                        **reels.excerpt_sheet(source["path"],0,seek=cut.start,duration=duration,fps=rate))
        if name in CUT_EDITS:
            if not self.data.cut:
                raise ValueError("No current GIF")
            if name=="trim_edge":
                current=self.data.cut
                duration=round(current.end-current.start,3)
                seconds=args.get("seconds")
                edge=args.get("edge")
                if (set(args)!={"edge","seconds"} or edge not in ("start","end")
                        or type(seconds) not in (int,float) or not 0<round(seconds,3)<duration):
                    raise HTTPException(422,f"Choose start or end and remove fewer than {duration} seconds, at least 0.001.")
                change=versions.Change(**{edge+"_shift":seconds if edge=="start" else -seconds})
            elif name=="set_dialogue":
                # Only replace words. No shot lookup, shifts or position defaults.
                if set(args)!={"lines"} or not args["lines"]:
                    raise HTTPException(422,"Supply just the timed lines for the current clip.")
                change=versions.Change(lines=args["lines"])
            elif name=="trim_preview":
                start,end=float(args["start"]),float(args["end"])
                duration=round(self.data.cut.end-self.data.cut.start,3)
                if not 0<=start<end<=duration:
                    raise HTTPException(422,f"Keep a range between 0 and {duration} seconds in the current preview.")
                change=versions.Change(start_shift=start,end_shift=end-duration)
            else:
                fields=dict(args["change"])
                if fields.get("caption") and fields.get("lines")==[]:
                    fields.pop("lines")
                if fields.get("lines") and fields.get("caption")=="":
                    fields.pop("caption")
                change=versions.Change.model_validate(fields)
            if change.search_adjacent and not change.keep_shot:
                if not change.remove_shot and (change.lines or change.start_shift or change.end_shift):
                    change.search_adjacent=None
                else:
                    raise HTTPException(422, "Use search_adjacent only with keep_shot. For dialogue alone retry with only lines.")
            if change.keep_shot or change.remove_shot:
                if not self.data.media:
                    raise HTTPException(422,"Select a clip before editing its shots.")
                if change.keep_shot and change.remove_shot:
                    raise HTTPException(422,"Both keep_shot and remove_shot were supplied. Use only keep_shot for the subject to retain, or omit both and use the inspected source times: start_shift = desired start minus current_start, end_shift = desired end minus current_end. Retry the edit now.")
                tool=reels.library(self.user["uid"],self.data.media.kind)
                source=tool.source_details(self.data.media.source,fingerprint_source=False)["source"]
                current=self.data.cut
                window=current.model_copy()
                if change.search_adjacent=="after":
                    window.start=max(current.start,current.end-.25)
                    window.end=min(source["duration"],current.end+5)
                elif change.search_adjacent=="before":
                    window.start=max(0,current.start-5)
                    window.end=min(current.end,current.start+.25)
                a,b=vision.locate(source["path"],window,change.keep_shot or change.remove_shot,
                                bool(change.remove_shot),edge=change.shot_edge,adjacent=change.search_adjacent)
                change.start_shift=window.start+a-current.start
                change.end_shift=window.end+b-current.end
            elif (change.caption and self.data.media and not change.start_shift and not change.end_shift
                  and not self.data.cut.surface_plan):
                media=self.data.media
                tool=reels.library(self.user["uid"],media.kind)
                source=tool.source_details(media.source,fingerprint_source=False)["source"]
                current=self.data.cut
                start,end=vision.loop_bounds(source["path"],current.start,current.end)
                change.start_shift=start-current.start
                change.end_shift=end-current.end
            cut=versions.apply(self.data,change)
            if self.selected_delivery and not change.search_adjacent:
                first,last=self.selected_delivery
                if cut.start>=last or cut.end<=first:
                    raise HTTPException(422,"That window completely misses the selected delivery. Keep its dialogue or choose a different occurrence.")
            # A correction within this turn must undo the proposed edit, not
            # pop a previously displayed take from the browser's history.
            self.pending_edits.append((cut,self.data.cut,deepcopy(self.result)))
            self.data.cut=cut
            if "matches" in self.result:
                pick=self.result["matches"]["ready"][0]
                pick.update(start=cut.start,end=cut.end,position=cut.position,
                            placement=cut.placement.model_dump() if cut.placement else None,lines=[l.model_dump() for l in cut.lines])
                pick["captions"]=[cut.caption] if cut.caption else []
                pick["silent"]=not (cut.caption or cut.lines or cut.subtitles)
            else:
                self.result={"cut":cut.model_dump()}
            return {"preview":cut.model_dump(),"seconds":round(cut.end-cut.start,3)}
        if name=="draft_action":
            if args["action"]=="undo" and self.pending_edits and self.pending_edits[-1][0] is self.data.cut:
                _,self.data.cut,self.result=self.pending_edits.pop()
                self.edit_recovery=None
                return {"draft_action":"undo","preview":self.data.cut.model_dump()}
            self.result[args["action"]]=True
            return {"draft_action":args["action"]}
        raise ValueError("Unknown tool")


def tool_error(exc):
    if isinstance(exc,ValidationError):
        issues=[".".join(map(str,issue["loc"])) + ": " + issue["msg"]
                for issue in exc.errors(include_input=False)[:6]]
        return "Correct these fields and retry the edit: " + "; ".join(issues)
    if isinstance(exc,HTTPException):
        return exc.detail
    return "The operation did not complete."


def rejection(exc):
    # Amplifier can omit failed tool results from the next model turn.
    # Deliver correctable validation feedback as explicit, unchanged state.
    if isinstance(exc, ValidationError) or isinstance(exc, HTTPException) and exc.status_code == 422:
        return {"output":{"applied":False,"retry":tool_error(exc)}}
    return {"error":tool_error(exc)}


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
                send(rejection(e))
        raise RuntimeError("Agent tool limit exceeded")


async def local(context,tools):
    import gallery_agent
    async def call(name,args):
        try:
            return await asyncio.to_thread(tools.invoke,name,args)
        except (HTTPException,ValidationError) as exc:
            return rejection(exc)
    reply=await asyncio.wait_for(gallery_agent.run(context,call),timeout=180)
    return dict(**tools.result,reply=reply)

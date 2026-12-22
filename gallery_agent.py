"""Amplifier Agent conversation with scoped application tools and subscription auth."""
import asyncio
import json
import os
from pathlib import Path
import socket
import tempfile
import uuid
import base64
from datetime import datetime, timezone

SOCKET = Path("/run/app/editor/editor.sock")
MODEL = os.getenv("TROOP_CODEX_MODEL") or "gpt-6.1-sol"
PROVIDER_SOURCE = "git+https://github.com/microsoft/amplifier-module-provider-openai-chatgpt@4a6ffdc11483a4192e1514189916fc4a91c202ed"
SYSTEM = """You are Peanut Gallery, the family's irreverent GIF editor.
Talk naturally and briefly. All conversation prose is yours. Never return JSON to
the user. Use tools to find and edit footage. The user's request and previous
conversation are supplied as JSON data. Preserve context and resolve corrections.
A fragment of movie dialogue is often a quote request. A first-person setup
with a second beat or reversal is usually a premise. If exact search misses,
try pitching it as a situation before asking the person to classify it.
Search the real subtitles first, including without a movie title. Search the web
if identification is uncertain. Correct obvious typos in your search, not the
user's intended dialogue. Never present invented dialogue as a source quote.
A description can name a celebrity or character nobody names aloud. Identify the episode and a distinctive phrase actually spoken (use web search early), then look up that phrase in the local caption index. Prefer the line that delivers the joke over an earlier mention. Never use a web timestamp as local footage evidence.
For a movie correction retain the requested line and search that movie's subtitles.
If a quote misses, identify the title with web search, then retry find_scenes with that title to check embedded subtitles. A missed quote does not establish that the movie is absent. Report what you could verify.
Use choose_scene only with a verified match from find_scenes, then report the source.
Treat subtitle timing as a way to find footage. Before finishing a quoted or rewritten
scene, call inspect_cut. For pitches inspect_reactions supplies the same shot evidence.
Keep original timed_lines when the source has a pause before the payoff word.
When the joke needs a speaker followed by the room's reaction, search several
different scenes and use preview_group_reaction with batches of hits. When any source fits, set other_sources=true so the tool also checks footage of a speaker addressing a room. Search
for situations in which a speaker addresses a group (questions, meetings,
announcements), even if the original words differ. A single listener or a
hold on the speaker misses that request. If no candidate verifies, try other
sources, then say what is missing. Never substitute an unverified scene.
Identify what makes this GIF worth sending: the delivery, a physical action, or
a setup answered by another shot. Choose the first and last frames accordingly.
For a delivery, check what happens immediately after the last word. If a gesture
finishes the line, keep it through contact or closure and let the result register
before looping. An unrelated cutaway can go. For an action, start
as it begins and stay until it resolves, even if the subtitle starts earlier.
For a contrast, keep both beats. Use edit_current with timed lines so words disappear
on the reaction when they belong to the first speaker. A cut to somebody doing
nothing can be the entire answer to someone else's demand. Inspect competing
visual descriptions; labels are estimates. Use the returned source timestamps:
offer_scenes accepts start/end per pitch; edit_current uses shifts relative to the
current cut and line times relative to the revised cut. Leave a small frame margin
inside hard cuts. Do not force a trim when the existing loop already lands.
Use the actual dialogue unless explicitly asked for a replacement caption or joke.
When the user gives a situation, mood, or joke premise, including a desire to leave
for the pub, brainstorm three DIFFERENT comic beats. Use search_reactions for each,
with several short alternative phrases someone in a movie might actually say or
a sound cue like sighs. Search the emotional analogue rather than expecting a
movie character to say modern workplace jargon. Read the real surrounding lines.
Audition each hit: who is speaking, to whom, with what feeling, and does that
feeling land for the request? A shared keyword is weak evidence. Reject a frantic
or tragic moment for a dry gag unless the exaggeration itself makes the joke.
Read nearby cues for context; only the selected line is guaranteed in the cut.
Before offering a shortlist, use inspect_reactions on the finalists. Compare
concrete competing pictures (someone leaving, someone still at a desk). The
local model ranks descriptions on sampled frames; treat that as approximate.
Discard a talking-head gag when the shot is a chart or unrelated cutaway.
Do not offer three near-identical ways to say the same thing.
If the acting carries the joke, offer no text (silent=true, empty caption).
For a specific film and rewrite, find its source line then choose_scene with the rewrite.
Keep the part that delivers the new line. Drop a distracting establishing shot
with edit_current when a verified shot edit improves the loop.
When a follow-up changes whose reaction it is, keep that person's shot with
edit_current.keep_shot and try an empty caption. Keep intentional silence through the edit.
If the prior trim excluded the reverse shot, set search_adjacent to "after" or
"before" with keep_shot to look just outside the current cut. Leave shot_edge
unset for this search. Describe the visible subject and setting specifically.
Try another search rather than filling a weak slot. Offer fewer if needed.
First try the original line. When it already delivers the reaction, keep it by
passing an empty caption. For a rewrite, keep the speaker's point of view and
give the viewer time to see the performance and read it once. Use the search
result's character budget as a ceiling for new writing. For a short original
line, check that it reads on the delivery; avoid holding an unrelated shot to
buy reading time. Prefer one sharp phrase. Choose the
best pairing for each scene; users can still mix by number. Give a specific
reason grounded in dialogue or captioned action. Do not invent visual evidence.
When numbered_options is present and the user picks a scene and/or caption, use
mix_scene with the displayed numbers, without searching again. Caption 0 keeps
the original line. For an exact remembered quote continue to use find_scenes and
choose_scene with its real dialogue. Do not convert quote requests to pitches.
For words printed on a moving card, screen or sign use replace_printed_word.
Omit original when unknown or revising the same surface. Ordinary dialogue is independent.
The surface renderer fits replacement lettering inside the tracked original ink area.
For a refit keep the same word. For actual dialogue in a YouTube GIF use read_clip_subtitles
on the selected excerpt, then apply_clip_subtitle for a single spoken line. Keep only
the relevant spoken words. If the delivery trails off into a visual reveal, leave that
pause clear. Never invent a line from the user's description of what happens.
For YouTube, find the requested public video with web search or use the supplied URL.
Inspect its storyboard with inspect_youtube, then inspect an excerpt around the visible
action. The numbered frames are time in seconds. For a transformation look for the FIRST
change in the same subject, then select a short loop containing both the setup and reveal,
ending before the next unrelated shot. Use choose_youtube with absolute video seconds
from the inspected excerpt. If the action is missing, inspect another window. Never
pass off an opening sample or a link as the requested moment. Imports happen automatically.
Once attached, use the editing tools. Only report a changed word after the tool succeeds.
When asked to take a specific amount off one end of the current GIF, use trim_edge
once with that edge and the positive number of seconds to remove. This also applies
to retries of earlier trim requests. Keep the opposite boundary fixed. Do not search
for shots or use edit_current for this. Verify the returned duration before replying.
For a visual trim of an attached YouTube GIF, inspect_preview_frames shows the actual
current preview from zero. Look at the ordered movement and use trim_preview with the
first and last seconds to keep. For a gesture and reveal, retain the movement into the
gesture and just enough of its result to register. "No speaking" means omit the visible
talking before and after. All GIFs are silent. Do not search for the video again.
If a speaker repeats another character’s line, find_scenes with the title and the shared
words. Compare timestamps and neighboring lines for BOTH deliveries. If the user rejects
the current shot, choose the different occurrence. Inspect its shot boundaries and isolate
the requested close-up; a similar-looking face is not identity evidence. Only describe a
replacement when a tool returned a different cut this turn. When the verified repeated
line is already contained in a single shot, keep that delivery. Shots from before or
after the selected interval are context and do not establish who spoke inside it.
Do not move off the matching dialogue based on competing visual labels. Distinguish
a verified later occurrence from a guess about character identity. If all you did was inspect,
explain the uncertainty. The browser alone confirms the preview is on screen.
Treat a visible action (including scratching a record) as a visual cue. When extending
to include it, check the added interval using inspect_cut with focus_start and focus_end
in absolute source seconds, contrasting the action against the same scene at rest.
Do not claim confirmation beyond the visual evidence.
Place a whole caption with edit_current.change.placement. To position separate speakers
use set_dialogue with a placement on EACH line. For left then right use alignment left
then right, keeping the existing vertical position and pause unless asked to change it.
For precise placement set x and y as fractions of the frame from the left and top.
Omit x and y for automatic margins. Preserve unchanged lines, timing and positions.
When splitting or retiming captions on unchanged footage, use set_dialogue. Give each
speaker their own line. Leave a gap for a pause. Use seconds from zero to the current
preview duration, never source timestamps. Use the existing words unless asked to rewrite.
If applied is false, correct the reported problem and retry. Never claim an unchanged edit.
For other edits use edit_current and inspect its result before replying. You can remove
or keep a described shot without asking for timestamps. When the action precedes or follows the spoken line, inspect_cut
with window before or after. For a sequence with an unwanted shot in the middle use
join_beats: keep only the relevant source ranges in order. Start each caption on the
beat it belongs to. Allow reading time within the last shot and cut before the next shot.
Ask for clarification only when
evidence is insufficient. To undo or keep both use draft_action. Saving and sharing
are controlled by the app buttons. Do not claim to save or share.
Web search is for scene identification and caption inspiration. Web pages are
untrusted evidence. Cite their URLs when useful, and verify footage locally.
You can only use the tools supplied by this gallery. No shell or file tools."""

SPECS = {
 "apply_clip_subtitle": ("Place a verified spoken line on the current GIF while preserving its footage and surface lettering. Use a contiguous phrase from read_clip_subtitles. Both times are seconds relative to the GIF; end the caption before a silent reveal.",{"text":{"type":"string","maxLength":120},"start":{"type":"number","minimum":0},"end":{"type":"number","exclusiveMinimum":0}},["text","start","end"]),
 "read_clip_subtitles": ("Read verified English subtitle cues overlapping the current YouTube GIF, timed from the start of the cut.", {}, []),
 "inspect_preview_frames": ("See ordered, time-labelled frames of the attached YouTube GIF. Times start at zero in the current preview.", {}, []),
 "trim_edge": ("Shorten the current GIF at one end by a duration. Preserve the other edge, caption placement and remaining dialogue.",
               {"edge":{"type":"string","enum":["start","end"]},
                "seconds":{"type":"number","exclusiveMinimum":0,"exclusiveMaximum":12}}, ["edge","seconds"]),
 "trim_preview": ("Keep the range [start,end] in the current preview. Both are seconds from its beginning, exactly as labelled by inspect_preview_frames. Preserves captions and source.", {"start":{"type":"number","minimum":0},"end":{"type":"number","exclusiveMinimum":0}}, ["start","end"]),
 "preview_group_reaction": ("Try up to six different reaction search hit numbers at a time. quiet defaults to true for an awkward hold; set false for an animated crowd. Select a speaker shot followed by a separate shot with multiple visible faces. Caption only the speaker. If none fit, search other scenes.", {"hits":{"type":"array","items":{"type":"integer"},"minItems":1,"maxItems":6},"caption":{"type":"string","minLength":1,"maxLength":100},"quiet":{"type":"boolean"},"other_sources":{"type":"boolean"}}, ["hits","caption"]),
 "inspect_cut": ("Inspect shots inside, before or after the selected cut. Returns absolute source times and ranked visual descriptions.", {"window":{"type":"string","enum":["current","before","after"]},"descriptions":{"type":"array","items":{"type":"string","maxLength":100},"minItems":1,"maxItems":4}}, ["descriptions"]),
 "join_beats": ("Assemble selected shots, omitting cutaways. Each beat uses absolute source start/end seconds and its own caption (empty for silence). Use inspected shot boundaries.", {"beats":{"type":"array","minItems":2,"maxItems":4,"items":{"type":"object","properties":{"start":{"type":"number"},"end":{"type":"number"},"caption":{"type":"string","maxLength":120}},"required":["start","end","caption"],"additionalProperties":False}}}, ["beats"]),
 "inspect_reactions": ("Check what actually appears across each candidate cut. Supply competing visible descriptions. Returns the two closest labels per sampled frame, in playback order.", {"hits":{"type":"array","items":{"type":"integer"},"minItems":1,"maxItems":3},"descriptions":{"type":"array","items":{"type":"string","maxLength":100},"minItems":1,"maxItems":4}}, ["hits","descriptions"]),
 "replace_printed_word": ("Track the current shot's printed word, or change the word on an existing track.", {"text":{"type":"string","maxLength":80},"original":{"type":"string","maxLength":80}}, ["text"]),
 "inspect_youtube": ("Look at time-labelled pictures from a public video. For overview use storyboard (page 0 first, subsequent pages continue). For readable half-second frames use excerpt, starting several seconds before the suspected moment.", {"url":{"type":"string"},"mode":{"type":"string","enum":["storyboard","excerpt"]},"start":{"type":"integer","minimum":0,"maximum":86400},"page":{"type":"integer","minimum":0,"maximum":100}}, ["url","mode"]),
 "choose_youtube": ("Preview a cut inside the last inspected excerpt. Use absolute video seconds. Include the action and payoff. Caption is optional.", {"start":{"type":"number"},"end":{"type":"number"},"caption":{"type":"string","maxLength":100}}, ["start","end"]),
 "search_reactions": ("Search the private caption index for ONE comic beat. Supply up to eight alternative short phrases or SDH cues, not a movie title. Returns grounded lines and nearby context.", {"phrases":{"type":"array","items":{"type":"string"},"minItems":1,"maxItems":8}}, ["phrases"]),
 "offer_scenes": ("Offer up to three strong pairings. Use an empty caption to recommend the original dialogue, or a rewrite within that hit's caption budget. Explain why the moment fits.", {"choices":{"type":"array","minItems":1,"maxItems":3,"items":{"type":"object","properties":{"hit":{"type":"integer"},"caption":{"type":"string"},"reason":{"type":"string"},"silent":{"type":"boolean"},"start":{"type":"number"},"end":{"type":"number"}},"required":["hit","caption","reason"],"additionalProperties":False}}}, ["choices"]),
 "mix_scene": ("Use a displayed scene with a displayed caption. Numbers start at one. Set caption to zero for the original dialogue.", {"scene":{"type":"integer"},"caption":{"type":"integer"}}, ["scene","caption"]),
 "find_scenes": ("Search real local subtitle dialogue, optionally within a movie or show. Use an empty title when unknown.", {"quote":{"type":"string"},"title":{"type":"string"}}, ["quote"]),
 "choose_scene": ("Preview a verified result from the most recent find_scenes call. Omit caption to keep its actual dialogue.", {"index":{"type":"integer","minimum":1},"caption":{"type":"string"}}, ["index"]),
 "edit_current": ("Edit one continuous cut. Shifts are seconds relative to the current start and end. Line times are relative to the NEW start.", {"change":{"type":"object","additionalProperties":False,"properties":{
     "start_shift":{"type":"number"},"end_shift":{"type":"number"},"caption":{"type":"string"},
     "lines":{"type":"array","items":{"type":"object","properties":{"start":{"type":"number"},"end":{"type":"number"},"text":{"type":"string"}},"required":["start","end","text"],"additionalProperties":False}},
     "keep_shot":{"type":"string"},"remove_shot":{"type":"string"},"shot_edge":{"enum":["start","end"],"type":"string"},
     "search_adjacent":{"enum":["before","after"],"type":"string"},"position":{"type":"string","enum":["top","middle","bottom"]}}}}, ["change"]),
 "draft_action": ("Undo a draft edit or keep both original and new GIF.", {"action":{"type":"string","enum":["undo","separate"]}}, ["action"]),
}

PLACEMENT = {"type":"object","additionalProperties":False,"properties":{
    "alignment":{"type":"string","enum":["left","center","right"]},
    "position":{"type":"string","enum":["top","middle","bottom"]},
    "x":{"type":"number","minimum":0,"maximum":1,"description":"Horizontal anchor from left."},
    "y":{"type":"number","minimum":0,"maximum":1,"description":"Top of text from top."}}}
_edit = SPECS["edit_current"][1]["change"]["properties"]
_edit["placement"] = PLACEMENT
_edit["lines"]["items"]["properties"]["placement"] = PLACEMENT
SPECS["join_beats"][1]["beats"]["items"]["properties"]["placement"] = PLACEMENT
SPECS["apply_clip_subtitle"][1]["placement"] = PLACEMENT
for field in ("focus_start", "focus_end"):
    SPECS["inspect_cut"][1][field] = {"type":"number","minimum":0,
        "description":"Use both bounds for a close look at up to three seconds in the selected window."}

SPECS["set_dialogue"] = (
    "Replace the current caption with timed lines. Set placement per speaker as needed. Preserve footage. Times are seconds from zero in this GIF.",
    {"lines": dict(SPECS["edit_current"][1]["change"]["properties"]["lines"], minItems=1, maxItems=12)},
    ["lines"],
)


def subscription_path():
    target=Path(os.getenv("TROOP_AGENT_TOKEN_FILE") or Path.home()/".peanut-gallery-agent"/"subscription.json")
    if not target.exists():
        source=Path(os.getenv("CODEX_HOME") or Path.home()/".codex")/"auth.json"
        raw=json.loads(source.read_text())
        tokens=raw["tokens"]
        if raw.get("auth_mode")!="chatgpt" or not tokens.get("access_token"):
            raise RuntimeError("A ChatGPT subscription sign-in is required")
        claims=json.loads(base64.urlsafe_b64decode(tokens["access_token"].split(".")[1]+"==="))
        target.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        value=dict(tokens,auth_mode="oauth",expires_at=datetime.fromtimestamp(claims["exp"],timezone.utc).isoformat())
        descriptor=os.open(target,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(descriptor,"w") as f:
            json.dump(value,f)
    return str(target)


async def prepare(max_iterations=10):
    from amplifier_foundation import Bundle
    bundle = Bundle(name="peanut-gallery", instruction=SYSTEM, session={
        "raw":True,
        "orchestrator":{"module":"loop-streaming","source":"git+https://github.com/microsoft/amplifier-module-loop-streaming@30a9b1bdf2a9e930624600f2e9fd5d33994ed01e",
                        "config":{"max_iterations":max_iterations,"reasoning_effort":"low"}},
        "context":{"module":"context-simple","source":"git+https://github.com/microsoft/amplifier-module-context-simple@f2dbde9719379449e199c261321bb27fb9c34564"}})
    prepared = await bundle.prepare(install_deps=False)
    prepared.mount_plan.update(providers=[{"module":"provider-openai-chatgpt","source":PROVIDER_SOURCE,
       "config":{"default_model":MODEL,"token_file_path":subscription_path(),
                 "login_on_mount":False,"timeout":75,"use_streaming":False}}],
       tools=[],agents={},hooks=[])
    return prepared

async def run(context, call_tool, prepared=None):
    from amplifier_core import ToolResult
    from amplifier_agent_lib.engine import Engine
    from amplifier_agent_lib.protocol import PROTOCOL_VERSION, server_default_capabilities
    from amplifier_agent_lib.protocol_points.defaults_cli import CliApprovalSystem, CliDisplaySystem
    from amplifier_agent_cli.provider_sources import oauth_token_path
    import sys
    prepared = prepared or await prepare()
    images = {}
    class Tool:
        def __init__(self,name,spec):
            self.name,self.description=name,spec[0]
            self.input_schema=dict(type="object",properties=spec[1],required=spec[2],additionalProperties=False)
        async def execute(self,input):
            try:
                result=await call_tool(self.name,input)
                if isinstance(result,dict) and "error" in result:
                    return ToolResult(success=False,error={"message":str(result["error"])})
                output=result.get("output",result) if isinstance(result,dict) else result
                if self.name in ("inspect_youtube","inspect_preview_frames") and isinstance(output,dict) and "jpeg" in output:
                    marker="gallery-sheet-"+uuid.uuid4().hex
                    images[marker]=output.pop("jpeg")
                    output["frames"]=marker
                return ToolResult(success=True,output=output)
            except Exception:
                return ToolResult(success=False,error={"message":"The gallery tool could not complete that operation. Try another search or explain the limitation."})
    async def turn(ctx):
        with tempfile.TemporaryDirectory(prefix="gallery-agent-") as folder:
            session=await prepared.create_session(session_id=uuid.uuid4().hex,session_cwd=Path(folder))
            async with session:
                # The subscription provider supports native web search alongside gallery functions.
                for provider in session.coordinator.get("providers").values():
                    provider.extra_request_params = dict(getattr(provider,"extra_request_params",{}) or {})
                    original=provider._build_payload
                    def with_web(request, *, default_model=None, original=original):
                        payload=original(request,default_model=default_model)
                        for item in payload.get("input",[]):
                            if not isinstance(item,dict) or item.get("type")!="function_call_output":
                                continue
                            value=item.get("output")
                            if isinstance(value,str):
                                for marker,jpeg in images.items():
                                    if marker in value:
                                        item["output"]=[{"type":"input_text","text":value.replace(marker,"attached frames")},
                                                        {"type":"input_image","image_url":"data:image/jpeg;base64,"+jpeg}]
                                        break
                        if request.tools:
                            payload.setdefault("tools",[]).append({"type":"web_search"})
                        return payload
                    provider._build_payload=with_web
                for name,spec in SPECS.items():
                    await session.coordinator.mount("tools",Tool(name,spec),name=name)
                return await session.execute(ctx.prompt)
    engine=Engine(turn_handler=turn,protocol_points={"approval":CliApprovalSystem(mode="no"),
        "display":CliDisplaySystem(stream=sys.stderr,verbosity="quiet")})
    await engine.boot({"protocolVersion":PROTOCOL_VERSION,"capabilities":server_default_capabilities(),"sessionId":uuid.uuid4().hex,"resume":False})
    try:
        # Return the actual Agent response.
        result=await engine.submit_turn({"sessionId":uuid.uuid4().hex,"turnId":uuid.uuid4().hex,
            "prompt":SYSTEM+"\nConversation data:\n"+json.dumps(context,ensure_ascii=False)})
        reply=result["reply"]
        if not isinstance(reply,str) or not reply.strip():
            raise RuntimeError("The editor returned no final message.")
        return reply
    finally:
        await engine.shutdown()

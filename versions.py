"""Propose changes to a single clip. Only the renderer has access to the media."""
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

import ideas

Position = Literal["top", "middle", "bottom"]


class Fields(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, str_strip_whitespace=True)


class Placement(Fields):
    # Fractions of the displayed frame, matching Outtake's text anchors.
    alignment: Literal["left", "center", "right"] | None = None
    x: float | None = Field(None, ge=0, le=1)
    y: float | None = Field(None, ge=0, le=1)
    position: Position | None = None


class Positioned(Fields):
    placement: Placement | None = Field(None, exclude_if=lambda value: value is None)


class Line(Positioned):
    start: float = Field(ge=0, lt=12)
    end: float = Field(gt=0, le=12)
    text: str = Field(min_length=1, max_length=120)


class NumberedOption(Fields):
    label: str = Field(max_length=300)
    quote: str = Field(max_length=180)
    caption: str = Field(max_length=100)


class Cut(Positioned):
    surface_plan: str | None = Field(None, pattern=r"^plan_[a-f0-9]{32}$")
    start: float = Field(ge=0)
    end: float = Field(gt=0)
    caption: str = Field(default="", max_length=100)
    position: Position = "bottom"
    subtitles: bool = False
    lines: list[Line] = Field(default_factory=list, max_length=12)


class Change(Positioned):
    start_shift: float = Field(default=0, ge=-12, le=12)
    end_shift: float = Field(default=0, ge=-12, le=12)
    position: Position | None = None
    caption: str | None = Field(default=None, max_length=100)
    lines: list[Line] | None = Field(default=None, max_length=12)
    question: str = Field(default="", max_length=180)
    suggestions: list[Annotated[str, Field(min_length=1, max_length=100)]] = Field(default_factory=list, max_length=4)
    keep_shot: str = Field(default="", max_length=120)
    search_adjacent: Literal["before","after"] | None = None
    remove_shot: str = Field(default="", max_length=120)
    shot_edge: Literal["start", "end"] | None = None
    brief: ideas.Brief | None = None
    scene: int | None = Field(default=None, ge=1, le=5)
    undo: bool = False
    separate: bool = False
    pin: bool = False
    reply: str = Field(default="", max_length=300)


def context(data):
    result = dict(instruction=data.query, earlier_messages=data.history,
                  scenes=data.scenes, numbered_options=[dict(number=i+1,**p.model_dump()) for i,p in enumerate(data.options)], unresolved=data.unresolved)
    cut = data.cut
    if cut:
        result.update(attached_clip={"source": data.media.kind} if data.media else None,
                      cut_start=cut.start, cut_end=cut.end, flattened=data.flattened, seconds=round(cut.end - cut.start, 3),
                      available_before=min(12, cut.start),
                      available_after=max(0, min(12, round(data.duration - cut.end, 3))),
                      dialogue_timing=f"For caption splits, supply only lines from 0 to {cut.end-cut.start:.3f}s. Leave gaps for silence. Omit shot fields.",
                      has_moving_word=bool(cut.surface_plan),
                      **cut.model_dump(exclude={"start", "end", "surface_plan"}))
    return result


def apply(data, change):
    import reels
    if change.question:
        raise HTTPException(422, change.question)
    if change.caption is not None and change.lines is not None:
        raise HTTPException(422, "Try one caption or a set of timed lines.")
    before = data.cut
    cut = before.model_copy()
    cut.start = round(before.start + change.start_shift, 3)
    cut.end = round(before.end + change.end_shift, 3)
    cut.position = change.position or before.position
    if change.placement is not None:
        cut.placement = change.placement
        if cut.placement.position:
            cut.position = cut.placement.position
            cut.placement = cut.placement.model_copy(update={"position": None})
    elif change.position and cut.placement:
        cut.placement = cut.placement.model_copy(update={"y": None, "position": None})
    if change.caption is not None or change.lines is not None:
        cut.caption, cut.lines, cut.subtitles = change.caption or "", change.lines or [], False
    else:
        # Keep existing dialogue pinned to the footage when trimming.
        cut.lines = []
        for line in before.lines:
            start = round(max(0, before.start + line.start - cut.start), 3)
            end = round(min(cut.end, before.start + line.end) - cut.start, 3)
            if start < end:
                cut.lines.append(line.model_copy(update=dict(start=start, end=end)))
    if change.lines and not change.placement:
        # Retiming or rewording a placed line keeps its anchor unless overridden.
        for i, line in enumerate(cut.lines):
            if line.placement is not None:
                continue
            matches = [old for old in before.lines if old.text == line.text]
            prior = matches[0] if len(matches) == 1 else (
                before.lines[i] if len(before.lines) == len(cut.lines) else None)
            if prior and prior.placement:
                cut.lines[i] = line.model_copy(update={"placement": prior.placement})
    if change.placement or change.position:
        updated = []
        for line in cut.lines:
            if line.placement and change.lines is None:
                local = line.placement.model_dump(exclude_none=True)
                if change.placement:
                    local.clear()
                elif change.position:
                    local.pop("y", None)
                    local.pop("position", None)
                line = line.model_copy(update={"placement": Placement(**local) if local else None})
            updated.append(line)
        cut.lines = updated
    reels.validate_cut(cut, data.duration)
    if cut == before or (cut.position != before.position and not (cut.lines or cut.caption)
                         and cut.model_copy(update={"position": before.position}) == before):
        raise HTTPException(422, "No change yet. Try a new caption or describe how much to trim.")
    return cut

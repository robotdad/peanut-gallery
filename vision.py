"""Match a visual description to the current cut entirely on the gallery host."""
import functools
import os
import subprocess
import sys
import threading
from pathlib import Path

from fastapi import HTTPException

import reels

ROOT = Path(os.getenv("TROOP_VISION", reels.DATA / "vision"))
VENDOR = reels.HOME / ".venv" / "vision"
FPS = 20
lock = threading.Lock()


@functools.lru_cache(maxsize=1)
def models():
    if VENDOR.is_dir() and str(VENDOR) not in sys.path:
        sys.path.append(str(VENDOR))
    import numpy as np
    import onnxruntime as ort
    from tokenizers import Tokenizer

    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 4
    def load(kind):
        return ort.InferenceSession(str(ROOT / f"{kind}_model_quantized.onnx"), opts,
                                    providers=["CPUExecutionProvider"])
    tokenizer = Tokenizer.from_file(str(ROOT / "tokenizer.json"))
    if hasattr(tokenizer, "compile"):
        tokenizer = tokenizer.compile()
    else:
        tokenizer.enable_truncation(max_length=77)
    return np, tokenizer, load("text"), load("vision")


def shots(np, frames):
    """Isolated spikes in frame differences mark hard cuts. Ignore sustained motion."""
    small = frames[:, ::4, ::4].astype(np.float32)
    delta = np.abs(np.diff(small, axis=0)).mean(axis=(1, 2, 3))
    points = [0]
    for i in np.argsort(-delta):
        near = delta[max(0, i-6):i+7]
        boundary = int(i)+1
        if (delta[i] >= max(21, 2.6*np.median(near)) and
                min(abs(boundary-p) for p in [*points, len(frames)]) >= 4):
            points.append(boundary)
        if len(points) == 10:
            break
    points = sorted(points) + [len(frames)]
    return list(zip(points, points[1:]))


def paced_words(path,start,end,quote):
    """Reveal a short declaration in beats only when the audio separates every word."""
    words=quote.split()
    if not 2<=len(words)<=6 or end-start<2.8:
        return []
    try:
        import numpy as np
        raw=subprocess.run(["ffmpeg","-nostdin","-v","error","-protocol_whitelist","file",
            "-ss",str(start),"-i",str(path),"-t",str(end-start),"-map","0:a:0",
            "-ac","1","-ar","8000","-f","f32le","-"],capture_output=True,timeout=15,check=True).stdout
        samples=np.frombuffer(raw,np.float32)
        if len(samples)<400:return []
        energy=10*np.log10(1e-10+np.mean(samples[:len(samples)//400*400].reshape(-1,400)**2,axis=1))
        active=np.flatnonzero(energy>max(-42,float(np.percentile(energy,90))-16))
        groups=[g for g in np.split(active,np.where(np.diff(active)>5)[0]+1) if len(g)>=3]
        if len(groups)!=len(words) or max(b[0]-a[-1] for a,b in zip(groups,groups[1:]))<11:
            return []
        starts=[round(float(g[0])*.05,3) for g in groups]
        stops = [*starts[1:], round(end-start, 3)]
        return [dict(start=t, end=stop, text=word)
                for word, t, stop in zip(words, starts, stops)]
    except (ImportError,OSError,ValueError,subprocess.SubprocessError):
        return []


def face_detector():
    import cv2
    cv2.setNumThreads(1)
    model=ROOT/"face_detection_yunet_2023mar.onnx"
    if not model.is_file():
        raise HTTPException(503,"Group-shot detection needs the local vision models installed.")
    return cv2.FaceDetectorYN.create(str(model),"",(480,270),.82,.3,500)


def group_exchange(path,cue_start,cue_end,quiet=True):
    """Find a readable single-speaker shot followed by a sustained group shot."""
    import numpy as np
    origin=max(0,cue_start-2)
    rate=10
    raw=subprocess.run(["ffmpeg","-nostdin","-v","error","-protocol_whitelist","file",
        "-ss",str(origin),"-i",str(path),"-t",str(min(12,cue_end-origin+5)),"-an","-sn",
        "-vf",f"fps={rate},scale=480:270","-pix_fmt","bgr24","-f","rawvideo","-"],
        timeout=25,check=True,capture_output=True).stdout
    frames=np.frombuffer(raw,np.uint8).reshape(-1,270,480,3)
    ranges=shots(np,frames)
    detector=face_detector()
    for (a,b),(_,c) in zip(ranges,ranges[1:]):
        boundary=origin+b/rate
        if boundary<cue_start or origin+a/rate>cue_end or b-a<9 or c-b<11:continue
        first=max(a,b-24)
        last=min(c,b+24)
        if quiet:
            # Compare frames half a second apart. Small looks and blinks survive;
            # a jump, a pan, or people getting up ends the usable listening beat.
            small=frames[b:last,::4,::4].mean(axis=3)
            moving=(np.abs(small[5:]-small[:-5])>22).mean(axis=(1,2))
            busy=np.flatnonzero(moving>.23)
            if len(busy):last=b+int(busy[0])+3
            if last-b<12:continue
        def counts(lo,hi):
            result=[]
            for fraction in (.25,.55,.8):
                _,faces=detector.detect(frames[lo+int((hi-lo-1)*fraction)])
                result.append(0 if faces is None else sum(min(face[2:4])>=16 for face in faces))
            return result
        if counts(first,b).count(1)<2 or sum(n>=3 for n in counts(b,last))<2:continue
        return tuple(round(t,3) for t in (origin+first/rate+.1,boundary,origin+last/rate-.15))
    return None


def delivery_end(path,start,end):
    """For a quoted line, avoid carrying the caption onto a short trailing cutaway."""
    try:
        import numpy as np
        origin=max(0,start-.4)
        raw=subprocess.run(["ffmpeg","-nostdin","-v","error","-protocol_whitelist","file",
            "-ss",str(origin),"-i",str(path),"-t",str(end-origin+.4),"-an","-sn",
            "-vf",f"fps={FPS},scale=128:72","-pix_fmt","rgb24","-f","rawvideo","-"],
            capture_output=True,timeout=15,check=True).stdout
        frames=np.frombuffer(raw,np.uint8).reshape(-1,72,128,3)
        for a,_ in reversed(shots(np,frames)):
            boundary=origin+a/FPS
            if a and boundary-start>=1.05 and .12<=end-boundary<=1.05:
                return round(boundary-.06,3)
    except (ImportError,OSError,ValueError,subprocess.SubprocessError):
        pass
    return end


def audition(path, start, end, descriptions):
    """Return local shot boundaries and visual comparisons within each shot."""
    with lock:
        try:
            np, tokenizer, text, vision = models()
        except Exception:
            return {"available":False}
        labels=list(dict.fromkeys([*descriptions,"people talking face to face",
            "a person reacting in close-up","a map, chart or page of writing",
            "an empty room or an exterior establishing shot"]))
        try:
            raw=subprocess.run(["ffmpeg","-nostdin","-v","error","-protocol_whitelist","file",
                "-ss",str(start),"-i",str(path),"-t",str(end-start),"-an","-sn",
                "-vf",f"fps={FPS},scale=224:224",
                "-pix_fmt","rgb24","-f","rawvideo","-"],capture_output=True,timeout=30,check=True).stdout
            frames=np.frombuffer(raw,np.uint8).reshape(-1,224,224,3)
            if not len(frames):
                return {"available":False}
            ranges=shots(np,frames)
            samples=[a+int((b-a-1)*fraction) for a,b in ranges for fraction in (.2,.5,.8)]
            pixels=frames[samples].astype(np.float32)/255
            pixels-=[.48145466,.4578275,.40821073]
            pixels/=[.26862954,.26130258,.27577711]
            vectors=vision.run(None,{"pixel_values":pixels.transpose(0,3,1,2)})[0]
            texts=[]
            for label in labels:
                ids=tokenizer.encode("a film still of "+label).ids
                ids=ids[:76]+ids[-1:] if len(ids)>77 else ids
                vector=text.run(None,{"input_ids":np.array([ids],dtype=np.int64)})[0][0]
                texts.append(vector/np.linalg.norm(vector))
            scores=(vectors/np.linalg.norm(vectors,axis=1,keepdims=True))@np.array(texts).T
            ranked=[[labels[j] for j in row.argsort()[-1:-3:-1]] for row in scores]
            return {"available":True,"shots":[dict(start=round(start+a/FPS,3),
                end=round(min(end,start+b/FPS),3),frames_in_order=ranked[3*i:3*i+3])
                for i,(a,b) in enumerate(ranges)]}
        except (OSError,ValueError,subprocess.SubprocessError):
            return {"available":False}


def edge_shot(ranges, scores, edge):
    """A real transition plus a plausible subject match can disambiguate similar shots."""
    i = 0 if edge == "start" else -1
    if scores[i] < .18 or scores[i] < max(scores) - .025:
        raise HTTPException(422, f"I couldn’t match that subject at the {edge}. Which shot should I keep?")
    return ranges[i]


def locate(path, cut, description, remove, *, edge=None, adjacent=None):
    """Return relative shifts, keeping one contiguous reaction and its audio-free timing."""
    with lock:
        try:
            np, tokenizer, text, vision = models()
        except Exception:
            raise HTTPException(503, "Local shot recognition isn’t installed on this host.") from None
        duration = round(cut.end-cut.start, 3)
        try:
            raw = subprocess.run(
                ["ffmpeg", "-v", "error", "-nostdin", "-protocol_whitelist", "file",
                 "-ss", str(cut.start), "-i", str(path), "-t", str(duration), "-an", "-sn",
                 "-vf", f"fps={FPS},scale=224:224", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"],
                check=True, timeout=65, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout
        except (OSError, subprocess.SubprocessError):
            raise HTTPException(422, "I couldn’t read that shot from the source. Try again.") from None
        frames = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 224, 224, 3)
        if len(frames) < 8:
            raise HTTPException(422, "That loop is too short to separate into shots.")
        ranges = shots(np, frames)
        continuous = len(ranges) == 1
        if continuous:
            # Within one moving shot, compare short beats instead of inventing a scene cut.
            steps = np.linspace(0, len(frames), min(12, max(2, len(frames)//9))+1, dtype=int)
            ranges = list(zip(steps, steps[1:]))
        # The subject may also be visible as background in other shots.
        targets = []
        for suffix in ("", " in the foreground"):
            ids = tokenizer.encode("a film still of " + description + suffix).ids
            ids = ids[:76]+ids[-1:] if len(ids)>77 else ids
            targets.append(text.run(None, {"input_ids": np.array([ids], dtype=np.int64)})[0][0])
        target = np.mean(targets, axis=0)
        target /= np.linalg.norm(target)
        samples = [frames[a+int((b-a)*p)] for a,b in ranges for p in (.32, .7)]
        pixels = np.asarray(samples, np.float32)/255
        pixels -= [.48145466, .4578275, .40821073]
        pixels /= [.26862954, .26130258, .27577711]
        vectors = vision.run(None, {"pixel_values": pixels.transpose(0,3,1,2)})[0]
        scores = ((vectors @ target)/np.linalg.norm(vectors, axis=1)).reshape(-1,2).mean(axis=1)
        if adjacent:
            # The window overlaps the old edit by at most a quarter second.
            # Select the first readable shot on the requested side; a later
            # establishing shot can score higher for the same subject word.
            order=range(len(ranges)) if adjacent=="after" else reversed(range(len(ranges)))
            i=next((i for i in order if (ranges[i][1]-ranges[i][0])/FPS>=.75),None)
            if continuous:
                if float(np.mean(scores))<.18:
                    raise HTTPException(422,"The neighboring footage does not match that description.")
                a,b=0,len(frames)
            elif i is None or scores[i]<.18:
                raise HTTPException(422,"The neighboring shot does not clearly match that description.")
            else:
                a,b=ranges[i]
        elif edge and not continuous:
            a,b = edge_shot(ranges, scores, edge)
        else:
            peak = int(scores.argmax())
            if scores[peak] < .18 or np.ptp(scores) < (.009 if len(ranges) < 5 else .015):
                raise HTTPException(422, "I couldn’t isolate that shot. Describe what you want to keep instead.")
            a,b = ranges[peak]
            threshold = scores[peak] - min(.025, np.ptp(scores)*.45)
            for i in range(peak-1, -1, -1) if continuous else ():
                if scores[i] < threshold:
                    break
                a = ranges[i][0]
            for i in range(peak+1, len(ranges)) if continuous else ():
                if scores[i] < threshold:
                    break
                b = ranges[i][1]
            if (edge == "start" and a != 0) or (edge == "end" and b != len(frames)):
                raise HTTPException(422, f"I couldn’t isolate that at the {edge}. Which part should I keep?")
        start = float(a)/FPS
        end = duration if b == len(frames) else float(b)/FPS
        if not continuous and not remove and end-start>.45:
            # The sampled boundary can land a source frame into the next shot.
            if a: start+=1/FPS
            if b<len(frames): end-=min(.2,(end-start)*.15)
        if remove:
            start,end = (0, start) if start >= duration-end else (end, duration)
        elif end-start < .65:
            raise HTTPException(422, "Only a flash of that subject is in this cut. Try keep_shot with search_adjacent before or after for a readable reaction.")
        if end-start < .15:
            raise HTTPException(422, "That’s most of this clip. What should the loop focus on?")
        return start, round(end-duration, 3)

"""Exercise the real Outtake public API in a disposable library. No network or model calls."""
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image, ImageChops

import ideas
import embedded
import gallery_tools
import file_clipboard
import reels
import scenes
import server
import versions
import vision


class Troop(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = root = Path(temp.name)
        for obj, name, value in [
            (reels, "DATA", root), (server, "DATA", root), (server, "ORIGIN", ""),
            (reels, "NAS", root / "nas")
        ]:
            self.enterContext(patch.object(obj, name, value))
        self.enterContext(patch.dict(os.environ, {"TROOP_CHATGPT_MODEL": "", "TROOP_GEMINI_MODEL": ""}))
        folder = reels.NAS / "Movies" / "Tiny Reel"
        folder.mkdir(parents=True)
        self.clip = folder / "Tiny Reel.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                        "testsrc2=size=320x240:rate=12:duration=3", "-c:v", "libx264",
                        str(self.clip)], check=True)
        self.clip.with_suffix(".srt").write_text(
            "1\n00:00:00,500 --> 00:00:01,900\nCoffee, please\n\n", encoding="utf-8")
        self.owner = self.enterContext(self.client())
        self.assertEqual(self.join(self.owner, "Owner").status_code, 200)
        self.guest = self.client()
        self.addCleanup(self.guest.close)
        invite = self.owner.post("/api/invite", json={}).json()["code"]
        self.assertEqual(self.join(self.guest, "Sibling", invite).status_code, 200)
        self.assertEqual(self.join(self.guest, "Extra", invite).status_code, 403)

    @staticmethod
    def client():
        return TestClient(server.app, base_url="http://localhost", client=("127.0.0.1", 5000),
                          headers={"x-troop": "1"})

    @staticmethod
    def join(client, name, code=""):
        return client.post("/api/login", json={"join": True, "invite": code, "name": name,
                                               "password": "sample-test"})

    def select_source(self):
        response = self.owner.post("/api/search", json={"kind": "Movies", "query": "tiny"})
        self.assertNotIn(str(self.root), response.text)
        return dict(source=response.json()["items"][0]["id"], kind="Movies")

    def test_share_size_planned_before_render(self):
        profile = reels.Outtake.output_profiles()["share"]
        self.assertIsNone(reels.share_width(dict(width=1920, height=1080), 1, profile))
        self.assertIsNone(reels.share_width(dict(width=640, height=480), 5, profile))
        for width, height, sar, duration in [(1440, 1080, "1:1", 5.62), (720, 480, "4:3", 12),
                                              (3840, 2160, "1:1", 12)]:
            shape = dict(width=width, height=height, sample_aspect_ratio=sar)
            cap = reels.share_width(shape, duration, profile)
            self.assertGreater(cap, 480)
            rows = int(height * cap / reels.display_width(shape))
            frames = int(duration * profile["gif_fps"]) + 2
            self.assertLess(frames * (cap * rows * 1.51 + 1024) + 4096, reels.SHARE_BYTES)

    def test_share_caption_uses_display_size(self):
        text = "Keep the caption inside the frame"
        wide = dict(width=2880, height=2160, sample_aspect_ratio="4:3")
        self.assertEqual(reels.caption_overlay(wide, text, "bottom", 1280),
                         reels.caption_overlay(dict(width=1280, height=720), text, "bottom", 1280))

    def test_catalog_caption_render_and_isolation(self):
        original = self.clip.read_bytes()
        pick = self.select_source()
        self.assertEqual(self.guest.post("/api/details", json=pick).status_code, 422)
        info = self.owner.post("/api/details", json=pick).json()
        self.assertEqual(info["tracks"][0]["id"], "sidecar")
        hits = self.owner.post("/api/quote", json=dict(**pick, query="Coffee", track="sidecar")).json()
        self.assertEqual(hits["hits"], [{"text": "Coffee, please", "start": .5, "end": 1.9}])
        edit = dict(**pick, start=.5, end=1.9, title="Morning", caption="Hello everyone",
                    position="top", subtitles=True, track="sidecar", request_id="a"*32)
        wrong = self.owner.post("/api/preview", json={**edit, "track": "stream:88"})
        self.assertEqual(wrong.status_code, 422)
        preview = self.owner.post("/api/preview", json=edit)
        self.assertEqual(preview.content[:3], b"GIF")
        self.assertFalse(self.owner.get("/api/gallery").json()["items"])
        with patch.object(reels, "make_plan", side_effect=AssertionError("unexpected second render")):
            key = self.owner.post("/api/render", json=edit).json()["id"]
        item = self.owner.get("/api/gallery").json()["items"][0]
        self.assertEqual(item["caption"], "Hello everyone Coffee, please")
        self.assertEqual(key, self.owner.post("/api/render", json=edit).json()["id"])
        self.assertEqual(len(list(self.root.glob("people/*/exports/*/receipt.json"))), 1)
        self.assertEqual(self.clip.read_bytes(), original)
        url = "/g/" + key
        self.assertEqual(self.owner.get(url).content, preview.content)
        with Image.open(next(self.root.glob("people/*/exports/*/*.gif"))) as gif:
            self.assertEqual(gif.size, (320, 240))
            self.assertGreater(gif.n_frames, 8)
            receipt = json.loads(next(self.root.glob("people/*/exports/*/receipt.json")).read_text())
            self.assertEqual(receipt["plan"]["profile"], "share")
            self.assertEqual(float(receipt["frame_rate"]), 15)
            first = gif.convert("RGB")
            gif.seek(6)
            self.assertTrue(ImageChops.difference(first, gif.convert("RGB")).getbbox())
        self.assertEqual(self.guest.get(url+"?download=true").status_code, 404)
        self.assertEqual(self.guest.post("/api/video/"+key, json={}).status_code, 404)
        self.assertEqual(self.guest.post("/api/share/"+key, json={"enabled": True}).status_code, 404)
        self.owner.post("/api/share/"+key, json={"enabled": True})
        self.assertEqual(self.guest.get(url).status_code, 200)
        self.assertEqual(self.guest.post("/api/video/"+key, json={}).headers["content-type"], "video/mp4")
        self.assertEqual(self.guest.post("/api/heart/"+key, json={"enabled": True}).status_code, 200)
        self.owner.post("/api/share/"+key, json={"enabled": False})
        self.assertEqual(self.guest.get(url).status_code, 404)
        self.assertEqual(self.guest.get("/api/gallery").json()["items"], [])
        with server.db() as con:
            con.execute("DELETE FROM gifs")
        with patch.object(reels, "NAS", self.root/"offline"):
            server.setup()
            self.assertEqual(self.owner.get(url).content, preview.content)
            self.assertEqual(self.guest.get(url).status_code, 404)
        self.owner.post("/api/logout", json={})
        self.assertEqual(self.owner.get(url).status_code, 404)

    def test_preview_save_is_scoped_and_changed_edits_do_not_reuse_it(self):
        edit = dict(**self.select_source(), start=.1, end=1.6, title="First", caption="Coffee?",
                    request_id="f"*32)
        preview = self.owner.post("/api/preview", json=edit)
        self.assertEqual(preview.status_code, 200)
        key = server.preview_key(self.owner.get("/api/gallery").json()["draft_owner"], server.Edit(**edit))
        staged = server._previews[key][2]["artifact_id"]
        self.assertEqual(self.owner.get("/g/"+staged).status_code, 404)
        self.assertNotEqual(server.preview_key("other", server.Edit(**edit)), key)
        self.assertNotEqual(server.preview_key(key[1], server.Edit(**dict(edit, caption="Tea?"))), key)
        with patch.object(reels, "make_plan", side_effect=AssertionError("unexpected second render")):
            saved = self.owner.post("/api/render", json=dict(edit, shared=True, save_as_new=True, request_id="b"*32))
        self.assertEqual(preview.headers["X-Preview-Id"], staged)
        self.assertEqual(saved.json()["item"], self.owner.get("/api/gallery").json()["items"][0])
        self.assertEqual(saved.json()["id"], staged)
        self.assertNotIn(key, server._previews)
        self.assertEqual(self.guest.get("/g/"+staged).content, preview.content)
        self.assertEqual(self.owner.post("/api/remix/"+staged, json={}).json()["caption"], "Coffee?")
        changed = dict(edit, request_id="c"*32)
        self.assertEqual(self.owner.post("/api/preview", json=changed).status_code, 200)
        saved = self.owner.post("/api/render", json=dict(changed, caption="Tea?")).json()["id"]
        self.assertNotEqual(self.owner.get("/g/"+saved).content, preview.content)

    def test_private_copy_belongs_to_recipient_and_retains_editable_timing(self):
        pick=self.select_source()
        lines=[dict(start=0,end=.7,text="Coffee"),dict(start=.7,end=1.5,text="Please")]
        edit=dict(**pick,start=.25,end=1.75,title="Morning",lines=lines,request_id="a"*32)
        source=self.owner.post("/api/render",json=edit).json()["id"]
        recipient=self.owner.get("/api/recipients").json()[0]["uid"]
        send=dict(recipient=recipient,request_id="b"*32)
        url="/api/send-copy/"+source
        result=self.owner.post(url,json=send)
        self.assertEqual(result.status_code,200,result.text)
        copy=result.json()["id"]
        self.assertEqual(self.owner.post(url,json=send).json()["id"],copy)
        item=self.guest.get("/api/gallery").json()["items"][0]
        self.assertEqual((item["id"],item["mine"],item["shared"]),(copy,True,False))
        self.assertEqual(self.owner.get("/g/"+copy).status_code,404)
        self.assertEqual(self.guest.get("/g/"+source).status_code,404)
        self.assertEqual(self.owner.get("/g/"+source).content,self.guest.get("/g/"+copy).content)
        reopened=self.guest.post("/api/remix/"+copy,json={}).json()
        self.assertEqual(reopened["lines"],lines)
        self.assertFalse(reopened["flattened"])

    def test_imported_video_transcript_uses_cut_relative_times(self):
        uid=self.owner.get("/api/gallery").json()["draft_owner"]
        folder=self.root/"people"/uid/"imports"/("c"*32)
        folder.mkdir(parents=True)
        shutil.copyfile(self.clip,folder/"clip.mp4")
        key="abcdefghijk"
        (folder/"source.json").write_text(json.dumps(dict(video=key,start=24)))
        sid=reels.resolve(reels.library(uid,"youtube"),folder,"clip.mp4")
        raw="YouTube transcript\nVideo ID: abcdefghijk\n[0:23] First\n[0:26] Here it is\n[0:29] Next"
        url="/api/clip-transcript"
        self.assertEqual(self.owner.post(url,json=dict(source=sid,transcript=raw)).status_code,200)
        self.assertNotEqual(self.guest.post(url,json=dict(source=sid,transcript=raw)).status_code,200)
        cut=versions.Cut(start=1,end=3)
        self.assertEqual(reels.clip_transcript(uid,sid,cut)["cues"],
                         [dict(start=0,end=1,text="First"),dict(start=1,end=2,text="Here it is")])
        self.assertEqual(self.owner.post(url,json=dict(source=sid,transcript=raw.replace(key,"differentID"))).status_code,422)

    def test_versions_favorites_review_and_private_deletion(self):
        admin, author = self.owner, self.guest
        reader = self.enterContext(self.client())
        invite = admin.post("/api/invite", json={}).json()["code"]
        self.assertEqual(self.join(reader, "Reader", invite).status_code, 200)

        def gallery(client):
            return {i["id"]: i for i in client.get("/api/gallery").json()["items"]}

        source = author.post("/api/search", json={"kind": "Movies", "query": "tiny"}).json()["items"][0]
        edit = dict(source=source["id"], kind="Movies", start=.25, end=2, title="Morning",
                    subtitles=True, track="sidecar", request_id="a"*32)
        key = author.post("/api/render", json=edit).json()["id"]
        original = author.get("/g/"+key).content
        delete = dict(confirm=True, scope="private")
        review = dict(confirm=True, scope="review")
        hide = dict(enabled=True, scope="gallery")
        self.assertEqual(admin.post("/api/remix/"+key, json={}).status_code, 404)
        self.assertEqual(admin.post("/api/delete/"+key, json=delete).status_code, 404)
        self.assertEqual(author.post("/api/share/"+key, json={"enabled": True}).status_code, 200)
        self.assertEqual(reader.post("/api/hide/"+key, json=hide).status_code, 403)
        self.assertEqual(reader.post("/api/hide/"+key, json=dict(hide, scope="me")).status_code, 200)
        self.assertTrue(gallery(reader)[key]["hidden"])
        self.assertFalse(gallery(author)[key]["hidden"])
        self.assertEqual(reader.post("/api/hide/"+key, json=dict(scope="me", enabled=False)).status_code, 200)
        self.assertEqual(reader.post("/api/heart/"+key, json={"enabled": True}).status_code, 200)
        before = gallery(reader)
        rename = "/api/rename/" + key
        for other in (reader, admin):
            self.assertEqual(other.post(rename, json={"title":"Changed"}).status_code, 403)
        for invalid in ("   ", "X"*71, "a\nb"):
            self.assertEqual(author.post(rename, json={"title":invalid}).status_code, 422)
        self.assertEqual(author.post(rename, json={"title":"  Coffee break  "}).status_code, 200)
        before[key]["title"] = "Coffee break"
        self.assertEqual(gallery(reader), before)
        self.assertEqual(author.get("/g/"+key).content, original)
        cut = reader.post("/api/remix/"+key, json={})
        self.assertNotIn(str(self.root), cut.text)
        self.assertEqual(cut.json()["lines"], [dict(start=.25, end=1.65, text="Coffee, please")])
        self.assertFalse(cut.json()["flattened"])
        version = dict(edit, parent=key, start=.75, end=2.5, title="Afternoon", caption="Tea instead",
                       request_id="b"*32, subtitles=False, position="middle")
        self.assertEqual(author.post("/api/render", json=dict(version, end=4)).status_code, 422)
        self.assertFalse(gallery(author)[key]["hidden"])
        child = author.post("/api/render", json=version).json()["id"]
        self.assertEqual(author.post("/api/render", json=version).json()["id"], child)
        self.assertEqual(gallery(author)[child]["parent"], key)
        self.assertTrue(gallery(admin)[child]["shared"])
        second = author.post("/api/remix/"+child, json={}).json()
        self.assertEqual((second["start"], second["end"], second["caption"], second["position"]),
                         (.75, 2.5, "Tea instead", "middle"))
        self.assertEqual(reader.get("/g/"+key).content, original)
        self.assertTrue(gallery(reader)[key]["favorite"])
        self.assertTrue(gallery(admin)[key]["protected"])
        self.assertFalse(gallery(admin)[key]["review"])
        self.assertEqual(admin.post("/api/delete/"+key, json=review).status_code, 409)
        self.assertEqual(reader.post("/api/heart/"+key, json={"enabled": False}).status_code, 200)
        self.assertNotIn(key, gallery(reader))
        self.assertEqual(reader.get("/g/"+key).status_code, 404)
        self.assertTrue(gallery(admin)[key]["review"])
        self.assertEqual(author.post("/api/delete/"+key, json=review).status_code, 409)
        self.assertEqual(author.post("/api/delete/"+key, json=delete).status_code, 403)
        author.post("/api/heart/"+key, json={"enabled": True})
        self.assertEqual(admin.post("/api/delete/"+key, json=review).status_code, 409)
        author.post("/api/heart/"+key, json={"enabled": False})
        self.assertEqual(admin.post("/api/hide/"+key, json=dict(hide, enabled=False)).status_code, 200)
        self.assertEqual(reader.get("/g/"+key).content, original)
        self.assertEqual(admin.post("/api/delete/"+key, json=review).status_code, 409)
        admin.post("/api/hide/"+key, json=hide)
        self.assertEqual(admin.post("/api/delete/"+key, json=review).status_code, 200)
        self.assertNotIn("parent", gallery(author)[child])
        self.assertEqual(author.get("/g/"+child).content[:3], b"GIF")
        author.post("/api/heart/"+child, json={"enabled": True})
        self.assertEqual(author.post("/api/delete/"+child, json=dict(delete, confirm=False)).status_code, 400)
        self.assertEqual(author.post("/api/delete/"+child, json=delete).status_code, 403)
        author.post("/api/share/"+child, json={"enabled": False})
        self.assertEqual(author.post("/api/delete/"+child, json=delete).status_code, 200)
        server.setup()
        self.assertFalse(gallery(author))
        self.assertTrue(self.clip.exists())

    def test_adjust_and_save_as_new(self):
        def items(client):
            return {i["id"]: i for i in client.get("/api/gallery").json()["items"]}

        new = dict(**self.select_source(), start=0, end=1.2, title="First", shared=True,
                   caption="Before", request_id="a"*32)
        key = self.owner.post("/api/render", json=new).json()["id"]
        copy = dict(new, parent=key, shared=False, save_as_new=True, request_id="b"*32, caption="Different")
        second = self.owner.post("/api/render", json=copy).json()["id"]
        self.assertNotIn(second, items(self.guest))
        self.assertFalse(items(self.owner)[key]["hidden"])
        private = dict(copy, parent=second, request_id="c"*32, save_as_new=False, caption="Tighter")
        third = self.owner.post("/api/render", json=private).json()["id"]
        self.assertTrue(items(self.owner)[second]["hidden"])
        self.assertNotIn(third, items(self.guest))
        stale = dict(private, parent=key, request_id="d"*32)
        self.assertEqual(self.owner.post("/api/render", json=stale).status_code, 409)
        self.assertFalse(items(self.owner)[key]["hidden"])
        other = self.guest.post("/api/remix/"+key, json={}).json()
        guest_edit = dict(new, parent=key, source=other["source"], caption="New ending", request_id="e"*32)
        child = self.guest.post("/api/render", json=guest_edit).json()["id"]
        self.assertTrue(items(self.owner)[child]["shared"])
        self.assertTrue(items(self.guest)[key]["hidden"])
        self.assertFalse(items(self.owner)[key]["hidden"])

    def test_example_recipe_and_flattened_fallback(self):
        edit = dict(self.select_source(), start=.5, end=2, title="Test", request_id="d"*32,
                    lines=[dict(start=.1, end=1.3, text="Coffee!")])
        key = self.owner.post("/api/render", json=edit).json()["id"]
        recipe = json.loads(next(self.root.glob("people/*/exports/*/receipt.json")).read_text())["plan"]
        path = self.root / "examples" / "Starter.gif"
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(self.owner.get("/g/"+key).content)
        seed = next(iter(server.examples()))
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        (self.root / "recipes").mkdir()
        (self.root / "recipes" / (digest+".json")).write_text(json.dumps(recipe))
        cut = self.guest.post("/api/remix/"+seed, json={}).json()
        self.assertEqual(cut["lines"], edit["lines"])
        with patch.object(reels, "NAS", self.root / "offline"):
            flat = self.guest.post("/api/remix/"+seed, json={}).json()
            self.assertTrue(flat["flattened"])
            self.assertEqual(flat["kind"], "gif")
            edit = dict(kind="gif", source=flat["source"], start=0, end=.8, title="Again",
                        position="top", caption="Tea!", request_id="e"*32, parent=seed)
            self.assertEqual(self.guest.post("/api/preview", json=edit).content[:3], b"GIF")
        self.owner.post("/api/hide/"+seed, json={"enabled": True, "scope": "gallery"})
        self.assertEqual(self.owner.post("/api/delete/"+seed, json=dict(scope="review", confirm=True)).status_code, 200)
        self.assertTrue(path.exists())
        self.assertEqual(self.owner.get("/g/"+seed).status_code, 404)

    def test_configurable_library_and_portable_sources(self):
        config = self.root / "library.toml"
        movies = self.root / "Films"
        shows = self.root / "Shows"
        movies.mkdir()
        shows.mkdir()
        config.write_text(f"movies = '{movies}'\ntv = '{shows}'\n", encoding="utf8")
        base, overrides = reels.media_config(self.root, {})
        self.assertIsNone(base)
        self.assertEqual(overrides, {"Movies": movies, "TV": shows})
        self.assertEqual(reels.media_config(self.root, {"TROOP_NAS": str(self.root)}),
                         (self.root, {"Movies": None, "TV": None}))
        with self.assertRaises(ValueError):
            reels.media_config(self.root, {"TROOP_TV": "../etc"})
        edit = dict(self.select_source(), start=.3, end=2, title="First location",
                    caption="Keep me", request_id="b"*32)
        key = self.owner.post("/api/render", json=edit).json()["id"]
        source = self.clip.relative_to(reels.NAS/"Movies")
        self.assertTrue(scenes.library().videos)
        (movies/source).parent.mkdir()
        shutil.copyfile(self.clip, movies/source)
        shutil.copyfile(self.clip, shows/"My episode.mp4")
        with patch.object(reels, "NAS", base), patch.object(reels, "MEDIA_DIRS", overrides):
            self.assertEqual({v.path for v in scenes.library().videos}, {movies/source, shows/"My episode.mp4"})
            response = self.owner.post("/api/remix/"+key, json={})
            self.assertEqual(response.json()["kind"], "Movies")
            self.assertEqual(response.json()["caption"], "Keep me")
            self.assertNotIn(str(self.root), response.text)
            found = self.owner.post("/api/search", json={"query":"My episode","kind":"TV"})
            self.assertEqual(found.json()["items"][0]["label"], "My episode")
            for rel in ("/etc/passwd", "../file.mp4", "Z:/another.mp4", r"..\elsewhere.mp4"):
                self.assertIsNone(reels.from_ref({"kind": "Movies", "relative": rel}))
            self.assertIsNone(reels.from_ref({"kind": "youtube", "relative": "file.mp4"}))
        with patch.object(reels, "NAS", None):
            self.assertEqual(self.owner.post("/api/search", json={"kind":"Movies","query":"tiny"}).status_code,503)
            self.assertEqual(self.owner.get("/g/"+key).content[:3],b"GIF")

    def test_title_search_returns_both_deliveries_and_context(self):
        self.clip.with_suffix(".srt").write_text(
            "1\n00:00:00,100 --> 00:00:00,500\nCoffee, please\n\n"
            "2\n00:00:00,600 --> 00:00:01,200\nHe repeats her order.\n\n"
            "3\n00:00:01,500 --> 00:00:02,700\nCoffee, please\n", encoding="utf8")
        tools=gallery_tools.GalleryTools(server.Turn(query="his echo"), {"uid":"probe"})
        found=tools.invoke("find_scenes", {"title":"Tiny Reel","quote":"Coffee, please"})
        self.assertEqual(sorted(item["start"] for item in found["matches"]), [0,1.15])
        self.assertTrue(all("He repeats her order." in item["nearby"] for item in found["matches"]))

    def test_index_embedded_text_and_reuse(self):
        video = self.clip.parent / "Inside.mkv"
        srt = self.clip.with_suffix(".srt")
        subprocess.run(["ffmpeg","-v","error","-i",str(self.clip),"-i",str(srt),
                        "-map","0:v","-map","1:s","-c","copy","-metadata:s:s:0","language=eng",
                        str(video)],check=True)
        embedded.sweep(video)
        hits = scenes.reaction_hits(["Coffee, please"],within_title="Inside")
        self.assertEqual(hits[0][1],(.5,1.9,"Coffee, please"))
        self.assertEqual(hits[0][0].path,video)
        with patch.object(embedded,"extract",side_effect=AssertionError("duplicate extraction")):
            embedded.sweep(video)

    def test_joined_beats_keep_editable_lines_on_the_new_clock(self):
        uid="probe"
        source=reels.library(uid,"Movies").catalog(title="Tiny Reel")["sources"][0]["id"]
        turn=server.Turn(query="skip the middle",duration=3,media={"kind":"Movies","source":source},
                         cut={"start":0,"end":3})
        tools=gallery_tools.GalleryTools(turn,{"uid":uid})
        result=tools.invoke("join_beats",{"beats":[{"start":0,"end":.75,"caption":"Setup"},
                                                   {"start":2,"end":2.5,"caption":"Payoff"}]})
        self.assertEqual(result["caption_ranges"],[[0,.75],[.75,1.25]])
        pick=tools.result["matches"]["ready"][0]
        tool=reels.library(uid,pick["kind"])
        self.assertAlmostEqual(tool.source_details(pick["source"])["source"]["duration"],1.25,places=2)
        edit=server.Edit(**turn.cut.model_dump(),**turn.media.model_dump(),title="Joined",request_id="b"*32)
        self.assertTrue(server.preview(edit,{"uid":uid}).body.startswith(b"GIF"))

    def test_agent_tools_use_real_dialogue_and_scoped_sources(self):
        data=server.Turn(query="coffee please",provider="codex")
        tool=gallery_tools.GalleryTools(data,{"uid":"probe","owner":False})
        hits=tool.invoke("find_scenes",{"quote":"coffee please"})
        self.assertEqual(hits["matches"][0]["quote"],"Coffee, please")
        selected=tool.invoke("choose_scene",{"index":1})
        self.assertEqual(selected["actual_dialogue"],"Coffee, please")
        self.assertEqual(tool.result["matches"]["ready"][0]["captions"],[])
        self.assertEqual(tool.invoke("find_scenes",{"quote":"Nonexistent dialogue"})["matches"],[])
        with self.assertRaises(ValueError):
            tool.invoke("choose_scene",{"index":1})

    def test_creative_options_keep_verified_lines_and_mix_without_search(self):
        folder=self.clip.parent
        self.clip.with_suffix(".srt").rename(self.clip.with_suffix(".en.srt"))
        other=folder/"Another Reel.mp4"
        shutil.copyfile(self.clip,other)
        other.with_suffix(".eng.srt").write_text("1\n00:00:00,200 --> 00:00:01,200\nPermission denied.\n")
        tools=gallery_tools.GalleryTools(server.Turn(query="a workplace joke"),{"uid":"probe"})
        first=tools.invoke("search_reactions",{"phrases":["coffee"]})["matches"][0]
        second=tools.invoke("search_reactions",{"phrases":["permission denied"]})["matches"][0]
        self.assertIn("Coffee, please",first["nearby"])
        self.assertTrue(scenes.reaction_hits(["coffee"],within_title="Tiny Reel"))
        self.assertFalse(scenes.reaction_hits(["coffee"],within_title="Another Reel"))
        self.assertTrue(tools.invoke("find_scenes",{"quote":"coffee","title":"Tiny Reel"})["matches"])
        with self.assertRaisesRegex(server.HTTPException,"Shorten"):
            tools.invoke("offer_scenes",{"choices":[dict(hit=second["hit"],reason="A refusal.",
                caption="One tiny package. A full committee hearing.")]})
        cards=tools.invoke("offer_scenes",{"choices":[
            dict(hit=first["hit"],reason="A request.",caption=""),
            dict(hit=second["hit"],reason="A refusal.",caption="Ticket closed.")]})["numbered_options"]
        self.assertEqual(cards[0]["suggested_caption"],"Coffee, please")
        self.assertEqual([c["actual_line"] for c in cards],["Coffee, please","Permission denied."])
        options=[dict(label=c["title"],quote=c["actual_line"],caption=c["suggested_caption"]) for c in cards]
        follow=gallery_tools.GalleryTools(server.Turn(query="first scene, second caption",options=options),{"uid":"probe"})
        self.assertEqual(follow.invoke("mix_scene",{"scene":1,"caption":2})["text"],options[1]["caption"])
        self.assertEqual(follow.result["mix"],{"scene":1,"caption":2})
        silent=tools.invoke("offer_scenes",{"choices":[dict(hit=first["hit"],reason="Hold the reaction.",caption="",silent=True)]})
        self.assertEqual(silent["numbered_options"][0]["suggested_caption"],"")
        self.assertEqual(tools.result["matches"]["ready"][0]["captions"],[""])
        shots=[{"start":.1,"end":1.2,"frames_in_order":[["someone speaking"]]},
               {"start":1.2,"end":2.7,"frames_in_order":[["an empty street"]]}]
        with patch("vision.audition",return_value={"available":True,"shots":shots}):
            tools.invoke("inspect_reactions",{"hits":[first["hit"]],"descriptions":["someone speaking"]})
        choice=dict(hit=first["hit"],reason="End on the speaker.",start=.1,end=1.2,caption="Nope.")
        tools.invoke("offer_scenes",{"choices":[choice]})
        self.assertEqual(tools.result["matches"]["ready"][0]["end"],1.2)
        with self.assertRaisesRegex(server.HTTPException,"inspected footage"):
            tools.invoke("offer_scenes",{"choices":[dict(choice,end=3.2)]})

    def test_adjacent_shot_replaces_a_captioned_cut(self):
        uid={"uid":"probe"}
        tool=reels.library("probe","Movies")
        pick=tool.catalog(title="Tiny Reel")["sources"][0]
        turn=server.Turn(query="Keep the reaction after the line",duration=3,
            cut=dict(start=.3,end=1.2,caption="Hello"),media=dict(kind="Movies",source=pick["id"]))
        with patch("vision.locate",return_value=(.35,-.1)) as locate:
            result=gallery_tools.GalleryTools(turn,uid).invoke("edit_current",{"change":{
                "keep_shot":"the listener", "search_adjacent":"after", "caption":""}})
        window=locate.call_args.args[1]
        self.assertAlmostEqual(window.start,.95)
        self.assertEqual(window.end,3)
        self.assertEqual((result["preview"]["start"],result["preview"]["end"],result["preview"]["caption"]),(1.3,2.9,""))

    def test_agent_chat_preserves_reply_and_access_boundary(self):
        with patch("server.idea_provider",return_value="codex"), patch("gallery_tools.local") as run:
            async def respond(context,tools):
                self.assertEqual(context["instruction"],"coffee please")
                matches=tools.invoke("find_scenes",{"quote":"coffee please"})
                tools.invoke("choose_scene",{"index":1})
                return dict(**tools.result,reply="Coffee, please — I found the actual line.")
            run.side_effect=respond
            response=self.owner.post("/api/chat",json=dict(query="coffee please",provider="codex"))
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.json()["reply"],"Coffee, please — I found the actual line.")
            self.assertEqual(response.json()["matches"]["ready"][0]["quote"],"Coffee, please")
        self.assertEqual(self.owner.post("/api/chat",json=dict(query="hi")).status_code,503)

    def test_spoken_beats(self):
        from types import SimpleNamespace

        def beats(line, timings, onsets, transcript=None):
            heard = [SimpleNamespace(word=w, start=a, end=b, probability=.93)
                     for w, (a, b) in zip((transcript or line).split(), timings)]
            return vision.spoken_beats(line.split(), heard, onsets, 5)

        result = beats("I declare bankruptcy!", [(0,.8),(.8,1.8),(1.8,4.24)], [.45,1.35,3.5])
        self.assertEqual([(b["start"],b["text"]) for b in result],
                         [(.45,"I"),(1.35,"declare"),(3.5,"bankruptcy!")])
        refusal = beats("No. Not today.", [(0,.66),(1.54,1.84),(1.84,2.14)], [.15,1.45,3.35])
        self.assertEqual([b["text"] for b in refusal], ["No.","Not today."])
        repeat = beats("yes yes yes", [(0,.4),(.6,.9),(1.2,1.6)], [])
        self.assertGreaterEqual(repeat[1]["start"] - repeat[0]["end"], .2)
        self.assertGreaterEqual(repeat[2]["start"] - repeat[1]["end"], .2)
        self.assertEqual(beats("Oh my God", [(0,1),(1.5,2),(2.5,3)], [], "On my way"), [])
        self.assertEqual(beats("That's what she said", [(0,.2),(.2,.4),(.4,.6),(.6,.9)], []), [])

    def test_editorial20_rejects_lone_listener_and_uses_second_candidate(self):
        tools=gallery_tools.GalleryTools(server.Turn(query="A room reacting"),{"uid":"probe"})
        video=scenes.Video("Movies",self.clip,self.clip.parent.name)
        tools.reactions=[(video,(.3,.9,"Me?")),(video,(1.2,1.8,"Yes?"))]
        with patch("vision.group_exchange",side_effect=[None,(.2,1.35,2.8)]) as inspect:
            miss=tools.invoke("preview_group_reaction",{"hits":[1],"caption":"Who, me?"})
            self.assertIsNone(miss["selected"])
            self.assertFalse(tools.result)
            chosen=tools.invoke("preview_group_reaction",{"hits":[1,2],"caption":"Who, me?"})
            self.assertEqual(inspect.call_count,2)
        self.assertEqual(chosen["group_seconds"],1.45)
        self.assertEqual(tools.data.cut.caption,"")
        self.assertEqual(tools.data.cut.lines[0].end,1.15)

    def test_split_dialogue_preserves_shot_position_and_pause(self):
        lines = [dict(start=0, end=1.15, text="What are you doing?"),
                 dict(start=1.55, end=3.766, text="Just a bit of routine mischief.")]
        for tool, extra in (("set_dialogue", {}), ("edit_current", {"search_adjacent":"after"})):
            data = server.Turn(query="Separate the speakers", duration=800,
                               cut=dict(start=779.918, end=783.684, position="top",
                                        caption=" ".join(line["text"] for line in lines)))
            tools = gallery_tools.GalleryTools(data, {"uid":"probe"})
            original = data.cut.model_dump()
            def invoke(cues):
                args = dict(lines=cues, **extra)
                return tools.invoke(tool, args if tool=="set_dialogue" else {"change":args})
            for invalid in (dict(lines[1], start=1), dict(lines[1], end=4)):
                with self.assertRaises(server.HTTPException) as rejected:
                    invoke([lines[0], invalid])
                feedback = gallery_tools.rejection(rejected.exception)["output"]
                self.assertFalse(feedback["applied"])
                self.assertIn("Line 2", feedback["retry"])
                self.assertIn("3.766", feedback["retry"])
                self.assertEqual(data.cut.model_dump(), original)
                self.assertFalse(tools.result)
            with patch.object(vision, "locate", side_effect=AssertionError):
                result = invoke(lines)
            self.assertEqual(result["preview"], dict(original, lines=lines, caption=""))
            self.assertIsNone(tools.edit_recovery)

    def test_trim_one_edge_after_undoing_an_unpublished_shift(self):
        data=server.Turn(query="half a second off the end", duration=4000,
                         cut=dict(start=3015.428,end=3019.262,caption="Routine mischief.",position="top"))
        tools=gallery_tools.GalleryTools(data,{"uid":"probe"})
        original=data.cut.model_dump()
        tools.invoke("edit_current",{"change":{"start_shift":.5,"end_shift":.5}})
        undo=tools.invoke("draft_action",{"action":"undo"})
        self.assertEqual(undo["preview"],original)
        self.assertFalse(tools.result)
        for amount in (0,-.5,3.834):
            with self.assertRaises(server.HTTPException):
                tools.invoke("trim_edge",{"edge":"end","seconds":amount})
        with patch.object(vision,"locate",side_effect=AssertionError):
            result=tools.invoke("trim_edge",{"edge":"end","seconds":.5})
            self.assertEqual(result["seconds"],3.334)
            self.assertEqual(tools.result,{"cut":dict(original,end=3018.762)})
            tools.invoke("draft_action",{"action":"undo"})
            tools.invoke("edit_current",{"change":{"end_shift":-.5,"search_adjacent":"after"}})
            self.assertEqual(tools.result,{"cut":dict(original,end=3018.762)})
        tools.invoke("trim_edge",{"edge":"start","seconds":.25})
        self.assertEqual(data.cut.start,3015.678)
        self.assertEqual(data.cut.end,3018.762)

    def test_two_speakers_keep_their_anchors(self):
        import gallery_agent
        for name in ("set_dialogue", "edit_current"):
            props = gallery_agent.SPECS[name][1]
            if name == "edit_current":
                props = props["change"]["properties"]
            self.assertIn("placement",props["lines"]["items"]["properties"])
        subprocess.run(["ffmpeg","-v","error","-y","-f","lavfi","-i",
                        "color=black:size=320x240:rate=12:duration=3","-c:v","libx264",str(self.clip)],check=True)
        pick=self.select_source()
        data=server.Turn(query="Question left, answer right",provider="codex",media=pick,
                         cut=dict(start=0,end=2,caption="One? Two."),duration=3)
        tools=gallery_tools.GalleryTools(data,{"uid":"probe"})
        lines=[dict(start=0,end=.7,text="One?",placement=dict(alignment="left",position="top")),
               dict(start=1,end=2,text="Two.",placement=dict(alignment="right",x=.88,y=.72))]
        tools.invoke("set_dialogue",dict(lines=lines))
        edit=dict(**pick,**tools.result["cut"],title="Two speakers",request_id="a"*32)
        preview=self.owner.post("/api/preview",json=edit)
        self.assertEqual(preview.status_code,200)
        saved=self.owner.post("/api/render",json=edit).json()["id"]
        self.assertEqual(self.owner.get("/g/"+saved).content,preview.content)
        with Image.open(next(self.root.glob("people/*/exports/*/*.gif"))) as gif:
            def bounds(index):
                gif.seek(index)
                return gif.convert("L").point(lambda v: 255 if v>150 else 0).getbbox()
            left=bounds(2)
            self.assertLess(left[2],120)
            self.assertLess(left[3],80)
            self.assertIsNone(bounds(12))
            right=bounds(20)
            self.assertGreater(right[0],180)
            self.assertGreater(right[1],150)
        reopened=self.owner.post("/api/remix/"+saved,json={}).json()
        self.assertEqual(reopened["lines"],edit["lines"])
        tools.invoke("trim_edge",dict(edge="end",seconds=.2))
        self.assertEqual(data.cut.lines[1].placement.x,.88)
        tools.invoke("set_dialogue",dict(lines=[dict(start=0,end=.6,text="One?"),
                                               dict(start=1,end=1.7,text="Three.")]))
        self.assertEqual(data.cut.lines[1].placement.alignment,"right")
        with self.assertRaises(ValueError):
            tools.invoke("edit_current",dict(change=dict(placement=dict(x=1.1))))
        tools.invoke("edit_current",dict(change=dict(placement=dict(alignment="center",position="middle"))))
        self.assertTrue(all(line.placement is None for line in data.cut.lines))
        self.assertEqual(data.cut.position,"middle")

    def test_inspect_visual_action_in_extension(self):
        data=server.Turn(query="Check the record scratch",provider="codex",
            media=dict(kind="Movies",source="source_"+"a"*64),cut=dict(start=1,end=4.4),duration=7)
        tools=gallery_tools.GalleryTools(data,{"uid":"probe"})
        with patch.object(reels,"library") as lib, patch.object(vision,"audition",return_value={"available":True}) as inspect:
            lib.return_value.source_details.return_value={"source":{"path":"clip","duration":7}}
            args=dict(window="current",focus_start=3,focus_end=4.4,descriptions=["hand scratching record"])
            tools.invoke("inspect_cut",args)
            inspect.assert_called_once_with("clip",3,4.4,args["descriptions"],focus=True)
            with self.assertRaises(server.HTTPException):
                tools.invoke("inspect_cut",dict(args,focus_end=7))

    def test_agent_edits_validate_and_retime(self):
        data=server.Turn(query="trim",provider="codex",cut=dict(start=.2,end=2.9,
            lines=[dict(start=.2,end=1,text="Coffee?"),dict(start=1.2,end=2.6,text="Yes!")]),
            duration=3)
        tools=gallery_tools.GalleryTools(data,{"uid":"probe"})
        tools.invoke("edit_current",{"change":{"start_shift":.5}})
        self.assertEqual(tools.result["cut"]["start"],.7)
        self.assertEqual(tools.result["cut"]["lines"][0],dict(start=0,end=.5,text="Coffee?"))
        with self.assertRaises(ValueError):
            tools.invoke("edit_current",{"change":{"shared":True}})

    def test_recover_rejected_shot_edit_before_returning_to_chat(self):
        data=server.Turn(query="Keep the speaker and cut the reflection",provider="codex",
                         media=dict(kind="Movies",source="source_"+"a"*64),
                         cut=dict(start=1,end=3,caption="Hello"), duration=5)
        def run(context,tools):
            if "edit_error" in context:
                self.assertIn("Both keep_shot and remove_shot",context["edit_error"])
                tools.invoke("edit_current",{"change":{"end_shift":-.4}})
                return dict(tools.result,reply="Kept the speaker.")
            with self.assertRaises(server.HTTPException):
                tools.invoke("edit_current",{"change":{"keep_shot":"speaker","remove_shot":"reflection"}})
            return {"reply":"Tool failed."}
        with patch.object(server,"HOSTED",True), patch.object(server,"idea_provider",return_value="codex"), patch.object(ideas,"WORKER") as worker, patch.object(gallery_tools,"request",side_effect=run) as request:
            worker.is_socket.return_value=True
            result=server.chat(data,{"uid":"probe"})
        self.assertEqual(request.call_count,2)
        self.assertEqual(result["cut"]["end"],2.6)
        self.assertEqual(result["cut"]["caption"],"Hello")

    def test_caption_can_end_before_the_reaction_on_a_new_gif(self):
        data=server.Turn(query="a demand followed by a silent stare")
        tools=gallery_tools.GalleryTools(data,{"uid":"probe"})
        tools.invoke("find_scenes",{"quote":"coffee please"})
        tools.invoke("choose_scene",{"index":1})
        line=dict(start=0,end=.8,text="Coffee!")
        tools.invoke("edit_current",{"change":{"lines":[line]}})
        pick=tools.result["matches"]["ready"][0]
        self.assertEqual(pick["lines"],[line])
        self.assertEqual(pick["captions"],[])
        self.assertGreater(pick["end"]-pick["start"],line["end"])

    def test_closing_gesture_stays_with_the_speaker_until_the_cutaway(self):
        import numpy as np
        frames=np.full((30,32,32,3),140,dtype=np.uint8)
        # A shutter crosses the opening over six frames; the next shot is a hard cut.
        for i in range(12,22):
            frames[i,:,:min(32,(i-11)*6)]=95
        frames[22:]=25
        self.assertEqual(vision.shots(np,frames),[(0,22),(22,30)])
        # Include the decoder's preroll. The short next shot must not become the loop tail.
        preroll=np.full((10,72,128,3),140,dtype=np.uint8)
        full=np.full((48,72,128,3),140,dtype=np.uint8)
        full[32:]=25
        with patch("vision.subprocess.run") as decode:
            decode.return_value.stdout=np.concatenate((preroll,full)).tobytes()
            self.assertAlmostEqual(vision.loop_bounds("fixture",2,4)[1],3.64)
            preroll[:]=200
            full[:6]=200
            decode.return_value.stdout=np.concatenate((preroll,full)).tobytes()
            self.assertEqual(vision.loop_bounds("fixture",2,4),(2.45,3.64))
            decode.return_value.stdout=preroll.tobytes()
            self.assertEqual(vision.loop_bounds("fixture",2,4)[1],4)

    def test_deployment_logo(self):
        folder = self.root / "branding"
        folder.mkdir()
        path = folder / "logo.png"
        with self.client() as fresh:
            original = fresh.get("/brand")
            self.assertEqual(original.headers["content-type"], "image/svg+xml")
            path.write_text("<svg/>")
            self.assertEqual(fresh.get("/brand").content, original.content)
            Image.new("RGBA", (64, 64), "purple").save(path)
            self.assertEqual(fresh.get("/brand").content, path.read_bytes())
            self.assertEqual(fresh.get("/branding/logo.png").status_code, 404)
            with patch.object(server, "WORKSTATION", True), patch.object(server, "DATA", self.root/"workstation"):
                self.assertEqual(fresh.get("/brand").content, path.read_bytes())
            Image.new("RGB", (2049, 1)).save(path)
            self.assertEqual(fresh.get("/brand").content, original.content)

    def test_workstation_without_an_account(self):
        with patch.object(server, "ORIGIN", "https://example.org"), self.assertRaises(ValueError):
            server.workstation()
        with patch.object(server, "WORKSTATION", False), patch.object(server, "DATA", self.root), \
                patch.object(reels, "DATA", self.root):
            server.workstation()
            with self.client() as local:
                gallery = local.get("/api/gallery").json()
                self.assertTrue(gallery["workstation"])
                self.assertFalse(gallery["first"])
                self.assertFalse(local.cookies)
                for headers in [{"host": "elsewhere"}, {"forwarded": "for=unknown"},
                                {"x-forwarded-host": "localhost"}, {"sec-fetch-site": "cross-site"},
                                {"origin": "http://localhost:9000"}]:
                    self.assertEqual(local.get("/api/gallery", headers=headers).status_code, 403)
                with TestClient(server.app, base_url="http://localhost", client=("192.0.2.1", 1)) as remote:
                    self.assertEqual(remote.get("/api/gallery").status_code, 403)
                self.assertEqual(self.join(local, "Stranger").status_code, 404)
                self.assertEqual(local.post("/api/invite", json={}).status_code, 404)
                pick = local.post("/api/search", json={"kind": "Movies", "query": "tiny"}).json()["items"][0]
                edit = dict(kind="Movies", source=pick["id"], start=.5, end=1.9, title="Morning",
                            caption="Coffee", request_id="e"*32)
                self.assertEqual(local.post("/api/render", json=dict(edit, shared=True)).status_code, 400)
                key = local.post("/api/render", json=edit).json()["id"]
                self.assertEqual(local.post("/api/share/"+key, json={"enabled": True}).status_code, 404)
                self.assertEqual(local.post("/api/heart/"+key, json={"enabled": True}).status_code, 200)
                with server.db() as con:
                    self.assertEqual(con.execute("SELECT count(*) FROM users").fetchone()[0], 0)
                    con.execute("DELETE FROM gifs")
            with self.client() as fresh:
                saved = fresh.get("/api/gallery").json()["items"][0]
                self.assertTrue(saved["mine"] and saved["favorite"])
                self.assertEqual(fresh.get("/g/"+key).content[:3], b"GIF")
        self.assertEqual(self.owner.get("/g/"+key).status_code, 404)
        self.assertEqual(self.owner.get("/api/gallery").json()["name"], "Owner")

    def test_local_file_copy(self):
        headers = {"origin": "http://localhost"}
        with patch("file_clipboard.available", return_value=True), patch("file_clipboard.put_file") as put:
            self.assertFalse(self.owner.get("/api/gallery").json()["file_copy"])
            self.assertEqual(self.owner.post("/api/copy/example_unknown", headers=headers, json={}).status_code, 404)
            with patch.object(server, "WORKSTATION", True):
                path = self.root / "examples" / "Sample.gif"
                Image.new("RGB", (101, 81), "red").save(path, save_all=True, duration=[300, 700], loop=0,
                    append_images=[Image.new("RGB", (101, 81), "green")])
                with patch("server.deployment_root", return_value=self.root):
                    key = next(iter(server.examples()))
                    url = "/api/copy/" + key
                    self.assertTrue(self.owner.get("/api/gallery").json()["file_copy"])
                    self.assertEqual(self.owner.post(url, json={}).status_code, 403)
                    self.assertEqual(self.owner.post(url, json={}, headers={"origin":"https://elsewhere"}).status_code, 403)
                    self.assertEqual(self.owner.post(url + "x", json={}, headers=headers).status_code, 404)
                    with reels.work:
                        self.assertEqual(self.owner.post(url, json={}, headers=headers).status_code, 409)
                    put.assert_not_called()
                    self.assertEqual(self.owner.post(url, json={}, headers=headers).json(), {"copied": True})
                    staged = put.call_args.args[0]
                    self.assertNotEqual(path, staged)
                    self.assertEqual(path.read_bytes(), staged.read_bytes())
                    put.side_effect = OSError("private path")
                    failed = self.owner.post(url, json={}, headers=headers)
                    self.assertEqual(failed.status_code, 503)
                    self.assertNotIn("private path", failed.text)
                    self.assertEqual(list(staged.parent.iterdir()), [staged])
                    put.side_effect = None
                    self.assertEqual(self.owner.post(url+"?format=avi", json={}, headers=headers).status_code, 422)
                    self.assertEqual(self.owner.post(url+"?format=mp4", json={}, headers=headers).status_code, 200)
                    self.assertFalse(staged.exists())
                    staged = put.call_args.args[0]
                    self.assertEqual(staged.suffix, ".mp4")
                    video = self.owner.post("/api/video/"+key, json={})
                    self.assertEqual(video.content, staged.read_bytes())
                    streams = json.loads(subprocess.check_output([
                        "ffprobe", "-v", "error", "-show_streams", "-of", "json", str(staged)
                    ]))["streams"]
                    self.assertEqual(len(streams), 1)
                    stream = streams[0]
                    self.assertEqual(stream["codec_name"], "h264")
                    self.assertEqual(stream["pix_fmt"], "yuv420p")
                    self.assertEqual((stream["width"], stream["height"]), (102, 82))
                    self.assertAlmostEqual(float(stream["duration"]), 1, delta=.04)
                    with patch("server.subprocess.run", side_effect=subprocess.TimeoutExpired("ffmpeg", 25)):
                        self.assertEqual(self.owner.post(url+"?format=mp4", json={}, headers=headers).status_code, 503)
                    self.assertEqual(list(staged.parent.iterdir()), [staged])
                    file_clipboard.clean(staged.parent, removed=key)
                    self.assertFalse(staged.exists())
                    self.assertTrue(path.exists())

    def test_dialogue_timing(self):
        import json
        pick = self.select_source()
        lines = [{"start": .1, "end": .8, "text": "Who?"},
                 {"start": 1.1, "end": 1.85, "text": "You."}]
        edit = dict(**pick, start=.5, end=2.5, title="Retort", lines=lines, request_id="f"*32)
        for changes in [{"lines": lines[::-1]}, {"end": 1}, {"caption": "overlap"}, {"subtitles": True}]:
            self.assertEqual(self.owner.post("/api/preview", json={**edit, **changes}).status_code, 422)
        self.assertEqual(self.owner.post("/api/render", json=edit).status_code, 200)
        receipt = json.loads(next(self.root.glob("people/*/exports/*/receipt.json")).read_text())
        cues = receipt["plan"]["cues"]
        self.assertEqual([(c["start"], c["end"]) for c in cues], [(.6, 1.3), (1.6, 2.35)])
        self.assertEqual(self.owner.get("/api/gallery").json()["items"][0]["caption"], "Who? You.")

    def test_curated_examples(self):
        self.assertEqual(self.owner.get("/api/gallery").json()["items"], [])
        examples = self.root / "examples"
        (examples / "ignore.gif").write_text("invalid")
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(self.clip), "-t", "0.6",
                        str(examples / "Review.gif")], check=True)
        (examples / "Review.json").write_text('{"film":"Tiny Reel","caption":"Word","private":"no"}')
        items = self.owner.get("/api/gallery").json()["items"]
        self.assertEqual((items[0]["by"],items[0]["caption"]), ("Tiny Reel", "Word"))
        self.assertTrue(self.guest.get("/api/gallery").json()["items"][0]["shared"])
        self.assertNotIn("private", items[0])
        self.assertEqual([item["title"] for item in items], ["Review"])
        link = "/g/" + items[0]["id"]
        self.assertEqual(self.guest.get(link).content[:3], b"GIF")
        self.guest.post("/api/logout", json={})
        self.assertEqual(self.guest.get(link).status_code, 404)
        self.assertEqual(self.owner.get("/g/loop0").status_code, 404)

    def test_scope(self):
        self.assertEqual(self.guest.post("/api/invite", json={}).status_code, 403)
        self.assertEqual(self.owner.post("/api/invite", headers={"origin": "https://example.org"},
                                         json={}).status_code, 403)
        self.assertEqual(self.owner.get("/api/gallery", headers={"host": "example.org"}).status_code, 403)
        self.assertEqual(self.owner.post("/api/search", json={"kind": "../", "query": "x"}).status_code, 422)
        clue = dict(**self.select_source(), request_id="b"*32, query="Find a cup", consent=True)
        with patch.dict(os.environ, {"TROOP_CHATGPT_MODEL": "test-model"}):
            self.assertEqual(self.guest.post("/api/find", json=clue).status_code, 403)
            with patch.object(reels.Outtake, "find", return_value={"id": "finding_"+"a"*64,
                              "candidates": []}) as find:
                self.assertEqual(self.owner.post("/api/find", json=clue).status_code, 200)
                request, grant = find.call_args.args
                self.assertEqual(request["source_ids"], [clue["source"]])
                self.assertEqual(grant["provider"], "openai-chatgpt")
                self.assertFalse(grant["allow_frames"])
                self.assertEqual(grant["max_frames"], 0)
                self.assertEqual(self.owner.post("/api/find", json={**clue,"consent": False}).status_code, 403)
                find.assert_called_once()
            with patch.dict(os.environ, {"TROOP_GEMINI_MODEL":"sample", "GOOGLE_API_KEY":"fake"}):
                self.assertEqual(self.guest.get("/api/gallery").json()["provider"], "gemini")
                self.assertEqual(self.owner.get("/api/gallery").json()["provider"], "openai-chatgpt")

    def test_amplifier_reuse(self):
        from amplifier_agent_cli import provider_sources
        legacy = self.root / "old.json"
        current = self.root / "new.json"
        legacy.write_text('{"access_token": "test-only"}')
        with (patch.object(provider_sources, "legacy_oauth_token_path", return_value=legacy),
              patch.object(provider_sources, "oauth_token_path", return_value=current)):
            tool = reels.library("host", "archive")
            self.assertFalse(tool.preferences()["credentials"]["openai-chatgpt"])
            self.assertTrue(server.existing_login(tool))
            self.assertTrue(legacy.is_file())
            self.assertTrue(tool.preferences()["credentials"]["openai-chatgpt"])
            self.assertTrue(server.existing_login(tool))
        self.assertFalse((self.root / "owner-model.txt").exists())

    def test_saved_youtube_word_reopens_after_cache_expiry(self):
        with server.db() as db:
            uid = db.execute("SELECT uid FROM users WHERE owner=1").fetchone()["uid"]
        tool = reels.library(uid, "youtube")
        folder = self.root / "people" / uid / "imports" / ("a" * 32)
        folder.mkdir()
        clip = folder / "clip.mp4"
        shutil.copyfile(self.clip, clip)
        media = dict(kind="youtube", source=reels.resolve(tool, folder, clip.name))
        base = tool.plan(str(clip), 0, 1, format="gif")
        # Geometry is tested against moving footage in Outtake. This checks the
        # gallery's independent ownership, cache and version boundaries.
        sample = dict(x=.5, y=.4, width=.16, height=.07, angle=0)
        tracked = tool.revise(base, {"surface_text": dict(source_sha256=base.source.sha256,
                              original="Door", text="neuralese",
                              samples=[dict(time=0, **sample), dict(time=.25, **sample)])})
        edit = dict(**media, start=0, end=1, title="Secret word", surface_plan=tracked.id,
                    request_id="f"*32, shared=True)
        key = self.owner.post("/api/render", json=edit).json()["id"]
        receipt = tool.artifact(key)
        self.assertEqual(receipt["plan"]["profile"], "editing")
        self.assertEqual(float(receipt["frame_rate"]), 12)
        expired = time.time() - reels.WEEK - 1
        os.utime(clip, (expired, expired))
        reels.expire()
        self.assertTrue(clip.exists(), (str(clip), tool.artifact(key)["plan"]["source"]["path"]))
        reopened = self.owner.post("/api/remix/"+key, json={}).json()
        self.assertFalse(reopened["flattened"], (reopened,tool.artifact(key)["plan"]["source"]["path"]))
        self.assertEqual(tool.get_plan(reopened["surface_plan"]).surface_text, tracked.surface_text)
        guest = self.guest.post("/api/remix/"+key, json={}).json()
        self.assertTrue(guest["flattened"])
        self.assertFalse(guest.get("surface_plan"))
        self.owner.post("/api/share/"+key, json={"enabled":False})
        self.assertEqual(self.owner.post("/api/delete/"+key,json={"scope":"private","confirm":True}).status_code, 200)
        reels.expire()
        self.assertFalse(clip.exists())

    def test_youtube_cache(self):
        data = {"url": "https://youtu.be/abcdefghijk?other=xyz", "start": 15}
        for bad in ("file:///x", "https://youtube.com.example.org/watch?v=abcdefghijk",
                    "https://youtube.com@localhost/watch?v=abcdefghijk", "https://youtu.be/../../"):
            self.assertEqual(self.owner.post("/api/import", json={**data,"url": bad}).status_code, 400)
        calls = []
        run = subprocess.run
        def fake_download(args, **kwargs):
            if args[0] != "yt-dlp":
                return run(args, **kwargs)
            calls.append(args)
            shutil.copyfile(self.clip, Path(kwargs["cwd"])/"part.mp4")
        with patch("reels.subprocess.run", side_effect=fake_download):
            first = self.owner.post("/api/import", json=data).json()
            self.assertEqual(first, self.owner.post("/api/import", json=data).json())
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0][-1], "https://www.youtube.com/watch?v=abcdefghijk")
            self.assertIn("*15-35", calls[0])
        turn = server.Turn(query="Find the costume change")
        tools = gallery_tools.GalleryTools(turn, {"uid": "test"})
        with self.assertRaises(server.HTTPException):
            tools.invoke("choose_youtube", {"start": 8, "end": 11})
        tools.youtube_excerpt = (first["id"], "Public clip", 7, 6)
        tools.invoke("choose_youtube", {"start": 8, "end": 11})
        pick = tools.result["matches"]["ready"][0]
        self.assertEqual((pick["start"], pick["end"], pick["silent"]), (1, 4, True))
        self.assertEqual(turn.media.source, first["id"])
        tools.invoke("trim_preview", {"start": .5, "end": 2})
        self.assertEqual((turn.cut.start,turn.cut.end), (1.5,3))
        with self.assertRaises(server.HTTPException):
            tools.invoke("trim_preview", {"start": 0, "end": 2})
        with self.assertRaises(server.HTTPException):
            tools.invoke("choose_youtube", {"start": 5, "end": 10})
        self.assertEqual(self.guest.get("/api/imports").json(), [])
        self.assertEqual(self.owner.get("/api/imports").json()[0]["id"], first["id"])
        edit = dict(source=first["id"], kind="youtube", start=0, end=1, title="Import",
                    request_id="c"*32)
        key = self.owner.post("/api/render", json=edit).json()["id"]
        self.owner.post("/api/share/"+key, json={"enabled": True})
        self.assertEqual(self.owner.post("/api/remix/"+key, json={}).json()["kind"], "youtube")
        other = self.guest.post("/api/remix/"+key, json={}).json()
        self.assertEqual(other["kind"], "gif")
        self.assertLess(other["duration"], 1.2)
        clip = next(self.root.glob("people/*/imports/*/clip.mp4"))
        expired = time.time()-reels.WEEK-1
        os.utime(clip, (expired, expired))
        self.assertEqual(self.owner.get("/api/imports").json(), [])
        self.assertFalse(clip.exists())
        self.assertEqual(self.owner.get("/g/"+key).status_code, 200)
        self.assertTrue(self.owner.post("/api/remix/"+key, json={}).json()["flattened"])

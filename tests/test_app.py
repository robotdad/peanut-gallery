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

    def test_idea_search_without_a_title(self):
        with patch("ideas.codex_brief") as model:
            self.assertEqual(self.guest.post("/api/chat", json=dict(query="hi", provider="codex")).status_code, 403)
            self.assertEqual(self.owner.post("/api/chat", json=dict(query="Coffee")).status_code, 503)
            model.assert_not_called()
        with patch("server.complete", return_value=versions.Change(brief=ideas.Brief(specific=True,
                pitches=[ideas.Pitch(title="", scene="dialogue", quotes=["Coffee"], captions=[""])]))):
            response = self.owner.post("/api/chat", json=dict(query="I forget the film", provider="codex"))
        self.assertNotIn(str(self.root), response.text)
        hit = response.json()["matches"]["ready"][0]
        self.assertEqual((hit["quote"], hit["start"], hit["end"]), ("Coffee, please", .15, 2.45))
        still = dict(kind=hit["kind"], source=hit["source"], at=hit["start"]+.4)
        self.assertEqual(self.owner.post("/api/still", json=still).content[:2], bytes.fromhex("ffd8"))
        self.assertEqual(self.guest.post("/api/still", json=still).status_code, 422)
        self.assertEqual(self.owner.post("/api/still", json=dict(still, kind="youtube")).status_code, 422)
        self.assertEqual(self.owner.post("/api/chat", json={"query":"  "}).status_code, 422)
        self.assertFalse(self.owner.get("/api/gallery").json()["items"])

    def test_pitch_grounding_replacement_and_provider_boundary(self):
        general = ideas.Brief(specific=False, pitches=[
            ideas.Pitch(title="Something absent", scene="A dramatic refusal", captions=["Nope"])],
            reactions=[ideas.Pitch(title="", scene="A tired request", quotes=["coffee"],
                                   captions=["Before my first dependency", "Make it a double"])])
        specific = ideas.Brief(specific=True, pitches=[
            ideas.Pitch(title="Star Trek II", scene="A shout", quotes=["Khan"], captions=["Patch!!!"])])
        with patch.object(server, "WORKSTATION", True), patch.object(server, "CODEX_IDEAS", True), \
                patch("server.shutil.which", return_value="codex.exe"), \
                patch("ideas.codex_brief", side_effect=[versions.Change(brief=general), versions.Change(brief=specific), RuntimeError("private detail")]) as model:
            data = dict(query="I need a package", provider="codex")
            result = self.owner.post("/api/chat", json=data).json()["matches"]
            self.assertEqual(model.call_args.args[0]["instruction"], data["query"])
            self.assertEqual(result["ready"][0]["captions"], general.reactions[0].captions)
            self.assertEqual(result["ready"][0]["quote"], "Coffee, please")
            wrong = self.owner.post("/api/chat", json=dict(query="Kirk yelling Patch!!!", provider="codex")).json()["matches"]
            self.assertFalse(wrong["ready"] or wrong["leads"])
            self.assertEqual(wrong["missing"][0]["captions"], ["Patch!!!"])
            self.assertNotIn("start", wrong["missing"][0])
            failed = self.owner.post("/api/chat", json=dict(query="Coffee", provider="codex"))
            self.assertNotIn("private detail", failed.text)
            self.assertEqual(failed.status_code, 503)
            self.assertNotIn("matches", failed.json())
        self.assertNotEqual(server.idea_provider({"owner":False}), "codex")
        with self.assertRaises(ValueError):
            ideas.parse('{"specific":true,"pitches":[]}')

    def test_described_versions(self):
        edit = dict(**self.select_source(), start=.2, end=2.9, title="Private",
                    lines=[dict(start=.2, end=1, text="Coffee?"), dict(start=1.2, end=2.6, text="Yes!")],
                    request_id="e"*32)
        key = self.owner.post("/api/render", json=edit).json()["id"]
        url = "/api/chat/" + key
        data = dict(cut=versions.Cut(**{k: edit[k] for k in ("start", "end", "lines")}).model_dump(),
                    duration=3, flattened=False, query='Change just the second line to “Tea!”')
        self.assertEqual(self.guest.post(url, json=data).status_code, 404)
        self.assertEqual(self.owner.post(url, json=data).status_code, 503)
        with patch("server.complete", side_effect=[
                versions.Change(lines=[edit["lines"][0],dict(start=1.2,end=2.6,text="Tea!")]),
                versions.Change(start_shift=.5)]) as model:
            result = self.owner.post(url, json=data).json()["cut"]
            self.assertEqual(result["lines"], [edit["lines"][0], dict(start=1.2, end=2.6, text="Tea!")])
            data.update(cut=result, query="Trim half a second off the start")
            result = self.owner.post(url, json=data).json()["cut"]
            self.assertEqual(model.call_count,2)
        self.assertEqual(result["start"], .7)
        self.assertEqual(result["lines"], [dict(start=0, end=.5, text="Coffee?"),
                                           dict(start=.7, end=2.1, text="Tea!")])
        data.update(cut=result, query="Make this a joke about IT")
        self.assertEqual(self.owner.post(url, json=data).status_code, 503)
        data.update(provider="codex")
        self.assertEqual(self.owner.post(url, json=data).status_code, 403)
        with patch("server.idea_provider", return_value="codex"), patch("ideas.codex_brief") as provider:
            provider.return_value = versions.Change(caption="Access decaf.", position="top", end_shift=-.25)
            updated = self.owner.post(url, json=data).json()["cut"]
            payload, prompt, schema = provider.call_args.args
            self.assertEqual(set(payload), {"instruction", "earlier_messages", "seconds", "available_before", "available_after",
                                            "caption", "lines", "position", "subtitles", "flattened", "scenes", "unresolved"})
            self.assertEqual(payload["lines"], result["lines"])
            self.assertEqual((updated["caption"], updated["position"], updated["lines"], updated["end"]),
                             ("Access decaf.", "top", [], 2.65))
            self.assertEqual(self.owner.post("/api/preview", json={**edit, **updated}).content[:3], b"GIF")
            for malicious in ['{"shared":true}', '{"source":"bad"}', '{"end_shift":100}']:
                with self.assertRaises(ValueError):
                    ideas.parse(malicious, schema)
            provider.return_value = versions.Change(start_shift=-1)
            self.assertEqual(self.owner.post(url, json=data).status_code, 422)
            provider.side_effect = RuntimeError("secret")
            failed = self.owner.post(url, json=data)
            self.assertEqual(failed.status_code, 503)
            self.assertNotIn("secret", failed.text)
        self.assertEqual(len(self.owner.get("/api/gallery").json()["items"]), 1)

    def test_chat_visual_edit_and_history(self):
        pick = self.select_source()
        data = dict(query="Cut the car, we don't need that.", provider="codex", media=pick,
                    cut=dict(start=0, end=3, caption="Original"), duration=3, flattened=False)
        with patch("vision.locate", return_value=(0, -.5)) as locate, patch("ideas.codex_brief") as model:
            model.return_value = versions.Change(remove_shot="the car")
            with patch("server.idea_provider", return_value="codex"):
                result = self.owner.post("/api/chat", json=data).json()["cut"]
            self.assertEqual(result["end"], 2.5)
            self.assertEqual(result["caption"], "Original")
            self.assertEqual(locate.call_args.args[2:], ("the car", True))
            model.assert_called_once()
            self.assertEqual(self.guest.post("/api/chat", json=data).status_code, 403)
            locate.assert_called_once()
            with patch("server.idea_provider", return_value="codex"):
                model.return_value = versions.Change(suggestions=["Got milk?", "Where’s IT?"])
                data.update(query="Give me two more ideas", history=["Package manager jokes"])
                result = self.owner.post("/api/chat", json=data).json()
                self.assertEqual(result["suggestions"], ["Got milk?", "Where’s IT?"])
                self.assertEqual(model.call_args.args[0]["earlier_messages"], data["history"])
                self.assertNotIn(pick["source"], str(model.call_args.args))

    def test_visual_trim_at_a_specific_edge(self):
        data = dict(query="cut the car at the end", media=self.select_source(),
                    cut=dict(start=.1, end=2.417, caption="A reaction"), duration=3, flattened=False)
        with patch("vision.locate", return_value=(0, -.917)) as locate, patch("server.complete", return_value=versions.Change(remove_shot="the car",shot_edge="end")) as model:
            result = self.owner.post("/api/chat", json=data)
            self.assertEqual(result.status_code, 200)
            self.assertEqual(locate.call_args.args[2:], ("the car", True))
            self.assertEqual(locate.call_args.kwargs, {"edge": "end"})
            cut = result.json()["cut"]
            self.assertEqual((cut["start"], cut["end"], cut["caption"]), (.1, 1.5, "A reaction"))
            model.assert_called_once()
            self.assertEqual(model.call_args.args[2]["instruction"],data["query"])
        ranges = [(0,28), (28,47)]
        self.assertEqual(vision.edge_shot(ranges, [.25,.24], "end"), (28,47))
        self.assertEqual(vision.edge_shot(ranges, [.24,.25], "start"), (0,28))
        with self.assertRaises(server.HTTPException):
            vision.edge_shot(ranges, [.28,.19], "end")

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

    def test_youtube_cache(self):
        data = {"url": "https://youtu.be/abcdefghijk?other=xyz", "start": 15, "permitted": True}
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

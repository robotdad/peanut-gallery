"""One-shot host companion. All executable paths and deployment inputs are host-owned."""
import argparse
import fcntl
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import tempfile
import time
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

REPO = "@REPO@"
API = "https://api.github.com/repos/" + REPO + "/releases?per_page=100"
VERSION = re.compile(r"v(\d{1,6})\.(\d{1,6})\.(\d{1,6})(?:-preview\.(\d{1,6}))?")
ACTIONS = ("manual", "stable", "preview", "rollback", "check", "install")


def version(tag):
    match = VERSION.fullmatch(tag)
    if not match:
        return (-1,)
    major, minor, patch, pre = match.groups()
    return (int(major), int(minor), int(patch), int(pre is None), int(pre or 0))


def latest(releases, channel):
    choices = []
    for release in releases:
        tag = release["tag_name"]
        if release["draft"] or version(tag) == (-1,):
            continue
        if release["prerelease"] != ("-preview." in tag):
            continue
        if channel == "stable" and release["prerelease"]:
            continue
        if not {"app.json", "app.json.sig"} <= {a["name"] for a in release["assets"]}:
            continue
        choices.append({"version":tag, "notes":(release.get("body") or "")[:4000]})
    return max(choices, key=lambda x: version(x["version"]), default=None)


def download(url, limit):
    with urlopen(Request(url, headers={"User-Agent":"House-Apps-Updater"}), timeout=25) as r:
        if urlsplit(r.url).scheme != "https":
            raise ValueError("HTTPS required")
        data = r.read(limit + 1)
        if len(data) > limit:
            raise ValueError("Release exceeds limit")
        return data


def run(*args, **kwargs):
    return subprocess.run(args, check=True, timeout=kwargs.pop("timeout", 120),
                          stdout=subprocess.PIPE, **kwargs).stdout.decode().strip()


def write(path, value):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value))
    temp.replace(path)


def image_id(name):
    result = run("docker", "image", "inspect", "--format", "{{.Id}}", name)
    if not re.fullmatch("sha256:[0-9a-f]{64}", result):
        raise ValueError("Unknown image")
    return result


class Manager:
    def __init__(self, base):
        self.base = base
        self.config = json.loads((base / "host.json").read_text())
        self.local = Path(self.config["local"])
        self.project = self.config["project"]
        self.status = base / "status.json"
        self.state = json.loads(self.status.read_text())
        self.gate = base / "updating"
        self.origin = json.loads((self.local / "app.json").read_text())["origin"]

    def save(self, **changes):
        self.state.update(changes)
        write(self.status, self.state)

    def event(self, message, **changes):
        record = {"time":int(time.time()), "message":message}
        self.save(history=([record] + self.state["history"])[:30], phase=message, **changes)

    def build(self, tag):
        if not VERSION.fullmatch(tag):
            raise ValueError("Invalid tag")
        url = "https://github.com/" + REPO + "/releases/download/" + tag + "/app.json"
        local = self.base / "seed" / tag / "app.json"
        raw = local.read_bytes() if local.is_file() else download(url, 6_000_000)
        with tempfile.TemporaryDirectory(dir=self.base) as tmp:
            work = Path(tmp)
            sig = work / "signature"
            sig.write_bytes(local.with_suffix(".json.sig").read_bytes() if local.is_file() else download(url + ".sig", 16384))
            run("ssh-keygen", "-Y", "verify", "-f", self.base / "signers", "-I", "release",
                "-n", "@APP@", "-s", sig, input=raw)
            payload = json.loads(raw)
            if payload["version"] != tag or payload["schema"] != 1:
                raise ValueError("Incompatible update")
            if payload.get("application") != "@APP@" or not re.fullmatch("[a-f0-9]{40}",payload["commit"]):
                raise ValueError("Unexpected application")
            files = payload["files"]
            allow = (self.base / "Dockerfile.dockerignore").read_text().splitlines()
            if set(files) != {name[1:] for name in allow if name.startswith("!")}:
                raise ValueError("Review changed build inputs on host")
            context = work / "context"
            context.mkdir()
            shutil.copyfile(self.base / "Dockerfile", context / "Dockerfile")
            for name, content in files.items():
                path = context / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content.encode())
            # A systemd umask may be stricter than a developer shell. Only
            # signed public sources go into the private build context.
            for path in context.rglob("*"):
                path.chmod(0o755 if path.is_dir() else 0o644)
            self.save(phase="Building " + tag)
            label = self.project + "-release:" + tag
            run("docker", "build", "--network=default", "-t", label, context, timeout=900)
            image = image_id(label)
            self.save(phase="Testing " + tag)
            # Load the real entrypoint and UI as the service UID, with no
            # production mounts, permissions or network.
            run("docker", "run", "--rm", "--network=none", "--read-only", "--cap-drop=ALL",
                "--security-opt=no-new-privileges", "--user=@APP_UID@:@WEB_UID@", "--pids-limit=96",
                "--memory=2g", "--tmpfs=/tmp:size=64m,mode=1777", "--entrypoint=python",
                image, "-B", "-c", self.config["preflight"], timeout=180)
            return {"version":tag, "image":image, "commit":payload["commit"]}

    def probe(self):
        sock = self.local / "sockets/app.sock"
        host = urlsplit(self.origin).netloc
        with socket.socket(socket.AF_UNIX) as conn:
            conn.settimeout(3)
            conn.connect(str(sock))
            conn.sendall(f"GET /_house/health HTTP/1.0\r\nHost: {host}\r\n\r\n".encode())
            response = http.client.HTTPResponse(conn)
            response.begin()
            status = json.loads(response.read(4096))
            if response.status != 200 or status.get("ready") is not True:
                raise RuntimeError("Application is not ready")
            return status["active"] is not False

    def active(self):
        return self.probe()

    def apply(self, release):
        image = release["image"]
        if image_id(image) != image:
            raise ValueError("Missing local image")
        # The local compose file fixes every mount, capability and identity.
        env = dict(os.environ, APP_IMAGE=image)
        run("docker", "compose", "-p", self.project, "-f", self.base / "compose.yaml",
            "up", "-d", "--no-build", "--pull", "never", "--force-recreate", "app", env=env)
        self.healthy(image)

    def healthy(self, image):
        for _ in range(90):
            try:
                self.probe()
                if self.live_image() == image:
                    return
            except (OSError, http.client.HTTPException, ValueError, RuntimeError, KeyError):
                pass
            time.sleep(1)
        raise RuntimeError("Application failed health check")

    def restore(self):
        old = self.state["current"]
        self.save(phase="Restoring " + old["version"], channel="manual")
        self.apply(old)
        self.event("Restored " + old["version"] + " after an unsuccessful switch",
                   pending=None, channel="manual")
        self.gate.unlink(missing_ok=True)

    def live_image(self):
        return run("docker", "inspect", "--format", "{{.Image}}", self.project + "-app-1")

    def switch(self, candidate, rollback=False):
        old = self.state["current"]
        if self.active():
            self.save(phase="Waiting for jobs to finish", nextCheck=0)
            return
        if self.live_image() != old["image"]:
            raise RuntimeError("Running image changed outside updater")
        self.gate.touch()
        try:
            # Refuse new requests while existing requests drain.
            time.sleep(2)
            if self.active():
                self.save(phase="Waiting for app requests", nextCheck=0)
                return
            self.save(pending=candidate, phase="Switching to " + candidate["version"])
            try:
                self.apply(candidate)
            except Exception:
                self.restore()
                return
            self.event(("Rolled back to " if rollback else "Installed ") + candidate["version"],
                       current=candidate, previous=old, pending=None, available=None,
                       channel="manual" if rollback else self.state["channel"])
        finally:
            if not self.state.get("pending"):
                self.gate.unlink(missing_ok=True)

    def tick(self, action=None):
        state = self.state
        if state.get("pending"):
            self.restore()
            return
        self.gate.unlink(missing_ok=True)
        if action in ("manual", "stable", "preview"):
            self.event("Channel changed to " + action, channel=action, nextCheck=0, available=None)
        if action == "rollback":
            if state.get("previous"):
                self.switch(state["previous"], True)
            return
        if not action and time.time() < state["nextCheck"]:
            return
        self.save(phase="Checking GitHub", nextCheck=int(time.time()) + 900)
        choice = latest(json.loads(download(API, 4_000_000)), state["channel"])
        if choice and version(choice["version"]) <= version(state["current"]["version"]):
            choice = None
        self.save(available=choice, checked=int(time.time()),
                  phase="Update available" if choice else "Up to date")
        if not choice or action == "check" or (state["channel"] == "manual" and action != "install"):
            return
        self.save(phase="Verifying " + choice["version"])
        candidate = self.build(choice["version"])
        self.switch(candidate)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("base", type=Path)
    parser.add_argument("--bootstrap", help="Install the first signed release on an empty host")
    args = parser.parse_args()
    with (args.base / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        manager = Manager(args.base)
        if args.bootstrap:
            if manager.state.get("current"):
                raise ValueError("Already initialized")
            candidate = manager.build(args.bootstrap)
            manager.apply(candidate)
            manager.event("Installed " + candidate["version"], current=candidate)
            manager.gate.unlink(missing_ok=True)
            return
        action = None
        for name in ACTIONS:
            try:
                # Never open or execute anything supplied by the web service.
                (manager.local / "login" / ("update." + name)).unlink()
                action = name
                break
            except FileNotFoundError:
                pass
        try:
            manager.tick(action)
        except Exception as exc:
            phase = manager.state.get("phase", "Startup")
            manager.event("Update failed during " + phase[:64] + " (" + type(exc).__name__ + ")",
                          nextCheck=int(time.time()) + 900)
            raise


if __name__ == "__main__":
    main()

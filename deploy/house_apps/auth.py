"""Per-application NAS login and session broker for nginx auth_request."""
import hashlib
import pwd
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import socket
import sqlite3
import sys
import time
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE / "libs"), str(HERE)]
import nas
from webauthn import (generate_registration_options, generate_authentication_options,
                      verify_registration_response, verify_authentication_response,
                      options_to_json, base64url_to_bytes)
from webauthn.helpers.structs import (AuthenticatorSelectionCriteria, ResidentKeyRequirement,
                                      UserVerificationRequirement, PublicKeyCredentialDescriptor)

SESSION = "__Host-@APP@"
DEVICE = "__Host-@APP@-device"
FLOW = "__Host-@APP@-flow"
MONTH = 30 * 86400
UV = UserVerificationRequirement.REQUIRED
STATE = Path("/run/@APP@-auth-state")


def digest(text):
    return hashlib.sha256(text.encode()).digest()


def require(condition):
    if not condition:
        raise ValueError("Denied")


class Auth:
    def __init__(self, config, path):
        self.origin = config["origin"]
        url = urlsplit(self.origin)
        require(url.scheme == "https" and self.origin == "https://" + url.netloc)
        self.host, self.rp = url.netloc, url.hostname
        self.accounts = config["accounts"]
        self.title = config["title"]
        self.uids = config["uids"]
        self.sessions, self.codes = {}, {}
        require(all(re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,47}", key) for key in self.accounts))
        require(len(set(self.uids.values())) == len(self.accounts))
        for key in self.accounts:
            self.check_account(key)
        require(all(re.fullmatch(r"[A-Za-z0-9_-]+", name) for name in self.accounts.values()))
        self.admins = frozenset(config.get("update_admins", []))
        require(self.admins <= self.accounts.keys())
        self.pin = config.get("certificate_sha256")
        self.db = sqlite3.connect(path, isolation_level=None)
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS users (name TEXT PRIMARY KEY, handle BLOB UNIQUE);
        CREATE TABLE IF NOT EXISTS keys (id BLOB PRIMARY KEY, name TEXT, pub BLOB, counter INTEGER, created INTEGER);
        CREATE TABLE IF NOT EXISTS devices (token BLOB PRIMARY KEY, name TEXT, expires INTEGER);
        """)
        self.flows, self.recent, self.failures = {}, {}, {}

    def check_account(self, key):
        require(self.uids[key] > 0 and pwd.getpwnam(self.accounts[key]).pw_uid == self.uids[key])

    def identify(self, session):
        user, expiry = self.sessions.get(digest(session), (None, 0))
        if expiry <= time.monotonic():
            return None
        self.check_account(user)
        return user

    def deliver(self, user):
        self.check_account(user)
        now = time.monotonic()
        if self.codes.get(user, (0,))[0] > now + 90:
            return
        code = "-".join("".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789")
                                for _ in range(4)) for _ in range(4))
        with socket.socket(socket.AF_UNIX) as peer:
            peer.settimeout(5)
            peer.connect("/run/@APP@-code-" + self.accounts[user] + ".sock")
            peer.sendall(code.encode("ascii"))
            require(peer.recv(1) == b"1")
        self.codes[user] = (now + 120, digest(code))

    def begin(self, user, session):
        if user:
            self.db.execute("INSERT OR IGNORE INTO users VALUES (?,?)", (user, secrets.token_bytes(32)))
            handle = self.db.execute("SELECT handle FROM users WHERE name=?", (user,)).fetchone()[0]
            keys = self.db.execute("SELECT id FROM keys WHERE name=?", (user,)).fetchall()
            require(len(keys) < 10)
            options = generate_registration_options(
                rp_id=self.rp, rp_name=self.title, user_name=user, user_id=handle,
                exclude_credentials=[PublicKeyCredentialDescriptor(id=k) for k, in keys],
                authenticator_selection=AuthenticatorSelectionCriteria(
                    resident_key=ResidentKeyRequirement.REQUIRED, user_verification=UV))
        else:
            options = generate_authentication_options(rp_id=self.rp, user_verification=UV)
        ticket = secrets.token_urlsafe(32)
        self.flows[digest(ticket)] = (time.monotonic()+120, user, digest(session), options.challenge)
        return json.loads(options_to_json(options)), ticket

    def finish(self, ticket, user, session, credential):
        limit, owner, binding, challenge = self.flows.pop(digest(ticket))
        require(limit > time.monotonic() and owner == user and binding == digest(session))
        args = dict(credential=credential, expected_challenge=challenge, expected_rp_id=self.rp,
                    expected_origin=self.origin, require_user_verification=True)
        raw_id = base64url_to_bytes(credential["rawId"])
        require(raw_id == base64url_to_bytes(credential["id"]))
        if user:
            verified = verify_registration_response(**args)
            self.db.execute("INSERT INTO keys VALUES (?,?,?,?,?)", (
                verified.credential_id, user, verified.credential_public_key, verified.sign_count, int(time.time())))
            return user
        owner, pub, counter, handle = self.db.execute(
            "SELECT name,pub,counter,handle FROM keys JOIN users USING(name) WHERE id=?", (raw_id,)).fetchone()
        require(owner in self.accounts and base64url_to_bytes(credential["response"]["userHandle"]) == handle)
        verified = verify_authentication_response(**args, credential_public_key=pub,
                                                  credential_current_sign_count=counter)
        self.db.execute("UPDATE keys SET counter=? WHERE id=?", (verified.new_sign_count, raw_id))
        return owner

    def process(self, action, body, cookies, output):
        def read(key):
            return cookies[key].value if key in cookies else ""

        def write(key, value, age):
            output.append(f"{key}={value}; Secure; HttpOnly; SameSite=Strict; Path=/; Max-Age={age}")

        now = time.monotonic()
        self.flows = {k:v for k,v in self.flows.items() if v[0] > now}
        self.recent = {k:v for k,v in self.recent.items() if v > now}
        session, device = read(SESSION), digest(read(DEVICE))
        db = self.db
        db.execute("DELETE FROM devices WHERE expires<=?", (int(time.time()),))
        if action in ("admin", "updates"):
            user = self.identify(session)
            if action == "admin":
                return {"updates":user in self.admins}
            require(user in self.admins)
            request = body.get("action")
            if request is not None:
                require(request in ("stable", "manual", "preview", "check", "install", "rollback"))
                flag = STATE / ("update." + request)
                try:
                    flag.touch(mode=0o600, exist_ok=False)
                except FileExistsError:
                    pass
            state = json.loads((HERE / "update/status.json").read_text())
            return {key:state.get(key) for key in (
                "channel", "phase", "current", "previous", "available", "history", "checked")}
        if action == "logout":
            db.execute("DELETE FROM devices WHERE token=?", (device,))
            self.recent.pop(digest(session), None)
            self.sessions.pop(digest(session), None)
            write(DEVICE, "", 0)
            write(SESSION, "", 0)
            return {}
        if action in ("resume", "status", "register", "save", "remove", "forget"):
            user = self.identify(session)
            if user and action in ("status", "resume"):
                keys = db.execute("SELECT rowid,created FROM keys WHERE name=? ORDER BY created", (user,)).fetchall()
                return dict(user=user, keys=keys, fresh=digest(session) in self.recent)
            if action != "resume":
                require(user)
                if action == "forget":
                    db.execute("DELETE FROM devices WHERE name=?", (user,))
                    write(DEVICE, "", 0)
                    return {}
                require(digest(session) in self.recent)
                if action == "remove":
                    db.execute("DELETE FROM keys WHERE name=? AND rowid=?", (user, int(body["id"])))
                    db.execute("DELETE FROM devices WHERE name=?", (user,))
                    write(DEVICE, "", 0)
                    return {}
                if action == "register":
                    options, ticket = self.begin(user, session)
                    write(FLOW, ticket, 120)
                    return options
                self.finish(read(FLOW), user, session, body["credential"])
                write(FLOW, "", 0)
                return {}
            row = db.execute("SELECT name,expires FROM devices WHERE token=?", (device,)).fetchone()
            if not row:
                return {}
            expected, expires = row
            require(expected in self.accounts)
        elif action == "options":
            options, ticket = self.begin(None, session)
            write(FLOW, ticket, 120)
            return options
        elif action == "passkey":
            expected = self.finish(read(FLOW), None, session, body["credential"])
            write(FLOW, "", 0)
        elif action == "password":
            expected = body["account"].strip().lower()
            require(self.pin and expected in self.accounts)
            failed = [t for t in self.failures.get(expected, []) if now-t < 900]
            require(len(failed) < 4)
            self.failures[expected] = failed + [now]
            require(nas.authenticate(self.accounts[expected], body["password"], self.pin))
            self.failures.pop(expected, None)
        elif action == "request":
            name = body["account"].strip().lower()
            if name in self.accounts:
                self.deliver(name)
            return {}
        elif action == "code":
            expected, code = body["account"].strip().lower(), body["code"]
            limit, hashed = self.codes.pop(expected)
            require(now < limit and secrets.compare_digest(hashed, digest(code.strip().upper())))
        else:
            raise ValueError("Unknown action")
        self.check_account(expected)
        user, token = expected, secrets.token_urlsafe(32)
        self.sessions = {k:v for k,v in self.sessions.items() if v[1] > now}
        self.sessions[digest(token)] = (user, now + 8*3600)
        write(SESSION, token, 8*3600)
        if action != "resume":
            self.recent[digest(token)] = now + 300
            expires = int(time.time()) + MONTH if body.get("remember") is True else 0
        db.execute("DELETE FROM devices WHERE token=?", (device,))
        if expires:
            new = secrets.token_urlsafe(32)
            db.execute("INSERT INTO devices VALUES (?,?,?)", (digest(new), user, expires))
            write(DEVICE, new, max(0, expires-int(time.time())))
        else:
            write(DEVICE, "", 0)
        if session and session != token:
            self.sessions.pop(digest(session), None)
        return dict(user=user, enrolled=bool(db.execute("SELECT 1 FROM keys WHERE name=?", (user,)).fetchone()))


class Endpoint(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        # Only the proxy's internal subrequest can reach this path.
        auth = self.server.auth
        try:
            require(self.path == "/verify" and self.headers.get_all("Host") == [auth.host])
            session = SimpleCookie(self.headers.get("Cookie",""))[SESSION].value
            user = auth.identify(session)
            require(user)
        except Exception:
            return self.send_error(401)
        self.send_response(204)
        self.send_header("X-House-User", user)
        self.end_headers()

    def do_POST(self):
        auth = self.server.auth
        if (self.headers.get_all("Origin") != [auth.origin] or self.headers.get_all("Host") != [auth.host]
                or self.headers.get_all("X-House") != ["1"]
                or self.headers.get_all("Content-Type") != ["application/json"]
                or not re.fullmatch("/auth/[a-z]+", self.path)):
            return self.send_error(403)
        output = []
        action = self.path[6:]
        try:
            length = int(self.headers["Content-Length"])
            require(0 < length <= 65536)
            body = json.loads(self.rfile.read(length))
            require(isinstance(body, dict))
            result = auth.process(action, body, SimpleCookie(self.headers.get("Cookie", "")), output)
        except Exception as exc:
            # No request data, assertion payloads, credentials or exception messages.
            print("Sign-in request declined", action, type(exc).__name__, file=sys.stderr)
            return self.send_error(401)
        data = json.dumps(result).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        for header in output:
            self.send_header("Set-Cookie", header)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class Local(HTTPServer):
    address_family = socket.AF_UNIX

    def get_request(self):
        conn, _ = self.socket.accept()
        conn.settimeout(10)
        return conn, ("localhost", 0)


if __name__ == "__main__":
    require(os.getuid() == int("@AUTH_UID@") and os.environ["LISTEN_PID"] == str(os.getpid())
            and os.environ.get("LISTEN_FDS") == "1")
    with Local("", Endpoint, bind_and_activate=False) as server:
        server.socket.close()
        server.socket = socket.socket(fileno=3)
        server.auth = Auth(json.loads((HERE / "auth.json").read_text()), STATE / "devices.db")
        server.serve_forever()

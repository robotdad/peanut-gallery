"""Run inside a rendered Linux deployment with synthetic accounts and no live state."""
from http.cookies import SimpleCookie
import json
import os
from pathlib import Path
import pwd
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent))
import auth
sys.path.insert(0, str(Path(__file__).parent / "update"))
import companion as updater


def verify():
    with tempfile.TemporaryDirectory() as tmp:
        user = pwd.getpwuid(os.getuid())
        config = dict(title="Demo",origin="https://demo.example.test:8888",accounts={"member":user.pw_name},
                      uids={"member":user.pw_uid},certificate_sha256="0"*64)
        broker = auth.Auth(config, Path(tmp)/"devices.db")
        cookies=SimpleCookie()
        def call(action, body=None):
            output=[]
            result=broker.process(action,body or {},cookies,output)
            for value in output:
                cookies.load(value)
            return result
        with patch.object(auth.nas,"authenticate",return_value=True):
            assert call("password",dict(account="member",password="synthetic",remember=True))["user"]=="member"
        assert call("admin")=={"updates":False}
        try:
            call("updates",dict(action="install"))
        except ValueError:
            pass
        else:
            raise AssertionError("Member could install updates")
        assert call("status")["fresh"]
        assert "challenge" in call("register")
        cookies.pop(auth.SESSION)
        assert call("resume")["user"]=="member"
        assert not call("status")["fresh"]
        token=cookies[auth.SESSION].value
        call("logout")
        assert not broker.identify(token) and call("resume")=={}
        broker.db.close()
        def release(tag):
            return dict(tag_name=tag,prerelease="preview" in tag,draft=False,
                        assets=[dict(name="app.json"),dict(name="app.json.sig")])
        feed=[release("v0.1.0"),release("v0.2.0-preview.1")]
        assert updater.latest(feed,"stable")["version"]=="v0.1.0"
        assert updater.latest(feed,"preview")["version"]=="v0.2.0-preview.1"
        manager=object.__new__(updater.Manager)
        manager.state={"current":{"image":"old","version":"v0.1.0"},"history":[]}
        manager.status=Path(tmp)/"status.json"
        manager.gate=Path(tmp)/"gate"
        manager.active=lambda:True
        manager.switch({"image":"ignored"})
        assert not manager.gate.exists()
        manager.live_image=lambda:"old"
        manager.active=lambda:False
        with patch.object(manager,"apply",side_effect=[RuntimeError("bad"),None]) as apply,patch("time.sleep"):
            try:
                manager.switch({"image":"bad","version":"v0.2.0"})
            except RuntimeError:
                pass
            assert apply.call_count==2 and apply.call_args.args[0]["image"]=="old"
            assert manager.state["channel"]=="manual" and not manager.gate.exists()
    print("Broker, device rotation, roles, channels, busy deferral and rollback passed")


if __name__=="__main__":
    verify()

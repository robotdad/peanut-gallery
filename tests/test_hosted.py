"""Exercise the hosted adapter without altering the development server."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from deploy.house_apps import install


class Hosted(unittest.TestCase):
    def test_web_listener(self):
        # RFC 5737 documentation network.
        config = dict(app="demo", origin="https://example.test", ip="192.0.2.1", lan="192.0.2.0/24")
        for suffix in ("", ":443", ":8443"):
            settings = install.web_settings(dict(config, origin=config["origin"] + suffix))
            host = "example.test:8443" if suffix == ":8443" else "example.test"
            self.assertEqual(settings["HOST"], host)
            self.assertEqual(settings["ORIGIN"], "https://" + host)
            self.assertEqual(settings["LISTEN"], config["ip"] + (suffix or ":443") + " ssl")
            self.assertEqual(bool(settings["BIND_CAP"]), suffix != ":8443")
            self.assertNotIn("real_ip", settings["TRANSPORT"])
        for suffix in (":0", ":65536", ":", "/", "@invalid", "?query"):
            with self.assertRaises(ValueError):
                install.web_settings(dict(config, origin=config["origin"] + suffix))

    def test_proxy_listener(self):
        proxy = dict(listen_ip="192.0.2.2", listen_port=8080, trusted_ip="192.0.2.3")
        config = dict(app="demo", origin="https://example.test", lan="192.0.2.0/24",
                      reverse_proxy=proxy)
        settings = install.web_settings(config)
        self.assertEqual(settings["HOST"], "example.test")
        self.assertEqual(settings["LISTEN"], "192.0.2.2:8080")
        self.assertFalse(settings["BIND_CAP"])
        transport = settings["TRANSPORT"]
        self.assertIn("set_real_ip_from 192.0.2.3;", transport)
        self.assertIn("real_ip_header X-Forwarded-For;", transport)
        self.assertIn('$realip_remote_addr != "192.0.2.3"', transport)
        self.assertIn("absolute_redirect off;", transport)
        self.assertNotIn("ssl", transport)
        for bad in (dict(listen_port=0), dict(trusted_ip=config["lan"]), dict(listen_ip="*")):
            with self.assertRaises(ValueError):
                install.web_settings(dict(config, reverse_proxy={**proxy, **bad}))

    def test_hosted_members(self):
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run([sys.executable,"-c",CHECK],check=True,cwd=Path(__file__).resolve().parents[1],
                           env={**os.environ,"TROOP_DATA":tmp,"TROOP_NAS":tmp,"TROOP_ORIGIN":"https://gallery.test"})


CHECK = """
import hosted, ideas, versions
from unittest.mock import patch
import server
from fastapi.testclient import TestClient
app=hosted.configure(dict(origin=server.ORIGIN,members={
    k:dict(name=k.title(),owner=k=="one") for k in ("one","two","three","four")}))
server.WARM_LIBRARY=False
with TestClient(app,base_url=server.ORIGIN) as c:
    assert c.get("/_house/health").json()=={"ready":True,"active":False}
    assert c.get("/api/gallery").status_code==401
    assert c.get("/api/gallery",headers={"x-house-user":"other"}).status_code==401
    assert c.post("/api/chat",json={}).status_code==401
    for key in ("one","two","three","four"):
        c.headers.update({"x-house-user":key,"x-troop":"1","origin":server.ORIGIN})
        g=c.get("/api/gallery").json()
        assert g["name"]==key.title() and g["owner"]==(key=="one")
        assert g["items"]==[] and g["hosted"] and not g["workstation"] and not g["first"]
        with patch("ideas.WORKER") as worker, patch("gallery_tools.request") as call:
            worker.is_socket.return_value=True
            call.return_value={"reply":"Which scene?"}
            assert c.get("/api/gallery").json()["ideas"]=="codex"
            response=c.post("/api/chat",json=dict(query="make a reaction",provider="codex"))
            assert response.json()["reply"]=="Which scene?"
            assert call.call_args.args[0]["earlier_messages"]==[]
            worker.is_socket.return_value=False
            assert c.post("/api/chat",json=dict(query="undo",provider="codex")).status_code==403
            call.assert_called_once()
        for route in ("login","invite","logout"):
            assert c.post("/api/"+route,json={}).status_code==404
        assert c.post("/api/search",json={},headers={"origin":"https://other.test"}).status_code==403
    assert c.get("/api/gallery",headers={"x-house-user":"one","host":"different.test"}).status_code==403
"""

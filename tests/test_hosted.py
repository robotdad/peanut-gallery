"""Exercise the hosted adapter without altering the development server."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class Hosted(unittest.TestCase):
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
        with patch("ideas.WORKER") as worker, patch("ideas.worker_request") as call:
            worker.is_socket.return_value=True
            call.return_value=versions.Change(question="Which scene?")
            assert c.get("/api/gallery").json()["ideas"]=="codex"
            response=c.post("/api/chat",json=dict(query="make a reaction",provider="codex"))
            assert response.json()["question"]=="Which scene?"
            assert call.call_args.args[0]["earlier_messages"]==[]
            worker.is_socket.return_value=False
            assert c.post("/api/chat",json=dict(query="undo",provider="codex")).status_code==403
            call.assert_called_once()
        for route in ("login","invite","logout"):
            assert c.post("/api/"+route,json={}).status_code==404
        assert c.post("/api/search",json={},headers={"origin":"https://other.test"}).status_code==403
    assert c.get("/api/gallery",headers={"x-house-user":"one","host":"different.test"}).status_code==403
"""

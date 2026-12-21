"""Exercise the Unix tool relay without a provider, login or NAS."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import socket
import tempfile
import threading
import unittest
from unittest.mock import patch

import ideas
import gallery_tools
import server


@unittest.skipUnless(hasattr(os,"getuid"),"Unix transport")
class Worker(unittest.TestCase):
    def test_tool_relay_preserves_agent_reply(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"agent.sock"
            ready=threading.Event()
            def agent():
                with socket.socket(socket.AF_UNIX) as listener:
                    listener.bind(str(path));listener.listen(1);ready.set()
                    client,_=listener.accept()
                    with client:
                        f=client.makefile("rwb")
                        request=json.loads(f.readline())
                        self.assertEqual(request["instruction"],"keep both")
                        f.write(json.dumps({"tool":"draft_action","arguments":{"action":"separate"}}).encode()+b"\n");f.flush()
                        result=json.loads(f.readline())
                        self.assertEqual(result["output"],{"draft_action":"separate"})
                        f.write(json.dumps({"reply":"I’ll keep the original too."}).encode()+b"\n");f.flush()
            thread=threading.Thread(target=agent)
            thread.start();ready.wait(5)
            tools=gallery_tools.GalleryTools(server.Turn(query="keep both"),{"uid":"test"})
            with patch.object(ideas,"WORKER",path):
                result=gallery_tools.request({"instruction":"keep both"},tools)
            thread.join(5)
            self.assertEqual(result,{"separate":True,"reply":"I’ll keep the original too."})

class ConcurrentChats(unittest.TestCase):
    def test_same_member_can_overlap_four_turns_and_wait_for_capacity(self):
        entered = threading.Barrier(5)
        finish = threading.Event()
        async def local(context, tools):
            entered.wait(timeout=10)
            await asyncio.to_thread(finish.wait, 10)
            return {"reply":tools.data.query}

        user = {"uid": "test"}
        def submit(query):
            return server.chat(server.Turn(query=query, provider="codex"), user)

        with patch.object(server, "HOSTED", False), patch.object(server, "idea_provider", return_value="codex"), patch.object(gallery_tools, "local", local):
            with ThreadPoolExecutor(max_workers=4) as pool:
                turns = [pool.submit(submit, str(i)) for i in range(4)]
                try:
                    entered.wait(timeout=10)
                    waiting = submit("next")
                    self.assertEqual(waiting.status_code, 202)
                    self.assertEqual(json.loads(waiting.body), {"waiting": True})
                finally:
                    finish.set()
                results=[turn.result() for turn in turns]
                self.assertEqual([r["reply"] for r in results], ["0", "1", "2", "3"])
                self.assertEqual(len({r["trace_id"] for r in results}),4)

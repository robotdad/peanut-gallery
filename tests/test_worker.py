"""Exercise the Unix tool relay without a provider, login or NAS."""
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

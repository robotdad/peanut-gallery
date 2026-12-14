"""Exercise the actual Unix transport with a disposable CLI in place of a login."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import ideas
import versions


@unittest.skipUnless(hasattr(os, "getuid") and os.getuid() != 0, "needs an ordinary Unix user")
class Worker(unittest.TestCase):
    def test_editor(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cli = root / "codex"
            cli.write_text("""#!/bin/sh
set -eu
if [ "$1" = login ]; then echo 'Logged in using ChatGPT'; exit; fi
test "$2" = "--model"
test "$3" = "gpt-6-luna"
test -z "${OPENAI_API_KEY:-}"
test -z "${CODEX_API_KEY:-}"
while [ "$1" != -o ]; do shift; done
grep -q 'another pass' || exit 2
echo '{"reply":"Try this.","remove_shot":"car","shot_edge":"end"}' > "$2"
""")
            cli.chmod(0o700)
            sock = root / "editor.sock"
            env = dict(os.environ, PATH=tmp + os.pathsep + os.environ["PATH"],
                       TROOP_CODEX_MODEL="", OPENAI_API_KEY="sentinel", CODEX_API_KEY="sentinel", EDITOR_TEST=str(sock))
            proc = subprocess.Popen([sys.executable, "-c",
                'import os, ideas; ideas.WORKER=ideas.Path(os.environ["EDITOR_TEST"]); ideas.serve()'],
                cwd=Path(ideas.__file__).parent, env=env)
            try:
                for _ in range(100):
                    if sock.is_socket() or proc.poll() is not None:
                        break
                    time.sleep(.05)
                self.assertTrue(sock.is_socket())
                self.assertEqual(sock.stat().st_mode & 0o777, 0o660)
                with patch.object(ideas, "WORKER", sock):
                    with self.assertRaises(ValueError):
                        ideas.worker_request({"instruction":"fail"}, versions.Change)
                    for _ in range(2):
                        change = ideas.worker_request({"instruction":"another pass"}, versions.Change)
                        self.assertEqual((change.remove_shot, change.shot_edge), ("car", "end"))
                        self.assertEqual(change.model_fields_set, {"reply","remove_shot","shot_edge"})
            finally:
                proc.terminate()
                proc.wait(timeout=5)

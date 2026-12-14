"""Fetch the pinned x86-64 Linux CLI in a fresh staging directory. No login."""
import base64
import hashlib
import io
from pathlib import Path
import shutil
import tarfile
import urllib.request

URL = "https://registry.npmjs.org/@openai/codex/-/codex-0.177.4-linux-x64.tgz"
DIGEST = "DRvCCqRt4krDATyxcEYVHHniCshGkSlDOAyZXp0APe1y9F3ZFlDnNKZSnGVtQVUPhjR/h5t4GeT8jCp/kUnfFw=="
MEMBER = "package/vendor/x86_64-unknown-linux-musl/bin/codex"


def main():
    with urllib.request.urlopen(URL, timeout=90) as response:
        data = response.read()
    if hashlib.sha512(data).digest() != base64.b64decode(DIGEST):
        raise ValueError("Codex CLI package digest mismatch")
    binary = Path("codex")
    with tarfile.open(fileobj=io.BytesIO(data)) as package:
        member = package.getmember(MEMBER)
        if not member.isfile():
            raise ValueError("Expected a regular CLI binary")
        with binary.open("xb") as stream:
            shutil.copyfileobj(package.extractfile(member), stream)
    binary.chmod(0o755)


if __name__ == "__main__":
    main()

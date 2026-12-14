"""Optional UGOS credential verification over pinned host loopback TLS only."""
from base64 import b64decode, b64encode
import hashlib
import hmac
import http.client
import json
import ssl
import uuid

from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.serialization import load_pem_public_key, load_der_public_key


def authenticate(username, password, fingerprint):
    if not isinstance(password, str) or not 0 < len(password) <= 256:
        return False
    client = str(uuid.uuid4())
    headers = {"Content-Type": "application/json", "Client-Id": client, "UG-Client-Id": client}

    def post(action, data):
        # The appliance uses a self-signed certificate. Pin the exact certificate
        # on every connection before sending any data, including the username.
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        conn = http.client.HTTPSConnection("127.0.0.1", 9443, context=ctx, timeout=5)
        try:
            conn.connect()
            actual = hashlib.sha256(conn.sock.getpeercert(binary_form=True)).hexdigest()
            if not hmac.compare_digest(actual, fingerprint.lower()):
                raise ValueError("Certificate changed")
            conn.auto_open = False
            conn.request("POST", "/ugreen/v1/verify/" + action, json.dumps(data), headers)
            response = conn.getresponse()
            if response.status != 200:
                raise ValueError("Authentication failed")
            result = json.loads(response.read(65536))
            if result.get("code") not in (0, 200):
                raise ValueError("Authentication failed")
            return result.get("data"), response.getheader("x-rsa-token") or result.get("xRsaToken")
        finally:
            conn.close()

    _, encoded = post("check", {"username": username})
    raw = encoded.encode() if "BEGIN" in encoded else b64decode(encoded)
    key = load_pem_public_key(raw) if b"BEGIN" in raw else load_der_public_key(raw)
    if not isinstance(key, rsa.RSAPublicKey) or key.key_size < 2048:
        return False
    encrypted = key.encrypt(password.encode("utf8"), padding.PKCS1v15())
    data, _ = post("login", dict(username=username, password=b64encode(encrypted).decode(),
                                 keepalive=False, otp=False, is_simple=False))
    return isinstance(data, dict) and isinstance(data.get("token"), str) and bool(data["token"])

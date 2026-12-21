import json
import socket
import ssl
import time
import urllib.error
import urllib.request
from pathlib import Path

KEY_FILE = Path(__file__).with_name("api_key.txt")
MODEL = "gpt-4o-mini"
URL = "https://api.openai.com/v1/chat/completions"


class AIError(RuntimeError):
    def __init__(self, status, code=""):
        self.status = status
        self.code = code
        super().__init__(status)


def read_key():
    try:
        key = KEY_FILE.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        return ""
    return key if key.startswith("sk-") and len(key) > 20 else ""


def key_status():
    try:
        value = KEY_FILE.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        return "Missing API key"
    if not value:
        return "Missing API key"
    return "Checking connection" if read_key() else "Invalid credentials"


def key_stamp():
    try:
        stat = KEY_FILE.stat()
        return stat.st_mtime_ns, stat.st_size
    except OSError:
        return None


def http_status(status, code, kind):
    if status == 401 or code in ("invalid_api_key", "incorrect_api_key"):
        return "Invalid credentials"
    if status == 404 and code == "model_not_found":
        return "Model unavailable"
    if status == 429:
        if code == "credit_balance_exhausted":
            return "Insufficient credits"
        if code in ("insufficient_quota", "organization_spend_limit_exceeded", "project_spend_limit_exceeded", "api_key_spend_limit_exceeded", "organization_usage_limit_exceeded") or kind == "insufficient_quota":
            return "Quota or billing limit"
        return "Rate limited"
    if status == 403:
        return "Access denied"
    return "API error"


def send(payload, timeout=4):
    key = read_key()
    if not key:
        raise AIError(key_status())
    req = urllib.request.Request(
        URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
        method="POST",
    )
    start = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            body = json.load(res)
        return body, time.monotonic() - start
    except urllib.error.HTTPError as e:
        try:
            error = json.loads(e.read(4096)).get("error", {})
        except (ValueError, TypeError):
            error = {}
        code = error.get("code") if isinstance(error, dict) else None
        kind = error.get("type") if isinstance(error, dict) else None
        code = code if isinstance(code, str) and code.replace("_", "").isalnum() and len(code) <= 80 else ""
        kind = kind if isinstance(kind, str) and kind.replace("_", "").isalnum() and len(kind) <= 80 else ""
        raise AIError(http_status(e.code, code, kind), code) from None
    except (urllib.error.URLError, TimeoutError) as e:
        reason = e.reason if isinstance(e, urllib.error.URLError) else e
        if isinstance(reason, (TimeoutError, socket.timeout)):
            raise AIError("Connection failure", "timeout") from None
        if isinstance(reason, socket.gaierror):
            raise AIError("Connection failure", "dns_lookup_failed") from None
        if isinstance(reason, ssl.SSLError):
            raise AIError("Connection failure", "tls_error") from None
        raise AIError("Connection failure", "network_error") from None
    except (OSError, ValueError, TypeError):
        raise AIError("Connection failure", "response_error") from None


def check_connection(timeout=4):
    body, latency = send({"model": MODEL, "messages": [{"role": "user", "content": "Reply OK"}], "max_completion_tokens": 2}, timeout)
    if not isinstance(body, dict) or not body.get("choices"):
        raise AIError("API error", "unexpected_response")
    return latency


def recommend(data, timeout=4):
    msg = {
        "model": MODEL,
        "temperature": 0,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": "Choose one permitted airport operation independently from eligible_operations. Use uppercase action LAND, DEPART, HOLD, DIVERT or WAIT. Return JSON with action, id when needed, lane for LAND, a short reason, and congestion assessment. Never invent an operation."},
            {"role": "user", "content": json.dumps(data)},
        ],
    }
    body, latency = send(msg, timeout)
    try:
        answer = json.loads(body["choices"][0]["message"]["content"])
        if not isinstance(answer, dict):
            raise ValueError()
        return answer, latency
    except (KeyError, IndexError, TypeError, ValueError):
        raise AIError("API error", "invalid_response") from None

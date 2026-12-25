"""Shared transport, configuration and notification handling. No remote code."""
import http.client
import json
import os
from pathlib import Path
import random
import re
import subprocess
import time

LIB = Path("Library")
DRY = os.getenv("DRY_RUN") == "1"


class Unavailable(Exception):
    """A single upstream could not be checked."""


class DeliveryError(Exception):
    pass


def get(url, *headers):
    # Never send the Telegram secrets or checkout credentials to a monitored host.
    cmd = ["curl", "-q", "-fsSL", "--max-redirs", "5", "--proto", "=https",
           "--connect-timeout", "6", "--max-time", "25", "--max-filesize", "67108864",
           "--write-out", "%{stderr}%{http_code}"]
    for header in headers:
        cmd.extend(["-H", header])
    for attempt in range(4):
        proc = subprocess.run(cmd + ["--", url], capture_output=True, env={"PATH": os.environ["PATH"]})
        status = proc.stderr[-3:].decode("ascii", "replace")
        if proc.returncode == 0 and status == "200" and proc.stdout:
            if b"api capacity exceeded" not in proc.stdout[:2048].lower():
                return proc.stdout
            status = "429"
        if status in {"400", "401", "403", "404", "410", "451"}:
            break
        if attempt < 3:
            print(f"HTTP {status}, retry {attempt + 1}/3")
            time.sleep(2 ** (attempt + 1) + random.random())
    raise Unavailable(f"HTTP {status} (curl {proc.returncode})")


def options(base, overrides):
    result = base.copy()
    for name, value in overrides.items():
        if isinstance(value, dict):
            result[name] = options(result.get(name, {}), value)
        elif value is not None:
            result[name] = value
    return result


def credentials():
    token = os.environ.get("_TOKEN", "").strip()
    chat = os.environ.get("_CHAP_ID", "").strip()
    if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token) or not chat:
        raise DeliveryError("Missing or invalid Telegram configuration")
    return token, chat


def telegram(method, **params):
    # Keep credentials out of process arguments and raw responses out of logs.
    token, _ = credentials()
    conn = http.client.HTTPSConnection("api.telegram.org", timeout=20)
    try:
        conn.request("POST", f"/bot{token}/{method}", json.dumps(params),
                     {"Content-Type": "application/json"})
        response = conn.getresponse()
        result = json.loads(response.read())
        if (response.status == 200 and isinstance(result, dict) and result.get("ok") is True
                and isinstance(result.get("result"), dict)):
            return result["result"]
        raise DeliveryError(f"Telegram {method} failed (HTTP {response.status})")
    except (OSError, http.client.HTTPException, ValueError):
        raise DeliveryError(f"Telegram {method} unavailable or malformed response") from None
    finally:
        conn.close()


def verify_destination():
    _, chat = credentials()
    if not telegram("getMe").get("is_bot") or not telegram("getChat", chat_id=chat).get("id"):
        raise DeliveryError("Telegram destination check failed")
    print("Telegram getMe and getChat OK (read only)")


def notify(text):
    if DRY:
        print("Preview: notification pending")
        return
    _, chat = credentials()
    # Do not repeat a POST after an ambiguous timeout.
    if not telegram("sendMessage", chat_id=chat, text=text).get("message_id"):
        raise DeliveryError("Telegram delivery not confirmed")
    print("Telegram accepted")


def run(check):
    cfg = json.loads((LIB / "Preferences/com.nan.cac.js").read_text())
    if not cfg["enable"]:
        return
    if DRY and os.getenv("VERIFY_TELEGRAM") == "1":
        verify_destination()
    elif not DRY:
        credentials()
    entries = [e for e in cfg["app"] if e.get("enable", 1)]
    good = failures = 0
    for i, item in enumerate(entries):
        if i:
            time.sleep(random.uniform(3, 6))
        try:
            print("Checking", item["url"])
            check(options(cfg, item))
            good += 1
        except Unavailable as exc:
            print(f"::warning::{item['url']} — {exc}")
        except DeliveryError as exc:
            failures += 1
            print(f"::error::{item['url']} — {exc}")
    print(f"Checked {good}/{len(entries)}, delivery failures: {failures}")
    if failures or not good:
        raise SystemExit(1)

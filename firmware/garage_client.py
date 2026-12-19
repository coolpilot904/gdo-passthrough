#!/usr/bin/env python3
"""Pure-stdlib Python client for the Garage RATGDO32 Breakout boards (zero pip).

The board's web server requires a login (web_username / web_password in the
firmware's secrets.yaml). Give the same pair to this script through the
environment, never on the command line:

    export GARAGE_USER=garage
    export GARAGE_PASS='...'

Usage:
    python3 garage_client.py 192.168.1.xxx status
    python3 garage_client.py 192.168.1.xxx open
    python3 garage_client.py 192.168.1.xxx close
    python3 garage_client.py 192.168.1.xxx light
"""

import base64
import json
import os
import sys
import urllib.error
import urllib.request


def _req(host: str, path: str, method: str = "GET", timeout: float = 5.0):
    url = f"http://{host}{path}"
    # A POST needs a body, even an empty one: without Content-Length the board answers 411.
    req = urllib.request.Request(url, data=b"" if method == "POST" else None, method=method)
    user, pw = os.environ.get("GARAGE_USER"), os.environ.get("GARAGE_PASS")
    if not user or not pw:
        sys.exit("Set GARAGE_USER and GARAGE_PASS (the web login from the firmware's secrets.yaml).")
    token = base64.b64encode(f"{user}:{pw}".encode()).decode()
    req.add_header("Authorization", f"Basic {token}")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = resp.read().decode("utf-8", errors="replace").strip()
        return json.loads(body) if body else {"ok": True}


def get_status(host: str) -> dict:
    door = _req(host, "/cover/Door")
    obs = _req(host, "/binary_sensor/Obstruction")
    light = _req(host, "/light/Light")
    return {
        "door": door.get("state"),
        "position": door.get("value"),
        "obstruction": obs.get("state"),
        "light": light.get("state"),
    }


def main():
    if len(sys.argv) < 3:
        print("Usage: garage_client.py <host-ip> <status|open|close|stop|light>")
        sys.exit(1)
    host, cmd = sys.argv[1], sys.argv[2].lower()
    try:
        run(host, cmd)
    except urllib.error.HTTPError as e:
        if e.code == 401:
            sys.exit("Login rejected (401): GARAGE_USER / GARAGE_PASS do not match the board.")
        sys.exit(f"Board answered HTTP {e.code} for that request.")
    except urllib.error.URLError as e:
        sys.exit(f"Could not reach {host}: {e.reason}")


def run(host: str, cmd: str):
    if cmd == "status":
        print(json.dumps(get_status(host), indent=2))
    elif cmd in ("open", "close", "stop"):
        print(json.dumps(_req(host, f"/cover/Door/{cmd}", method="POST"), indent=2))
    elif cmd == "light":
        print(json.dumps(_req(host, "/light/Light/toggle", method="POST"), indent=2))
    else:
        print(f"Unknown command: {cmd}")
        sys.exit(1)


if __name__ == "__main__":
    main()

"""Build identification shared by the starter, overlay and local server."""

from contextlib import closing
from http.client import HTTPConnection, HTTPException
import json
from pathlib import Path
import sys


APP_NAME = "Buildschmiede Runbook"
LEGACY_APP_NAME = "PoE2 Ingame Guide"
LEGACY_WINDOW_TITLES = {"Buildschmiede Companion (PoE2)",
                        f"{LEGACY_APP_NAME} – Kampagne", f"{LEGACY_APP_NAME} – Endgame & Atlas"}
BUILD = 257
VERSION = "1.3"
BUILD_LABEL = f"v.{VERSION}"
SERVER_NAME = "PoE2RaceControl/1.0"


def package_channel(directory=Path(__file__).resolve().parent):
    """System package channel such as "aur", from packaging.json written by the package build."""
    try:
        marker = json.loads((directory / "packaging.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    channel = marker.get("channel") if isinstance(marker, dict) else None
    return channel if isinstance(channel, str) else ""


PACKAGE_CHANNEL = package_channel()
# Setup builds and system packages keep user data in the per-user profile instead of app/userdata.
INSTALLED_BUILD = bool(getattr(sys, "frozen", False) or PACKAGE_CHANNEL)


def running_guide_build(port):
    """Return a known Guide's build, 0 for the previous unversioned server."""
    try:
        with closing(HTTPConnection("127.0.0.1", port, timeout=.25)) as server:
            server.request("GET", "/api/build")
            response = server.getresponse()
            if response.getheader("Server", "").split(" ", 1)[0] != SERVER_NAME:
                return None
            if response.status == 404:
                return 0
            if response.status == 200:
                info = json.loads(response.read(4096))
                if isinstance(info, dict) and info.get("name") in (APP_NAME, LEGACY_APP_NAME) and type(info.get("build")) is int:
                    return info["build"]
    except (OSError, HTTPException, ValueError):
        pass
    return None

"""Read the Companion release feed and stage a verified update download."""

from __future__ import annotations

from base64 import b64decode
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from time import monotonic, time
from urllib.request import HTTPRedirectHandler, Request, build_opener


SCHEMA = "buildschmiede.companion-update.v1"
FEED_URL = "https://buildschmiede.de/wp-json/buildschmiede/v1/companion/update"
DOWNLOAD_ROOT = "https://buildschmiede.de/wp-content/uploads/buildschmiede-downloads/"
PACKAGE_SUFFIX = {"windows-setup": ".exe", "windows-portable": ".zip", "linux": ".tar.gz",
                  "linux-appimage": ".AppImage"}
MAX_FEED_BYTES = 128 * 1024
MAX_PACKAGE_BYTES = 512 * 1024 * 1024
MAX_DOWNLOAD_SECONDS = 600
BLOCK_BYTES = 256 * 1024


class UpdateError(ValueError):
    """The release or its download could not be verified."""


@dataclass(frozen=True)
class UpdatePackage:
    url: str
    size: int
    sha256: str


@dataclass(frozen=True)
class SignedMetadata:
    payload: bytes
    signature: bytes


@dataclass(frozen=True)
class UpdateRelease:
    build: int
    version: str
    packages: dict[str, UpdatePackage]
    signed: SignedMetadata | None = None


def release_label(version: str) -> str:
    """The feed's "1.3.0" as the Runbook names its versions: "v.1.3"."""
    parts = version.split(".")
    while len(parts) > 2 and parts[-1] == "0":
        parts.pop()
    return "v." + ".".join(parts)


def parse_release(data: object) -> UpdateRelease:
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        raise UpdateError("Unknown update feed schema")
    build, version, packages = (data.get(key) for key in ("build", "version", "packages"))
    if (type(build) is not int or not 1 <= build <= 2_147_483_647
            or not isinstance(version, str) or not re.fullmatch(r"[0-9]{1,6}(\.[0-9]{1,6}){2}", version)
            or not isinstance(packages, dict)):
        raise UpdateError("Invalid release metadata")
    available = {}
    for platform, suffix in PACKAGE_SUFFIX.items():
        raw = packages.get(platform)
        if raw is None:
            continue
        if not isinstance(raw, dict):
            raise UpdateError("Invalid update package")
        url, size, digest = (raw.get(key) for key in ("url", "bytes", "sha256"))
        filename = url.removeprefix(DOWNLOAD_ROOT) if isinstance(url, str) and url.startswith(DOWNLOAD_ROOT) else ""
        if (not re.fullmatch(r"(?:PoE2-Companion|Buildschmiede-Runbook)-[A-Za-z0-9._-]{1,110}", filename)
                or not filename.endswith(suffix) or type(size) is not int or not 1 <= size <= MAX_PACKAGE_BYTES
                or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)):
            raise UpdateError("Invalid update package")
        available[platform] = UpdatePackage(url, size, digest)
    if not available:
        raise UpdateError("The release has no supported packages")

    signed = None
    envelope = data.get("signed")
    if isinstance(envelope, dict):
        try:
            payload = b64decode(envelope.get("payload", ""), validate=True)
            signature = b64decode(envelope.get("signature", ""), validate=True)
            if payload and signature and len(payload) + len(signature) <= MAX_FEED_BYTES:
                signed = SignedMetadata(payload, signature)
        except (TypeError, ValueError):
            pass
    return UpdateRelease(build, version, available, signed)


class _DirectDownloads(HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise UpdateError("The update server redirected the download")


def _download(url, *, timeout, media_type):
    request = Request(url, headers={"Accept": media_type, "Accept-Encoding": "identity",
                                    "User-Agent": "Buildschmiede-Runbook"})
    return build_opener(_DirectDownloads()).open(request, timeout=timeout)


def check_for_update(installed_build: int) -> UpdateRelease | None:
    with _download(FEED_URL, timeout=6, media_type="application/json") as response:
        if response.status == 204:
            return None
        raw = response.read(MAX_FEED_BYTES + 1)
    if len(raw) > MAX_FEED_BYTES:
        raise UpdateError("The update feed exceeds its size limit")
    release = parse_release(json.loads(raw))
    return release if release.build > installed_build else None


def _verified_release(payload: bytes, signature: bytes, pin: str, installed_build: int) -> UpdateRelease | None:
    from plattform.companion_update_signature import verify_signature

    if len(payload) + len(signature) > MAX_FEED_BYTES or not payload or not signature:
        return None
    try:
        data = json.loads(payload)
        release = parse_release(data)
        expires = data.get("expires")
        if type(expires) is not int or expires <= time() or release.build <= installed_build:
            return None
        if not verify_signature(payload, signature, pin):
            return None
        return release
    except (OSError, ValueError):
        return None


def authorize_setup(payload: bytes, signature: bytes, pinned_sha256: str, installed_build: int) -> dict | None:
    """Used by the Windows helper to re-authorize installation before executing Setup."""
    release = _verified_release(payload, signature, pinned_sha256, installed_build)
    package = release.packages.get("windows-setup") if release else None
    if package is None:
        return None
    return {"build": release.build, "version": release.version, "bytes": package.size, "sha256": package.sha256}


def verified_setup(release: UpdateRelease, pin: str, installed_build: int) -> UpdatePackage | None:
    if release.signed is None:
        return None
    signed_release = _verified_release(release.signed.payload, release.signed.signature, pin, installed_build)
    if (signed_release is None or signed_release.build != release.build
            or signed_release.version != release.version or signed_release.packages != release.packages):
        return None
    return signed_release.packages.get("windows-setup")


def stage_download(package: UpdatePackage, directory: Path, *, prefix: str, suffix: str) -> Path:
    """Download into directory and keep the file only with the exact size and SHA-256 of the release."""
    directory.mkdir(parents=True, exist_ok=True)
    digest = sha256()
    received = 0
    deadline = monotonic() + MAX_DOWNLOAD_SECONDS
    with NamedTemporaryFile(dir=directory, prefix=prefix, suffix=".part", delete=False) as handle:
        partial = Path(handle.name)
    try:
        with partial.open("wb") as handle:
            with _download(package.url, timeout=15, media_type="application/octet-stream") as response:
                length = response.headers.get("Content-Length")
                if length is not None and length != str(package.size):
                    raise UpdateError("The update download has an unexpected size")
                while chunk := response.read(BLOCK_BYTES):
                    received += len(chunk)
                    if received > package.size or monotonic() > deadline:
                        raise UpdateError("The update download exceeded its limits")
                    digest.update(chunk)
                    handle.write(chunk)
            if received != package.size or digest.hexdigest() != package.sha256:
                raise UpdateError("The update download does not match the release")
        return partial.rename(partial.with_suffix(suffix))
    finally:
        partial.unlink(missing_ok=True)


def stage_setup(package: UpdatePackage, directory: Path) -> Path:
    return stage_download(package, directory, prefix="setup-", suffix=".exe")

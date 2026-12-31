#!/usr/bin/env python3
"""Host-side image fetcher: registry API -> docker load tar.

Fallback for environments where the Docker daemon's own pulls stall (e.g.
Docker Desktop VM networking) while the host network is healthy. Downloads
manifest + blobs from a reachable mirror on the host, assembles a docker-load
compatible tar and loads it into the daemon.

Usage: python3 scripts/fetch_image.py <image:tag> [--arch arm64|amd64]
"""

import gzip
import json
import os
import platform
import re
import subprocess
import sys
import tarfile
import tempfile
import urllib.error
import urllib.request

MIRRORS = [
    "registry-1.docker.io",
    "docker.m.daocloud.io",
    "docker.1ms.run",
    "docker.xuanyuan.me",
    "hub.rat.dev",
]
ACCEPT = ", ".join([
    "application/vnd.oci.image.index.v1+json",
    "application/vnd.docker.distribution.manifest.list.v2+json",
    "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.docker.distribution.manifest.v2+json",
])
TIMEOUT = 90


def http_get(url: str, headers: dict | None = None) -> tuple[bytes, dict]:
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return resp.read(), dict(resp.headers)


def bearer_for(host: str, repo: str, www_auth: str) -> dict:
    parts = dict(re.findall(r'(\w+)="([^"]*)"', www_auth))
    realm = parts.get("realm")
    if not realm:
        return {}
    query = []
    if parts.get("service"):
        query.append(f"service={parts['service']}")
    query.append(f"scope=repository:{repo}:pull")
    url = f"{realm}?{'&'.join(query)}"
    body, _ = http_get(url)
    token = json.loads(body).get("token") or json.loads(body).get("access_token")
    return {"Authorization": f"Bearer {token}"} if token else {}


def get_json(url: str, repo: str) -> dict:
    headers = {"Accept": ACCEPT}
    try:
        body, _ = http_get(url, headers)
    except urllib.error.HTTPError as exc:
        if exc.code == 401:
            auth = bearer_for(url.split("/")[2], repo, exc.headers.get("WWW-Authenticate", ""))
            body, _ = http_get(url, {**headers, **auth})
        else:
            raise
    return json.loads(body)


def resolve_redirects(url: str, headers: dict, registry_host: str):
    """Open url, following redirects manually; drop registry auth cross-host."""
    for _ in range(8):
        req = urllib.request.Request(url, headers=headers)
        resp = urllib.request.urlopen(req, timeout=TIMEOUT)
        if resp.status in (301, 302, 303, 307, 308):
            location = resp.headers.get("Location")
            resp.close()
            if not location:
                raise RuntimeError("redirect without Location")
            if urllib.request.urlsplit(location).netloc != registry_host:
                headers = {k: v for k, v in headers.items() if k.lower() != "authorization"}
            url = location
            continue
        return resp
    raise RuntimeError("too many redirects")


def get_blob(host: str, repo: str, digest: str, auth: dict, size: int) -> bytes:
    """Download with resume + integrity check (size and sha256)."""
    origin = f"https://{host}/v2/{repo}/blobs/{digest}"
    buf = bytearray()
    headers = dict(auth)
    last_err: Exception | None = None
    for attempt in range(8):
        try:
            req_headers = dict(headers)
            if buf:
                req_headers["Range"] = f"bytes={len(buf)}-"
            resp = resolve_redirects(origin, req_headers, host)
            with resp:
                if buf and resp.status == 200:
                    buf.clear()  # server ignored Range; restart from full body
                while True:
                    chunk = resp.read(262144)
                    if not chunk:
                        break
                    buf.extend(chunk)
            if len(buf) >= size:
                break
            last_err = RuntimeError(f"short read {len(buf)}/{size}")
        except urllib.error.HTTPError as exc:
            if exc.code == 401 and attempt < 7:
                headers.update(bearer_for(host, repo, exc.headers.get("WWW-Authenticate", "")))
                continue
            last_err = exc
        except Exception as exc:  # noqa: BLE001 - network hiccup: resume
            last_err = exc
        print(f"[fetch] resume {digest[:19]}… at {len(buf) // 1024} KB (attempt {attempt + 1})",
              flush=True)
    if len(buf) != size:
        raise RuntimeError(f"blob {digest} incomplete: {len(buf)}/{size} ({last_err})")
    import hashlib
    if hashlib.sha256(buf).hexdigest() != digest.split(":")[1]:
        raise RuntimeError(f"blob {digest} checksum mismatch")
    print(f"[fetch] blob {digest[:19]}… {size // 1024} KB verified", flush=True)
    return bytes(buf)


def pick_manifest(index: dict, arch: str) -> str:
    for entry in index.get("manifests", []):
        p = entry.get("platform", {})
        if p.get("os") == "linux" and p.get("architecture") == arch:
            return entry["digest"]
    raise RuntimeError(f"no linux/{arch} manifest in index")


def fetch(image: str, arch: str) -> None:
    repo, _, tag = image.partition(":")
    tag = tag or "latest"
    if "/" not in repo:
        repo = f"library/{repo}"
    short = repo.removeprefix("library/")
    last_err: Exception | None = None
    for host in MIRRORS:
        try:
            print(f"[fetch] trying {host} for {image} (linux/{arch})", flush=True)
            base = f"https://{host}/v2/{repo}"
            auth: dict = {}
            try:
                body, headers = http_get(f"{base}/manifests/{tag}", {"Accept": ACCEPT})
                index = json.loads(body)
            except urllib.error.HTTPError as exc:
                if exc.code != 401:
                    raise
                auth = bearer_for(host, repo, exc.headers.get("WWW-Authenticate", ""))
                body, _ = http_get(f"{base}/manifests/{tag}", {"Accept": ACCEPT, **auth})
                index = json.loads(body)
            if "manifests" in index:
                digest = pick_manifest(index, arch)
                manifest = get_json(f"{base}/manifests/{digest}", repo)
            else:
                manifest = index
            config_digest = manifest["config"]["digest"]
            layers = manifest["layers"]
            print(f"[fetch] config + {len(layers)} layers", flush=True)
            config = get_blob(host, repo, config_digest, auth, manifest["config"]["size"])
            blobs = []
            for i, layer in enumerate(layers):
                media = layer.get("mediaType", "")
                if "zstd" in media:
                    raise RuntimeError("zstd layers unsupported by this fallback")
                data = get_blob(host, repo, layer["digest"], auth, layer["size"])
                if data[:2] == b"\x1f\x8b":
                    data = gzip.decompress(data)
                blobs.append(data)
                print(f"[fetch] layer {i + 1}/{len(layers)} ready ({len(data) // 1024} KB)", flush=True)
            with tempfile.TemporaryDirectory() as tmp:
                tar_path = os.path.join(tmp, "image.tar")
                cfg_name = config_digest.split(":")[1] + ".json"
                with tarfile.open(tar_path, "w") as tar:
                    def add(name: str, data: bytes) -> None:
                        info = tarfile.TarInfo(name)
                        info.size = len(data)
                        tar.addfile(info, __import__("io").BytesIO(data))
                    add(cfg_name, config)
                    names = []
                    for i, data in enumerate(blobs):
                        name = f"{i}/layer.tar"
                        add(name, data)
                        names.append(name)
                    manifest_json = json.dumps([{
                        "Config": cfg_name, "RepoTags": [f"{short}:{tag}"], "Layers": names,
                    }]).encode()
                    add("manifest.json", manifest_json)
                subprocess.run(["docker", "load", "-i", tar_path], check=True)
            print(f"[fetch] loaded {short}:{tag} OK", flush=True)
            return
        except Exception as exc:  # noqa: BLE001 - try next mirror
            last_err = exc
            print(f"[fetch] {host} failed: {exc}", flush=True)
    raise SystemExit(f"[fetch] all mirrors failed for {image}: {last_err}")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    arch = "arm64" if platform.machine() in ("arm64", "aarch64") else "amd64"
    for i, a in enumerate(sys.argv):
        if a == "--arch" and i + 1 < len(sys.argv):
            arch = sys.argv[i + 1]
    if not args:
        raise SystemExit(__doc__)
    fetch(args[0], arch)
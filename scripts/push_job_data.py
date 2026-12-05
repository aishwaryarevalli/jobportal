#!/usr/bin/env python3
"""Save a cloud run's data to the `job-data` branch, so the next run knows which jobs it already showed.

Commits are created through the GitHub API, so GitHub signs them and they show as Verified — this repo's
rule is that every commit is signed, and an Actions runner has no signing key. Files whose content is
already on the branch are not uploaded again (the USCIS files are ~2 MB each and rarely change).

Run inside GitHub Actions: needs GH_TOKEN and GITHUB_REPOSITORY. Files are taken from out/.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

API = "https://api.github.com"
BRANCH = "job-data"
PATTERNS = ["data/*.json", "data/*.csv", "data/h1b/*.csv",
            "*/data/*.json", "*/data/*.csv"]  # profiles (e.g. partner/) keep their own data


def call(method: str, path: str, body: dict | None = None, token: str = "", allow404: bool = False):
    req = urllib.request.Request(f"{API}{path}", method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                                          "Content-Type": "application/json", "User-Agent": "job-portal"})
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            return json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as e:
        if allow404 and e.code == 404:
            return None
        raise RuntimeError(f"{method} {path} -> {e.code}: {e.read()[:300].decode(errors='replace')}") from e


def git_blob_sha(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def main() -> int:
    token, repo = os.getenv("GH_TOKEN", ""), os.getenv("GITHUB_REPOSITORY", "")
    if not token or not repo:
        print("Not running in GitHub Actions (no GH_TOKEN / GITHUB_REPOSITORY) — nothing to push.")
        return 0
    out = Path("out")
    files = sorted({p for pat in PATTERNS for p in out.glob(pat) if p.is_file()})
    if not files:
        print("No job data to save.")
        return 0

    ref = call("GET", f"/repos/{repo}/git/ref/heads/{BRANCH}", token=token, allow404=True)
    parent = ref["object"]["sha"] if ref else None
    base_tree = call("GET", f"/repos/{repo}/git/commits/{parent}", token=token)["tree"]["sha"] if parent else None
    existing = {}
    if base_tree:
        tree = call("GET", f"/repos/{repo}/git/trees/{base_tree}?recursive=1", token=token)
        existing = {t["path"]: t["sha"] for t in tree.get("tree", []) if t["type"] == "blob"}

    entries = []
    for f in files:
        path, data = str(f.relative_to(out)), f.read_bytes()
        if existing.get(path) == git_blob_sha(data):
            continue
        blob = call("POST", f"/repos/{repo}/git/blobs", {"content": base64.b64encode(data).decode(), "encoding": "base64"}, token)
        entries.append({"path": path, "mode": "100644", "type": "blob", "sha": blob["sha"]})
    if not entries:
        print("Job data unchanged — nothing to commit.")
        return 0

    new_tree = call("POST", f"/repos/{repo}/git/trees", {"tree": entries, **({"base_tree": base_tree} if base_tree else {})}, token)
    run = os.getenv("GITHUB_RUN_NUMBER", "?")
    commit = call("POST", f"/repos/{repo}/git/commits", {
        "message": f"Job data from run #{run}\n\n{len(entries)} files changed, kept so the next run knows which jobs it already showed.",
        "tree": new_tree["sha"], "parents": [parent] if parent else []}, token)
    if ref:
        call("PATCH", f"/repos/{repo}/git/refs/heads/{BRANCH}", {"sha": commit["sha"]}, token)
    else:
        call("POST", f"/repos/{repo}/git/refs", {"ref": f"refs/heads/{BRANCH}", "sha": commit["sha"]}, token)
    print(f"Saved {len(entries)} files to {BRANCH} as {commit['sha'][:7]} (verified: {commit.get('verification', {}).get('verified')})")
    return 0


if __name__ == "__main__":
    sys.exit(main())

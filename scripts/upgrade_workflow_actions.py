"""Upgrade third-party GitHub Actions refs in workflow files to latest releases."""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Protocol

USES_LINE_RE = re.compile(
    r"^([ \t]*(?:-[ \t]*)?uses:[ \t]*)([\"']?)([^\"'\s#@]+)@([^\"'\s#]+)(\2)([ \t]*(?:#.*)?)$"
)
SHA_REF_RE = re.compile(r"^[0-9a-fA-F]{40}$")
MAJOR_REF_RE = re.compile(r"^(v?)(\d+)$")
MAJOR_MINOR_REF_RE = re.compile(r"^(v?)(\d+)\.(\d+)$")
SEMVER_PREFIX_RE = re.compile(r"^v?(\d+)(?:\.(\d+))?")
COMMENT_VERSION_RE = re.compile(r"^([ \t]*#[ \t]*)(v?\d+(?:\.\d+)*)(.*)$")


class ActionRefClient(Protocol):
    """GitHub metadata lookup interface for action ref resolution."""

    def latest_release(self, repo: str) -> str | None:
        """Return the latest release tag name for owner/repo, or None if 404."""

    def tag_exists(self, repo: str, tag: str) -> bool:
        """Return True when tag exists in owner/repo."""

    def commit_sha(self, repo: str, tag: str) -> str:
        """Return the commit SHA for tag in owner/repo."""


class GitHubApiClient:
    """Zero-dependency GitHub REST API client with per-repo caching."""

    def __init__(self, token: str | None = None) -> None:
        resolved = token if token is not None else (os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or "")
        self._token = resolved.strip()
        self._releases: dict[str, str | None] = {}
        self._tags: dict[tuple[str, str], bool] = {}
        self._commits: dict[tuple[str, str], str] = {}

    def _request_json(self, path: str) -> Any:
        url = f"https://api.github.com{path}"
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "haystack-weekly-upgrade",
        }
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def latest_release(self, repo: str) -> str | None:
        if repo in self._releases:
            return self._releases[repo]
        try:
            data = self._request_json(f"/repos/{repo}/releases/latest")
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                print(f"warning: {repo} has no latest release (404); skipping", file=sys.stderr)
                self._releases[repo] = None
                return None
            raise
        tag = str(data["tag_name"])
        self._releases[repo] = tag
        return tag

    def tag_exists(self, repo: str, tag: str) -> bool:
        key = (repo, tag)
        if key in self._tags:
            return self._tags[key]
        try:
            self._request_json(f"/repos/{repo}/git/ref/tags/{tag}")
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                self._tags[key] = False
                return False
            raise
        self._tags[key] = True
        return True

    def commit_sha(self, repo: str, tag: str) -> str:
        key = (repo, tag)
        if key in self._commits:
            return self._commits[key]
        data = self._request_json(f"/repos/{repo}/commits/{tag}")
        sha = str(data["sha"])
        self._commits[key] = sha
        return sha


def _format_major_tag(latest_tag: str, prefix: str) -> str | None:
    match = SEMVER_PREFIX_RE.match(latest_tag)
    if match is None:
        return None
    return f"{prefix}{match.group(1)}"


def _format_major_minor_tag(latest_tag: str, prefix: str) -> str | None:
    match = SEMVER_PREFIX_RE.match(latest_tag)
    if match is None or match.group(2) is None:
        return None
    return f"{prefix}{match.group(1)}.{match.group(2)}"


def _update_sha_comment(suffix: str, latest_tag: str) -> str:
    match = COMMENT_VERSION_RE.match(suffix)
    if match is None:
        return suffix
    lead, old_ver, rest = match.groups()
    if "." not in old_ver:
        prefix = "v" if old_ver.startswith("v") else ""
        replacement = _format_major_tag(latest_tag, prefix) or latest_tag
    elif old_ver.count(".") == 1:
        prefix = "v" if old_ver.startswith("v") else ""
        replacement = _format_major_minor_tag(latest_tag, prefix) or latest_tag
    else:
        replacement = latest_tag
    return f"{lead}{replacement}{rest}"


def resolve_new_ref(
    repo: str,
    current_ref: str,
    suffix: str,
    client: ActionRefClient,
) -> tuple[str, str]:
    """Return the upgraded (ref, suffix) pair for a workflow action reference."""
    latest_tag = client.latest_release(repo)
    if latest_tag is None:
        return current_ref, suffix

    if SHA_REF_RE.match(current_ref):
        new_sha = client.commit_sha(repo, latest_tag)
        return new_sha, _update_sha_comment(suffix, latest_tag)

    major_match = MAJOR_REF_RE.match(current_ref)
    if major_match is not None:
        candidate = _format_major_tag(latest_tag, major_match.group(1))
        if candidate is None:
            return latest_tag, suffix
        if candidate == current_ref:
            return current_ref, suffix
        if client.tag_exists(repo, candidate):
            return candidate, suffix
        return latest_tag, suffix

    minor_match = MAJOR_MINOR_REF_RE.match(current_ref)
    if minor_match is not None:
        candidate = _format_major_minor_tag(latest_tag, minor_match.group(1))
        if candidate is None:
            return latest_tag, suffix
        if candidate == current_ref:
            return current_ref, suffix
        if client.tag_exists(repo, candidate):
            return candidate, suffix
        return latest_tag, suffix

    return latest_tag, suffix


def upgrade_workflow_text(text: str, client: ActionRefClient) -> str:
    """Return workflow YAML text with every eligible uses: ref upgraded."""
    out_lines: list[str] = []
    for line in text.splitlines(keepends=True):
        newline = ""
        body = line
        if body.endswith("\r\n"):
            newline = "\r\n"
            body = body[:-2]
        elif body.endswith("\n"):
            newline = "\n"
            body = body[:-1]

        match = USES_LINE_RE.match(body)
        if match is None:
            out_lines.append(line)
            continue

        lead, quote, action_spec, current_ref, end_quote, suffix = match.groups()
        if action_spec.startswith(("./", "../", "docker://")) or "${{" in current_ref:
            out_lines.append(line)
            continue

        parts = action_spec.split("/")
        if len(parts) < 2:
            out_lines.append(line)
            continue

        repo = f"{parts[0]}/{parts[1]}"
        new_ref, new_suffix = resolve_new_ref(repo, current_ref, suffix, client)
        out_lines.append(f"{lead}{quote}{action_spec}@{new_ref}{end_quote}{new_suffix}{newline}")

    return "".join(out_lines)


def upgrade_workflows(workflows_dir: Path, client: ActionRefClient | None = None) -> list[Path]:
    """Upgrade action refs in all *.yml files under workflows_dir and return modified paths."""
    active_client = client if client is not None else GitHubApiClient()
    changed: list[Path] = []
    for path in sorted(workflows_dir.glob("*.yml")):
        original = path.read_text(encoding="utf-8")
        updated = upgrade_workflow_text(original, active_client)
        if updated != original:
            path.write_text(updated, encoding="utf-8")
            changed.append(path)
    return changed


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    workflows_dir = Path(args[0]) if args else Path(".github/workflows")
    for path in upgrade_workflows(workflows_dir):
        print(path.as_posix())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

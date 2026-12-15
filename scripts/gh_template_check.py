"""Validate GitHub issue and pull request bodies against repo templates."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Literal

ArtifactKind = Literal["issue", "pr"]

ROOT = Path(__file__).resolve().parents[1]
ISSUE_TEMPLATE_PATH = ROOT / ".github" / "ISSUE_TEMPLATE" / "issue.md"
PR_TEMPLATE_PATH = ROOT / ".github" / "pull_request_template.md"

ISSUE_HEADINGS: tuple[str, ...] = (
    "Problem",
    "Solution",
    "Out of scope",
    "Alternatives and risks",
    "Proof",
)
PR_HEADINGS: tuple[str, ...] = (
    "Why",
    "Change",
    "Tradeoffs and risks",
    "Proof",
    "Not done",
)

EXPECTED_HEADINGS: dict[ArtifactKind, tuple[str, ...]] = {
    "issue": ISSUE_HEADINGS,
    "pr": PR_HEADINGS,
}

TEMPLATE_PATHS: dict[ArtifactKind, Path] = {
    "issue": ISSUE_TEMPLATE_PATH,
    "pr": PR_TEMPLATE_PATH,
}

CLOSING_KEYWORD_RE = re.compile(
    r"\b(?:close|closes|closed|fix|fixes|fixed|resolve|resolves|resolved)\s+#\d+\b",
    re.IGNORECASE,
)
REFS_ISSUE_RE = re.compile(r"\bRefs\s+#\d+\b", re.IGNORECASE)
MAIN_RED_OR_REVERT_RE = re.compile(r"\b(?:revert|main-red)\b|main\s+is\s+red", re.IGNORECASE)
CLAUDE_COAUTHOR_RE = re.compile(
    r"^co-authored-by:.*(?:claude|@anthropic\.com)",
    re.IGNORECASE | re.MULTILINE,
)
GENERATED_CLAUDE_RE = re.compile(r"generated\s+with\s+claude\s+code", re.IGNORECASE)
FENCE_RE = re.compile(r"^\s*(```|~~~)")
HEADING_RE = re.compile(r"^##\s+(.+?)\s*$")


def _strip_frontmatter(text: str) -> str:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return text
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            return "\n".join(lines[idx + 1 :])
    return text


def extract_sections(markdown: str) -> list[tuple[str, str]]:
    """Return ordered (heading, body) pairs for top-level ## headings."""
    cleaned = _strip_frontmatter(markdown)
    sections: list[tuple[str, str]] = []
    current_heading: str | None = None
    buffer: list[str] = []
    in_fence = False

    for line in cleaned.splitlines():
        if FENCE_RE.match(line):
            in_fence = not in_fence
            if current_heading is not None:
                buffer.append(line)
            continue
        if not in_fence:
            match = HEADING_RE.match(line)
            if match is not None:
                if current_heading is not None:
                    sections.append((current_heading, "\n".join(buffer).strip()))
                current_heading = match.group(1)
                buffer = []
                continue
        if current_heading is not None:
            buffer.append(line)

    if current_heading is not None:
        sections.append((current_heading, "\n".join(buffer).strip()))
    return sections


def _normalize_whitespace(text: str) -> str:
    return " ".join(text.split())


def _default_template_text(kind: ArtifactKind) -> str:
    return TEMPLATE_PATHS[kind].read_text(encoding="utf-8")


def validate_body(
    kind: ArtifactKind,
    body: str,
    *,
    title: str = "",
    branch: str = "",
    template_text: str | None = None,
) -> list[str]:
    """Return validation error messages for an issue or PR body."""
    errors: list[str] = []
    expected = EXPECTED_HEADINGS[kind]
    raw_template = _default_template_text(kind) if template_text is None else template_text
    placeholders = dict(extract_sections(raw_template))
    sections = extract_sections(body)
    actual_headings = tuple(heading for heading, _ in sections)

    if actual_headings != expected:
        errors.append(
            f"{kind} body headings {list(actual_headings)} must match {list(expected)} in exact order"
        )
    else:
        for heading, content in sections:
            normalized = _normalize_whitespace(content)
            if not normalized:
                errors.append(f"section '## {heading}' must not be empty")
                continue
            placeholder = placeholders.get(heading, "")
            if placeholder and normalized == _normalize_whitespace(placeholder):
                errors.append(f"section '## {heading}' still contains untouched template text")

    if kind == "pr" and (
        MAIN_RED_OR_REVERT_RE.search(title) or MAIN_RED_OR_REVERT_RE.search(branch)
    ):
        if CLOSING_KEYWORD_RE.search(body):
            errors.append("revert or main-red PR must not use Closes/Fixes/Resolves #N; use Refs #N")
        if not REFS_ISSUE_RE.search(body):
            errors.append("revert or main-red PR must include Refs #N")

    if CLAUDE_COAUTHOR_RE.search(body) or GENERATED_CLAUDE_RE.search(body):
        errors.append("body must not contain Claude attribution lines")

    return errors


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Validate GitHub issue or PR body.")
    parser.add_argument("--kind", choices=("issue", "pr"), required=True)
    parser.add_argument("--body-file", required=True)
    parser.add_argument("--title", default="")
    parser.add_argument("--branch", default="")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint returning 0 on valid body and 1 on validation errors."""
    args = _parse_args(sys.argv[1:] if argv is None else argv)
    body = Path(args.body_file).read_text(encoding="utf-8")
    errors = validate_body(args.kind, body, title=args.title, branch=args.branch)
    if errors:
        template_rel = TEMPLATE_PATHS[args.kind].relative_to(ROOT)
        for error in errors:
            print(f"gh-template-check: {error}", file=sys.stderr)
        print(f"gh-template-check: see {template_rel}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""PreToolUse hook: deny bare gh pr/issue create/edit calls that bypass scripts/bin/gh."""

from __future__ import annotations

import json
import re
import shlex
import sys

GUARDED_COMMANDS: frozenset[tuple[str, str]] = frozenset(
    {
        ("pr", "create"),
        ("pr", "edit"),
        ("issue", "create"),
        ("issue", "edit"),
    }
)
SEPARATOR_RE = re.compile(r"^(?:[;&|\n]+)$")
ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
PREFIX_BINARIES: frozenset[str] = frozenset({"env", "sudo", "command", "exec"})


def _split_segments(command_line: str) -> list[list[str]]:
    lexer = shlex.shlex(command_line, posix=True, punctuation_chars=";&|\n")
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    try:
        tokens = list(lexer)
    except ValueError:
        return []

    segments: list[list[str]] = []
    current: list[str] = []
    for token in tokens:
        if SEPARATOR_RE.match(token):
            if current:
                segments.append(current)
                current = []
        else:
            current.append(token)
    if current:
        segments.append(current)
    return segments


def _check_segment(tokens: list[str]) -> str | None:
    idx = 0
    has_wrapper_path = False

    while idx < len(tokens):
        tok = tokens[idx]
        if ENV_ASSIGN_RE.match(tok):
            if tok.startswith("PATH=") and "scripts/bin" in tok:
                has_wrapper_path = True
            idx += 1
            continue
        if tok in PREFIX_BINARIES:
            idx += 1
            continue
        break

    if idx >= len(tokens):
        return None

    exe = tokens[idx]
    if exe.endswith("scripts/bin/gh"):
        return None
    if not (exe == "gh" or exe.endswith("/gh")):
        return None
    if has_wrapper_path:
        return None

    positionals = [tok for tok in tokens[idx + 1 :] if not tok.startswith("-")]
    if len(positionals) < 2:
        return None

    pair = (positionals[0], positionals[1])
    if pair in GUARDED_COMMANDS:
        return (
            f"Use scripts/bin/gh instead of {exe} {pair[0]} {pair[1]} "
            "so template and base-branch checks run."
        )
    return None


def evaluate_command(command_line: str) -> dict[str, str]:
    """Return a PreToolUse decision dict for a run_command CommandLine."""
    for segment in _split_segments(command_line):
        reason = _check_segment(segment)
        if reason is not None:
            return {"decision": "deny", "reason": reason}
    return {"decision": "allow"}


def _extract_command(payload: dict[str, object]) -> tuple[str, bool]:
    tool_input = payload.get("tool_input")
    if isinstance(tool_input, dict):
        return str(tool_input.get("command", "")), True
    tool_call = payload.get("toolCall")
    if isinstance(tool_call, dict):
        args = tool_call.get("args")
        if isinstance(args, dict):
            return str(args.get("CommandLine", "")), False
    return "", False


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except json.JSONDecodeError:
        print(json.dumps({"decision": "allow"}))
        return 0
    if not isinstance(payload, dict):
        print(json.dumps({"decision": "allow"}))
        return 0
    command_line, is_claude_code = _extract_command(payload)
    result = evaluate_command(command_line)
    if is_claude_code:
        if result["decision"] == "deny":
            print(result["reason"], file=sys.stderr)
            return 2
        return 0
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

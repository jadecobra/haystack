"""Minimal YAML-subset parser, shell command evaluator, and workflow policy checks."""

from __future__ import annotations

import itertools
import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS_DIR = ROOT / ".github" / "workflows"

BLOCK_HDR = re.compile(r"^([|>])(?:([+-])(\d+)?|(\d+)([+-])?)?$")
VAR_ASSIGN_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$", re.DOTALL)
VAR_TOKEN_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)")
TOKEN_CRED_RE = re.compile(r"x-access-token:|github\.token|GITHUB_TOKEN", re.IGNORECASE)
HTTP_AT_URL_RE = re.compile(r"https?://[^/\s]*@", re.IGNORECASE)
AUTH_OVERRIDE_RE = re.compile(r"x-access-token:|\burl\.[^\s\"']+\.insteadOf\b|\bhttp\.(?:[^\s\"']+\.)?extraheader\b", re.IGNORECASE)
ROOT_DIRS = frozenset({".", "./", "$GITHUB_WORKSPACE", "${GITHUB_WORKSPACE}"})
ROOT_CHECKOUT_PATHS = frozenset({"", ".", "./", "$GITHUB_WORKSPACE", "${{ github.workspace }}"})
VERCEL_VAL_OPTS = frozenset({
    "--cwd", "-t", "--token", "-S", "--scope", "--global-config", "-A", "--local-config", "--environment",
    "-e", "--env", "-b", "--build-env", "-m", "--meta", "--regions", "--archive", "--output",
})


@dataclass(frozen=True)
class WorkflowStep:
    """Parsed step metadata and shell payload from a workflow job."""

    uses: str | None
    step_id: str | None
    with_fields: dict[str, str]
    env_fields: dict[str, str]
    working_directory: str | None
    run_script: str | None


@dataclass(frozen=True)
class WorkflowJob:
    """Parsed workflow job with effective contents permission and steps."""

    job_id: str
    effective_contents: str
    working_directory: str | None
    env_fields: dict[str, str]
    needs: tuple[str, ...]
    steps: tuple[WorkflowStep, ...]


@dataclass(frozen=True)
class WorkflowSpec:
    """Parsed GitHub Actions workflow trigger, environment, and job metadata."""

    name: str | None
    has_schedule: bool
    watched_workflows: tuple[str, ...]
    triggers: Any
    concurrency: dict[str, str]
    working_directory: str | None
    env_fields: dict[str, str]
    jobs: tuple[WorkflowJob, ...]


def workflow_files(workflows_dir: Path = WORKFLOWS_DIR) -> list[Path]:
    """Return sorted YAML workflow paths in the workflow directory."""
    return sorted([*workflows_dir.glob("*.yml"), *workflows_dir.glob("*.yaml")])


def _read_yaml_quoted(text: str, pos: int, quote: str) -> tuple[str, int]:
    out, i, n = [], pos + 1, len(text)
    esc = {"n": "\n", "t": "\t", "r": "\r", "\\": "\\", '"': '"', " ": " "}
    while i < n:
        ch = text[i]
        if quote == "'" and text[i : i + 2] == "''":
            out.append("'")
            i += 2
        elif ch == quote:
            return "".join(out), i + 1
        elif quote == '"' and ch == "\\" and i + 1 < n:
            out.append(esc.get(text[i + 1], text[i + 1]))
            i += 2
        else:
            out.append(ch)
            i += 1
    raise ValueError(f"unclosed {quote} in YAML scalar")


def _scan_yaml_line(line: str, depth: int = 0, quote: str | None = None) -> tuple[str, int, str | None]:
    i, n = 0, len(line)
    while i < n:
        ch = line[i]
        if quote is None and ch in ("'", '"'):
            quote, i = ch, i + 1
        elif quote is None and ch == "#" and (i == 0 or line[i - 1].isspace()):
            return line[:i].rstrip(), depth, None
        elif quote is None and ch in "{[":
            depth, i = depth + 1, i + 1
        elif quote is None and ch in "}]":
            if (depth := depth - 1) < 0:
                raise ValueError("unmatched closing flow delimiter")
            i += 1
        elif (quote == "'" and line[i : i + 2] == "''") or (quote == '"' and ch == "\\" and i + 1 < n):
            i += 2
        else:
            if ch == quote:
                quote = None
            i += 1
    return line.rstrip(), depth, quote


def _parse_flow_value(text: str, pos: int = 0) -> tuple[Any, int]:
    n = len(text)

    def skip(p: int) -> int:
        while p < n and text[p].isspace():
            p += 1
        return p

    def scalar(p: int, stop: str) -> tuple[str, int]:
        if p < n and text[p] in ("'", '"'):
            return _read_yaml_quoted(text, p, text[p])
        start = p
        while p < n and text[p] not in stop:
            if text[p] == ":" and (p + 1 == n or text[p + 1].isspace() or text[p + 1] in ",}]"):
                break
            p += 1
        return text[start:p].strip(), p

    if (pos := skip(pos)) >= n:
        raise ValueError("unexpected end of YAML flow value")
    if (ch := text[pos]) not in "{[":
        return scalar(pos, ",}]")
    close_ch, pos = ("}" if ch == "{" else "]"), pos + 1
    out: Any = {} if ch == "{" else []
    while (pos := skip(pos)) < n:
        if text[pos] == close_ch:
            return out, pos + 1
        if ch == "{":
            key, pos = scalar(pos, ":,}")
            if (pos := skip(pos)) >= n or text[pos] != ":":
                raise ValueError(f"expected ':' after flow key {key!r}")
            pos = skip(pos + 1)
            out[key], pos = _parse_flow_value(text, pos) if pos < n and text[pos] not in (",", "}") else (None, pos)
        else:
            val, pos = _parse_flow_value(text, pos)
            out.append(val)
        if (pos := skip(pos)) < n and text[pos] == ",":
            pos += 1
        elif pos >= n or text[pos] != close_ch:
            raise ValueError(f"expected ',' or {close_ch!r} in flow collection")
    raise ValueError(f"unclosed {ch!r} in YAML flow collection")


def _is_seq(clean: str) -> bool:
    return clean == "-" or (len(clean) > 1 and clean[0] == "-" and clean[1].isspace())


def _split_map(clean: str) -> tuple[str, str] | None:
    if not clean or _is_seq(clean):
        return None
    if clean[0] in ("'", '"'):
        key, end = _read_yaml_quoted(clean, 0, clean[0])
        rest = clean[end:].lstrip(" \t")
        return (key, rest[1:].strip()) if rest.startswith(":") and (len(rest) == 1 or rest[1].isspace()) else None
    for i, ch in enumerate(clean):
        if ch in "{[":
            return None
        if ch == ":" and (i + 1 == len(clean) or clean[i + 1].isspace()):
            return clean[:i].strip(), clean[i + 1 :].strip()
    return None


def _consume_block(lines: list[str], idx: int, header: str, owner: int) -> tuple[str, int]:
    m = BLOCK_HDR.fullmatch(header)
    if m is None:
        raise ValueError(f"invalid block scalar header {header!r}")
    style, chomp, hint = m.group(1), m.group(2) or m.group(5) or "", m.group(3) or m.group(4)
    probe = next((j for j in range(idx, len(lines)) if lines[j].strip()), len(lines))
    p_indent = len(lines[probe]) - len(lines[probe].lstrip(" ")) if probe < len(lines) else -1
    if hint is None and p_indent <= owner:
        return "", idx
    indent = max(0, owner) + int(hint) if hint is not None else p_indent
    raw_lines: list[str] = []
    while idx < len(lines) and (not lines[idx].strip() or len(lines[idx]) - len(lines[idx].lstrip(" ")) >= indent):
        raw_lines.append(lines[idx][indent:] if len(lines[idx]) > indent else "")
        idx += 1
    if chomp != "+":
        while raw_lines and not raw_lines[-1].strip():
            raw_lines.pop()
    trailing = 0
    while raw_lines and raw_lines[-1] == "":
        raw_lines.pop()
        trailing += 1
    if not raw_lines:
        return ("\n" * trailing if chomp == "+" else ""), idx
    if style == "|":
        body = "\n".join(raw_lines)
    else:
        body, blanks, prev_more = "", 0, False
        for ln in raw_lines:
            if not ln:
                blanks += 1
            else:
                more = ln[0].isspace()
                body += (("\n" * blanks) if (not body or blanks) else ("\n" if prev_more or more else " ")) + ln
                blanks, prev_more = 0, more
    return body + ("" if chomp == "-" else ("\n" * (1 + trailing) if chomp == "+" else "\n")), idx


def parse_yaml_document(text: str) -> Any:
    """Parse a YAML-subset workflow document using stdlib only."""
    lines, total = text.splitlines(), len(text.splitlines())

    def next_line(idx: int) -> tuple[int, int, str] | None:
        while idx < total:
            s = lines[idx].lstrip(" ")
            if s == "...":
                return None
            if s != "---" and (clean := _scan_yaml_line(s)[0]):
                return idx, len(lines[idx]) - len(s), clean
            idx += 1
        return None

    def parse_val(rest: str, idx: int, owner: int, raw_after: str) -> tuple[Any, int]:
        if BLOCK_HDR.fullmatch(rest):
            return _consume_block(lines, idx, rest, owner)
        if rest[0] in "{[":
            joined, (_, depth, quote) = rest, _scan_yaml_line(rest)
            while depth > 0 or quote is not None:
                if idx >= total:
                    raise ValueError("unclosed YAML flow collection")
                part, depth, quote = _scan_yaml_line(lines[idx], depth, quote)
                joined += " " + part.strip()
                idx += 1
            val, end = _parse_flow_value(joined, 0)
            if joined[end:].strip():
                raise ValueError("trailing characters after YAML flow value")
            return val, idx
        if rest[0] in ("'", '"'):
            joined = raw_after
            while True:
                try:
                    val, end = _read_yaml_quoted(joined, 0, rest[0])
                except ValueError:
                    if idx >= total:
                        raise
                    joined += " " + lines[idx].strip()
                    idx += 1
                    continue
                if _scan_yaml_line(joined[end:])[0].strip():
                    raise ValueError("unexpected trailing text")
                return val, idx
        parts = [rest]
        while (nxt := next_line(idx)) is not None and nxt[1] > owner and not _is_seq(nxt[2]) and _split_map(nxt[2]) is None:
            parts.append(nxt[2])
            idx = nxt[0] + 1
        return " ".join(parts), idx

    def parse_node(idx: int, min_indent: int, ov: tuple[int, str] | None = None) -> tuple[Any, int]:
        nxt = (idx, ov[0], ov[1]) if ov is not None else next_line(idx)
        if nxt is None or nxt[1] < min_indent:
            return None, idx
        idx, indent, clean = nxt
        if _is_seq(clean):
            items: list[Any] = []
            cur: tuple[int, int, str] | None = (idx, indent, clean)
            while cur is not None and cur[1] == indent and _is_seq(cur[2]):
                c_idx, _, c_clean = cur
                after = c_clean[1:]
                if after.strip():
                    col = indent + 1 + len(after) - len(after.lstrip(" \t"))
                    val, idx = parse_node(c_idx, col, (col, after.lstrip(" \t")))
                elif (child := next_line(c_idx + 1)) and child[1] > indent:
                    val, idx = parse_node(child[0], indent + 1)
                else:
                    val, idx = None, c_idx + 1
                items.append(val)
                cur = next_line(idx)
            return items, idx
        if _split_map(clean) is not None:
            mapping: dict[str, Any] = {}
            cur_m: tuple[int, int, str] | None = (idx, indent, clean)
            while cur_m is not None and cur_m[1] == indent and (entry := _split_map(cur_m[2])):
                key, rest = entry
                idx = cur_m[0] + 1
                if rest:
                    c_raw = lines[cur_m[0]][indent:]
                    val, idx = parse_val(rest, idx, indent, c_raw[c_raw.find(":") + 1 :].strip())
                elif (child := next_line(idx)) and (child[1] > indent or (child[1] == indent and _is_seq(child[2]))):
                    val, idx = parse_node(child[0], indent)
                else:
                    val = None
                mapping[key] = val
                cur_m = next_line(idx)
            return mapping, idx
        return parse_val(clean, idx + 1, indent, lines[idx][indent:])

    first = next_line(0)
    return parse_node(first[0], 0)[0] if first else {}


def _str_dict(raw: Any) -> dict[str, str]:
    return {str(k): ("" if v is None else str(v)) for k, v in raw.items()} if isinstance(raw, dict) else {}


def _opt_str(mapping: dict[str, Any], key: str) -> str | None:
    return None if (val := mapping.get(key)) is None else str(val)


def parse_workflow_spec(text: str) -> WorkflowSpec:
    """Parse workflow triggers, permissions, defaults, env, and jobs from YAML text."""
    doc = parse_yaml_document(text)
    if not isinstance(doc, dict):
        return WorkflowSpec(None, False, (), None, {}, None, {}, ())

    def perm(owner: dict[str, Any]) -> str | None:
        if "permissions" not in owner:
            return None
        val = owner.get("permissions")
        if isinstance(val, str):
            return {"read-all": "read", "write-all": "write"}.get(val, "none")
        return str(val["contents"]) if isinstance(val, dict) and val.get("contents") is not None else "none"

    def wd(owner: dict[str, Any]) -> str | None:
        d = owner.get("defaults")
        r = d.get("run") if isinstance(d, dict) else None
        return _opt_str(r, "working-directory") if isinstance(r, dict) else None

    def str_tup(raw: Any) -> tuple[str, ...]:
        return tuple(str(x) for x in raw if x is not None) if isinstance(raw, list) else ((raw,) if isinstance(raw, str) else ())

    on_val = doc.get("on")
    has_schedule = on_val == "schedule" or (isinstance(on_val, (list, dict)) and "schedule" in on_val)
    wf_run = on_val.get("workflow_run") if isinstance(on_val, dict) else None
    watched = str_tup(wf_run.get("workflows")) if isinstance(wf_run, dict) else ()
    wf_perm, jobs = perm(doc), []
    if isinstance(raw_jobs := doc.get("jobs"), dict):
        for job_id, jr in raw_jobs.items():
            if not isinstance(jr, dict):
                continue
            jp, rs = perm(jr), jr.get("steps")
            steps = tuple(
                WorkflowStep(_opt_str(s, "uses"), _opt_str(s, "id"), _str_dict(s.get("with")), _str_dict(s.get("env")), _opt_str(s, "working-directory"), _opt_str(s, "run"))
                for s in (rs if isinstance(rs, list) else []) if isinstance(s, dict)
            )
            eff = jp if jp is not None else (wf_perm or "default")
            jobs.append(WorkflowJob(str(job_id), eff, wd(jr), _str_dict(jr.get("env")), str_tup(jr.get("needs")), steps))
    return WorkflowSpec(_opt_str(doc, "name"), has_schedule, watched, on_val, _str_dict(doc.get("concurrency")), wd(doc), _str_dict(doc.get("env")), tuple(jobs))


def _scan_balanced_span(text: str, pos: int, open_ch: str, close_ch: str) -> int:
    i, n, depth, quote = pos, len(text), 1, None
    while i < n:
        ch = text[i]
        if quote != "'" and ch == "\\" and i + 1 < n:
            i += 2
        elif quote == '"' and (end := _scan_dollar_span(text, i)) > i:
            i = end
        elif quote is None and ch in ("'", '"'):
            quote, i = ch, i + 1
        elif quote is None and ch == open_ch:
            depth, i = depth + 1, i + 1
        elif quote is None and ch == close_ch:
            if (depth := depth - 1) == 0:
                return i + 1
            i += 1
        else:
            if ch == quote:
                quote = None
            i += 1
    return n


def _scan_dollar_span(text: str, pos: int) -> int:
    n = len(text)
    if text[pos : pos + 3] == "${{":
        i, in_sq = pos + 3, False
        while i < n:
            if in_sq and text[i : i + 2] == "''":
                i += 2
            elif text[i] == "'":
                in_sq = not in_sq
                i += 1
            elif not in_sq and text[i : i + 2] == "}}":
                return i + 2
            else:
                i += 1
        return n
    if pos + 1 < n and text[pos : pos + 2] in ("$(", "${"):
        open_ch = text[pos + 1]
        return _scan_balanced_span(text, pos + 2, open_ch, ")" if open_ch == "(" else "}")
    return pos


def _iter_shell_commands(script: str) -> Iterator[tuple[str, tuple[int, ...]]]:
    scopes, next_id, quote, i, n, seps = [0], 1, None, 0, len(script), ("&&", "||", "|&", ";;", ";&")
    buf: list[str] = []

    def flush() -> str | None:
        raw = "".join(buf).strip()
        buf.clear()
        return re.sub(r"^(?:(?:if|elif|while|until|then|do|else|!|\{)\s+)+", "", raw).strip() or None

    while i < n:
        ch = script[i]
        if quote != "'" and ch == "\\" and i + 1 < n:
            if script[i + 1] != "\n" and script[i : i + 3] != "\\\r\n":
                buf.append(script[i : i + 2])
            i += 3 if script[i : i + 3] == "\\\r\n" else 2
        elif quote != "'" and (end := _scan_dollar_span(script, i)) > i:
            buf.append(script[i:end])
            i = end
        elif quote is not None:
            if ch == quote:
                quote = None
            buf.append(ch)
            i += 1
        elif ch == "#" and (not buf or buf[-1].isspace() or buf[-1] in ";|&\n("):
            nl = script.find("\n", i)
            i = n if nl < 0 else nl
        elif ch == "(" and script[i : i + 2] == "()" and "".join(buf).strip():
            buf.append("()")
            i += 2
        elif ch == "(" and script[i : i + 2] == "((" and "".join(buf).strip() in ("", "for"):
            end = _scan_balanced_span(script, i + 1, "(", ")")
            buf.append(script[i:end])
            i = end
        elif (
            ch in ("(", ")", ";", "|", "\n") or script[i : i + 2] in seps
            or (ch == "&" and not (i > 0 and script[i - 1] in "><") and not (i + 1 < n and script[i + 1] == ">"))
        ):
            if cmd := flush():
                yield cmd, tuple(scopes)
            if ch == "(":
                scopes.append(next_id)
                next_id += 1
            elif ch == ")" and len(scopes) > 1:
                scopes.pop()
            i += 2 if script[i : i + 2] in seps else 1
        else:
            if ch in ("'", '"'):
                quote = ch
            buf.append(ch)
            i += 1
    if cmd := flush():
        yield cmd, tuple(scopes)


def shell_words(cmd: str, vars_map: dict[str, str] | None = None, *, raw: bool = False) -> list[str]:
    """Tokenize a shell command while respecting quotes, escapes, and expressions."""
    tokens, buf, q, has_tok, i, n = [], [], None, False, 0, len(cmd)
    while i < n:
        ch = cmd[i]
        if q != "'" and ch == "\\" and i + 1 < n:
            escaped = cmd[i + 1] if (q is None or cmd[i + 1] in '\\"$`') else cmd[i : i + 2]
            buf.append(cmd[i : i + 2] if raw else escaped)
            has_tok, i = True, i + 2
        elif q != "'" and (end := _scan_dollar_span(cmd, i)) > i and (raw or cmd[i : i + 3] == "${{" or cmd[i : i + 2] == "$("):
            buf.append(cmd[i:end])
            has_tok, i = True, end
        elif q != "'" and not raw and vars_map is not None and (vm := VAR_TOKEN_RE.match(cmd, i)):
            buf.append(vars_map.get(vm.group(1) or vm.group(2), vm.group(0)))
            has_tok, i = True, vm.end()
        elif q is None and ch.isspace():
            if has_tok:
                tokens.append("".join(buf))
                buf.clear()
                has_tok = False
            i += 1
        elif (q is None and ch in ("'", '"')) or q == ch:
            q, has_tok = (None if q == ch else ch), True
            if raw:
                buf.append(ch)
            i += 1
        else:
            buf.append(ch)
            has_tok, i = True, i + 1
    if q is not None:
        raise ValueError(f"unclosed {q} in shell command {cmd!r}")
    if has_tok:
        tokens.append("".join(buf))
    return tokens


def _skip_flag_opts(words: list[str], idx: int, val_opts: set[str] | frozenset[str], *, allow_assign: bool = False) -> int:
    while idx < len(words) and (words[idx].startswith("-") or (allow_assign and VAR_ASSIGN_RE.match(words[idx]))):
        idx += 2 if words[idx] in val_opts and idx + 1 < len(words) else 1
    return idx


def _eval_shell_command(cmd: str, scope_vars: dict[str, str]) -> list[str]:
    raw = shell_words(cmd, raw=True)
    if not raw:
        return []

    def assign(target: dict[str, str], tok: str) -> bool:
        if (m := VAR_ASSIGN_RE.match(tok)) is None:
            return False
        target[m.group(1)] = shell_words(m.group(2), target)[0] if m.group(2) else ""
        return True

    decls = {"export", "local", "readonly", "declare", "typeset"}
    start = _skip_flag_opts(raw, 1, set()) if raw[0] in decls else 0
    if start < len(raw) and all(VAR_ASSIGN_RE.match(t) for t in raw[start:]):
        for t in raw[start:]:
            assign(scope_vars, t)
        return []
    cmd_vars, idx = dict(scope_vars), 0
    while idx < len(raw) and assign(cmd_vars, raw[idx]):
        idx += 1
    words, w = shell_words(" ".join(raw[idx:]), cmd_vars), 0
    wrappers: dict[str, set[str]] = {"command": set(), "exec": {"-a"}, "env": {"-u", "--unset", "-C", "--chdir", "-S", "--split-string"}}
    while w < len(words) and (exe := Path(words[w]).name) in wrappers:
        w = _skip_flag_opts(words, w + 1, wrappers[exe], allow_assign=(exe == "env"))
    return words[w:]


def _iter_step_cmds(wf: WorkflowSpec, job: WorkflowJob, step: WorkflowStep, base_cwd: str = ".") -> Iterator[tuple[str, list[str], str]]:
    if not step.run_script:
        return
    stack: list[tuple[int, dict[str, str], str]] = [(0, wf.env_fields | job.env_fields | step.env_fields, base_cwd)]
    for cmd, scope in _iter_shell_commands(step.run_script):
        limit = min(len(stack), len(scope))
        common = next((k for k in range(limit) if stack[k][0] != scope[k]), limit)
        del stack[common:]
        for sid in scope[common:]:
            stack.append((sid, dict(stack[-1][1]), stack[-1][2]))
        top = len(stack) - 1
        if not (words := _eval_shell_command(cmd, stack[top][1])):
            continue
        if words[0] in {"cd", "pushd"}:
            target = words[1] if len(words) > 1 else "~"
            stack[top] = (stack[top][0], stack[top][1], "." if target in ROOT_DIRS else target)
            continue
        yield cmd, words, stack[top][2]


def vercel_root_cwd_violations(deploy_text: str) -> list[str]:
    """Return violations if deploy-frontend leaves repo root or omits Vercel CLI steps."""
    wf = parse_workflow_spec(deploy_text)
    frontend = next((j for j in wf.jobs if j.job_id == "deploy-frontend"), None)
    if frontend is None:
        return ["missing deploy-frontend job"]
    violations = [
        f"{scope} defaults.run.working-directory={wd!r}"
        for scope, wd in (("top-level", wf.working_directory), ("deploy-frontend", frontend.working_directory)) if wd not in {None, ".", "./"}
    ]
    seen_pull = seen_build = seen_deploy = False
    for step in frontend.steps:
        base_cwd = step.working_directory or frontend.working_directory or wf.working_directory or "."
        step_has_vercel = False
        for _, words, cwd in _iter_step_cmds(wf, frontend, step, base_cwd=base_cwd):
            exe, v_idx, p_dir, v_args = Path(words[0]).name, None, None, None
            if exe == "vercel":
                v_args = words[1:]
            elif exe == "npx":
                v_idx = _skip_flag_opts(words, 1, {"-p", "--package", "-c", "--call", "--cache", "--userconfig"})
            elif exe == "pnpm":
                idx = 1
                while idx < len(words) and words[idx].startswith("-"):
                    opt = words[idx]
                    if (opt in {"--dir", "-C"} and idx + 1 < len(words)) or opt.startswith(("--dir=", "-C=")):
                        p_dir = opt.split("=", 1)[1] if "=" in opt else words[idx + 1]
                        idx += 1 if "=" in opt else 2
                    else:
                        idx += 2 if opt in {"--filter", "-F", "--config", "--store-dir"} else 1
                if idx < len(words) and words[idx] in {"dlx", "exec"}:
                    v_idx = _skip_flag_opts(words, idx + 1, {"--package"})
            if v_idx is not None and v_idx < len(words) and Path(words[v_idx]).name == "vercel":
                v_args = words[v_idx + 1 :]
            if v_args is None:
                continue
            step_has_vercel = True
            if p_dir and p_dir not in ROOT_DIRS:
                violations.append(f"pnpm --dir={p_dir!r} exec vercel leaves repo root")
            if cwd not in ROOT_DIRS:
                violations.append(f"vercel runs with cwd={cwd!r}")
            has_prod = has_prebuilt = False
            pos, idx = [], 0
            while idx < len(v_args):
                arg = v_args[idx]
                if arg == "--cwd" and idx + 1 < len(v_args):
                    target, idx = v_args[idx + 1], idx + 2
                elif arg.startswith("--cwd="):
                    target, idx = arg.split("=", 1)[1], idx + 1
                elif arg in VERCEL_VAL_OPTS:
                    idx += 2
                    continue
                else:
                    has_prod |= arg in {"--prod", "--prod=true"}
                    has_prebuilt |= arg in {"--prebuilt", "--prebuilt=true"}
                    if not arg.startswith("-"):
                        pos.append(arg)
                    idx += 1
                    continue
                if target not in ROOT_DIRS:
                    violations.append(f"vercel --cwd={target!r}")
            if pos and pos[0] in {"pull", "build", "deploy"}:
                violations.extend(f"vercel {pos[0]} targets non-root path {p!r}" for p in pos[1:] if p not in ROOT_DIRS)
                seen_pull |= pos[0] == "pull"
                seen_build |= pos[0] == "build" and has_prod
                seen_deploy |= pos[0] == "deploy" and has_prebuilt and has_prod
        if step_has_vercel and step.working_directory not in {None, ".", "./"}:
            violations.append(f"vercel step working-directory={step.working_directory!r}")
    return violations + [
        f"deploy-frontend missing 'vercel {msg}'"
        for ok, msg in ((seen_pull, "pull"), (seen_build, "build --prod"), (seen_deploy, "deploy --prebuilt --prod")) if not ok
    ]


def _is_trunk_push_command(words: list[str]) -> bool:
    if Path(words[0]).name != "git":
        return False
    idx = _skip_flag_opts(words, 1, {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env", "--exec-path"})
    if idx >= len(words) or words[idx] != "push":
        return False
    is_delete = is_all = is_tags = False
    pos, p_idx = [], idx + 1
    while p_idx < len(words):
        arg = words[p_idx]
        if arg in {"-d", "--delete", "--all", "--mirror", "--tags"}:
            is_delete |= arg in {"-d", "--delete"}
            is_all |= arg in {"--all", "--mirror"}
            is_tags |= arg == "--tags"
        elif arg in {"-o", "--push-option", "--repo", "--receive-pack", "--exec"}:
            p_idx += 1
        elif not arg.startswith("-"):
            pos.append(arg)
        p_idx += 1
    if is_all or len(pos) <= 1:
        return is_all or (not is_delete and not is_tags)
    return any(
        not (branch := (dest := refspec.lstrip("+").split(":", 1)[-1]).removeprefix("refs/heads/")).startswith("bot/")
        and not dest.startswith("refs/tags/")
        and (not is_delete or branch in {"main", "master", ""})
        and (branch in {"main", "master", "HEAD", ""} or "$" in branch)
        for refspec in pos[1:]
    )


def _gh_command_violation(prefix: str, cmd: str, words: list[str]) -> str | None:
    if len(words) < 2:
        return None
    if words[1:3] == ["pr", "merge"] or (words[1] == "pr" and "--auto" in words[2:]):
        return f"{prefix}: forbidden auto-merge ({cmd!r})"
    if words[1] != "api":
        return None
    args, tail = words[2:], " ".join(words[2:])
    is_gql = "graphql" in args or any(w.startswith(("query=", "-fquery=", "-Fquery=")) or "mutation" in w for w in args)
    has_trunk = bool(re.search(r"(?:git/)?refs/heads/(?:main|master)\b", tail))
    methods = {w.upper() for p, w in itertools.pairwise(["", *args]) if p in {"-X", "--method"}} | {
        w.split("=", 1)[1].upper() if "=" in w else w[2:].upper()
        for w in args if re.match(r"^(?:-X|--method=).+", w, re.IGNORECASE)
    }
    exp_get = "GET" in methods
    has_write = bool(methods & {"POST", "PATCH", "PUT", "DELETE"}) or any(
        re.match(r"^(?:-[fF]|--(?:raw-)?field|--input)", w, re.IGNORECASE) for w in args
    )
    gql_re = r"\b(?:mergePullRequest|enablePullRequestAutoMerge|updateRef|createRef|deleteRef)\b"
    if re.search(r"pulls/[^\s/]+/merge\b|(?:/|\s|^)merges\b", tail) or (is_gql and re.search(gql_re, tail)) or (has_trunk and has_write and not exp_get):
        return f"{prefix}: forbidden gh api merge/trunk write ({cmd!r})"
    return None


def _has_git_auth_override(words: list[str]) -> bool:
    exe = Path(words[0]).name
    sub = next((w for w in words[1:] if not w.startswith("-")), "") if exe == "git" else ""
    return (
        (exe == "gh" and words[1:3] == ["auth", "setup-git"]) or (sub == "remote" and "set-url" in words[1:])
        or any(((exe == "git" and "@" in w) or HTTP_AT_URL_RE.search(w)) and TOKEN_CRED_RE.search(w) for w in words[1:])
        or bool(AUTH_OVERRIDE_RE.search(" ".join(words)))
    )


def github_token_trunk_violations(wf_name: str, wf_text: str) -> tuple[list[tuple[str, str]], list[str]]:
    """Return (trunk_push_jobs, violations) for auto-merge and trunk-push token rules."""
    wf = parse_workflow_spec(wf_text)
    trunk_push_jobs: list[tuple[str, str]] = []
    violations: list[str] = []

    def add(msg: str) -> None:
        if msg not in violations:
            violations.append(msg)

    for job in wf.jobs:
        prefix, push_indices, job_auth_override = f"{wf_name}:{job.job_id}", [], False
        for idx, step in enumerate(job.steps):
            if (step.uses or "").startswith("actions/github-script@"):
                js = step.with_fields.get("script", "")
                trunk_ref = bool(re.search(r"(?:refs/)?heads/(?:main|master)\b", js))
                req_hit = re.search(r"\b(?:github|octokit)\.request\b", js) and (
                    re.search(r"pulls/[^\s/]+/merge|/merges\b", js) or (re.search(r"\b(?:POST|PATCH|PUT|DELETE)\b", js) and trunk_ref)
                )
                if re.search(r"\b(?:pulls|repos)\.merge\b", js) or (re.search(r"\b(?:updateRef|createRef)\b", js) and trunk_ref) or req_hit:
                    add(f"{prefix}: github-script merge/trunk write")
            for cmd, words, _ in _iter_step_cmds(wf, job, step):
                if Path(words[0]).name == "gh" and (err := _gh_command_violation(prefix, cmd, words)):
                    add(err)
                if _has_git_auth_override(words):
                    job_auth_override = True
                if _is_trunk_push_command(words):
                    push_indices.append(idx)
        if not push_indices:
            continue
        trunk_push_jobs.append((wf_name, job.job_id))
        if job.effective_contents not in {"read", "none"}:
            add(f"{prefix}: trunk-push job has contents:{job.effective_contents}")
        if job_auth_override:
            add(f"{prefix}: forbidden git auth override in trunk-push job")
        for push_idx in push_indices:
            tokens: list[tuple[int, str]] = []
            checkouts: list[tuple[int, WorkflowStep]] = []
            for idx, step in enumerate(job.steps[:push_idx]):
                uses = step.uses or ""
                if uses.startswith("actions/create-github-app-token@"):
                    if step.step_id and step.with_fields.get("app-id") and step.with_fields.get("private-key"):
                        tokens.append((idx, step.step_id))
                    else:
                        add(f"{prefix}: app-token step missing id/app-id/private-key")
                elif uses.startswith("actions/checkout@") and step.with_fields.get("path", "").strip() in ROOT_CHECKOUT_PATHS:
                    checkouts.append((idx, step))
            if not tokens:
                add(f"{prefix}: trunk-push job missing create-github-app-token step")
            if not checkouts:
                add(f"{prefix}: trunk-push job missing root actions/checkout before push")
                continue
            last_co_idx, last_co = checkouts[-1]
            if last_co.with_fields.get("persist-credentials", "").strip().lower() == "false":
                add(f"{prefix}: root checkout before push sets persist-credentials: false")
            if tokens:
                prior, tok = [tid for tidx, tid in tokens if tidx < last_co_idx], last_co.with_fields.get("token", "")
                if not prior or not any(re.fullmatch(rf"\$\{{\{{\s*steps\.{re.escape(tid)}\.outputs\.token\s*\}}\}}", tok) for tid in prior):
                    add(f"{prefix}: latest root checkout before push must use app-token output")
    return trunk_push_jobs, violations


def dispatches_deploy_workflow(wf: WorkflowSpec) -> bool:
    """Return whether any step in the workflow dispatches deploy.yml."""
    targets = {"deploy.yml", ".github/workflows/deploy.yml", "Deploy website"}
    gh_run_val = {"-R", "--repo", "-r", "--ref", "-F", "--raw-field", "-f", "--field", "--json"}
    for _, words, _ in (cmd for job in wf.jobs for step in job.steps for cmd in _iter_step_cmds(wf, job, step)):
        if any("workflows/deploy.yml/dispatches" in w for w in words):
            return True
        if Path(words[0]).name == "gh" and words[1:3] == ["workflow", "run"]:
            idx = _skip_flag_opts(words, 3, gh_run_val)
            if idx < len(words) and words[idx] in targets:
                return True
    return False

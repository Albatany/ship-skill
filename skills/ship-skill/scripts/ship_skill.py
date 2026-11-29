#!/usr/bin/env python3
"""ship-skill: from a SKILL.md folder to a GitHub-ready repo, checked for every agent.

    python ship_skill.py check PATH [--strict] [--json] [--repo]
    python ship_skill.py build PATH --owner USER [--repo NAME] [--license MIT] [--out DIR]
    python ship_skill.py fill-owner REPO_DIR USER
    python ship_skill.py agents [--markdown | --json]
    python ship_skill.py demo

Standard library only (Python 3.8+). It reads and writes files and makes zips. It never
runs the skills it checks and never uses the network.
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import shutil
import stat
import sys
import tempfile
import zipfile
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

__version__ = "0.1.0"
HOME_URL = "https://github.com/Albatany/ship-skill"
PLACEHOLDER_HOME = "https://github.com/" + "OWNER" + "/ship-skill"  # what fill-owner looks for

# --------------------------------------------------------------------------- agents
# (npx-skills id, name, project folder, global folder, allowed-tools, context: fork, hooks)
# True/False come from the compatibility table in vercel-labs/skills docs/agents.md;
# None means that table does not list the agent. PRs welcome: edit this list.
AGENTS: List[Tuple[str, str, str, str, Optional[bool], Optional[bool], Optional[bool]]] = [
    ("claude-code", "Claude Code", ".claude/skills/", "~/.claude/skills/", True, True, True),
    ("codex", "Codex", ".agents/skills/", "~/.agents/skills/", True, False, False),
    ("gemini-cli", "Gemini CLI", ".agents/skills/", "~/.gemini/skills/", None, None, None),
    ("cursor", "Cursor", ".agents/skills/", "~/.cursor/skills/", True, False, False),
    ("github-copilot", "GitHub Copilot", ".agents/skills/", "~/.copilot/skills/", True, False, False),
    ("opencode", "OpenCode", ".agents/skills/", "~/.config/opencode/skills/", True, False, False),
    ("cline", "Cline", ".agents/skills/", "~/.agents/skills/", True, False, True),
    ("roo", "Roo Code", ".roo/skills/", "~/.roo/skills/", True, False, False),
    ("windsurf", "Windsurf", ".windsurf/skills/", "~/.codeium/windsurf/skills/", None, None, None),
    ("amp", "Amp", ".agents/skills/", "~/.config/agents/skills/", True, False, False),
    ("goose", "Goose", ".goose/skills/", "~/.config/goose/skills/", None, None, None),
    ("kiro-cli", "Kiro CLI", ".kiro/skills/", "~/.kiro/skills/", False, False, True),
    ("continue", "Continue", ".continue/skills/", "~/.continue/skills/", None, None, None),
    ("junie", "Junie", ".junie/skills/", "~/.junie/skills/", None, None, None),
    ("antigravity", "Antigravity", ".agents/skills/", "~/.gemini/antigravity/skills/", True, False, False),
    ("qwen-code", "Qwen Code", ".qwen/skills/", "~/.qwen/skills/", None, None, None),
    ("droid", "Droid", ".agents/skills/", "~/.factory/skills/", None, None, None),
    ("zed", "Zed", ".agents/skills/", "~/.agents/skills/", None, None, None),
    ("warp", "Warp", ".agents/skills/", "~/.agents/skills/", None, None, None),
    ("trae", "Trae", ".trae/skills/", "~/.trae/skills/", None, None, None),
    ("zencoder", "Zencoder", ".zencoder/skills/", "~/.zencoder/skills/", False, False, False),
]
AGENTS_SOURCE = "vercel-labs/skills docs/agents.md (checked 2026-11-28)"
FEATURE_COLUMN = {"allowed-tools": 4, "context: fork": 5, "hooks": 6}

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", ".mypy_cache", ".pytest_cache"}
SKIP_FILES = {".DS_Store", "Thumbs.db"}


# --------------------------------------------------------------------------- helpers
def est_tokens(text: str) -> int:
    """Rough token estimate (about 4 characters per token)."""
    return len(text) // 4


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        inner = value[1:-1]
        if value[0] == '"':
            inner = inner.replace('\\"', '"').replace("\\\\", "\\")
        return inner
    return value


def _scalar(raw: str) -> Any:
    """Like _unquote, but unquoted numbers and booleans stay non-strings (as in real YAML)."""
    raw = raw.strip()
    if re.fullmatch(r"-?\d+", raw):
        return int(raw)
    if re.fullmatch(r"-?\d+\.\d+", raw):
        return float(raw)
    if raw.lower() in ("true", "false"):
        return raw.lower() == "true"
    return _unquote(raw)


def _flow_map(value: str) -> Optional[Dict[str, Any]]:
    value = value.strip()
    if not (value.startswith("{") and value.endswith("}")):
        return None
    out: Dict[str, Any] = {}
    for part in value[1:-1].split(","):
        if ":" in part:
            key, _, val = part.partition(":")
            out[key.strip().strip("\"'")] = _scalar(val)
    return out


def parse_frontmatter(text: str) -> Tuple[Dict[str, Any], Optional[str], int]:
    """A small, forgiving reader for the YAML subset skills use.

    Returns (fields, error, number_of_lines_before_the_body). Values are strings, a dict
    (for `metadata:`) or a list. For strict YAML validation use the official skills-ref tool.
    """
    text = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        return {}, "SKILL.md must start with a line that contains only ---", 0
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end is None:
        return {}, "the frontmatter is not closed (the second --- line is missing)", 0
    fields: Dict[str, Any] = {}
    i = 1
    while i < end:
        raw = lines[i]
        if not raw.strip() or raw.lstrip().startswith("#") or raw[0] in " \t":
            i += 1
            continue
        match = re.match(r"^([A-Za-z0-9_.-]+)\s*:\s*(.*)$", raw)
        if not match:
            i += 1
            continue
        key, value = match.group(1), match.group(2).strip()
        j = i + 1
        block: List[str] = []
        while j < end and (not lines[j].strip() or lines[j][0] in " \t"):
            block.append(lines[j])
            j += 1
        while block and not block[-1].strip():
            block.pop()
        if value[:1] in (">", "|"):
            parts = [b.strip() for b in block]
            joined = " ".join(p for p in parts if p) if value[0] == ">" else "\n".join(parts)
            fields[key] = joined.strip()
        elif value == "" and block:
            items = [b.strip() for b in block if b.strip()]
            if items and all(it.startswith("- ") for it in items):
                fields[key] = [_unquote(it[2:]) for it in items]
            else:
                sub: Dict[str, Any] = {}
                for it in items:
                    m2 = re.match(r"^([^:]+):\s*(.*)$", it)
                    if m2:
                        sub[m2.group(1).strip().strip("\"'")] = _scalar(m2.group(2))
                fields[key] = sub
        else:
            flow = _flow_map(value) if value.startswith("{") else None
            if flow is not None:
                fields[key] = flow
            else:
                if block and value:
                    value = value + " " + " ".join(b.strip() for b in block if b.strip())
                fields[key] = _unquote(value)
        i = j
    return fields, None, end + 1


# --------------------------------------------------------------------------- results
@dataclass
class Issue:
    level: str  # "error" | "warn" | "info"
    code: str
    message: str
    where: str = ""

    def to_dict(self) -> Dict[str, str]:
        return {"level": self.level, "code": self.code, "message": self.message, "where": self.where}


@dataclass
class SkillReport:
    name: str
    path: str
    issues: List[Issue] = field(default_factory=list)
    meta_tokens: int = 0
    body_tokens: int = 0
    features: List[str] = field(default_factory=list)

    def count(self, level: str) -> int:
        return sum(1 for i in self.issues if i.level == level)

    def add(self, level: str, code: str, message: str, where: str = "") -> None:
        self.issues.append(Issue(level, code, message, where))


# --------------------------------------------------------------------------- check rules
NAME_MAX, DESC_MAX, COMPAT_MAX = 64, 1024, 500
KNOWN_FIELDS = {"name", "description", "license", "compatibility", "metadata", "allowed-tools"}

REF_RE = re.compile(r"(?<![\w/.:-])((?:scripts|references|assets)/[A-Za-z0-9_./-]*[A-Za-z0-9_])")
TRIGGER_RE = re.compile(
    r"\b(?:when|whenever|if)\b|\buse (?:this|it|for|to)\b|\btriggers?\b|"
    r"\b(?:asks?|asked|mentions?|wants?|needs?|requests?|says?)\b",
    re.I,
)

# Each rule: (code, regex, message). They only look at SKILL.md and references/*.md.
PORT_RULES = [
    (
        "W-TOOL-NAME",
        re.compile(
            r"\b(?:TodoWrite|AskUserQuestion|ExitPlanMode|NotebookEdit|MultiEdit|KillShell|BashOutput|SlashCommand)\b"
            r"|\b(?:Read|Write|Edit|Bash|Grep|Glob|Task|Skill|WebFetch|WebSearch) tool\b|\bmcp__\w+__\w+"
        ),
        "names a tool only some agents have; describe the action in plain words "
        "(for example 'read the file' or 'ask the user')",
    ),
    (
        "W-AGENT-PATH",
        re.compile(r"(?<![\w-])\.claude/|~/\.claude\b"),
        "hard-codes one agent's folder; other agents keep skills elsewhere",
    ),
    (
        "W-AGENT-ENV",
        re.compile(r"\$\{?CLAUDE_[A-Z_]+\}?"),
        "uses an environment variable that only one agent sets",
    ),
    (
        "W-ABS-PATH",
        re.compile(r"(?<![\w.~$])/(?:mnt|home|Users)/[\w.-]+"),
        "uses an absolute path that exists only on one machine or sandbox",
    ),
]


def _line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def portability_notes(features: List[str]) -> List[str]:
    notes: List[str] = []
    for feature in features:
        col = FEATURE_COLUMN[feature]
        yes = [a[1] for a in AGENTS if a[col] is True]
        no = [a[1] for a in AGENTS if a[col] is False]
        if feature == "allowed-tools":
            notes.append(
                "`allowed-tools` is experimental in the spec and is not honoured by " + ", ".join(no) + "."
            )
        else:
            notes.append(
                f"`{feature}` only works in " + ", ".join(yes) + "; other agents ignore it."
            )
    return notes


def check_skill(skill_dir: str) -> SkillReport:
    skill_dir = os.path.abspath(skill_dir)
    folder = os.path.basename(skill_dir)
    report = SkillReport(name=folder, path=skill_dir)
    md_path = os.path.join(skill_dir, "SKILL.md")
    if not os.path.isfile(md_path):
        found = [f for f in os.listdir(skill_dir) if f.lower() == "skill.md"] if os.path.isdir(skill_dir) else []
        hint = f" (found {found[0]!r}; rename it)" if found else ""
        report.add("error", "E-FILE", "the file must be named exactly SKILL.md" + hint)
        return report
    with open(md_path, "rb") as handle:
        text = handle.read().decode("utf-8", errors="replace")
    fm, err, body_lines = parse_frontmatter(text)
    if err:
        report.add("error", "E-FRONTMATTER", err, "SKILL.md:1")
        return report

    body = "\n".join(text.replace("\r\n", "\n").split("\n")[body_lines:])
    name = fm.get("name") if isinstance(fm.get("name"), str) else ""
    desc = fm.get("description") if isinstance(fm.get("description"), str) else ""
    report.name = name or folder

    # --- name ---------------------------------------------------------------------------
    if not name:
        report.add("error", "E-NAME", "`name` is required", "SKILL.md")
    else:
        bad = (
            len(name) > NAME_MAX
            or name.startswith("-")
            or name.endswith("-")
            or "--" in name
            or not all((c.isalnum() and c == c.lower()) or c == "-" for c in name)
        )
        if bad:
            report.add(
                "error",
                "E-NAME",
                f"`name` {name!r} must be 1-{NAME_MAX} characters: lowercase letters, numbers and single "
                "hyphens, not starting or ending with a hyphen",
                "SKILL.md",
            )
        if name != folder:
            report.add(
                "error",
                "E-NAME-DIR",
                f"`name` ({name}) must match the folder name ({folder})",
                "SKILL.md",
            )
        if re.search(r"claude|anthropic", name):
            report.add(
                "warn",
                "W-NAME-RESERVED",
                "some platforms reserve names containing 'claude' or 'anthropic'; consider another name",
                "SKILL.md",
            )

    # --- description --------------------------------------------------------------------
    if not desc:
        report.add("error", "E-DESC", "`description` is required and must not be empty", "SKILL.md")
    else:
        if len(desc) > DESC_MAX:
            report.add("error", "E-DESC", f"`description` is {len(desc)} characters; the limit is {DESC_MAX}", "SKILL.md")
        if len(desc) < 60:
            report.add(
                "warn",
                "W-DESC-SHORT",
                "`description` is very short; say what the skill does AND when to use it",
                "SKILL.md",
            )
        if not TRIGGER_RE.search(desc):
            report.add(
                "warn",
                "W-DESC-TRIGGER",
                "`description` never says when to use the skill; agents choose skills from this text, so add "
                "something like 'Use when the user asks to ...'",
                "SKILL.md",
            )
        if re.match(r"^\s*(?:I|You|My|We)\b", desc):
            report.add("warn", "W-DESC-POV", "write the description in the third person (not 'I' or 'you')", "SKILL.md")
        if re.search(r"</?[A-Za-z][^>]*>", desc):
            report.add("warn", "W-DESC-XML", "avoid XML/HTML tags in the description; some platforms reject them", "SKILL.md")
    report.meta_tokens = est_tokens(name + " " + desc)
    report.body_tokens = est_tokens(body)

    # --- optional fields ----------------------------------------------------------------
    compat = fm.get("compatibility")
    if isinstance(compat, str) and len(compat) > COMPAT_MAX:
        report.add("error", "E-COMPAT", f"`compatibility` is {len(compat)} characters; the limit is {COMPAT_MAX}", "SKILL.md")
    meta = fm.get("metadata")
    if meta is not None and not isinstance(meta, dict):
        report.add("error", "E-METADATA", "`metadata` must be a map of text keys to text values", "SKILL.md")
    elif isinstance(meta, dict) and any(not isinstance(v, str) for v in meta.values()):
        report.add("error", "E-METADATA", "`metadata` values must be text (put numbers in quotes)", "SKILL.md")
    if not fm.get("license"):
        report.add(
            "warn",
            "W-LICENSE",
            "no `license` field; add one (for example `license: MIT`) so others may reuse the skill",
            "SKILL.md",
        )
    for key in fm:
        if key not in KNOWN_FIELDS and key not in ("context", "hooks"):
            report.add(
                "info",
                "I-FIELD",
                f"`{key}` is not in the open spec; agents that follow the spec strictly will ignore it",
                "SKILL.md",
            )

    # --- features that only some agents support -----------------------------------------
    if fm.get("allowed-tools"):
        report.features.append("allowed-tools")
    if str(fm.get("context", "")).strip() == "fork":
        report.features.append("context: fork")
    if "hooks" in fm:
        report.features.append("hooks")
    for note in portability_notes(report.features):
        report.add("warn", "W-FEATURE", note, "SKILL.md")

    # --- body ---------------------------------------------------------------------------
    if not body.strip():
        report.add("error", "E-BODY", "SKILL.md has no instructions after the frontmatter", "SKILL.md")
    n_lines = body.count("\n") + 1
    if n_lines > 500 or report.body_tokens > 5000:
        report.add(
            "warn",
            "W-BODY-LONG",
            f"the body is {n_lines} lines (~{report.body_tokens} tokens); the spec recommends staying under 500 "
            "lines and ~5000 tokens, so move detail into references/",
            "SKILL.md",
        )

    # --- files the instructions point at, and portability hints -------------------------
    docs: List[Tuple[str, str]] = [("SKILL.md", text)]
    ref_dir = os.path.join(skill_dir, "references")
    if os.path.isdir(ref_dir):
        for fname in sorted(os.listdir(ref_dir)):
            if fname.lower().endswith(".md"):
                with open(os.path.join(ref_dir, fname), "rb") as handle:
                    docs.append(("references/" + fname, handle.read().decode("utf-8", errors="replace")))
    seen_refs = set()
    for rel, content in docs:
        for code, rx, msg in PORT_RULES:
            m = rx.search(content)
            if m:
                report.add("warn", code, msg + f" ({m.group(0).strip()!r})", f"{rel}:{_line_of(content, m.start())}")
        if rel != "SKILL.md":
            continue
        for m in REF_RE.finditer(body):
            ref = m.group(1)
            if ref in seen_refs:
                continue
            seen_refs.add(ref)
            if not os.path.exists(os.path.join(skill_dir, *ref.split("/"))):
                report.add("warn", "W-REF-MISSING", f"SKILL.md mentions {ref}, but that file does not exist", "SKILL.md")
        if re.search(r"^\s*(?:\$\s+)?python\s", content, re.M):
            report.add(
                "info",
                "I-PYTHON",
                "an example calls `python`; macOS and some Linux systems only have `python3`",
                "SKILL.md",
            )

    scripts_dir = os.path.join(skill_dir, "scripts")
    script_names = sorted(os.listdir(scripts_dir)) if os.path.isdir(scripts_dir) else []
    compat_text = compat if isinstance(compat, str) else ""
    if any(s.endswith(".py") for s in script_names) and not re.search(r"python", compat_text, re.I):
        report.add("info", "I-COMPAT", "scripts need Python; say so in `compatibility` (for example 'Needs Python 3.8+')", "SKILL.md")
    only_sh = script_names and all(s.endswith(".sh") for s in script_names)
    if only_sh and not re.search(r"bash|shell|wsl", compat_text, re.I):
        report.add("info", "I-SHELL", "scripts are shell-only; Windows users need WSL or Git Bash. Mention it in `compatibility`", "SKILL.md")

    report.add(
        "info",
        "I-TOKENS",
        f"about {report.meta_tokens} tokens are always loaded (name + description) and ~{report.body_tokens} when the skill runs",
        "",
    )
    return report


# --------------------------------------------------------------------------- discovery
def find_skills(path: str) -> List[str]:
    p = os.path.abspath(path)
    if os.path.isfile(p):
        return [os.path.dirname(p)] if os.path.basename(p).lower() == "skill.md" else []
    found: List[str] = []
    for root, dirs, files in os.walk(p):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        if any(f.lower() == "skill.md" for f in files):
            found.append(root)
            dirs[:] = []
    return sorted(found)


@dataclass
class CheckResult:
    skills: List[SkillReport]
    repo_issues: List[Issue] = field(default_factory=list)

    @property
    def errors(self) -> int:
        return sum(s.count("error") for s in self.skills) + sum(1 for i in self.repo_issues if i.level == "error")

    @property
    def warnings(self) -> int:
        return sum(s.count("warn") for s in self.skills) + sum(1 for i in self.repo_issues if i.level == "warn")


def check_repo_files(root: str) -> List[Issue]:
    """Extra checks for a repo that is about to be published."""
    issues: List[Issue] = []
    readme = os.path.join(root, "README.md")
    if not os.path.isfile(readme):
        issues.append(Issue("warn", "W-README", "no README.md at the repo root", "README.md"))
        return issues
    with open(readme, "rb") as handle:
        text = handle.read().decode("utf-8", errors="replace")
    for m in re.finditer(r"<!--\s*TODO\(ship-skill\)", text):
        issues.append(Issue("warn", "W-README-TODO", "a TODO(ship-skill) marker is still in the README", f"README.md:{_line_of(text, m.start())}"))
    if re.search(r"\bOWNER\b", text):
        issues.append(Issue("warn", "W-OWNER", "README still contains the OWNER placeholder; run `fill-owner`", "README.md"))
    if not os.path.isfile(os.path.join(root, "LICENSE")):
        issues.append(Issue("warn", "W-LICENSE-FILE", "no LICENSE file at the repo root", "LICENSE"))
    return issues


def check_path(path: str, repo: bool = False) -> CheckResult:
    dirs = find_skills(path)
    reports = [check_skill(d) for d in dirs]
    if not reports:
        r = SkillReport(name=os.path.basename(os.path.abspath(path)), path=os.path.abspath(path))
        r.add("error", "E-FILE", "no SKILL.md found here (the file name must be exactly SKILL.md)")
        reports = [r]
    result = CheckResult(reports)
    if repo and os.path.isdir(path):
        result.repo_issues = check_repo_files(os.path.abspath(path))
    return result


# --------------------------------------------------------------------------- build: templates
class ShipError(Exception):
    """A problem the user can fix; shown without a traceback."""


MIT_TEXT = """MIT License

Copyright (c) @@YEAR@@ @@AUTHOR@@

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""

UNLICENSE_TEXT = """This is free and unencumbered software released into the public domain.

Anyone is free to copy, modify, publish, use, compile, sell, or
distribute this software, either in source code form or as a compiled
binary, for any purpose, commercial or non-commercial, and by any
means.

In jurisdictions that recognize copyright laws, the author or authors
of this software dedicate any and all copyright interest in the
software to the public domain. We make this dedication for the benefit
of the public at large and to the detriment of our heirs and
successors. We intend this dedication to be an overt act of
relinquishment in perpetuity of all present and future rights to this
software under copyright law.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND,
EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF
MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT.
IN NO EVENT SHALL THE AUTHORS BE LIABLE FOR ANY CLAIM, DAMAGES OR
OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE,
ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR
OTHER DEALINGS IN THE SOFTWARE.

For more information, please refer to <https://unlicense.org>
"""
LICENSE_TEXTS = {"MIT": MIT_TEXT, "Unlicense": UNLICENSE_TEXT}

GITIGNORE = """# OS
.DS_Store
Thumbs.db

# Python
__pycache__/
*.pyc
.venv/
venv/

# Node
node_modules/

# Editors
.vscode/
.idea/

# Build output (attach .skill files to a GitHub Release instead)
dist/
*.zip
*.skill
"""

CONTRIBUTING = """# Contributing

Thanks for helping make `@@NAME@@` better.

1. Fork the repo and create a branch.
2. Edit `skills/@@NAME@@/SKILL.md` (or the files next to it).
3. Check your changes against the Agent Skills spec:

   ```bash
   python tools/ship_skill.py check skills --strict
   ```

4. Open a pull request that says what changed and why. A short before/after example helps.

Keep `SKILL.md` under about 500 lines and move long material into `references/`.
"""

WORKFLOW = """name: validate

on:
  push:
    branches: [main]
  pull_request:

jobs:
  check:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - name: Check skills against the Agent Skills spec
        run: python tools/ship_skill.py check skills
"""


def first_sentence(text: str, limit: int = 220) -> str:
    text = " ".join(text.split())
    sentence = re.split(r"(?<=[.!?])\s+", text, maxsplit=1)[0]
    return sentence if len(sentence) <= limit else sentence[: limit - 3].rstrip() + "..."


def agents_markdown() -> str:
    rows = ["| Agent | Project folder | Global folder |", "| --- | --- | --- |"]
    for _id, name, proj, glob, *_ in AGENTS:
        rows.append(f"| {name} | `{proj}` | `{glob}` |")
    return "\n".join(rows)


def render_tree(root: str, max_depth: int = 4, max_entries: int = 14) -> str:
    lines = [os.path.basename(os.path.abspath(root)) + "/"]

    def walk(path: str, prefix: str, depth: int) -> None:
        entries = sorted(
            (e for e in os.listdir(path) if e not in SKIP_DIRS and e not in SKIP_FILES and not e.endswith(".pyc")),
            key=lambda e: (not os.path.isdir(os.path.join(path, e)), e.lower()),
        )
        shown, hidden = entries[:max_entries], len(entries) - max_entries
        for idx, entry in enumerate(shown):
            last = idx == len(shown) - 1 and hidden <= 0
            full = os.path.join(path, entry)
            lines.append(prefix + ("\u2514\u2500\u2500 " if last else "\u251c\u2500\u2500 ") + entry + ("/" if os.path.isdir(full) else ""))
            if os.path.isdir(full) and depth < max_depth:
                walk(full, prefix + ("    " if last else "\u2502   "), depth + 1)
        if hidden > 0:
            lines.append(prefix + f"\u2514\u2500\u2500 ... {hidden} more")

    walk(root, "", 1)
    return "\n".join(lines)


def render_readme(info: Dict[str, Any]) -> str:
    name, owner, repo = info["name"], info["owner"], info["repo"]
    desc = info["description"]
    lic = info["license"]
    out: List[str] = []
    out.append(f"# {name}")
    out.append("")
    out.append(f"> {first_sentence(desc)}")
    out.append("")
    out.append(
        "<!-- TODO(ship-skill): replace the line above with ONE sentence about the pain this solves: "
        "who is it for and what do they get? -->"
    )
    out.append("")
    out.append(
        f"[![validate](https://github.com/{owner}/{repo}/actions/workflows/validate.yml/badge.svg)]"
        f"(https://github.com/{owner}/{repo}/actions/workflows/validate.yml)"
        f" ![license: {lic}](https://img.shields.io/badge/license-{lic.replace('-', '--')}-blue.svg)"
        " ![format: Agent Skills](https://img.shields.io/badge/format-Agent%20Skills-6f42c1.svg)"
    )
    out.append("")
    out.append("## What it does")
    out.append("")
    out.append(desc)
    out.append("")
    out.append("## Try it in 30 seconds")
    out.append("")
    out.append(
        "<!-- TODO(ship-skill): paste a real prompt and the real result (a screenshot or pasted output). "
        "Never invent output. -->"
    )
    out.append("")
    out.append("Ask your agent:")
    out.append("")
    out.append(f'- "Use the {name} skill to ..." <!-- TODO(ship-skill): write a real example prompt -->')
    out.append("")
    out.append("## Install")
    out.append("")
    out.append("Works with any agent that reads the open [Agent Skills](https://agentskills.io) format.")
    out.append("")
    out.append("```bash")
    out.append(f"npx skills add {owner}/{repo}")
    out.append("```")
    out.append("")
    out.append(
        "Needs Node.js 22.20 or later. Skills install into the current project; add `-g` to install for every "
        "project, or `-a <agent>` to choose one agent."
    )
    out.append("")
    out.append("<details><summary>Manual install</summary>")
    out.append("")
    out.append(f"Copy the folder `skills/{name}/` into your agent's skills folder:")
    out.append("")
    out.append(agents_markdown())
    out.append("")
    out.append(
        f"Folders come from the `npx skills` docs ({AGENTS_SOURCE}) and can change; "
        "`npx skills add` always knows the current ones."
    )
    out.append("</details>")
    out.append("")
    out.append(
        f"**Claude app:** download `{name}.skill` from the latest Release and add it in Claude's skills settings."
    )
    out.append("")
    out.append(
        f"**Agent without skills support?** Paste the body of `skills/{name}/SKILL.md` into your `AGENTS.md` "
        "(or your tool's rules file)."
    )
    out.append("")
    out.append("## Requirements")
    out.append("")
    out.append(info["compat"] or "None beyond an agent that can read skills.")
    out.append("")
    out.append("## Repo layout")
    out.append("")
    out.append("```text")
    out.append(info["tree"])
    out.append("```")
    out.append("")
    out.append("## Contributing")
    out.append("")
    out.append(
        "Issues and pull requests are welcome. Run `python tools/ship_skill.py check skills --strict` before you "
        "open a PR (see [CONTRIBUTING.md](CONTRIBUTING.md))."
    )
    out.append("")
    out.append("## License")
    out.append("")
    out.append(f"{lic}. See [LICENSE](LICENSE)." if info["has_license_file"] else f"{lic}.")
    if info["credit"]:
        out.append("")
        out.append(f"<sub>Checked and packaged with [ship-skill]({HOME_URL}).</sub>")
    return "\n".join(out) + "\n"


def derive_topics(name: str, has_python: bool) -> List[str]:
    base = ["agent-skills", "ai-agents", "skill-md", "claude-code", "codex", "gemini-cli", "cursor", "github-copilot"]
    stop = {"the", "and", "for", "with", "skill", "skills", "agent", "agents"}
    words = [w for w in name.split("-") if len(w) >= 3 and w not in stop]
    extra = words[:4] + (["python"] if has_python else [])
    topics: List[str] = []
    for t in base + extra:
        if re.match(r"^[a-z0-9][a-z0-9-]{0,49}$", t) and t not in topics:
            topics.append(t)
    return topics[:20]


LAUNCH = """# Launch checklist for @@NAME@@

Made by ship-skill. Nothing here is automatic, and nobody can promise stars. These steps remove the usual
reasons people leave a repo in the first ten seconds.

## 1. Before you push (10 minutes)
- [ ] Fill in your GitHub username: `python tools/ship_skill.py fill-owner . YOUR_GITHUB_USERNAME` (run it inside the repo folder).
- [ ] Resolve every `TODO(ship-skill)` in README.md. Write the one-sentence hook and add a real demo
      (a screenshot or pasted output; never invent output).
- [ ] `python tools/ship_skill.py check . --repo --strict` shows no errors or warnings.
- [ ] Use the skill yourself in two different agents.

## 2. Create the repository
Create it under your own account.

```bash
cd @@REPO@@
git init -b main
git add .
git commit -m "Initial release"
gh repo create @@OWNER@@/@@REPO@@ --public --source=. --push
```

No `gh` command? Create an empty public repo on github.com (no README, no license) and run the push commands it shows.

## 3. Settings on github.com
- **About** (keep it under about 350 characters): `@@ABOUT@@`
- **Topics** (up to 20): @@TOPICS@@
- **Social preview** (Settings, General): a 1280x640 image works well. It is the card shown when the link is shared.
- **Release**: create `v0.1.0` and attach `@@NAME@@.skill` so people can try it without cloning.
- **Pin** the repo on your profile.

## 4. Test the install like a stranger
In an empty folder run `npx skills add @@OWNER@@/@@REPO@@` (needs Node.js 22.20 or later). If it fails, fix it before sharing.

## 5. Share it without spamming
- Share where people already look for skills for your agents, and read each community's self-promotion rules first.
- Show the demo, not the pitch: a ten-line before and after beats a paragraph.
- Ask for feedback, not stars. People star things that helped them.
- Look for "awesome" lists for the agents you support and open a pull request with a one-line entry.
- Answer every issue and comment quickly during the first week.

## 6. About Starstruck
GitHub's Starstruck achievement needs 16 stars on a single repository (later tiers are 128, 512 and 4,096), which is
why one focused repo beats many small ones. Please do not buy stars or trade them in groups; that goes against the spirit
of the achievement and can get an account flagged. The badge can take a while to appear on your profile.

## 7. After launch
Ship a small fix within a week. Visible activity tells newcomers that the project is alive.
"""


def render_launch(info: Dict[str, Any]) -> str:
    about = (first_sentence(info["description"], 200) + " Works with Claude Code, Codex, Gemini CLI, Cursor and more.")[:350]
    topics = ", ".join(f"`{t}`" for t in info["topics"])
    text = LAUNCH
    for key, value in {
        "@@NAME@@": info["name"],
        "@@REPO@@": info["repo"],
        "@@OWNER@@": info["owner"],
        "@@ABOUT@@": about.replace("`", "'"),
        "@@TOPICS@@": topics,
    }.items():
        text = text.replace(key, value)
    return text


# --------------------------------------------------------------------------- build: packaging
def _is_executable(path: str) -> bool:
    try:
        if os.stat(path).st_mode & stat.S_IXUSR:
            return True
        with open(path, "rb") as handle:
            return handle.read(2) == b"#!"
    except OSError:
        return False


def make_zip(src_dir: str, zip_path: str, top: str, skip_root_dirs: Tuple[str, ...] = ()) -> int:
    """Zip src_dir under one top-level folder. Skips junk and symlinks. Returns the file count."""
    count = 0
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for root, dirs, files in os.walk(src_dir):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not (root == src_dir and d in skip_root_dirs))
            for fname in sorted(files):
                full = os.path.join(root, fname)
                if fname in SKIP_FILES or fname.endswith(".pyc") or os.path.islink(full):
                    continue
                rel = os.path.relpath(full, src_dir).replace(os.sep, "/")
                info = zipfile.ZipInfo(f"{top}/{rel}", date_time=(2026, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = (0o755 if _is_executable(full) else 0o644) << 16
                with open(full, "rb") as handle:
                    zf.writestr(info, handle.read())
                count += 1
    return count


def _ignore_junk(_dir: str, names: List[str]) -> List[str]:
    return [n for n in names if n in SKIP_DIRS or n in SKIP_FILES or n.endswith(".pyc")]


def _write(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def build(
    skill_path: str,
    owner: str,
    repo: Optional[str] = None,
    license_id: Optional[str] = None,
    author: Optional[str] = None,
    out: str = ".",
    credit: bool = True,
    force: bool = False,
    allow_errors: bool = False,
) -> Dict[str, Any]:
    dirs = find_skills(skill_path)
    if len(dirs) != 1:
        raise ShipError(f"point build at ONE skill folder (found {len(dirs)} under {skill_path})")
    skill_dir = dirs[0]
    report = check_skill(skill_dir)
    if report.count("error") and not allow_errors:
        problems = "; ".join(f"{i.code}: {i.message}" for i in report.issues if i.level == "error")
        raise ShipError("fix these errors first (or pass --allow-errors): " + problems)
    with open(os.path.join(skill_dir, "SKILL.md"), "rb") as handle:
        fm, _err, _n = parse_frontmatter(handle.read().decode("utf-8", errors="replace"))
    name = os.path.basename(skill_dir)
    if not re.match(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$", owner):
        raise ShipError(f"{owner!r} does not look like a GitHub username (letters, numbers and hyphens)")
    repo = repo or name
    if not re.match(r"^[A-Za-z0-9._-]{1,100}$", repo):
        raise ShipError(f"{repo!r} is not a valid repository name")
    out = os.path.abspath(out)
    if out == skill_dir or out.startswith(skill_dir + os.sep):
        raise ShipError("--out must be outside the skill folder")
    dest = os.path.join(out, repo)
    if os.path.isdir(dest) and os.listdir(dest) and not force:
        raise ShipError(f"{dest} already exists and is not empty; use --force to overwrite the files ship-skill writes")
    os.makedirs(dest, exist_ok=True)

    shutil.copytree(skill_dir, os.path.join(dest, "skills", name), ignore=_ignore_junk, dirs_exist_ok=True)
    tools_dir = os.path.join(dest, "tools")
    os.makedirs(tools_dir, exist_ok=True)
    shutil.copy2(os.path.abspath(__file__), os.path.join(tools_dir, "ship_skill.py"))

    if credit and "/OWNER/" in HOME_URL:
        credit = False  # the tool's own home URL is still a placeholder: a link would be broken
        notes_credit = "Credit line skipped: run `fill-owner` in the ship-skill repo so its home URL is real."
    else:
        notes_credit = ""
    chosen = license_id or (fm.get("license") if isinstance(fm.get("license"), str) else "") or "MIT"
    has_license_file = chosen in LICENSE_TEXTS
    notes: List[str] = [notes_credit] if notes_credit else []
    if has_license_file:
        holder = author or owner
        _write(os.path.join(dest, "LICENSE"), LICENSE_TEXTS[chosen].replace("@@YEAR@@", "2026").replace("@@AUTHOR@@", holder))
    else:
        notes.append(f"No LICENSE file written: add the official {chosen} text from choosealicense.com.")
    _write(os.path.join(dest, ".gitignore"), GITIGNORE)
    _write(os.path.join(dest, "CONTRIBUTING.md"), CONTRIBUTING.replace("@@NAME@@", name))
    _write(os.path.join(dest, ".github", "workflows", "validate.yml"), WORKFLOW)

    desc = fm.get("description") if isinstance(fm.get("description"), str) else ""
    compat = fm.get("compatibility") if isinstance(fm.get("compatibility"), str) else ""
    scripts_dir = os.path.join(skill_dir, "scripts")
    has_python = os.path.isdir(scripts_dir) and any(f.endswith(".py") for f in os.listdir(scripts_dir))
    info: Dict[str, Any] = {
        "name": name, "owner": owner, "repo": repo, "description": desc, "license": chosen,
        "compat": compat, "credit": credit, "has_license_file": has_license_file,
        "topics": derive_topics(name, has_python), "tree": "",
    }
    _write(os.path.join(dest, "README.md"), "placeholder")  # so the tree lists it
    info["tree"] = render_tree(dest)
    _write(os.path.join(dest, "README.md"), render_readme(info))

    repo_zip = os.path.join(out, repo + ".zip")
    skill_file = os.path.join(out, name + ".skill")
    n_repo = make_zip(dest, repo_zip, repo)
    n_skill = make_zip(skill_dir, skill_file, name, skip_root_dirs=("evals",))
    launch_path = os.path.join(out, "LAUNCH-CHECKLIST.md")
    _write(launch_path, render_launch(info))
    return {
        "repo_dir": dest, "repo_zip": repo_zip, "skill_file": skill_file, "launch": launch_path,
        "files_in_zip": n_repo, "files_in_skill": n_skill, "warnings": report.count("warn"),
        "notes": notes, "name": name, "owner": owner, "repo": repo,
    }


def fill_owner(repo_dir: str, user: str) -> List[str]:
    """Replace the OWNER placeholder in the docs and CI files of a repo made by `build`."""
    if not re.match(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$", user):
        raise ShipError(f"{user!r} does not look like a GitHub username (letters, numbers and hyphens)")
    repo_dir = os.path.abspath(repo_dir)
    if not os.path.isdir(repo_dir):
        raise ShipError(f"{repo_dir} is not a folder")
    targets = [os.path.join(repo_dir, n) for n in ("README.md", "CONTRIBUTING.md")]
    wf = os.path.join(repo_dir, ".github", "workflows")
    if os.path.isdir(wf):
        targets += [os.path.join(wf, f) for f in sorted(os.listdir(wf)) if f.endswith((".yml", ".yaml"))]
    changed: List[str] = []
    for path in targets:
        if not os.path.isfile(path):
            continue
        with open(path, "rb") as handle:
            text = handle.read().decode("utf-8")
        new = re.sub(r"\bOWNER\b", user, text)
        if new != text:
            _write(path, new)
            changed.append(os.path.relpath(path, repo_dir))
    # Only the ship-skill repo itself carries the tool's own home URL.
    if os.path.isdir(os.path.join(repo_dir, "skills", "ship-skill")):
        for rel in (("skills", "ship-skill", "scripts", "ship_skill.py"), ("tools", "ship_skill.py")):
            path = os.path.join(repo_dir, *rel)
            if os.path.isfile(path):
                with open(path, "rb") as handle:
                    text = handle.read().decode("utf-8")
                new = text.replace(PLACEHOLDER_HOME, f"https://github.com/{user}/ship-skill")
                if new != text:
                    _write(path, new)
                    changed.append(os.path.relpath(path, repo_dir))
    return changed


# --------------------------------------------------------------------------- reports
def _short(path: str) -> str:
    try:
        rel = os.path.relpath(path)
    except ValueError:  # different drive on Windows
        return path
    return rel if not rel.startswith("..") else path


def render_check(result: CheckResult, color: bool = False, show_path: bool = True) -> str:
    def paint(text: str, code: str) -> str:
        return f"\033[{code}m{text}\033[0m" if color else text

    tags = {"error": paint("[ERROR]", "1;31"), "warn": paint("[WARN] ", "33"), "info": paint("[info] ", "2")}
    order = {"error": 0, "warn": 1, "info": 2}
    lines: List[str] = []
    for s in result.skills:
        lines.append(paint(s.name, "1") + (f"  ({_short(s.path)})" if show_path else ""))
        for i in sorted(s.issues, key=lambda x: order[x.level]):
            suffix = f" ({i.where})" if i.where else ""
            lines.append(f"  {tags[i.level]} {i.code}: {i.message}{suffix}")
        verdict = paint("FAIL", "1;31") if s.count("error") else paint("PASS", "1;32")
        lines.append(f"  -> {verdict}: {s.count('error')} error(s), {s.count('warn')} warning(s)")
        lines.append("")
    for i in result.repo_issues:
        suffix = f" ({i.where})" if i.where else ""
        lines.append(f"{tags[i.level]} {i.code}: {i.message}{suffix}")
    if result.repo_issues:
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def result_json(result: CheckResult, strict: bool) -> Dict[str, Any]:
    ok = result.errors == 0 and not (strict and result.warnings)
    return {
        "tool": "ship-skill",
        "version": __version__,
        "ok": ok,
        "errors": result.errors,
        "warnings": result.warnings,
        "skills": [
            {
                "name": s.name,
                "path": s.path,
                "ok": s.count("error") == 0,
                "tokens": {"always_loaded": s.meta_tokens, "when_used": s.body_tokens},
                "features": s.features,
                "issues": [i.to_dict() for i in s.issues],
            }
            for s in result.skills
        ],
        "repo_issues": [i.to_dict() for i in result.repo_issues],
    }


def render_build(info: Dict[str, Any], show_dir: bool = True) -> str:
    def p(path: str) -> str:
        return _short(path) if show_dir else os.path.basename(path)

    lines = [
        f"Built {info['name']} for {info['owner']}",
        "",
        f"  repo folder    {p(info['repo_dir'])}/",
        f"  repo zip       {p(info['repo_zip'])}  ({info['files_in_zip']} files)",
        f"  skill file     {p(info['skill_file'])}  ({info['files_in_skill']} files, for Claude and other skill uploaders)",
        f"  launch notes   {p(info['launch'])}",
    ]
    for note in info["notes"]:
        lines.append(f"  note: {note}")
    lines += [
        "",
        "Next",
        "  1. Open README.md and resolve the TODO(ship-skill) markers (the hook sentence and a real demo).",
        "  2. Inside the repo folder run: python tools/ship_skill.py check . --repo --strict",
        "  3. Follow LAUNCH-CHECKLIST.md to publish.",
    ]
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------- demo
DEMO_SKILL = """---
name: meeting-minutes
description: Turn raw meeting notes or a call transcript into clean minutes with decisions, owners and deadlines. Use when the user pastes notes from a meeting and asks for minutes, a recap, action items or a follow-up email.
---

# Meeting minutes

1. Read the notes and list every decision, and who made it.
2. List action items as owner, task and due date. Ask the user when a date is missing.
3. Track your progress with the TodoWrite tool.
4. Write the minutes using references/template.md.
"""
DEMO_TEMPLATE = "# Minutes: <meeting title>\n\n**Date:** ...\n\n## Decisions\n- ...\n\n## Action items\n| Owner | Task | Due |\n| --- | --- | --- |\n"


def run_demo() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        skill = os.path.join(tmp, "meeting-minutes")
        _write(os.path.join(skill, "SKILL.md"), DEMO_SKILL)
        _write(os.path.join(skill, "references", "template.md"), DEMO_TEMPLATE)
        print("A throwaway skill was created in a temp folder (it is deleted when this finishes).\n")
        print("$ python ship_skill.py check meeting-minutes")
        print(render_check(check_path(skill), show_path=False))
        print("$ python ship_skill.py build meeting-minutes --owner demo-user")
        info = build(skill, owner="demo-user", out=os.path.join(tmp, "out"), credit=False)
        print(render_build(info, show_dir=False))
        print("The repo it generated:\n")
        print(render_tree(info["repo_dir"], max_depth=3))
        print("\nThe top of the README it wrote:\n")
        with open(os.path.join(info["repo_dir"], "README.md"), encoding="utf-8") as handle:
            for line in handle.read().splitlines()[:14]:
                print("  | " + line)
    return 0


# --------------------------------------------------------------------------- CLI
def main(argv: Optional[List[str]] = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")  # type: ignore[attr-defined]
        except Exception:
            pass
    parser = argparse.ArgumentParser(
        prog="ship_skill.py",
        description="Check an agent skill against the spec, then package it as a GitHub-ready repo.",
    )
    parser.add_argument("--version", action="version", version="ship-skill " + __version__)
    sub = parser.add_subparsers(dest="cmd")

    c = sub.add_parser("check", help="validate skills and flag features that only some agents support")
    c.add_argument("path", help="a skill folder, a SKILL.md file, or a folder that contains skills")
    c.add_argument("--strict", action="store_true", help="exit with status 1 on warnings too")
    c.add_argument("--json", action="store_true", help="print machine-readable JSON")
    c.add_argument("--repo", action="store_true", help="also check README, LICENSE and leftover placeholders")

    b = sub.add_parser("build", help="turn one skill into a repo folder, zip, .skill file and launch checklist")
    b.add_argument("path", help="the skill folder (contains SKILL.md)")
    b.add_argument("--owner", required=True, help="your GitHub username")
    b.add_argument("--repo", help="repository name (default: the skill name)")
    b.add_argument("--license", dest="license_id", help="MIT or Unlicense (default: the skill's license field, else MIT)")
    b.add_argument("--author", help="name for the copyright line (default: the owner)")
    b.add_argument("--out", default=".", help="where to write the results (default: the current folder)")
    b.add_argument("--no-credit", action="store_true", help="leave the 'packaged with ship-skill' line out of the README")
    b.add_argument("--force", action="store_true", help="write into a folder that already exists (never deletes anything)")
    b.add_argument("--allow-errors", action="store_true", help="build even if the spec check reports errors")

    f = sub.add_parser("fill-owner", help="replace the OWNER placeholder in a repo's docs and CI files")
    f.add_argument("repo_dir")
    f.add_argument("user", help="your GitHub username")

    a = sub.add_parser("agents", help="show where each agent looks for skills")
    g = a.add_mutually_exclusive_group()
    g.add_argument("--markdown", action="store_true", help="print a Markdown table (default)")
    g.add_argument("--json", action="store_true", help="print JSON")

    sub.add_parser("demo", help="see check and build work on a throwaway skill")

    args = parser.parse_args(argv)
    if not args.cmd:
        parser.print_help()
        return 2
    try:
        if args.cmd == "check":
            if not os.path.exists(args.path):
                raise ShipError(f"{args.path} does not exist")
            result = check_path(args.path, repo=args.repo)
            if args.json:
                print(json.dumps(result_json(result, args.strict), indent=2))
            else:
                use_color = sys.stdout.isatty() and "NO_COLOR" not in os.environ
                sys.stdout.write(render_check(result, color=use_color))
                failed = result.errors or (args.strict and result.warnings)
                print("Result: " + ("FAIL" if failed else "PASS") + f" ({result.errors} error(s), {result.warnings} warning(s))")
            return 1 if (result.errors or (args.strict and result.warnings)) else 0
        if args.cmd == "build":
            info = build(
                args.path, args.owner, repo=args.repo, license_id=args.license_id, author=args.author,
                out=args.out, credit=not args.no_credit,
                force=args.force, allow_errors=args.allow_errors,
            )
            sys.stdout.write(render_build(info))
            return 0
        if args.cmd == "fill-owner":
            changed = fill_owner(args.repo_dir, args.user)
            print("Updated: " + (", ".join(changed) if changed else "nothing (no OWNER placeholder found)"))
            return 0
        if args.cmd == "agents":
            if args.json:
                keys = ("id", "name", "project_folder", "global_folder", "allowed_tools", "context_fork", "hooks")
                print(json.dumps([dict(zip(keys, row)) for row in AGENTS], indent=2))
            else:
                print(agents_markdown())
                print(f"\nSource: {AGENTS_SOURCE}. Edit AGENTS in this file to add or fix an agent.")
            return 0
        if args.cmd == "demo":
            return run_demo()
    except ShipError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    sys.exit(main())

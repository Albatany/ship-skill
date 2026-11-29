"""Tests for ship-skill. Run with:  python -m unittest discover -s tests -v"""
import contextlib
import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPT = os.path.join(ROOT, "skills", "ship-skill", "scripts", "ship_skill.py")

_spec = importlib.util.spec_from_file_location("ship_skill", SCRIPT)
ss = importlib.util.module_from_spec(_spec)
sys.modules["ship_skill"] = ss  # dataclasses need the module to be registered
_spec.loader.exec_module(ss)

GOOD_DESC = "Does a demo thing for the tests. Use when the user asks for a demo of the tests."


def write(path, text, mode=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    if mode is not None:
        os.chmod(path, mode)


def make_skill(root, name="demo-skill", fm=None, body="# Demo\n\nDo the demo.\n", files=None):
    folder = os.path.join(root, name)
    frontmatter = fm if fm is not None else f"name: {name}\ndescription: {GOOD_DESC}\nlicense: MIT"
    write(os.path.join(folder, "SKILL.md"), "---\n" + frontmatter + "\n---\n\n" + body)
    for rel, text in (files or {}).items():
        write(os.path.join(folder, *rel.split("/")), text)
    return folder


def codes(report, level=None):
    return {i.code for i in report.issues if level is None or i.level == level}


def run_cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = ss.main(list(argv))
    return code, out.getvalue(), err.getvalue()


class TmpCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name
        self.addCleanup(self._tmp.cleanup)


class FrontmatterTests(unittest.TestCase):
    def test_basic_fields(self):
        fm, err, n = ss.parse_frontmatter("---\nname: a-b\ndescription: Hello there\n---\nBody\n")
        self.assertIsNone(err)
        self.assertEqual(fm, {"name": "a-b", "description": "Hello there"})
        self.assertEqual(n, 4)

    def test_folded_and_literal_blocks(self):
        fm, _, _ = ss.parse_frontmatter("---\nname: x\ndescription: >-\n  one\n  two\nnotes: |\n  a\n  b\n---\n")
        self.assertEqual(fm["description"], "one two")
        self.assertEqual(fm["notes"], "a\nb")

    def test_quotes_and_colons_in_values(self):
        fm, _, _ = ss.parse_frontmatter('---\nname: x\ndescription: "Say: hello"\n---\n')
        self.assertEqual(fm["description"], "Say: hello")

    def test_metadata_block_and_flow_maps(self):
        fm, _, _ = ss.parse_frontmatter('---\nname: x\nmetadata:\n  author: bob\n  version: "1.0"\n---\n')
        self.assertEqual(fm["metadata"], {"author": "bob", "version": "1.0"})
        fm, _, _ = ss.parse_frontmatter('---\nname: x\nmetadata: {author: bob, version: "2"}\n---\n')
        self.assertEqual(fm["metadata"], {"author": "bob", "version": "2"})

    def test_unquoted_number_is_not_a_string(self):
        fm, _, _ = ss.parse_frontmatter("---\nname: x\nmetadata:\n  version: 1.0\n---\n")
        self.assertIsInstance(fm["metadata"]["version"], float)

    def test_list_value(self):
        fm, _, _ = ss.parse_frontmatter("---\nname: x\nallowed-tools:\n  - Read\n  - Bash(git:*)\n---\n")
        self.assertEqual(fm["allowed-tools"], ["Read", "Bash(git:*)"])

    def test_errors(self):
        self.assertIsNotNone(ss.parse_frontmatter("# no frontmatter\n")[1])
        self.assertIsNotNone(ss.parse_frontmatter("---\nname: x\n")[1])

    def test_windows_line_endings_and_bom(self):
        fm, err, _ = ss.parse_frontmatter("\ufeff---\r\nname: x\r\ndescription: y\r\n---\r\nBody\r\n")
        self.assertIsNone(err)
        self.assertEqual(fm["name"], "x")


class CheckTests(TmpCase):
    def test_clean_skill_is_clean(self):
        rep = ss.check_skill(make_skill(self.tmp))
        self.assertEqual(codes(rep, "error"), set())
        self.assertEqual(codes(rep, "warn"), set())
        self.assertIn("I-TOKENS", codes(rep, "info"))

    def test_bad_names(self):
        for bad in ("Bad_Name", "-lead", "trail-", "dou--ble", "UPPER", "a" * 65):
            with self.subTest(name=bad):
                fm = f"name: {bad}\ndescription: {GOOD_DESC}\nlicense: MIT"
                rep = ss.check_skill(make_skill(os.path.join(self.tmp, bad[:5] + str(len(bad))), name=bad, fm=fm))
                self.assertIn("E-NAME", codes(rep, "error"))

    def test_name_must_match_folder(self):
        fm = f"name: other-name\ndescription: {GOOD_DESC}\nlicense: MIT"
        rep = ss.check_skill(make_skill(self.tmp, name="demo-skill", fm=fm))
        self.assertIn("E-NAME-DIR", codes(rep, "error"))

    def test_reserved_word_in_name_warns(self):
        rep = ss.check_skill(make_skill(self.tmp, name="my-claude-helper"))
        self.assertIn("W-NAME-RESERVED", codes(rep, "warn"))

    def test_description_required_and_limited(self):
        rep = ss.check_skill(make_skill(self.tmp, fm="name: demo-skill\nlicense: MIT"))
        self.assertIn("E-DESC", codes(rep, "error"))
        long_fm = "name: long-one\ndescription: " + "x" * 1025 + "\nlicense: MIT"
        rep = ss.check_skill(make_skill(self.tmp, name="long-one", fm=long_fm))
        self.assertIn("E-DESC", codes(rep, "error"))
        ok_fm = "name: edge-one\ndescription: Use when needed. " + "x" * (1024 - len("Use when needed. ")) + "\nlicense: MIT"
        self.assertEqual(len(ok_fm.split("description: ")[1].split("\n")[0]), 1024)
        rep = ss.check_skill(make_skill(self.tmp, name="edge-one", fm=ok_fm))
        self.assertNotIn("E-DESC", codes(rep, "error"))

    def test_description_hints(self):
        fm = "name: demo-skill\ndescription: Formats stuff.\nlicense: MIT"
        rep = ss.check_skill(make_skill(self.tmp, fm=fm))
        self.assertTrue({"W-DESC-SHORT", "W-DESC-TRIGGER"} <= codes(rep, "warn"))
        fm = "name: pov-one\ndescription: I help you format documents into something much nicer than before.\nlicense: MIT"
        rep = ss.check_skill(make_skill(self.tmp, name="pov-one", fm=fm))
        self.assertIn("W-DESC-POV", codes(rep, "warn"))
        fm = "name: xml-one\ndescription: Use when asked. Wraps <b>things</b> in tags for the user every time.\nlicense: MIT"
        rep = ss.check_skill(make_skill(self.tmp, name="xml-one", fm=fm))
        self.assertIn("W-DESC-XML", codes(rep, "warn"))

    def test_compatibility_limit(self):
        fm = f"name: demo-skill\ndescription: {GOOD_DESC}\nlicense: MIT\ncompatibility: " + "y" * 501
        self.assertIn("E-COMPAT", codes(ss.check_skill(make_skill(self.tmp, fm=fm)), "error"))

    def test_metadata_values_must_be_text(self):
        fm = f"name: demo-skill\ndescription: {GOOD_DESC}\nlicense: MIT\nmetadata:\n  version: 1.0"
        self.assertIn("E-METADATA", codes(ss.check_skill(make_skill(self.tmp, fm=fm)), "error"))
        fm = f'name: demo-skill\ndescription: {GOOD_DESC}\nlicense: MIT\nmetadata:\n  version: "1.0"'
        self.assertNotIn("E-METADATA", codes(ss.check_skill(make_skill(os.path.join(self.tmp, "b"), fm=fm)), "error"))

    def test_missing_license_warns(self):
        fm = f"name: demo-skill\ndescription: {GOOD_DESC}"
        self.assertIn("W-LICENSE", codes(ss.check_skill(make_skill(self.tmp, fm=fm)), "warn"))

    def test_empty_body_is_an_error(self):
        self.assertIn("E-BODY", codes(ss.check_skill(make_skill(self.tmp, body="\n")), "error"))

    def test_long_body_warns(self):
        rep = ss.check_skill(make_skill(self.tmp, body="line\n" * 600))
        self.assertIn("W-BODY-LONG", codes(rep, "warn"))

    def test_missing_reference_files(self):
        body = "Run `scripts/run.py` and read references/guide.md and assets/logo.png.\n"
        rep = ss.check_skill(make_skill(self.tmp, body=body, files={"scripts/run.py": "print(1)\n"}))
        msgs = [i.message for i in rep.issues if i.code == "W-REF-MISSING"]
        self.assertEqual(len(msgs), 2)
        self.assertFalse(any("scripts/run.py" in m for m in msgs))

    def test_output_folders_like_docs_are_not_checked(self):
        rep = ss.check_skill(make_skill(self.tmp, body="Write the plan to docs/plans/2026-01-01.md\n"))
        self.assertNotIn("W-REF-MISSING", codes(rep))

    def test_portability_hints(self):
        body = (
            "Use the TodoWrite tool.\n"
            "Copy it to ~/.claude/skills/x.\n"
            "Export ${CLAUDE_PROJECT_DIR} first.\n"
            "Save to /mnt/user-data/outputs.\n"
        )
        rep = ss.check_skill(make_skill(self.tmp, body=body))
        self.assertTrue({"W-TOOL-NAME", "W-AGENT-PATH", "W-AGENT-ENV", "W-ABS-PATH"} <= codes(rep, "warn"))

    def test_portability_hints_in_references(self):
        rep = ss.check_skill(make_skill(self.tmp, files={"references/more.md": "Call AskUserQuestion now.\n"}))
        hit = [i for i in rep.issues if i.code == "W-TOOL-NAME"]
        self.assertEqual(hit[0].where.split(":")[0], "references/more.md")

    def test_feature_notes_name_the_agents(self):
        fm = (
            f"name: demo-skill\ndescription: {GOOD_DESC}\nlicense: MIT\n"
            "allowed-tools: Bash(git:*) Read\ncontext: fork\nhooks:\n  PreToolUse: x"
        )
        rep = ss.check_skill(make_skill(self.tmp, fm=fm))
        self.assertEqual(sorted(rep.features), ["allowed-tools", "context: fork", "hooks"])
        text = " ".join(i.message for i in rep.issues if i.code == "W-FEATURE")
        self.assertIn("Kiro CLI", text)   # does not honour allowed-tools
        self.assertIn("Claude Code", text)  # only agent with context: fork
        self.assertIn("Cline", text)      # hooks

    def test_unknown_field_is_info(self):
        fm = f"name: demo-skill\ndescription: {GOOD_DESC}\nlicense: MIT\nweird-field: yes"
        self.assertIn("I-FIELD", codes(ss.check_skill(make_skill(self.tmp, fm=fm)), "info"))

    def test_python_scripts_want_a_compatibility_note(self):
        rep = ss.check_skill(make_skill(self.tmp, files={"scripts/a.py": "print(1)\n"}))
        self.assertIn("I-COMPAT", codes(rep, "info"))

    def test_wrong_case_file_name(self):
        folder = os.path.join(self.tmp, "demo-skill")
        write(os.path.join(folder, "skill.md"), "---\nname: demo-skill\n---\nx\n")
        rep = ss.check_skill(folder)
        self.assertIn("E-FILE", codes(rep, "error"))
        self.assertIn("skill.md", rep.issues[0].message)

    def test_find_skills_walks_repos_and_skips_junk(self):
        make_skill(os.path.join(self.tmp, "skills"), "one-skill")
        make_skill(os.path.join(self.tmp, "skills"), "two-skill")
        make_skill(os.path.join(self.tmp, "node_modules", "pkg"), "ignored-skill")
        found = [os.path.basename(p) for p in ss.find_skills(self.tmp)]
        self.assertEqual(found, ["one-skill", "two-skill"])

    def test_check_path_with_nothing_to_check(self):
        res = ss.check_path(self.tmp)
        self.assertEqual(res.errors, 1)

    def test_check_path_accepts_the_skill_md_file(self):
        folder = make_skill(self.tmp)
        self.assertEqual(ss.check_path(os.path.join(folder, "SKILL.md")).errors, 0)

    def test_prose_mention_of_the_marker_is_not_a_todo(self):
        write(os.path.join(self.tmp, "README.md"), "Markers look like `TODO(ship-skill)` in comments.\n")
        write(os.path.join(self.tmp, "LICENSE"), "x")
        self.assertEqual(ss.check_repo_files(self.tmp), [])

    def test_repo_checks(self):
        write(os.path.join(self.tmp, "README.md"), "# x\n<!-- TODO(ship-skill): fix -->\nnpx skills add OWNER/x\n")
        got = {i.code for i in ss.check_repo_files(self.tmp)}
        self.assertEqual(got, {"W-README-TODO", "W-OWNER", "W-LICENSE-FILE"})
        self.assertEqual({i.code for i in ss.check_repo_files(os.path.join(self.tmp, "nope"))}, {"W-README"})


class BuildTests(TmpCase):
    def build(self, **kw):
        folder = kw.pop("folder", None) or make_skill(
            os.path.join(self.tmp, "src"),
            files={"scripts/run.py": "#!/usr/bin/env python3\nprint('hi')\n", "references/a.md": "A\n"},
        )
        return ss.build(folder, owner=kw.pop("owner", "alice"), out=kw.pop("out", os.path.join(self.tmp, "out")), **kw)

    def test_creates_the_whole_repo(self):
        info = self.build()
        d = info["repo_dir"]
        for rel in (
            "README.md", "LICENSE", ".gitignore", "CONTRIBUTING.md", ".github/workflows/validate.yml",
            "tools/ship_skill.py", "skills/demo-skill/SKILL.md", "skills/demo-skill/scripts/run.py",
        ):
            self.assertTrue(os.path.isfile(os.path.join(d, *rel.split("/"))), rel)
        self.assertTrue(os.path.isfile(info["repo_zip"]))
        self.assertTrue(os.path.isfile(info["skill_file"]))
        self.assertTrue(os.path.isfile(info["launch"]))

    def test_generated_repo_passes_its_own_checks(self):
        info = self.build()
        res = ss.check_path(os.path.join(info["repo_dir"], "skills"))
        self.assertEqual(res.errors, 0)
        # the copy of the tool inside the repo is the same tool
        with open(SCRIPT, "rb") as a, open(os.path.join(info["repo_dir"], "tools", "ship_skill.py"), "rb") as b:
            self.assertEqual(a.read(), b.read())

    def test_zip_layout_and_safety(self):
        info = self.build()
        with zipfile.ZipFile(info["repo_zip"]) as zf:
            names = zf.namelist()
        self.assertIn("demo-skill/README.md", names)
        self.assertIn("demo-skill/skills/demo-skill/SKILL.md", names)
        self.assertIn("demo-skill/.github/workflows/validate.yml", names)
        for n in names:
            self.assertFalse(n.startswith("/") or ".." in n.split("/"), n)
        with zipfile.ZipFile(info["skill_file"]) as zf:
            names = zf.namelist()
        self.assertIn("demo-skill/SKILL.md", names)
        self.assertIn("demo-skill/scripts/run.py", names)

    def test_junk_is_left_out_and_evals_only_leave_the_skill_file(self):
        folder = make_skill(
            os.path.join(self.tmp, "src"),
            files={"__pycache__/x.pyc": "x", "scripts/.DS_Store": "x", "evals/one.md": "case\n", "scripts/a.pyc": "x"},
        )
        info = self.build(folder=folder)
        with zipfile.ZipFile(info["repo_zip"]) as zf:
            repo_names = zf.namelist()
        with zipfile.ZipFile(info["skill_file"]) as zf:
            skill_names = zf.namelist()
        self.assertFalse(any("__pycache__" in n or n.endswith((".pyc", ".DS_Store")) for n in repo_names + skill_names))
        self.assertIn("demo-skill/skills/demo-skill/evals/one.md", repo_names)
        self.assertNotIn("demo-skill/evals/one.md", skill_names)

    @unittest.skipIf(os.name == "nt", "POSIX file modes")
    def test_scripts_stay_executable_in_the_zip(self):
        folder = make_skill(
            os.path.join(self.tmp, "src"),
            files={"scripts/run.sh": "#!/bin/sh\necho hi\n", "references/a.md": "A\n"},
        )
        os.chmod(os.path.join(folder, "scripts", "run.sh"), 0o755)
        info = self.build(folder=folder)
        with zipfile.ZipFile(info["skill_file"]) as zf:
            modes = {i.filename: (i.external_attr >> 16) & 0o777 for i in zf.infolist()}
        self.assertEqual(modes["demo-skill/scripts/run.sh"], 0o755)
        self.assertEqual(modes["demo-skill/references/a.md"], 0o644)

    def test_zips_are_reproducible(self):
        a = self.build(out=os.path.join(self.tmp, "o1"))
        b = self.build(out=os.path.join(self.tmp, "o2"))
        with open(a["repo_zip"], "rb") as fa, open(b["repo_zip"], "rb") as fb:
            self.assertEqual(fa.read(), fb.read())

    def test_readme_content(self):
        info = self.build()
        with open(os.path.join(info["repo_dir"], "README.md"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("npx skills add alice/demo-skill", text)
        self.assertIn("TODO(ship-skill)", text)
        self.assertIn("| Claude Code | `.claude/skills/` | `~/.claude/skills/` |", text)
        self.assertIn(GOOD_DESC.split(".")[0], text)
        self.assertIn("alice/demo-skill/actions/workflows/validate.yml", text)
        self.assertNotIn("OWNER", text)
        self.assertIn("```text\ndemo-skill/", text)
        self.assertLess(len(text.splitlines()), 150)

    def test_credit_line_is_optional(self):
        def readme(info):
            with open(os.path.join(info["repo_dir"], "README.md"), encoding="utf-8") as handle:
                return handle.read()

        with mock.patch.object(ss, "HOME_URL", "https://github.com/someone/ship-skill"):
            with_credit = self.build(credit=True, out=os.path.join(self.tmp, "a"))
            without = self.build(credit=False, out=os.path.join(self.tmp, "b"))
        self.assertIn("https://github.com/someone/ship-skill", readme(with_credit).split("## License")[1])
        self.assertNotIn("Checked and packaged", readme(without))

    def test_credit_is_skipped_while_the_home_url_is_a_placeholder(self):
        info = self.build(credit=True)
        with open(os.path.join(info["repo_dir"], "README.md"), encoding="utf-8") as handle:
            self.assertNotIn("Checked and packaged", handle.read())
        self.assertTrue(any("fill-owner" in n for n in info["notes"]))

    def test_license_choices(self):
        info = self.build(author="Alice A.", out=os.path.join(self.tmp, "m"))
        with open(os.path.join(info["repo_dir"], "LICENSE"), encoding="utf-8") as handle:
            self.assertIn("Copyright (c) 2026 Alice A.", handle.read())
        info = self.build(license_id="Unlicense", out=os.path.join(self.tmp, "u"))
        with open(os.path.join(info["repo_dir"], "LICENSE"), encoding="utf-8") as handle:
            self.assertIn("unencumbered", handle.read())
        info = self.build(license_id="Apache-2.0", out=os.path.join(self.tmp, "a"))
        self.assertFalse(os.path.exists(os.path.join(info["repo_dir"], "LICENSE")))
        self.assertTrue(any("choosealicense.com" in n for n in info["notes"]))

    def test_refuses_a_skill_with_errors(self):
        folder = make_skill(os.path.join(self.tmp, "src"), fm="name: demo-skill\nlicense: MIT")
        with self.assertRaises(ss.ShipError):
            self.build(folder=folder)
        info = self.build(folder=folder, allow_errors=True, out=os.path.join(self.tmp, "forced"))
        self.assertTrue(os.path.isdir(info["repo_dir"]))

    def test_needs_exactly_one_skill(self):
        make_skill(os.path.join(self.tmp, "many"), "aa-skill")
        make_skill(os.path.join(self.tmp, "many"), "bb-skill")
        with self.assertRaises(ss.ShipError):
            ss.build(os.path.join(self.tmp, "many"), owner="alice", out=os.path.join(self.tmp, "o"))

    def test_existing_output_needs_force_and_force_deletes_nothing(self):
        self.build()
        with self.assertRaises(ss.ShipError):
            self.build()
        keep = os.path.join(self.tmp, "out", "demo-skill", "my-notes.txt")
        write(keep, "mine")
        self.build(force=True)
        self.assertTrue(os.path.isfile(keep))

    def test_input_validation(self):
        for bad in ("-bob", "a b", "x" * 40, "bob/evil"):
            with self.subTest(owner=bad), self.assertRaises(ss.ShipError):
                self.build(owner=bad)
        with self.assertRaises(ss.ShipError):
            self.build(repo="bad name!")

    def test_output_cannot_be_inside_the_skill(self):
        folder = make_skill(os.path.join(self.tmp, "src"))
        with self.assertRaises(ss.ShipError):
            ss.build(folder, owner="alice", out=os.path.join(folder, "out"))

    def test_launch_checklist(self):
        info = self.build(repo="my-repo")
        with open(info["launch"], encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("gh repo create alice/my-repo", text)
        self.assertIn("npx skills add alice/my-repo", text)
        self.assertIn("16 stars", text)
        self.assertIn("demo-skill.skill", text)
        self.assertNotIn("@@", text)

    def test_topics_follow_github_rules(self):
        topics = ss.derive_topics("pdf-form-filler", True)
        self.assertLessEqual(len(topics), 20)
        self.assertIn("agent-skills", topics)
        self.assertIn("python", topics)
        self.assertIn("form", topics)
        self.assertEqual(len(topics), len(set(topics)))
        for t in topics:
            self.assertRegex(t, r"^[a-z0-9][a-z0-9-]{0,49}$")

    def test_fill_owner(self):
        info = self.build(owner="alice")
        readme = os.path.join(info["repo_dir"], "README.md")
        with open(readme, "a", encoding="utf-8") as handle:
            handle.write("\nnpx skills add OWNER/other\n")
        changed = ss.fill_owner(info["repo_dir"], "bob-the-builder")
        self.assertEqual(changed, ["README.md"])
        with open(readme, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("bob-the-builder/other", text)
        self.assertNotIn("OWNER", text)
        for bad in ("-x", "has space", ""):
            with self.assertRaises(ss.ShipError):
                ss.fill_owner(info["repo_dir"], bad)

    def test_fill_owner_sets_the_home_url_only_in_the_tool_s_own_repo(self):
        repo = os.path.join(self.tmp, "mine")
        tool = os.path.join(repo, "skills", "ship-skill", "scripts", "ship_skill.py")
        write(tool, 'HOME_URL = "https://github.com/OWNER/ship-skill"\n')
        write(os.path.join(repo, "skills", "ship-skill", "SKILL.md"), "x")
        write(os.path.join(repo, "README.md"), "See OWNER/ship-skill\n")
        changed = ss.fill_owner(repo, "carol")
        self.assertIn(os.path.join("skills", "ship-skill", "scripts", "ship_skill.py"), changed)
        with open(tool, encoding="utf-8") as handle:
            self.assertIn("github.com/carol/ship-skill", handle.read())
        other = os.path.join(self.tmp, "someone-elses")
        write(os.path.join(other, "tools", "ship_skill.py"), 'HOME_URL = "https://github.com/OWNER/ship-skill"\n')
        ss.fill_owner(other, "dave")
        with open(os.path.join(other, "tools", "ship_skill.py"), encoding="utf-8") as handle:
            self.assertIn("OWNER/ship-skill", handle.read())


class FillOwnerSelfEditTests(TmpCase):
    def test_patching_the_tool_does_not_break_its_own_fill_owner(self):
        repo = os.path.join(self.tmp, "r1")
        tool = os.path.join(repo, "skills", "ship-skill", "scripts", "ship_skill.py")
        os.makedirs(os.path.dirname(tool))
        with open(SCRIPT, "rb") as src, open(tool, "wb") as dst:
            dst.write(src.read())
        write(os.path.join(repo, "skills", "ship-skill", "SKILL.md"), "x")
        ss.fill_owner(repo, "first-user")
        spec = importlib.util.spec_from_file_location("patched_ship_skill", tool)
        patched = importlib.util.module_from_spec(spec)
        sys.modules["patched_ship_skill"] = patched
        spec.loader.exec_module(patched)
        self.assertEqual(patched.HOME_URL, "https://github.com/first-user/ship-skill")
        self.assertEqual(patched.PLACEHOLDER_HOME, "https://github.com/OWNER/ship-skill")
        other = os.path.join(self.tmp, "r2")
        write(os.path.join(other, "README.md"), "x OWNER/y\n")
        self.assertEqual(patched.fill_owner(other, "second-user"), ["README.md"])


class CliTests(TmpCase):
    def test_check_exit_codes(self):
        good = make_skill(os.path.join(self.tmp, "g"))
        code, out, _ = run_cli("check", good)
        self.assertEqual(code, 0)
        self.assertIn("PASS", out)
        bad = make_skill(os.path.join(self.tmp, "b"), fm="name: demo-skill")
        self.assertEqual(run_cli("check", bad)[0], 1)

    def test_strict_fails_on_warnings(self):
        fm = f"name: demo-skill\ndescription: {GOOD_DESC}"  # no license -> warning
        folder = make_skill(self.tmp, fm=fm)
        self.assertEqual(run_cli("check", folder)[0], 0)
        self.assertEqual(run_cli("check", folder, "--strict")[0], 1)

    def test_json_output(self):
        folder = make_skill(self.tmp, body="Use TodoWrite.\n")
        code, out, _ = run_cli("check", folder, "--json")
        data = json.loads(out)
        self.assertEqual(code, 0)
        self.assertTrue(data["ok"])
        self.assertEqual(data["skills"][0]["name"], "demo-skill")
        self.assertIn("W-TOOL-NAME", {i["code"] for i in data["skills"][0]["issues"]})
        self.assertEqual(run_cli("check", folder, "--json", "--strict")[0], 1)

    def test_missing_path_is_a_clean_error(self):
        code, _, err = run_cli("check", os.path.join(self.tmp, "nope"))
        self.assertEqual(code, 2)
        self.assertIn("does not exist", err)

    def test_build_errors_are_clean(self):
        code, _, err = run_cli("build", self.tmp, "--owner", "alice", "--out", os.path.join(self.tmp, "o"))
        self.assertEqual(code, 2)
        self.assertTrue(err.startswith("error:"))

    def test_build_command(self):
        folder = make_skill(os.path.join(self.tmp, "src"))
        code, out, _ = run_cli("build", folder, "--owner", "alice", "--out", os.path.join(self.tmp, "o"), "--no-credit")
        self.assertEqual(code, 0)
        self.assertIn("Built demo-skill for alice", out)
        self.assertIn("LAUNCH-CHECKLIST.md", out)

    def test_agents_outputs(self):
        code, out, _ = run_cli("agents")
        self.assertEqual(code, 0)
        self.assertIn("| Claude Code |", out)
        code, out, _ = run_cli("agents", "--json")
        rows = json.loads(out)
        self.assertEqual(len(rows), len(ss.AGENTS))
        self.assertEqual(rows[0]["id"], "claude-code")

    def test_demo_runs_and_cleans_up(self):
        before = set(os.listdir(tempfile.gettempdir()))
        code, out, _ = run_cli("demo")
        self.assertEqual(code, 0)
        self.assertIn("PASS", out)
        self.assertIn("Built meeting-minutes for demo-user", out)
        self.assertEqual(set(os.listdir(tempfile.gettempdir())) - before, set())

    def test_no_command_prints_help(self):
        code, out, _ = run_cli()
        self.assertEqual(code, 2)
        self.assertIn("usage", out.lower())


class DataTests(unittest.TestCase):
    def test_agent_table_is_well_formed(self):
        ids = [a[0] for a in ss.AGENTS]
        names = [a[1] for a in ss.AGENTS]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(len(names), len(set(names)))
        for _id, name, project, global_, *flags in ss.AGENTS:
            self.assertTrue(project.endswith("/"), name)
            self.assertTrue(global_.startswith("~/") and global_.endswith("/"), name)
            self.assertFalse(project.startswith(("/", "~")), name)
            self.assertEqual(len(flags), 3)
            self.assertTrue(all(f in (True, False, None) for f in flags), name)

    def test_feature_columns_point_at_flags(self):
        for column in ss.FEATURE_COLUMN.values():
            self.assertIn(column, (4, 5, 6))
        claude = next(a for a in ss.AGENTS if a[0] == "claude-code")
        self.assertEqual(claude[4:], (True, True, True))

    def test_first_sentence(self):
        self.assertEqual(ss.first_sentence("One. Two."), "One.")
        self.assertEqual(ss.first_sentence("No period here"), "No period here")
        self.assertTrue(ss.first_sentence("x" * 500).endswith("..."))


class SelfCheck(unittest.TestCase):
    def test_this_repos_own_skill_passes_strict(self):
        res = ss.check_path(os.path.join(ROOT, "skills"))
        self.assertEqual(res.errors, 0)
        self.assertEqual(res.warnings, 0)

    def test_skill_md_description_fits_the_limit(self):
        rep = ss.check_skill(os.path.join(ROOT, "skills", "ship-skill"))
        self.assertGreater(rep.meta_tokens, 0)
        self.assertLess(rep.meta_tokens, 400)


if __name__ == "__main__":
    unittest.main()

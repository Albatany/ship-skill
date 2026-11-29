---
name: ship-skill
description: Package an agent skill (a folder with SKILL.md) as a GitHub-ready repo that works across agents. Checks it against the Agent Skills spec, flags features only some agents support, writes a README with per-agent install steps, LICENSE and CI, builds a zip and a .skill file, and drafts a launch checklist. Use when the user wants to publish, share, release, open-source, upload or zip a skill, asks whether a skill will work in Codex, Cursor, Gemini CLI or other agents, needs a README or install instructions for a skill, or says "make my skill ready for GitHub".
license: MIT
compatibility: Needs Python 3.8 or later (standard library only). Works offline.
metadata:
  version: "0.1.0"
---

# ship-skill

Take a finished skill folder to a repo that people can install with one command. The script does the checking and
the file generation. You do the judgement and the writing.

Run the script from this skill's folder: `python3 scripts/ship_skill.py <command>` (use `python` if `python3` is missing).

## Workflow

1. **Find the skill.** Ask for the folder if it is not obvious. It must contain `SKILL.md`. If the user only has an idea
   or a chat history, help them write the skill first; that is a different job.
2. **Check it.** Run `python3 scripts/ship_skill.py check <folder>`.
   - Fix every ERROR. They break the open Agent Skills spec, and some agents refuse to load such a skill.
   - Go through each WARN with the user and offer to fix it. Do not change what the skill does without asking.
   - Portability warnings say which agents ignore a feature. Where you can, replace tool names and paths with plain
     instructions that every agent can follow.
3. **Get the owner.** Ask for the user's GitHub username. Never guess one and never invent one.
4. **Build.** Run `python3 scripts/ship_skill.py build <folder> --owner <username> --out <output folder>`.
   It writes a repo folder, a repo zip, a `.skill` file and `LAUNCH-CHECKLIST.md`.
5. **Finish the README.** The generated README has `TODO(ship-skill)` markers. Replace every one:
   - a one-sentence hook: who it helps and what they get;
   - a real demo: run the skill or its script yourself and paste what actually happened, never invented output;
   - two or three real example prompts.
   Read `references/readme-guide.md` first and keep the README under about 150 lines.
6. **Check the repo.** Inside the repo folder run `python3 tools/ship_skill.py check . --repo --strict` and fix what it
   reports. If files changed, run `build` again with `--force` so the zip matches.
7. **Hand over.** Give the user the zip, the `.skill` file and the launch checklist. Say plainly which steps only they
   can do: create the GitHub repo, set the topics, share the link.

## Rules

- Be honest. Nobody can promise stars, installs or that something will go viral. Never write that in the README.
- Do not add badges, claims or comparison tables you cannot back up.
- Never run the skill you are checking while you check it. The script only reads files.
- Never delete the user's files. `build` only creates files, and `--force` only overwrites the files it writes.
- Ask before changing the skill's own instructions. Packaging is not editing.

## Other commands

- `check <folder> --json` prints machine-readable results.
- `agents` prints where each agent keeps skills (`--json` for scripts).
- `fill-owner <repo folder> <username>` replaces the OWNER placeholder in a repo's docs.
- `demo` shows check and build on a throwaway skill.

## If Python is not available

Read `references/readme-guide.md` and check by hand: the name matches the folder (lowercase letters, numbers and single
hyphens, at most 64 characters), the description is 1 to 1024 characters and says when to use the skill, SKILL.md is under
about 500 lines, and every file it mentions exists.

# ship-skill

> Ship your agent skill to GitHub in one command: checked against the spec, flagged for the agents that will ignore parts of it, with the README, install steps and zip done for you.

[![ci](https://github.com/Albatany/ship-skill/actions/workflows/ci.yml/badge.svg)](https://github.com/Albatany/ship-skill/actions/workflows/ci.yml) ![license: MIT](https://img.shields.io/badge/license-MIT-blue.svg) ![python 3.8+](https://img.shields.io/badge/python-3.8%2B-blue.svg) ![dependencies: none](https://img.shields.io/badge/dependencies-none-brightgreen.svg)

You wrote a skill and it works in your agent. Now other people should be able to install it in *their* agent. That last step is boring and easy to get wrong: a name that breaks the spec, a tool name only one agent has, a README with no install steps, no license, a zip with junk inside.

`ship-skill` does that step. It is a **skill** (your agent runs the workflow and writes the README text) and a **plain Python script** (no dependencies, no network, and it never runs the skill it checks).

## See it work in 30 seconds

```bash
git clone https://github.com/Albatany/ship-skill && cd ship-skill
python3 skills/ship-skill/scripts/ship_skill.py demo
```

It makes a throwaway skill in a temp folder, checks it, and builds a repo from it. Real output (trimmed):

```text
$ python ship_skill.py check meeting-minutes
meeting-minutes
  [WARN]  W-LICENSE: no `license` field; add one (for example `license: MIT`) ... (SKILL.md)
  [WARN]  W-TOOL-NAME: names a tool only some agents have; describe the action in plain words ... ('TodoWrite') (SKILL.md:10)
  [info]  I-TOKENS: about 57 tokens are always loaded (name + description) and ~66 when the skill runs
  -> PASS: 0 error(s), 2 warning(s)

$ python ship_skill.py build meeting-minutes --owner demo-user
Built meeting-minutes for demo-user

  repo folder    meeting-minutes/
  repo zip       meeting-minutes.zip  (8 files)
  skill file     meeting-minutes.skill  (2 files, for Claude and other skill uploaders)
  launch notes   LAUNCH-CHECKLIST.md
```

## Use it on your own skill

```bash
python3 skills/ship-skill/scripts/ship_skill.py check ./my-skill
python3 skills/ship-skill/scripts/ship_skill.py build ./my-skill --owner YOUR_USERNAME --out ./dist
```

`./dist` then holds the repo folder, a repo zip, a `.skill` file (for Claude and other skill uploaders) and a launch checklist.
The README it writes has `TODO(ship-skill)` markers for the parts that need a real author: the hook sentence and a real demo.
`check . --repo` keeps warning until they are gone.

## Use it as a skill

```bash
npx skills add Albatany/ship-skill
```

Needs Node.js 22.20 or later. Then ask your agent: *"Check ./my-skill and get it ready for GitHub. My username is ..."*

No Node? Copy `skills/ship-skill/` into your agent's skills folder (`python3 skills/ship-skill/scripts/ship_skill.py agents` lists the folders), or upload `ship-skill.skill` in Claude.

## What `check` tells you

| Level | What it catches |
| --- | --- |
| ERROR | Anything that breaks the [Agent Skills spec](https://agentskills.io/specification): a `name` that is not lowercase letters, numbers and single hyphens (at most 64) or does not match the folder; a missing or over-long `description` (1 to 1024); `compatibility` over 500; non-text `metadata` values; no instructions; a wrong file name |
| WARN | A `description` that never says *when* to use the skill; no license; files the instructions mention that do not exist; a body over about 500 lines; tool names, folders, variables and absolute paths that belong to one agent |
| WARN | Frontmatter that only some agents honour (table below) |

| Frontmatter | Works in | Ignored by |
| --- | --- | --- |
| `allowed-tools` | Claude Code, Codex, Cursor, GitHub Copilot, OpenCode, Cline, Roo Code, Amp, Antigravity | Kiro CLI, Zencoder |
| `context: fork` | Claude Code | every other agent in the table |
| `hooks` | Claude Code, Cline, Kiro CLI | the rest |

From the `npx skills` docs (vercel-labs/skills `docs/agents.md`, checked 2026-11-28). Agents that table does not list are shown as unknown, not as unsupported.

## What `build` writes

```text
./dist/
├── my-skill/                      the repo to push
│   ├── skills/my-skill/           your skill, copied (junk left out)
│   ├── tools/ship_skill.py        so contributors can run the same checks
│   ├── .github/workflows/validate.yml
│   └── README.md  LICENSE  CONTRIBUTING.md  .gitignore
├── my-skill.zip                   the repo, zipped
├── my-skill.skill                 just the skill, zipped
└── LAUNCH-CHECKLIST.md            what only you can do on github.com
```

The README includes install steps for 21 agents. Zips keep script permissions, hold only paths inside one top-level folder, and come out byte-for-byte the same every time.

## How it fits with other tools

- **`skills-ref`** is the spec's reference validator. Run it as a second opinion: ship-skill reads frontmatter without a YAML library, so it is more forgiving, and it adds the portability hints.
- **`npx skills`** installs skills and can start a template (`npx skills init`). ship-skill prepares the repo that `npx skills add` installs from.
- **Anthropic's `skill-creator`** writes and tests a skill's behaviour. Use it first, then use ship-skill when the skill is done.

## Limits

- The checks are hints, not proof. A clean result does not mean the skill works in every agent, so try it in at least two.
- The agent table comes from the docs above and will drift. Fixing a row is a one-line pull request.
- CI runs on Linux and macOS. Windows should work (standard library only) but is not tested yet.
- It cannot create the GitHub repo, set topics or share the link; the launch checklist covers those. No tool can promise stars.

## Contributing

Fixing an agent row, adding a check or improving a message are all welcome. See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

MIT. See [LICENSE](LICENSE).
# ship-skill
# ship-skill

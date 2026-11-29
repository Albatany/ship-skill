# README guide for skill repos

A stranger decides in about ten seconds whether to keep reading. Give them these things, in this order.

1. **A hook.** One sentence: who it helps and what they get. Write the outcome, not "A skill that ...".
2. **A demo.** A real prompt and the real result, as a screenshot or pasted text. If the skill has a script, run it and
   paste the true output.
3. **A one-line install.** `npx skills add OWNER/REPO` (needs Node.js 22.20 or later), then the manual table for people who
   do not use that tool.
4. **How it works.** Three bullets, so a reviewer can trust it without reading every file.
5. **Limits.** Say what it does not do. Honest limits earn more trust than adjectives.

## Checklist before you publish

- [ ] The first screen (before scrolling) shows the hook and the install line.
- [ ] You ran every command in the README yourself.
- [ ] No claims you cannot back up: "fastest", "best", "viral", or numbers without a source.
- [ ] No placeholder text left: TODO markers, OWNER, lorem ipsum.
- [ ] Every image and link works, and relative paths point at files that exist.
- [ ] A LICENSE file exists and the README names the license.
- [ ] Under about 150 lines. Move long detail into `references/` or `docs/`.

## Writing tips

- Short sentences, plain words, active voice. Many readers use English as a second language.
- A before and after example teaches faster than a feature list.
- Name an agent as "tested" only if you tested it. Otherwise say "any agent that reads Agent Skills".
- Keep the install section short. Put the long table inside a collapsed `<details>` block.

## Checking a skill by hand

Use this when Python is not available.

1. The folder name equals `name` in the frontmatter: lowercase letters, numbers and single hyphens, at most 64 characters,
   not starting or ending with a hyphen.
2. `description` is 1 to 1024 characters and says what the skill does and when to use it.
3. `compatibility`, if present, is at most 500 characters. `metadata` values are quoted text.
4. SKILL.md has real instructions under the frontmatter and stays under about 500 lines.
5. Every file the instructions mention (scripts, references, assets) exists.
6. Anything only one agent supports (a particular tool name, a hard-coded folder, hooks) is either removed or explained.

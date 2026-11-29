# Contributing

Thanks for helping. The most useful contributions are small.

- **Fix or add an agent.** Agents live in one list, `AGENTS`, near the top of `skills/ship-skill/scripts/ship_skill.py`.
  Each row is: id, name, project folder, global folder, and three flags for `allowed-tools`, `context: fork` and hooks
  (`True`, `False`, or `None` when unknown). Link your source in the pull request.
- **Add or tune a check.** Checks live in `check_skill`. Add a test next to it in `tests/test_ship_skill.py`.
- **Report a confusing message.** Open an issue and paste the output you saw.

## Run the tests

```bash
python3 -m unittest discover -s tests -v
python3 skills/ship-skill/scripts/ship_skill.py check skills --strict
```

## Ground rules

- Standard library only, and syntax that works on Python 3.8.
- The script must never run the skills it checks and must never use the network.
- Messages are short and in plain English: many readers use English as a second language.

# Contributing

Thanks for helping make Chief36S Tools better.

## Ground rules

- One file, standard library only. `chief36s_tools.py` must keep
  running with a plain Python 3.10+ install, nothing to pip install.
- Safety first: tools never delete games, saves or covers unless the
  user explicitly asked (Remove Duplicates, Clean Junk Files), and
  even then the first copy always stays. Look-only checks stay
  look-only. Never overwrite an existing file silently.
- This tool does not download ROMs, and contributions must keep it
  that way.

## Before you open a pull request

1. Run the tests: `python3 -m unittest discover -s tests`
2. Add a regression test in `tests/` for every bug you fix.
3. Update `CHANGELOG.md` under an "Unreleased" heading.
4. Keep UI labels in title case and log messages in plain English.

## Bug reports

Run **Doctor Report** inside the app, press **Copy Log**, and paste
the result into the issue template. Say which OS your R36S runs
(dArkOS or andr36oid) and what you clicked.

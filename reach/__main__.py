"""Enable `python3 -m reach <command>` CLI execution."""

from reach.cli import main

if __name__ == "__main__":
    raise SystemExit(main())

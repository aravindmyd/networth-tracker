"""Allow ``python -m wealthtracker``."""

from wealthtracker.cli import main

if __name__ == "__main__":
    raise SystemExit(main())

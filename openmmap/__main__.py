"""Entry point: ``python -m openmmap [files...]``."""
import sys


def main() -> int:
    from .gui.main_window import run
    return run(sys.argv)


if __name__ == "__main__":
    sys.exit(main())

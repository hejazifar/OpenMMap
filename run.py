"""Convenience launcher:  python run.py [file.mmap ...]"""
import sys

from openmmap.__main__ import main

if __name__ == "__main__":
    sys.exit(main())

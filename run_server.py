#!/usr/bin/env python3
"""Convenient entry point to launch the Elephant Fence Server."""
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from server.server import main

if __name__ == "__main__":
    main()

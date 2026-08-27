"""PyInstaller-friendly launcher: absolute import of the app package."""

import sys

from app.main import main

if __name__ == "__main__":
    sys.exit(main())

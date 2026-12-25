"""Entry point for the Study Monitor V2 development application."""

from __future__ import annotations

import sys

from app.application import StudyMonitorApplication


def main() -> int:
    app = StudyMonitorApplication()
    return app.run()


if __name__ == "__main__":
    sys.exit(main())

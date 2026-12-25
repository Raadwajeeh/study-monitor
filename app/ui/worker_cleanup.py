"""Safe release of worker threads that may still be blocked in a driver."""

from __future__ import annotations

import logging

from PySide6.QtCore import QThread

logger = logging.getLogger(__name__)

# A running QThread must stay referenced; destroying it ends the application.
_lingering: set[QThread] = set()


def release_worker(worker: QThread | None) -> None:
    """Delete a stopped worker, or keep a late one alive until it finishes."""
    if worker is None:
        return
    if not worker.isRunning():
        worker.deleteLater()
        return
    logger.warning("%s did not stop in time and is kept until it finishes", type(worker).__name__)
    _lingering.add(worker)
    worker.finished.connect(lambda: _forget(worker))
    if worker.isFinished():
        _forget(worker)


def _forget(worker: QThread) -> None:
    if worker in _lingering:
        _lingering.discard(worker)
        worker.deleteLater()


def wait_for_lingering_workers(milliseconds: int = 5000) -> None:
    """Give late threads a last chance before the application exits."""
    for worker in tuple(_lingering):
        worker.wait(milliseconds)

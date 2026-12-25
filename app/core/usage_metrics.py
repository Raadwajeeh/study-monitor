"""Holds back MediaPipe's usage metrics until a parent has allowed them.

MediaPipe Tasks sends metrics about its own use to Google whenever a model is
loaded (https://developers.google.com/edge/mediapipe/legal/tos). It offers no
switch for that. Its HTTP client does follow the proxy variables of the process,
so without permission those point to a closed port on this computer and the
messages never leave it. Camera images are not part of these messages.
"""

from __future__ import annotations

from contextlib import contextmanager
import os
from typing import Iterator

CLOSED_PROXY = "http://127.0.0.1:9"
_VARIABLES = ("https_proxy", "HTTPS_PROXY", "all_proxy", "ALL_PROXY", "no_proxy", "NO_PROXY")

_original: dict[str, str | None] | None = None


def _restore(values: dict[str, str | None]) -> None:
    for name, value in values.items():
        if value is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value


def set_allowed(allowed: bool) -> None:
    """Apply the parent's choice to every model that is loaded from now on."""
    global _original
    if allowed:
        if _original is not None:
            _restore(_original)
            _original = None
        return
    if _original is None:
        _original = {name: os.environ.get(name) for name in _VARIABLES}
    # An exception list of the user could otherwise bypass the closed port.
    for name in ("no_proxy", "NO_PROXY"):
        os.environ.pop(name, None)
    for name in ("https_proxy", "HTTPS_PROXY", "all_proxy", "ALL_PROXY"):
        os.environ[name] = CLOSED_PROXY


@contextmanager
def original_environment() -> Iterator[None]:
    """Start another program, such as the browser, with the user's own settings."""
    if _original is None:
        yield
        return
    set_allowed(True)
    try:
        yield
    finally:
        set_allowed(False)


# Nothing is sent before anybody was asked, whichever entry point is used.
set_allowed(False)

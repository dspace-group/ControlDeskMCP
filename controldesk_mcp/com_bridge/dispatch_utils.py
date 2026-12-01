"""Helpers for calling methods on dynamically dispatched COM objects."""

from __future__ import annotations

import sys
from typing import Any


def prepare_dispatch_method(obj: Any, name: str) -> None:
    """Prevent pywin32 from invoking a dynamic method as a property."""
    if sys.platform == "win32":
        from win32com.client.dynamic import CDispatch

        if isinstance(obj, CDispatch):
            obj._FlagAsMethod(name)

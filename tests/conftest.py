"""Phase6 pytest bootstrap, display-policy guardrails, and test taxonomy markers."""
from __future__ import annotations

import os
from pathlib import Path
import sys
import tkinter as tk

import pytest


PROJECT_ROOT = Path(__file__).resolve().parents[1]
root = str(PROJECT_ROOT)
if root not in sys.path:
    sys.path.insert(0, root)

from tools.test_lane_policy import classify_test


_TK_DISPLAY_ERROR_FRAGMENTS = (
    "no display name and no $DISPLAY environment variable",
    "couldn't connect to display",
)
_TK_DISPLAY_SKIP_REASON = "requires Tk display; Linux headless runs need DISPLAY"
_DISPLAY_REASON_TOKENS = ("display", "tk", "xvfb")


def _is_missing_display_tcl_error(exc: BaseException) -> bool:
    """Return True only for Tcl errors caused by an unavailable GUI display."""
    if not isinstance(exc, tk.TclError):
        return False
    message = str(exc).lower()
    return any(fragment.lower() in message for fragment in _TK_DISPLAY_ERROR_FRAGMENTS)


def _item_requires_display_for_taxonomy(item: pytest.Item) -> bool:
    """Classify display ownership without changing skip/fail behavior.

    Legacy tests commonly use ``skipif`` with a DISPLAY/Tk reason instead of the
    explicit ``requires_tk_display`` marker.  The reason text is stable across
    headless and Xvfb collection, unlike the already-evaluated boolean condition.
    """
    if item.get_closest_marker("requires_tk_display") is not None:
        return True
    for marker in item.iter_markers(name="skipif"):
        reason = str(marker.kwargs.get("reason", "")).lower()
        if any(token in reason for token in _DISPLAY_REASON_TOKENS):
            return True
    return False


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers",
        "requires_tk_display: test requires native Tk; Linux headless runs skip when DISPLAY is absent",
    )


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Attach taxonomy markers only; never deselect, skip, xfail, or mutate outcomes."""
    for item in items:
        path = str(getattr(item, "path", getattr(item, "fspath", "")))
        try:
            rel = Path(path).resolve().relative_to(PROJECT_ROOT).as_posix()
        except (OSError, ValueError):
            rel = Path(path).as_posix()
        classification = classify_test(
            path=rel,
            nodeid=item.nodeid,
            requires_display=_item_requires_display_for_taxonomy(item),
        )
        item.add_marker(getattr(pytest.mark, classification.primary))
        for marker_name in classification.secondary:
            item.add_marker(getattr(pytest.mark, marker_name))


def pytest_runtest_setup(item: pytest.Item) -> None:
    """Skip only Linux GUI tests without X; Windows/macOS provide native Tk."""
    if os.environ.get("DISPLAY") or not sys.platform.startswith("linux"):
        return
    if item.get_closest_marker("requires_tk_display") is not None:
        pytest.skip(_TK_DISPLAY_SKIP_REASON)


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo[object]):
    """Convert only missing-DISPLAY Tk failures from legacy unmarked tests into skips.

    This is a compatibility net while old GUI tests are migrated to
    ``@pytest.mark.requires_tk_display``.  It intentionally does not hide other
    TclError failures, and it is inactive whenever DISPLAY is present (including
    Xvfb), so GUI regressions still fail in the release gate.
    """
    outcome = yield
    report = outcome.get_result()
    if (os.environ.get("DISPLAY") or not sys.platform.startswith("linux")
            or call.excinfo is None):
        return
    if not _is_missing_display_tcl_error(call.excinfo.value):
        return

    report.outcome = "skipped"
    report.longrepr = (
        str(getattr(item, "path", getattr(item, "fspath", ""))),
        report.location[1],
        f"Skipped: {_TK_DISPLAY_SKIP_REASON}",
    )

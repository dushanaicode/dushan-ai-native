import io
import sys
from types import SimpleNamespace

import pytest

from framework.starter_web.banner.cat_mascot_tui import CatMascotTUI

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    "error",
    [
        io.UnsupportedOperation("not reconfigurable"),
        OSError("bad fd"),
        ValueError("bad mode"),
        LookupError("no codec"),
    ],
)
def test_setup_terminal_ignores_known_reconfigure_unsupported_errors(monkeypatch, error):
    def fail(**kwargs):
        raise error

    monkeypatch.setattr(sys, "stdout", SimpleNamespace(reconfigure=fail))
    CatMascotTUI.setup_terminal()


def test_setup_terminal_handles_stdout_without_reconfigure(monkeypatch):
    monkeypatch.setattr(sys, "stdout", io.StringIO())
    CatMascotTUI.setup_terminal()


def test_setup_terminal_propagates_unexpected_runtime_errors(monkeypatch):
    def boom(**kwargs):
        raise RuntimeError("unexpected terminal fault")

    monkeypatch.setattr(sys, "stdout", SimpleNamespace(reconfigure=boom))
    with pytest.raises(RuntimeError, match="unexpected terminal fault"):
        CatMascotTUI.setup_terminal()

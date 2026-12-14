"""Give each desktop test its own window on one main-thread Tk interpreter."""

import gc

import pytest


@pytest.fixture(scope="session")
def tk_root():
    import tkinter as tk

    root = tk.Tk()
    root.withdraw()
    try:
        yield root
    finally:
        root.destroy()
        gc.collect()


@pytest.fixture
def tk_window(tk_root):
    import tkinter as tk

    # Recreating the Tcl interpreter between suites intermittently fails
    # during tk.tcl loading on Windows. Do not share windows or timers.
    before = set(tk_root.tk.call("after", "info"))
    window = tk.Toplevel(tk_root)
    try:
        yield window
    finally:
        for timer in set(tk_root.tk.call("after", "info")) - before:
            tk_root.tk.call("after", "cancel", timer)
        window.destroy()
        # Finalize cycles of widgets and Tk variables on their owning thread.
        gc.collect()

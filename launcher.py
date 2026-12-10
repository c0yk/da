# Launcher: runs cancel_booster.py from the folder next to this exe,
# so the script can be replaced without rebuilding the exe.

import os
import sys
import runpy
import traceback

# Imported here only so PyInstaller bundles everything the script needs.
import collections, ctypes, ctypes.wintypes, gc, json, math, queue  # noqa: F401
import shutil, subprocess, threading, time  # noqa: F401
import tkinter  # noqa: F401
import tkinter.font  # noqa: F401
from tkinter import ttk  # noqa: F401
import pygame  # noqa: F401
import pygame.mixer  # noqa: F401
import vgamepad  # noqa: F401


def app_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def show_error(text):
    try:
        import tkinter.messagebox as mb
        root = tkinter.Tk()
        root.withdraw()
        mb.showerror("Cancel Booster", text)
        root.destroy()
    except Exception:
        pass


script = os.path.join(app_dir(), "cancel_booster.py")

if not os.path.exists(script):
    show_error("cancel_booster.py was not found.\n\n"
               "Put it in the same folder as this exe:\n" + app_dir())
    sys.exit(1)

try:
    runpy.run_path(script, run_name="__main__")
except SystemExit:
    raise
except Exception:
    show_error("Cancel Booster crashed:\n\n" + traceback.format_exc())
    sys.exit(1)

"""Message language of the shared scanner modules.

The older scanner scripts (withbutton*.py) talk Russian; turntable_scan.py sets ARCHOAI_LANG=en and
everything it prints, including the shared modules' messages, is English. tr(ru, en) picks one.
"""
import os


def english():
    return (os.getenv("ARCHOAI_LANG") or "").strip().lower().startswith("en")


def tr(ru, en):
    return en if english() else ru

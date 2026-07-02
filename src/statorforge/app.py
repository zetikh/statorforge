"""Single-file application entry point.

Launches the local web UI and opens the default browser. This is the
target of the PyInstaller one-file build (build_exe.bat) so non-developers
get a double-clickable StatorForge.exe: fill in the form, press
"Design my motor", download the complete motor file set (Gerbers, KiCad
project, datasheet, validation) as one zip.
"""
from __future__ import annotations

import threading
import webbrowser

from .webapp import create_app

PORT = 8151


def main() -> None:
    print("StatorForge starting...")
    print(f"UI: http://127.0.0.1:{PORT}  (close this window to stop)")
    threading.Timer(
        1.2, lambda: webbrowser.open(f"http://127.0.0.1:{PORT}")).start()
    create_app().run(host="127.0.0.1", port=PORT, debug=False)


if __name__ == "__main__":
    main()

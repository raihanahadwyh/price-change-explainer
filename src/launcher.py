# launcher.py - what the Start menu / desktop shortcut runs (SUBMISSION.md 3.2 "Launcher")
#
# - starts the app on 127.0.0.1 only (never reachable from other computers)
# - uses port 8501, or the next free one if 8501 is busy
# - opens the user's browser at it
# - closing this window stops the system
#
# Developers can run it too:  python src/launcher.py

import os
import socket
import sys
import threading
import time
import webbrowser
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import settings  # noqa: E402

FIRST_PORT = 8501


def free_port(start=FIRST_PORT, tries=30):
    for port in range(start, start + tries):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise SystemExit(f"No free port between {start} and {start + tries - 1}. Close other programs and try again.")


def open_browser_when_ready(port):
    url = f"http://127.0.0.1:{port}"
    for _ in range(120):  # wait up to 60 seconds for the server
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                break
        except OSError:
            time.sleep(0.5)
    webbrowser.open(url)


def app_script():
    # Installed: app.py is inside the bundle; from source: next to this file
    return settings.app_root() / "src" / "app.py" if settings.is_installed() else HERE / "app.py"


def main():
    port = free_port()
    print("Price Change Explainer")
    print(f"Running at http://127.0.0.1:{port}  (your browser opens by itself)")
    print("Close this window to stop the system.")
    print(f"Your settings and data: {settings.user_folder()}")
    os.environ.setdefault("STREAMLIT_BROWSER_GATHER_USAGE_STATS", "false")
    threading.Thread(target=open_browser_when_ready, args=(port,), daemon=True).start()

    from streamlit.web import bootstrap
    flags = {
        "server.address": "127.0.0.1",
        "server.port": port,
        "server.headless": True,
        "server.enableXsrfProtection": True,
        "server.maxUploadSize": 5,
        "global.developmentMode": False,
        "browser.gatherUsageStats": False,
        "client.toolbarMode": "viewer",
    }
    # Same order as the "streamlit run" command: apply the options first, then start the server
    bootstrap.load_config_options(flag_options=flags)
    bootstrap.run(str(app_script()), False, [], flags)


def _bundle_hints():
    # Never called. Lists what app.py imports so PyInstaller puts these libraries in the installer.
    import altair, pandas, openpyxl, openai, tkinter, tkinter.filedialog  # noqa: F401,E401
    import clean_sap_exports, clean_company_files, compare, explain, app  # noqa: F401,E401


if __name__ == "__main__":
    main()

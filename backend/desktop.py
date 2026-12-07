"""PyWebView desktop launcher for AutoPilot.

Starts the FastAPI backend in a background thread, waits for it to be ready,
then opens a native desktop window via pywebview.  The window title-bar has
no browser chrome so AutoPilot looks like a native application.

Usage:
    python desktop.py
"""
from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

# ---------------------------------------------------------------------------
# Ensure the backend package is importable when running from this directory.
# ---------------------------------------------------------------------------
_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))


BACKEND_HOST = "127.0.0.1"
BACKEND_PORT = 8000
APP_URL = f"http://{BACKEND_HOST}:{BACKEND_PORT}"
WINDOW_TITLE = "AutoPilot"
WINDOW_WIDTH = 1280
WINDOW_HEIGHT = 820
MIN_WIDTH = 900
MIN_HEIGHT = 600


# ---------------------------------------------------------------------------
# Backend thread
# ---------------------------------------------------------------------------

def _run_backend() -> None:
    """Run uvicorn inside the same process (non-reload mode)."""
    import uvicorn

    from app.main import create_app

    server_app = create_app()
    config = uvicorn.Config(
        server_app,
        host=BACKEND_HOST,
        port=BACKEND_PORT,
        log_level="warning",
        reload=False,
    )
    server = uvicorn.Server(config)
    server.run()


def _wait_for_backend(timeout: float = 30.0) -> bool:
    """Block until the backend HTTP server accepts connections."""
    import urllib.request
    import urllib.error

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            urllib.request.urlopen(f"{APP_URL}/api/health", timeout=1)
            return True
        except Exception:
            time.sleep(0.25)
    return False


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    # Start backend in a daemon thread so it dies with the process.
    t = threading.Thread(target=_run_backend, daemon=True, name="autopilot-backend")
    t.start()

    print(f"[desktop] Waiting for backend at {APP_URL} …", flush=True)
    if not _wait_for_backend():
        print("[desktop] ERROR: backend did not start in time — aborting.", file=sys.stderr)
        sys.exit(1)
    print("[desktop] Backend ready. Opening window …", flush=True)

    try:
        import webview  # type: ignore[import]
    except ImportError:
        print(
            "[desktop] pywebview is not installed. Install it with:\n"
            "    pip install pywebview\n"
            "Then re-run desktop.py.",
            file=sys.stderr,
        )
        sys.exit(1)

    window = webview.create_window(
        WINDOW_TITLE,
        APP_URL,
        width=WINDOW_WIDTH,
        height=WINDOW_HEIGHT,
        min_size=(MIN_WIDTH, MIN_HEIGHT),
        text_select=True,
    )

    # Expose a minimal JS bridge so the frontend can call Python functions.
    class _JSApi:
        def get_app_version(self) -> str:  # noqa: D401
            return "1.0.0"

        def minimize(self) -> None:
            window.minimize()

        def toggle_fullscreen(self) -> None:
            window.toggle_fullscreen()

        def close(self) -> None:
            window.destroy()

    webview.start(debug=False, http_server=False)


if __name__ == "__main__":
    main()

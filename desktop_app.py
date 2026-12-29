"""Native desktop shell for the Economist Hub.

Runs the Streamlit dashboard inside a real application window (WebView2 on
Windows) instead of a browser tab, and without a console window:

    pythonw.exe desktop_app.py

Behaviour
---------
1. Start the dashboard server headless on a free port (no console, no email
   onboarding prompt).
2. Open a native window with the WebView2 runtime; if that is unavailable,
   fall back to Edge's ``--app`` mode (chromeless window) and finally to the
   default browser.
3. Stop the server when the window closes.

Flags::

    --browser      open the default browser instead of a native window
    --port N      use a fixed port instead of an automatic one
    --no-server   assume a server is already running on --port
"""

from __future__ import annotations

import argparse
import os
import socket
import subprocess
import sys
import time
import traceback
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

LOG_PATH = ROOT / "data" / "desktop_app.log"
READY_FLAG = ROOT / "data" / "desktop_ready.flag"
ICON_PATH = ROOT / "static" / "icon.ico"
EDGE_CANDIDATES = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]


def show_error(title: str, message: str) -> None:
    """Show a Windows message box so a failure is never silent.

    The application runs under ``pythonw.exe``, which has no console.  Without
    this, any failure - a bad command line, a server that never starts, an
    unexpected exception - simply disappears and the desktop shortcut looks
    broken.
    """
    if os.name != "nt":
        sys.stderr.write(f"{title}: {message}\n")
        return
    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, message, title, 0x10)  # MB_ICONERROR
    except Exception:  # noqa: BLE001 - the message box is best effort
        pass


def write_ready_flag(detail: str) -> None:
    """Publish the launch marker the command-line launcher waits for."""
    try:
        READY_FLAG.parent.mkdir(parents=True, exist_ok=True)
        READY_FLAG.write_text(f"{time.time():.6f} {detail}\n", encoding="utf-8")
    except OSError as exc:
        log(f"could not write the ready flag: {exc}")


class _ArgumentError(Exception):
    """Raised instead of exiting when the command line cannot be parsed."""


class _Parser(argparse.ArgumentParser):
    """An argument parser that reports errors instead of exiting silently."""

    def error(self, message: str):  # noqa: D102 - argparse hook
        raise _ArgumentError(message)



# ---------------------------------------------------------------------------
# Windows process lifetime
# ---------------------------------------------------------------------------
def _kill_on_close_job():
    """Put this process and everything it starts into a job that dies with it.

    Without this, killing the desktop app leaves the Streamlit server and the
    WebView2 renderer running in the background, still holding the port.
    ``JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`` makes the operating system clean up
    on any exit - normal close, crash or forced termination.
    """
    if os.name != "nt":
        return None
    try:
        import ctypes
        from ctypes import wintypes
    except Exception:  # noqa: BLE001
        return None

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    # Handles are 64-bit on a 64-bit host: without explicit signatures ctypes
    # truncates them to 32 bits and every call fails with ERROR_INVALID_HANDLE.
    kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.SetInformationJobObject.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    kernel32.SetInformationJobObject.restype = wintypes.BOOL
    kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    class IO_COUNTERS(ctypes.Structure):
        _fields_ = [
            ("ReadOperationCount", ctypes.c_ulonglong),
            ("WriteOperationCount", ctypes.c_ulonglong),
            ("OtherOperationCount", ctypes.c_ulonglong),
            ("ReadTransferCount", ctypes.c_ulonglong),
            ("WriteTransferCount", ctypes.c_ulonglong),
            ("OtherTransferCount", ctypes.c_ulonglong),
        ]

    class BASIC_LIMIT(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class EXTENDED_LIMIT(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", BASIC_LIMIT),
            ("IoInfo", IO_COUNTERS),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    handle = kernel32.CreateJobObjectW(None, None)
    if not handle:
        return None
    info = EXTENDED_LIMIT()
    info.BasicLimitInformation.LimitFlags = 0x00002000  # KILL_ON_JOB_CLOSE
    if not kernel32.SetInformationJobObject(handle, 9, ctypes.byref(info), ctypes.sizeof(info)):
        kernel32.CloseHandle(handle)
        return None

    if not kernel32.AssignProcessToJobObject(handle, kernel32.GetCurrentProcess()):
        # The process may already sit in a job that forbids nesting.  The app
        # still works; only the kill-on-exit guarantee is lost.
        log(
            "could not join the kill-on-close job (error %d) - the server may "
            "survive a forced exit" % ctypes.get_last_error()
        )
    # Keep the handle alive for the lifetime of the process: closing it early
    # would kill the job.
    return handle


#: Held for the lifetime of the process so the job is never closed early.
_JOB_HANDLE = None

#: Name of the single-instance mutex.
_MUTEX_NAME = "Local\\EconomistHubDesktopApp"
_MUTEX_HANDLE = None


def _acquire_single_instance():
    """Return ``True`` when this is the only running copy of the app."""
    global _MUTEX_HANDLE
    if os.name != "nt":
        return True
    try:
        import ctypes
        from ctypes import wintypes
    except Exception:  # noqa: BLE001
        return True
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    handle = kernel32.CreateMutexW(None, False, _MUTEX_NAME)
    if not handle:
        return True
    # ERROR_ALREADY_EXISTS (183) means another copy already holds the mutex.
    if ctypes.get_last_error() == 183:
        kernel32.CloseHandle(handle)
        return False
    _MUTEX_HANDLE = handle
    return True


def _focus_existing_window() -> bool:
    """Bring an already running Economist Hub window back to the front."""
    if os.name != "nt":
        return False
    try:
        import ctypes

        user32 = ctypes.windll.user32
        hwnd = user32.FindWindowW(None, "Economist Hub")
        if not hwnd:
            return False
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        user32.SetForegroundWindow(hwnd)
        return True
    except Exception:  # noqa: BLE001 - focusing is best effort
        return False


def log(message: str) -> None:
    """Append a line to the desktop log (there is no console to print to)."""
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        with LOG_PATH.open("a", encoding="utf-8") as handle:
            handle.write(f"{stamp} | {message}\n")
    except OSError:
        pass


def free_port() -> int:
    """Pick an unused TCP port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def wait_for_server(url: str, timeout: float = 90.0) -> bool:
    """Poll the server until it answers or the timeout expires."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=3) as response:
                if response.status == 200:
                    return True
        except (urllib.error.URLError, OSError):
            pass
        time.sleep(1.0)
    return False


def start_server(port: int) -> subprocess.Popen:
    """Start the terminal's web server.

    The terminal is a web application: a JSON API over the analytics engine and
    a static front end, served by the hub's own server.  The native window
    therefore shows exactly what a browser would show.
    """
    command = [
        sys.executable,
        "-m",
        "server.app",
        "--port",
        str(port),
        "--host",
        "127.0.0.1",
    ]
    log(f"starting server: {' '.join(command)}")
    return subprocess.Popen(
        command,
        cwd=str(ROOT),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def start_streamlit_server(port: int) -> subprocess.Popen:
    """Start the legacy Streamlit dashboard.

    The Streamlit application is kept for maintenance: it is the older surface
    over the same engine, and ``--streamlit`` opens it when the web terminal
    needs to be compared against it.
    """
    command = [
        sys.executable,
        "-m",
        "streamlit",
        "run",
        str(ROOT / "app.py"),
        "--server.port",
        str(port),
        "--server.address",
        "127.0.0.1",
        "--server.headless",
        "true",
        "--server.fileWatcherType",
        "none",
        "--browser.gatherUsageStats",
        "false",
    ]
    log(f"starting server: {' '.join(command)}")
    return subprocess.Popen(
        command,
        cwd=str(ROOT),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def stop_server(process: subprocess.Popen | None) -> None:
    """Stop the dashboard server and everything it spawned.

    ``streamlit run`` re-execs itself, so the process that actually holds the
    port is a *grandchild* of the one we started.  Terminating only the direct
    child leaves that grandchild listening, so the whole tree is killed.
    """
    if process is None:
        return
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                check=False,
            )
        else:
            process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
    except Exception as exc:  # noqa: BLE001
        log(f"could not stop the server cleanly: {exc}")


def _as_hwnd(value: object) -> int:
    """Convert a window handle to an integer.

    pywebview's Windows backends hand back either a ctypes pointer or a .NET
    ``IntPtr``; neither converts with a plain ``int()``.
    """
    if value is None:
        return 0
    to_int64 = getattr(value, "ToInt64", None)
    if callable(to_int64):
        try:
            return int(to_int64())
        except Exception:  # noqa: BLE001
            return 0
    inner = getattr(value, "value", None)
    if isinstance(inner, int):
        return inner
    try:
        return int(value)
    except Exception:  # noqa: BLE001
        return 0


def _set_window_icon(hwnd: int) -> bool:
    """Apply the application icon to the native window.

    pywebview does not expose an icon option, so the Win32 API is used
    directly once the window exists.
    """
    if os.name != "nt" or not hwnd or not ICON_PATH.exists():
        return False
    try:
        import ctypes
    except Exception:  # noqa: BLE001
        return False

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    wm_seticon = 0x0080
    icon_small = 1
    icon_big = 0
    lr_loadfromfile = 0x0010
    image_icon = 1
    try:
        handle = user32.LoadImageW(
            None,
            str(ICON_PATH),
            image_icon,
            0,
            0,
            lr_loadfromfile,
        )
        if not handle:
            log("the window icon could not be loaded from static/icon.ico")
            return False
        user32.SendMessageW(hwnd, wm_seticon, icon_big, handle)
        user32.SendMessageW(hwnd, wm_seticon, icon_small, handle)
    except Exception as exc:  # noqa: BLE001 - an icon is cosmetic
        log(f"could not set the window icon: {exc}")
        return False
    return True


def _apply_window_icon() -> None:
    """Find the native window handle and give it the application icon."""
    time.sleep(2.0)
    try:
        import webview  # noqa: PLC0415 - optional dependency

        for window in webview.windows:
            native = getattr(window, "native", None)
            hwnd = _as_hwnd(getattr(native, "Handle", None)) or _as_hwnd(
                getattr(native, "hwnd", None)
            )
            if hwnd:
                if _set_window_icon(hwnd):
                    log("window icon applied")
                return
        log("no native window handle was found for the icon")
    except Exception as exc:  # noqa: BLE001 - an icon is cosmetic
        log(f"could not apply the window icon: {exc}")


def work_area() -> tuple[int, int]:
    """The usable desktop area in logical pixels.

    ``pywebview`` takes logical pixels, so a fixed 1500x940 window is larger
    than the screen on a 150% display and the window is clipped - the dock
    column then sits outside the visible area.  Sizing the window to the work
    area keeps the whole terminal on screen at any scaling.
    """
    if os.name != "nt":
        return 1920, 1080
    try:
        import ctypes

        class RECT(ctypes.Structure):
            _fields_ = [
                ("left", ctypes.c_long),
                ("top", ctypes.c_long),
                ("right", ctypes.c_long),
                ("bottom", ctypes.c_long),
            ]

        rect = RECT()
        # SPI_GETWORKAREA
        ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0)
        width = int(rect.right - rect.left)
        height = int(rect.bottom - rect.top)
        if 640 <= width <= 12000 and 480 <= height <= 12000:
            return width, height
    except Exception:  # noqa: BLE001 - fall back to a sensible default
        pass
    return 1920, 1080


def enable_downloads() -> bool:
    """Let the native window save files.

    pywebview cancels every download unless it is told to allow them, and it
    does so silently: the button appears, the click does nothing, and the file
    never reaches the disk.  The printable decision terminal is exactly the
    kind of thing that has to leave the application, so downloads are enabled
    here - the native window then asks where to save the file, the same way a
    browser does.
    """
    try:
        import webview  # noqa: PLC0415 - optional dependency
    except Exception as exc:  # noqa: BLE001
        log(f"pywebview unavailable: {exc}")
        return False
    try:
        webview.settings["ALLOW_DOWNLOADS"] = True
        log("downloads enabled in the native window")
        return True
    except Exception as exc:  # noqa: BLE001 - the window still works without it
        log(f"could not enable downloads in the native window: {exc}")
        return False


def open_native_window(url: str) -> bool:
    """Open the dashboard in a native WebView2 window."""
    try:
        import webview  # noqa: PLC0415 - optional dependency
    except Exception as exc:
        log(f"pywebview unavailable: {exc}")
        return False

    enable_downloads()

    screen_w, screen_h = work_area()
    width = max(1100, int(screen_w * 0.94))
    height = max(700, int(screen_h * 0.94))
    try:
        webview.create_window(
            "Economist Hub",
            url,
            width=width,
            height=height,
            min_size=(1000, 640),
            background_color="#0b1120",
            text_select=False,
        )
        webview.start(debug=False, func=_apply_window_icon)
        return True
    except Exception as exc:
        log(f"native window failed: {exc}")
        return False


def open_edge_window(url: str) -> bool:
    """Fallback: Edge in application mode (no tabs, no address bar)."""
    edge = next((path for path in EDGE_CANDIDATES if Path(path).exists()), None)
    if not edge:
        return False
    profile = ROOT / "data" / "edge_app_profile"
    try:
        subprocess.Popen(
            [
                edge,
                f"--app={url}",
                "--window-size=1500,940",
                f"--user-data-dir={profile}",
                "--no-first-run",
                "--no-default-browser-check",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        log("opened Edge application window")
        return True
    except Exception as exc:
        log(f"edge window failed: {exc}")
        return False


def main() -> int:
    parser = _Parser(description="Economist Hub desktop shell.")
    parser.add_argument("--browser", action="store_true", help="use the default browser")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--no-server", action="store_true")
    parser.add_argument(
        "--streamlit",
        action="store_true",
        help="serve the legacy Streamlit dashboard instead of the web terminal",
    )
    try:
        args = parser.parse_args()
    except _ArgumentError as exc:
        log(f"invalid command line: {exc}")
        show_error(
            "Economist Hub",
            "The application was started with an invalid command line.\n\n"
            f"{exc}\n\n"
            "Start it from the desktop shortcut, or run:\n"
            "  python desktop_app.py --browser",
        )
        return 2

    global _JOB_HANDLE
    if not _acquire_single_instance():
        log("another Economist Hub window is already open - focusing it")
        _focus_existing_window()
        return 0
    _JOB_HANDLE = _kill_on_close_job()

    port = args.port or free_port()
    url = f"http://127.0.0.1:{port}"

    process: subprocess.Popen | None = None
    if not args.no_server:
        process = start_streamlit_server(port) if args.streamlit else start_server(port)
        if not wait_for_server(url):
            log("server did not become ready")
            if process:
                process.terminate()
            show_error(
                "Economist Hub",
                "The dashboard server did not start.\n\n"
                f"Details are in:\n  {LOG_PATH}\n\n"
                "Run the sync pipeline once with:\n"
                "  python pipelines\\sync_hub.py --mode all --offline",
            )
            return 1
    log(f"dashboard ready at {url}")
    write_ready_flag(url)

    try:
        if args.browser or os.environ.get("EH_FORCE_BROWSER"):
            webbrowser.open(url)
            if process:
                process.wait()
            return 0
        if open_native_window(url):
            return 0
        if open_edge_window(url):
            if process:
                process.wait()
            return 0
        webbrowser.open(url)
        if process:
            process.wait()
        return 0
    finally:
        stop_server(process)
        log("server stopped")


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except BaseException:  # noqa: BLE001 - the last line of defence
        details = traceback.format_exc()
        log(f"fatal error:\n{details}")
        show_error(
            "Economist Hub",
            "The Economist Hub could not start.\n\n"
            f"The error was written to:\n  {LOG_PATH}\n\n"
            f"{details.strip().splitlines()[-1] if details.strip() else 'unknown error'}",
        )
        raise SystemExit(1)

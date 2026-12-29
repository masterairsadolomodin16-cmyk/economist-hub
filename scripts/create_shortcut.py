"""Create or refresh the Economist Hub desktop shortcut.

The shortcut points at ``launch_dashboard.cmd`` and carries the application
icon, so the terminal looks like an application on the desktop rather than a
script.  It uses the Windows Script Host, which is part of Windows, so no
extra Python dependency is needed.

Usage::

    python scripts/create_shortcut.py [--path PATH]
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LAUNCHER = ROOT / "launch_dashboard.cmd"
ICON = ROOT / "static" / "icon.ico"


def desktop_path() -> Path:
    """The user's desktop folder."""
    profile = Path.home()
    one_drive = profile / "OneDrive" / "Desktop"
    if one_drive.exists():
        return one_drive
    desktop = profile / "Desktop"
    if desktop.exists():
        return desktop
    return desktop


def _ps_quote(value: str) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def build_shortcut(shortcut_path: Path) -> bool:
    """Write the shortcut with the Windows Script Host."""
    script = f"""
$shell = New-Object -ComObject WScript.Shell
$link = $shell.CreateShortcut({_ps_quote(shortcut_path)})
$link.TargetPath = {_ps_quote(LAUNCHER)}
$link.WorkingDirectory = {_ps_quote(ROOT)}
# Clear the arguments explicitly.  WScript.Shell keeps every field that is not
# overwritten, so a shortcut that once carried the script path as an argument
# would keep it - and the launcher would hand that path back to desktop_app.py,
# which argparse then rejects, killing the app silently under pythonw.
$link.Arguments = ''
$link.Description = 'Economist Hub - US Economic & USD Intelligence Terminal'
$link.WindowStyle = 7
$icon = {_ps_quote(ICON)}
if (Test-Path $icon) {{ $link.IconLocation = "$icon,0" }}
$link.Save()
"""
    result = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        print(result.stderr.strip() or "the shortcut could not be created")
        return False
    return shortcut_path.exists()


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Create the Economist Hub shortcut.")
    parser.add_argument(
        "--path",
        default=None,
        help="override the shortcut location (defaults to the desktop)",
    )
    args = parser.parse_args(argv[1:])

    if not LAUNCHER.exists():
        print(f"launcher not found: {LAUNCHER}")
        return 1

    if args.path:
        target = Path(args.path)
    else:
        target = desktop_path() / "Economist Hub.lnk"

    target.parent.mkdir(parents=True, exist_ok=True)
    if build_shortcut(target):
        print(f"shortcut: {target}")
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

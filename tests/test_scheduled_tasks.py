"""The Windows tasks - what they run and how they are launched.

A scheduled ``cmd.exe`` draws a console window on the desktop every few
minutes, which is not what a desktop tool should do.  The tasks run a hidden
launcher instead; these tests keep it that way.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"

#: installer -> (the batch file it runs, the hidden launcher that starts it)
INSTALLERS = {
    "install_macro_sync_task.ps1": (
        "run_macro_sync.cmd",
        "hidden_run_macro_sync.vbs",
    ),
    "install_calendar_poll_task.ps1": (
        "run_calendar_poll.cmd",
        "hidden_run_calendar_poll.vbs",
    ),
    "install_econ_bot_task.ps1": (
        "run_econ_bot.cmd",
        "hidden_run_econ_bot.vbs",
    ),
    "install_session_alerts_task.ps1": (
        "run_session_brief.cmd",
        "hidden_run_session_brief.vbs",
    ),
}


def test_every_installer_starts_the_job_through_a_hidden_launcher():
    """The task runs wscript.exe, not cmd.exe - so no console is drawn."""
    for name, (_, shim) in INSTALLERS.items():
        text = (SCRIPTS / name).read_text(encoding="utf-8")
        assert "wscript.exe" in text, f"{name} would flash a console window"
        assert shim in text, f"{name} does not use {shim}"


def test_every_launcher_exists_and_starts_its_batch_file():
    for _, (runner, shim) in INSTALLERS.items():
        launcher = SCRIPTS / shim
        assert launcher.is_file(), f"{shim} is missing"
        text = launcher.read_text(encoding="utf-8")
        assert runner in text, f"{shim} does not start {runner}"
        assert (SCRIPTS / runner).is_file(), f"{runner} is missing"


def test_the_launchers_find_their_batch_file_wherever_the_hub_lives():
    """The launcher resolves its own directory instead of a fixed path.

    A hard-coded path breaks the moment the project is moved or cloned
    somewhere else.
    """
    for _, (_, shim) in INSTALLERS.items():
        text = (SCRIPTS / shim).read_text(encoding="utf-8")
        assert "WScript.ScriptFullName" in text, f"{shim} does not resolve its own path"
        assert "Economist Hub" not in text, f"{shim} carries a fixed installation path"

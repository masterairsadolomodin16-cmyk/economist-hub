' Hidden launcher for run_calendar_poll.cmd.
'
' The scheduled task runs this shim instead of the batch file.  Task Scheduler
' would give cmd.exe a real console, which flashes a black window on the
' desktop every five minutes.  The shim starts the very same batch file with
' the window style set to hidden (the 0 below), so the job still runs in full
' - same user, same working directory, same network, same logs - but no window
' is ever drawn.
Option Explicit

Dim shell, fso, cmdPath

Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")

' The batch file lives next to this shim, wherever the hub was installed.
cmdPath = fso.BuildPath(fso.GetParentFolderName(WScript.ScriptFullName), "run_calendar_poll.cmd")

If Not fso.FileExists(cmdPath) Then
    WScript.Quit 1
End If

' 0 = hidden window
' True = wait for it to finish, so the scheduler still tracks the job exactly
'        as it did before.
shell.Run "cmd.exe /d /c call """ & cmdPath & """", 0, True

' Hidden launcher for run_session_brief.cmd.
'
' The scheduled task runs this shim instead of the batch file.  Task Scheduler
' would give cmd.exe a real console, which flashes a black window on the
' desktop every five minutes.  The shim starts the very same batch file with
' the window style set to hidden (the 0 below), so the job still runs in full
' - same user, same working directory, same network, same logs - but no window
' is ever drawn.
'
' The session name travels with the task, because two tasks share this shim.
Option Explicit

Dim shell, fso, cmdPath, session

Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")

' The batch file lives next to this shim, wherever the hub was installed.
cmdPath = fso.BuildPath(fso.GetParentFolderName(WScript.ScriptFullName), "run_session_brief.cmd")

If Not fso.FileExists(cmdPath) Then
    WScript.Quit 1
End If

session = ""
If WScript.Arguments.Count > 0 Then
    session = WScript.Arguments(0)
End If

If Len(session) = 0 Then
    WScript.Quit 1
End If

' 0 = hidden window
' True = wait for it to finish, so the scheduler still tracks the job exactly
'        as it did before.
shell.Run "cmd.exe /d /c call """ & cmdPath & """ " & session, 0, True

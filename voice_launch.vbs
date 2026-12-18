' voice_launch.vbs
' One-click silent launcher for the classroom voice-control mode.
' Double-click (via the desktop shortcut) -> starts local proxy server if needed,
' tries to set the Bluetooth headset mic as Windows default input, then opens
' the voice page in the default browser. No console window is shown.
' ASCII-only on purpose (wscript reads .vbs using the system ANSI codepage).

Option Explicit
Dim sh, fso, here, url, py

Set sh  = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
here = fso.GetParentFolderName(WScript.ScriptFullName)
url  = "http://127.0.0.1:8765/"

' 1) Start the local proxy server if it is not already answering.
If Not ServerUp() Then
    py = FindPythonW()
    If py <> "" Then
        ' window style 0 = hidden; False = do not wait
        sh.Run """" & py & """ """ & here & "\classroom_mode.py"" --no-browser", 0, False
    Else
        MsgBox "Python not found. Install Python 3 or edit voice_launch.vbs.", 16, "Voice homework"
    End If
End If

' 2) Best-effort: make the Bluetooth Hands-Free headset the default input.
'    Runs hidden; if it cannot (headset not connected), the page still works
'    via the "Open Sound Settings" button.
If fso.FileExists(here & "\set_default_mic.ps1") Then
    sh.Run "powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File """ & here & "\set_default_mic.ps1""", 0, False
End If

' 3) Wait until the page actually answers (up to ~12s), then open it.
Dim tries
For tries = 1 To 24
    If ServerUp() Then Exit For
    WScript.Sleep 500
Next
sh.Run url, 1, False

Function ServerUp()
    On Error Resume Next
    Dim x
    Set x = CreateObject("MSXML2.XMLHTTP")
    ' Probe the LOCAL page, not /api/status: the latter proxies to the VPS and can
    ' time out while the server is actually up, which used to spawn a second
    ' pythonw on the same port (ERR_EMPTY_RESPONSE). "/" is served locally.
    x.Open "GET", "http://127.0.0.1:8765/", False
    x.setTimeouts 2500, 2500, 2500, 2500
    x.Send
    ServerUp = (Err.Number = 0 And x.Status = 200)
    Err.Clear
    On Error GoTo 0
End Function

Function FindPythonW()
    Dim c, i
    c = Array( _
        "D:\Anaconda3\pythonw.exe", _
        "C:\Users\user\AppData\Local\Programs\Python\Python310\pythonw.exe", _
        "C:\Users\user\.workbuddy\binaries\python\versions\3.13.12\pythonw.exe")
    FindPythonW = ""
    For i = 0 To UBound(c)
        If fso.FileExists(c(i)) Then
            FindPythonW = c(i)
            Exit Function
        End If
    Next
    ' Last resort: whatever pythonw.exe is on PATH
    On Error Resume Next
    FindPythonW = sh.ExpandEnvironmentStrings("%LocalAppData%\Programs\Python\Python310\pythonw.exe")
    If Not fso.FileExists(FindPythonW) Then FindPythonW = "pythonw.exe"
    On Error GoTo 0
End Function

' Runs inside the Windows Installer session. Do not use WScript.Quit.
Dim sh, fso, shellApp, folder, ui, dest, code, repo
Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
repo = "https://github.com/DimV3rs3/Kerniq.git"

code = sh.Run("cmd.exe /c git --version >nul 2>&1", 0, True)
If code <> 0 Then
  MsgBox "Git for Windows is required." & vbCrLf & "Install it from https://git-scm.com/download/win and run Kerniq Setup again.", vbCritical, "Kerniq"
  Err.Raise 1603
End If

ui = "5"
On Error Resume Next
ui = CStr(Session.Property("UILevel"))
On Error GoTo 0

If ui = "2" Or ui = "3" Then
  dest = sh.ExpandEnvironmentStrings("%USERPROFILE%\Kerniq")
Else
  MsgBox "Kerniq will clone its repository into a folder you choose." & vbCrLf & vbCrLf & "The next step asks about base plugins. You can refuse them." & vbCrLf & "A settings database is optional. Pressing Enter keeps JSON files.", vbInformation, "Kerniq"
  Set shellApp = CreateObject("Shell.Application")
  Set folder = shellApp.BrowseForFolder(0, "Choose an empty folder for Kerniq.", &H40)
  If folder Is Nothing Then
    Err.Raise 1602
  End If
  dest = folder.Self.Path
  If Len(dest) = 0 Then
    Err.Raise 1602
  End If
End If

If fso.FolderExists(dest & "\.git") Then
  code = sh.Run("cmd.exe /c git -C """ & dest & """ pull --ff-only", 1, True)
Else
  If fso.FolderExists(dest) Then
    If (fso.GetFolder(dest).Files.Count + fso.GetFolder(dest).SubFolders.Count) > 0 Then
      MsgBox "That folder already has files:" & vbCrLf & dest, vbCritical, "Kerniq"
      Err.Raise 1603
    End If
    fso.DeleteFolder dest, True
  End If
  code = sh.Run("cmd.exe /c git clone --depth 1 " & repo & " """ & dest & """", 1, True)
End If

If code <> 0 Then
  MsgBox "Git could not download Kerniq.", vbCritical, "Kerniq"
  Err.Raise 1603
End If

code = sh.Run("cmd.exe /c cd /d """ & dest & """ && scripts\install.bat", 1, True)
If code <> 0 Then
  MsgBox "Kerniq setup stopped with code " & code & ".", vbExclamation, "Kerniq"
  Err.Raise 1603
End If

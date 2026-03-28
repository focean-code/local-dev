Set fso = CreateObject("Scripting.FileSystemObject")
Set WshShell = CreateObject("WScript.Shell")
baseDir = fso.GetParentFolderName(WScript.ScriptFullName)
cmd = Chr(34) & baseDir & "\Launch_Local_Dev_Console.bat" & Chr(34)
WshShell.Run cmd, 0
Set WshShell = Nothing
Set fso = Nothing

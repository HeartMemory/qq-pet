' 后台启动 qq-pet：不开窗口。
' 停止方式：任务管理器里结束 python.exe，或命令行 taskkill /f /im python.exe
' 状态与错误看 logs\qq-pet.log
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
folder = fso.GetParentFolderName(WScript.ScriptFullName)
cmd = "cmd /c cd /d """ & folder & """ && uv run qq-pet"
shell.Run cmd, 0, False

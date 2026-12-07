# Собрать MusicPlayer.exe и положить ярлык на рабочий стол.
#
#   powershell -ExecutionPolicy Bypass -File build.ps1
#
# Запускайте заново, когда YouTube перестанет отдавать треки: скрипт сначала
# обновляет yt-dlp (внутри exe он «заморожен» и сам не обновится).
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$py = ".\.venv\Scripts\python.exe"

& $py -m pip install -q -U "yt-dlp[default]" pyinstaller
if ($LASTEXITCODE) { throw "pip не смог обновить пакеты" }

# Программа может быть открыта — тогда её файлы заняты и сборка упадёт.
Get-Process MusicPlayer -ErrorAction SilentlyContinue | Stop-Process -Force

& $py -m PyInstaller MusicPlayer.spec --noconfirm --clean
if ($LASTEXITCODE) { throw "сборка не удалась" }

$exe = Join-Path $PSScriptRoot "dist\MusicPlayer\MusicPlayer.exe"
$shell = New-Object -ComObject WScript.Shell
$link = $shell.CreateShortcut((Join-Path ([Environment]::GetFolderPath("Desktop")) "Music Player.lnk"))
$link.TargetPath = $exe
$link.WorkingDirectory = Split-Path $exe
$link.IconLocation = "$exe,0"
$link.Save()
Write-Host "Готово: $exe  (ярлык «Music Player» на рабочем столе)"

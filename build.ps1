# Собрать MusicPlayer.exe и положить ярлык на рабочий стол.
#
#   powershell -ExecutionPolicy Bypass -File build.ps1
#
# Запускайте заново, когда YouTube перестанет отдавать треки: скрипт сначала
# обновляет yt-dlp (внутри exe он «заморожен» и сам не обновится).
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$py = ".\.venv\Scripts\python.exe"

# Открытая программа держит свои файлы — сборка упадёт. Не убиваем её
# (потеряется место в треке), а просим закрыться по-хорошему: --quit.
$running = Get-Process MusicPlayer -ErrorAction SilentlyContinue
if ($running) {
    Write-Host "Плеер запущен — закрываю его с сохранением…"
    & ".\dist\MusicPlayer\MusicPlayer.exe" --quit
    $running | Wait-Process -Timeout 15 -ErrorAction SilentlyContinue
    if (Get-Process MusicPlayer -ErrorAction SilentlyContinue) {
        throw "Плеер не закрылся. Выйдите из него: правый клик по значку в трее -> «Выход»."
    }
}

& $py -m pip install -q -U "yt-dlp[default]" pyinstaller
if ($LASTEXITCODE) { throw "pip не смог обновить пакеты" }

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

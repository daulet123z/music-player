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

# Собираем в стороне: это минуты, и всё это время плеером можно пользоваться.
& $py -m PyInstaller MusicPlayer.spec --noconfirm --clean --distpath build\ready
if ($LASTEXITCODE) { throw "сборка не удалась" }
$new = Join-Path $PSScriptRoot "build\ready\MusicPlayer"

# Открытая программа держит свои файлы. Не убиваем её (потеряется место
# в треке), а просим закрыться по-хорошему: --quit.
$running = Get-Process MusicPlayer -ErrorAction SilentlyContinue
if ($running) {
    Write-Host "Плеер запущен — закрываю его с сохранением…"
    Start-Process "$new\MusicPlayer.exe" "--quit" -Wait
    $running | Wait-Process -Timeout 40 -ErrorAction SilentlyContinue
    if (Get-Process MusicPlayer -ErrorAction SilentlyContinue) {
        throw "Плеер не закрылся. Выйдите из него: правый клик по значку в трее -> «Выход»."
    }
}

# Подмена папок — мгновенная. Если старая занята, ошибка будет здесь, и она останется целой.
$dist = Join-Path $PSScriptRoot "dist\MusicPlayer"
$old = Join-Path $PSScriptRoot "build\old"
if (Test-Path $old) { Remove-Item $old -Recurse -Force }
if (Test-Path $dist) { Move-Item $dist $old }
New-Item -ItemType Directory -Force (Split-Path $dist) | Out-Null
Move-Item $new $dist
Remove-Item $old -Recurse -Force -ErrorAction SilentlyContinue

$exe = Join-Path $dist "MusicPlayer.exe"
$shell = New-Object -ComObject WScript.Shell
$link = $shell.CreateShortcut((Join-Path ([Environment]::GetFolderPath("Desktop")) "Music Player.lnk"))
$link.TargetPath = $exe
$link.WorkingDirectory = Split-Path $exe
$link.IconLocation = "$exe,0"
$link.Save()
Write-Host "Готово: $exe  (ярлык «Music Player» на рабочем столе)"

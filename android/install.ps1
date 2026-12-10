# Собрать Android-приложение и поставить на подключённый телефон.
#
#   powershell -ExecutionPolicy Bypass -File android\install.ps1
#
# Телефон должен быть подключён: кабелем с «Отладкой по USB» или по Wi-Fi
# (adb pair / adb connect — см. README.md рядом).
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
# Java для Gradle — та, что внутри Android Studio (своей ставить не нужно).
$env:JAVA_HOME = "C:\Program Files\Android\Android Studio\jbr"
$adb = "$env:LOCALAPPDATA\Android\Sdk\platform-tools\adb.exe"

& .\gradlew.bat assembleDebug --console=plain
if ($LASTEXITCODE) { throw "Сборка не удалась" }

# Один и тот же телефон по Wi-Fi adb видит дважды (по адресу и по имени) — берём первый.
$device = (& $adb devices | Select-String "\tdevice$" | Select-Object -First 1).ToString().Split("`t")[0]
if (-not $device) { throw "Телефон не подключён: adb devices пуст" }
& $adb -s $device install -r app\build\outputs\apk\debug\app-debug.apk
if ($LASTEXITCODE) { throw "Не удалось установить на телефон" }
& $adb -s $device shell am start -n io.github.daulet123z.musicplayer/.MainActivity | Out-Null
Write-Host "Готово: приложение установлено и запущено на $device"

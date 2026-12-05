Сюда кладётся `libmpv-2.dll` (64-bit сборка libmpv для Windows).
DLL не хранится в git (см. .gitignore, файл ~120 МБ).

Откуда взять: https://github.com/shinchiro/mpv-winbuild-cmake/releases
архив `mpv-dev-x86_64-<дата>-git-<hash>.7z` (не `-v3`: та требует AVX2),
из него нужен только `libmpv-2.dll`.

Сейчас используется сборка 20261204 (git-97f1d50712).

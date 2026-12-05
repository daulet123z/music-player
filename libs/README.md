Нативные зависимости, которые не ставятся через pip. В git не хранятся
(см. .gitignore) — после клонирования их нужно положить сюда вручную.

## libmpv-2.dll — движок воспроизведения
Откуда: https://github.com/shinchiro/mpv-winbuild-cmake/releases
архив `mpv-dev-x86_64-<дата>-git-<hash>.7z` (не `-v3`: та требует AVX2),
из него нужен только `libmpv-2.dll`.
Сейчас: сборка 20261204 (git-97f1d50712).

## deno.exe — JS-движок для yt-dlp
Без него yt-dlp не может получить ссылки на потоки YouTube.
Откуда: https://github.com/denoland/deno/releases
архив `deno-x86_64-pc-windows-msvc.zip`, из него `deno.exe`.
Сейчас: v2.9.8.

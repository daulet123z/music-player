# Music Player для Android

План по этапам — в [../docs/ANDROID_PLAN.md](../docs/ANDROID_PLAN.md).

## Что нужно на ПК
- Android Studio (в ней Java и Android SDK).
- Телефон с включённой отладкой (Параметры разработчика → «Отладка по USB»
  или «Беспроводная отладка»).

## Подключить телефон по Wi-Fi (один раз)
1. Телефон: «Беспроводная отладка» → «Подключить устройство с помощью кода».
2. ПК: `adb pair <IP>:<порт из этого окна>` и ввести код.
3. ПК: `adb connect <IP>:<порт с главного экрана «Беспроводная отладка»>`.

`adb` лежит в `%LOCALAPPDATA%\Android\Sdk\platform-tools`. После перезагрузки
телефона повторить только шаг 3 (порт меняется).

## Собрать и поставить
```
powershell -ExecutionPolicy Bypass -File android\install.ps1
```

## Как устроено
- `app/src/main/python/core.py` — ядро: единственная дверь из Kotlin в общий
  с ПК код (папка `player/` в корне; при сборке копируется без `ui/` и
  `engine.py`). Ответы — строкой JSON.
- `app/src/main/java/.../core/` — `Core` (обёртка над ядром, suspend-функции),
  `Models` (трек, поток, текст…), `KeystoreCipher` (шифр хранилища входа).
- Тесты ядра запускаются на ПК: `pytest tests/test_android_core.py`.

## Почему так
- Папка проекта с кириллицей («Проекты») — сборка Android такой путь по
  умолчанию не пускает; в `gradle.properties` проверка отключена.
- `compileSdk` 37.2: этого требуют свежие библиотеки Compose.

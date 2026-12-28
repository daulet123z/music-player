#!/bin/bash
# Подготовить то, чего нет в репозитории: Python для iOS, библиотеки и общий код.
# Работает на сервере GitHub (macOS), из папки ios/.
set -euo pipefail
cd "$(dirname "$0")"

# Python 3.15 — той же версии, что на ПК и Android. Сумму сверяем: файл чужой.
TAG=3.15-b4
SHA=fe2838f5e2e896f0d6b51ca6489002c0f8890965f157de747b01d84d409eb126
mkdir -p build
curl -fsSL --retry 3 -o build/python.tar.gz \
  "https://github.com/beeware/Python-apple-support/releases/download/$TAG/Python-3.15-iOS-support.b4.tar.gz"
echo "$SHA  build/python.tar.gz" | shasum -a 256 -c -
tar -xzf build/python.tar.gz -C . Python.xcframework

# Все библиотеки — на чистом Python (--platform any): одни и те же для телефона и симулятора.
python3 -m pip install --quiet --disable-pip-version-check --target app_packages --only-binary=:all: \
  --platform any --python-version 3.15 --implementation py --abi none requests ytmusicapi yt-dlp

# Общий код: тот же player/ и тот же core.py, что в Android-приложении.
mkdir -p app
rsync -a --delete --exclude __pycache__ --exclude ui --exclude engine.py ../player app/
cp ../android/app/src/main/python/core.py python/bridge.py app/
du -sh Python.xcframework app_packages app

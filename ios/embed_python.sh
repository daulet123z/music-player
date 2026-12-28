#!/bin/bash
# Шаг сборки Xcode: положить Python, библиотеки и общий код внутрь приложения.
# По инструкции https://docs.python.org/3/using/ios.html
set -e
# Собираем без подписи, но модулям Python она нужна хоть какая-то: «-» — подпись без аккаунта.
export EXPANDED_CODE_SIGN_IDENTITY="${EXPANDED_CODE_SIGN_IDENTITY:--}"
source "$PROJECT_DIR/Python.xcframework/build/utils.sh"
mkdir -p "$CODESIGNING_FOLDER_PATH"
rsync -a --delete "$PROJECT_DIR/app" "$PROJECT_DIR/app_packages" "$CODESIGNING_FOLDER_PATH/"
install_python Python.xcframework app app_packages
# Тесты самого Python в приложении ни к чему.
rm -rf "$CODESIGNING_FOLDER_PATH"/python/lib/python3.*/{test,idlelib,turtledemo,ensurepip}

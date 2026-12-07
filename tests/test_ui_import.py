"""Дымовой тест: модули интерфейса хотя бы импортируются.

Остальные тесты интерфейс не трогают, и опечатка в main_window.py (например,
незакрытая строка) прошла бы мимо них. Импорт — дёшево и ловит такое сразу.
"""
import importlib

import pytest


@pytest.mark.parametrize("module", [
    "player.ui.main_window",
    "player.ui.video_window",
    "player.ui.tray",
    "player.ui.media_keys",
    "player.ui.single_instance",
])
def test_ui_module_imports(module):
    importlib.import_module(module)

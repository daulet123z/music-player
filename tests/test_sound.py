"""Выравнивание громкости и плавный переход: строка фильтров и кривые затухания."""
import pytest

from player.engine import SILENT_DB, fade_gains
from player.equalizer import NORMALIZE_FILTER, EqualizerSettings, audio_filters


def test_audio_filters_combines_normalize_and_equalizer():
    eq = EqualizerSettings(enabled=True)
    eq.apply_preset("Бас")
    assert audio_filters(EqualizerSettings(), normalize=False) == ""
    assert audio_filters(EqualizerSettings(), normalize=True) == NORMALIZE_FILTER
    chain = audio_filters(eq, normalize=True)
    assert chain.startswith(NORMALIZE_FILTER + ",@eqpre:")   # сначала выравнивание, потом эквалайзер
    assert audio_filters(eq, normalize=False) == chain[len(NORMALIZE_FILTER) + 1:]


def test_fade_gains_equal_power():
    assert fade_gains(0) == (0.0, SILENT_DB)
    assert fade_gains(1) == (SILENT_DB, 0.0)
    out_db, in_db = fade_gains(0.5)
    assert out_db == pytest.approx(-3.01, abs=0.01) and in_db == pytest.approx(-3.01, abs=0.01)
    assert fade_gains(-1) == fade_gains(0) and fade_gains(2) == fade_gains(1)

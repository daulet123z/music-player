"""Эквалайзер: пресеты, строка фильтров, сохранение (без mpv)."""
from player.equalizer import BANDS, CUSTOM, MAX_GAIN, PRESETS, EqualizerSettings, af_chain, preamp


def test_presets_shape():
    for name, gains in PRESETS.items():
        assert len(gains) == len(BANDS), name
        assert all(-MAX_GAIN <= g <= MAX_GAIN for g in gains), name


def test_disabled_or_flat_means_no_filters():
    s = EqualizerSettings()
    s.apply_preset("Бас")
    assert af_chain(s) == ""                 # выключен — звук не трогаем
    s.enabled = True
    s.apply_preset("Ровно")
    assert af_chain(s) == ""                 # всё по нулям — фильтры не нужны


def test_chain():
    s = EqualizerSettings(enabled=True)
    s.set_gain(1, 6)
    s.set_gain(7, -3.5)
    assert af_chain(s) == (
        "@eqpre:lavfi=[volume=-6dB],"
        "@eq1:lavfi=[equalizer=f=62:t=o:w=1:g=6],"
        "@eq7:lavfi=[equalizer=f=4000:t=o:w=1:g=-3.5]"
    )


def test_preamp():
    assert preamp([0, 3, -12, 6]) == -6
    assert preamp([-3, -6]) == 0            # только срезы — опускать нечего


def test_set_gain_clamps_and_tracks_preset():
    s = EqualizerSettings()
    s.apply_preset("Бас")
    assert s.preset == "Бас"
    s.set_gain(0, 99)
    assert s.gains[0] == MAX_GAIN and s.preset == CUSTOM
    s.set_gain(0, PRESETS["Бас"][0])         # вернули как было — снова «Бас»
    assert s.preset == "Бас"


def test_roundtrip_and_bad_data():
    s = EqualizerSettings(enabled=True)
    s.apply_preset("Рок")
    assert EqualizerSettings.from_dict(s.to_dict()) == s
    assert EqualizerSettings.from_dict(None) == EqualizerSettings()
    broken = EqualizerSettings.from_dict({"enabled": True, "gains": [1, 2, 3]})  # не 10 полос
    assert broken.gains == [0.0] * len(BANDS) and broken.enabled

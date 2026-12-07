"""Эквалайзер: полосы, пресеты и строка фильтров для mpv.

Как это звучит в mpv: цепочка из 10 фильтров ffmpeg `equalizer` — каждый
поднимает или опускает узкую полосу частот вокруг своей средней частоты
(шириной в октаву). Перед ними `volume` — предусилитель: если какую-то
полосу подняли на +6 дБ, общий уровень опускаем на 6 дБ, иначе громкие
места «упрутся в потолок» и захрипят (клиппинг).

Почему всю цепочку заменяем целиком, а не меняем усиление на лету:
команда af-command в нашей сборке mpv для этих фильтров не работает (проверено),
а замена цепочки занимает ~15 мс и не прерывает воспроизведение.

Без Qt и mpv — проверяется тестами (tests/test_equalizer.py).
"""
from __future__ import annotations

from dataclasses import dataclass, field

# Стандартные 10 полос (как в Winamp, foobar и большинстве плееров), Гц.
BANDS = (31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000)
MAX_GAIN = 12.0  # дБ в обе стороны

PRESETS: dict[str, tuple[float, ...]] = {
    "Ровно":           (0, 0, 0, 0, 0, 0, 0, 0, 0, 0),
    "Бас":             (6, 5, 4, 2, 0, 0, 0, 0, 0, 0),
    "Супербас":        (9, 8, 6, 3, 0, -1, -1, 0, 0, 0),
    "Вокал":           (-2, -2, -1, 1, 3, 4, 3, 1, 0, -1),
    "Рок":             (4, 3, 2, 0, -1, -1, 1, 3, 4, 4),
    "Поп":             (-1, 1, 3, 4, 3, 0, -1, -1, 0, 1),
    "Электроника":     (5, 4, 1, 0, -2, 1, 0, 2, 4, 5),
    "Хип-хоп":         (5, 4, 1, 3, -1, -1, 1, 0, 2, 3),
    "Классика":        (3, 2, 1, 0, 0, 0, 0, 1, 2, 3),
    "Тише верха":      (0, 0, 0, 0, 0, 0, -2, -4, -6, -8),
}
CUSTOM = "Свой"  # имя, когда ползунки двигали руками


@dataclass
class EqualizerSettings:
    enabled: bool = False
    gains: list[float] = field(default_factory=lambda: [0.0] * len(BANDS))
    preset: str = "Ровно"

    def apply_preset(self, name: str) -> None:
        self.gains = [float(g) for g in PRESETS[name]]
        self.preset = name

    def set_gain(self, band: int, gain: float) -> None:
        self.gains[band] = max(-MAX_GAIN, min(MAX_GAIN, float(gain)))
        # Двинули ползунок — это уже не пресет (если только не совпало точно).
        self.preset = next((n for n, g in PRESETS.items() if list(map(float, g)) == self.gains), CUSTOM)

    # --- В базу и обратно -------------------------------------------------------

    def to_dict(self) -> dict:
        return {"enabled": self.enabled, "gains": self.gains, "preset": self.preset}

    @classmethod
    def from_dict(cls, data: dict | None) -> EqualizerSettings:
        settings = cls()
        if not data:
            return settings
        gains = data.get("gains") or []
        if len(gains) == len(BANDS):  # другая сетка полос (старая версия?) — игнорируем
            settings.gains = [max(-MAX_GAIN, min(MAX_GAIN, float(g))) for g in gains]
        settings.enabled = bool(data.get("enabled"))
        settings.preset = data.get("preset") or CUSTOM
        return settings


def preamp(gains: list[float]) -> float:
    """Насколько опустить общий уровень, чтобы подъём полос не хрипел, дБ (≤ 0)."""
    return -max(0.0, max(gains, default=0.0))


def af_chain(settings: EqualizerSettings) -> str:
    """Строка для свойства mpv `af`. Пустая — эквалайзер выключен (звук не трогаем)."""
    if not settings.enabled or not any(settings.gains):
        return ""  # «ровно» — фильтры не нужны вовсе
    parts = []
    pre = preamp(settings.gains)
    if pre:
        parts.append(f"@eqpre:lavfi=[volume={pre:g}dB]")
    for i, (freq, gain) in enumerate(zip(BANDS, settings.gains)):
        if gain:  # полоса на нуле ничего не меняет — не тратим на неё процессор
            parts.append(f"@eq{i}:lavfi=[equalizer=f={freq}:t=o:w=1:g={gain:g}]")
    return ",".join(parts)


# Выравнивание громкости. YouTube и SoundCloud не сообщают громкость трека
# (ReplayGain), поэтому выравниваем на лету: dynaudnorm смотрит на соседние
# ~3 секунды звука и плавно подтягивает тихое и придерживает громкое.
# Параметры подобраны замером: громкий и тихий треки было −6 и −32 дБ,
# стало −16 и −20 дБ. m=8 — тишину не раздувает в шум, r=0.15 — целевой уровень.
NORMALIZE_FILTER = "@norm:lavfi=[dynaudnorm=f=250:g=11:p=0.9:m=8:r=0.15]"


def audio_filters(settings: EqualizerSettings, normalize: bool) -> str:
    """Вся цепочка `af`: сначала выравнивание, потом эквалайзер."""
    return ",".join(p for p in (NORMALIZE_FILTER if normalize else "", af_chain(settings)) if p)

"""Тёмная тема в духе YouTube Music.

Как устроено (два слоя):
  1. Стиль Fusion + тёмная QPalette. Fusion — встроенный в Qt стиль, который
     честно рисует всё из палитры. Системный стиль Windows палитру частично
     игнорирует (кнопки, меню остались бы светлыми).
  2. Таблица стилей (QSS, синтаксис как у CSS) — для того, что палитрой не
     задать: скругления, тонкий ползунок, полосы прокрутки, «таблетки»-кнопки.

Отдельные виджеты помечаются через setObjectName(...) — и в QSS к ним
обращаются как #Имя. Так стили лежат в одном месте, а не размазаны
по setStyleSheet в коде окна.
"""
from __future__ import annotations

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

# Цвета YouTube Music (подобраны по сайту).
BG = "#030303"         # фон окна
SURFACE = "#212121"    # панель плеера, поля ввода, меню
HOVER = "#1d1d1d"      # строка под мышью
SELECTED = "#333333"   # выделенная строка
TEXT = "#ffffff"
TEXT_2 = "#aaaaaa"     # второстепенный текст: исполнитель, длительность
TEXT_3 = "#717171"     # ещё тише: выключенные переключатели, подсказки
ACCENT = "#ff0000"     # красный YouTube: прогресс трека
LIKE = "#ff4e45"

QSS = f"""
QToolTip {{ background: {SURFACE}; color: {TEXT}; border: 1px solid #3a3a3a; padding: 4px; }}

/* --- Боковое меню ------------------------------------------------------ */
#Sidebar {{ background: {BG}; border-right: 1px solid {SURFACE}; }}
#SidebarCaption {{ color: {TEXT_2}; font-size: 11px; font-weight: 600; padding: 14px 12px 4px 12px; }}
#NavList, #PlaylistNav {{ background: transparent; border: none; outline: 0; font-size: 14px; }}
#NavList::item, #PlaylistNav::item {{ padding: 9px 12px; border-radius: 8px; margin: 1px 6px; }}
#NavList::item:hover, #PlaylistNav::item:hover {{ background: {HOVER}; }}
#NavList::item:selected, #PlaylistNav::item:selected {{ background: {SELECTED}; color: {TEXT}; }}
#SidebarButton {{ color: {TEXT_2}; text-align: left; padding: 7px 12px; border-radius: 8px; }}
#SidebarButton:hover {{ background: {HOVER}; color: {TEXT}; }}

/* --- Списки треков (фон строки рисует делегат через стиль, см. track_list) */
TrackList {{ background: transparent; border: none; outline: 0; }}
TrackList::item {{ border-radius: 6px; }}
TrackList::item:hover {{ background: {HOVER}; }}
TrackList::item:selected {{ background: {SELECTED}; }}
/* Карточки на странице исполнителя (альбомы, похожие) */
#ItemGrid {{ background: transparent; border: none; outline: 0; }}
#RowTitle {{ font-size: 21px; font-weight: 700; }}
#RowArrow {{ background: transparent; border: 1px solid #4a4a4a; border-radius: 16px; }}
#RowArrow:hover {{ background: {HOVER}; border-color: #6a6a6a; }}
#RowArrow:disabled {{ border-color: #2a2a2a; }}
#ItemGrid::item:selected, #ItemGrid::item:hover {{ background: transparent; }}

/* --- Поиск ------------------------------------------------------------- */
#SearchEdit {{
    background: {SURFACE}; color: {TEXT}; border: 1px solid #333333;
    border-radius: 8px; padding: 9px 14px; font-size: 14px;
}}
#SearchEdit:focus {{ border-color: #5a5a5a; }}

/* --- Шапка плейлиста --------------------------------------------------- */
#PageTitle {{ font-size: 30px; font-weight: 700; }}
#PageKind, #PageMeta {{ color: {TEXT_2}; font-size: 13px; }}
#PrimaryButton {{
    background: {TEXT}; color: #000000; border: none; border-radius: 16px;
    padding: 8px 20px; font-weight: 600; font-size: 14px;
}}
#PrimaryButton:hover {{ background: #e3e3e3; }}
#PillButton {{
    background: transparent; color: {TEXT}; border: 1px solid #4a4a4a; border-radius: 16px;
    padding: 7px 16px; font-size: 13px;
}}
#PillButton:hover {{ background: {HOVER}; border-color: #6a6a6a; }}
#PillButton:disabled, #PrimaryButton:disabled {{ color: #5a5a5a; background: transparent; border-color: #2e2e2e; }}

/* --- Панель плеера ----------------------------------------------------- */
#PlayerBar {{ background: {SURFACE}; }}
#PlayerBar QToolButton {{ border: none; border-radius: 16px; padding: 4px; }}
#PlayerBar QToolButton:hover {{ background: #333333; }}
#NowTitle {{ font-size: 14px; font-weight: 600; }}
#NowArtist, #TimeLabel {{ color: {TEXT_2}; }}
/* Мини-плеер: окошко со скруглёнными углами поверх всех окон. */
#MiniPlayer {{ background: {SURFACE}; border: 1px solid #3a3a3a; border-radius: 12px; }}
#MiniPlayer QToolButton {{ border: none; border-radius: 14px; padding: 4px; }}
#MiniPlayer QToolButton:hover {{ background: #3a3a3a; }}
#MiniTitle {{ font-size: 14px; font-weight: 600; }}
#MiniArtist {{ color: {TEXT_2}; }}
#Toggle {{ color: {TEXT_3}; font-size: 18px; min-width: 30px; }}
#Toggle:checked {{ color: {TEXT}; font-weight: bold; }}
#Toggle:disabled {{ color: #444444; }}
#LikeButton {{ color: {TEXT_2}; font-size: 20px; min-width: 30px; }}
#LikeButton:checked {{ color: {LIKE}; }}

/* Ползунки. Важно описать все части: groove (жёлоб), sub-page (пройденное),
   add-page (оставшееся) и handle (ручку) — иначе Fusion дорисует свои
   части поверх. margin ручки отрицательный: она выше жёлоба. */
#Progress::groove:horizontal {{ height: 4px; background: #4d4d4d; border: none; }}
#Progress::sub-page:horizontal {{ background: {ACCENT}; }}
#Progress::add-page:horizontal {{ background: #4d4d4d; }}
#Progress::handle:horizontal {{ background: {ACCENT}; width: 12px; margin: -4px 0; border-radius: 6px; }}
#Progress::sub-page:horizontal:disabled {{ background: #4d4d4d; }}
#Progress::handle:horizontal:disabled {{ background: transparent; }}

#Volume::groove:horizontal {{ height: 3px; background: #4d4d4d; border: none; }}
#Volume::sub-page:horizontal {{ background: {TEXT}; }}
#Volume::add-page:horizontal {{ background: #4d4d4d; }}
#Volume::handle:horizontal {{ background: {TEXT}; width: 11px; margin: -4px 0; border-radius: 5px; }}

/* --- Очередь справа ---------------------------------------------------- */
#QueuePanel {{ background: {BG}; border-left: 1px solid {SURFACE}; }}
#QueueTitle {{ font-size: 15px; font-weight: 600; }}
#QueuePanel QToolButton {{ color: {TEXT_2}; border: none; padding: 4px 8px; border-radius: 6px; }}
#QueuePanel QToolButton:hover {{ background: {HOVER}; color: {TEXT}; }}
/* Вкладки «Очередь / Текст»: как на сайте — белые с подчёркиванием, когда выбраны. */
#PanelTab {{
    background: transparent; color: {TEXT_2}; border: none; border-bottom: 2px solid transparent;
    padding: 6px 4px; margin-right: 14px; font-size: 14px; font-weight: 600;
}}
#PanelTab:hover {{ color: {TEXT}; }}
#PanelTab:checked {{ color: {TEXT}; border-bottom-color: {TEXT}; }}

#QueueSourceCaption {{ color: {TEXT_2}; font-size: 12px; }}
#QueueSource {{ color: {TEXT}; font-size: 14px; font-weight: 600; }}

/* --- Большой экран песни --------------------------------------------- */
#VideoSwitch {{ background: {SURFACE}; border-radius: 18px; }}
#VideoSwitch QToolButton {{ color: {TEXT_2}; border: none; border-radius: 15px; padding: 6px 16px; font-size: 13px; }}
#VideoSwitch QToolButton:hover {{ color: {TEXT}; }}
#VideoSwitch QToolButton:checked {{ background: #3d3d3d; color: {TEXT}; }}
#VideoSwitch QToolButton:disabled {{ color: #555555; }}
#NowPageStatus {{ color: {TEXT_2}; font-size: 13px; }}

/* --- Окно клипа -------------------------------------------------------- */
#VideoSurface {{ background: #000000; }}
#VideoMessage {{ background: #000000; color: {TEXT_2}; font-size: 15px; padding: 20px; }}
#VideoBar {{ background: {SURFACE}; }}
#VideoTitle {{ color: {TEXT}; font-weight: 600; }}
#PillButton::menu-indicator {{ image: none; width: 0; }}  /* «⋯» — без стрелки меню */
#PillButton:checked {{ background: {TEXT}; color: #000000; border-color: {TEXT}; }}
/* Сдвиг текста песни: кнопки под текстом */
#QueuePanel #ShiftButton {{ color: {TEXT_2}; border: 1px solid #3a3a3a; border-radius: 12px; padding: 3px 10px; }}
#QueuePanel #ShiftButton:hover {{ color: {TEXT}; background: {HOVER}; }}
#QueuePanel #ShiftLabel {{ color: {TEXT_3}; border: none; padding: 3px 6px; }}
#QueuePanel #ShiftLabel:hover {{ color: {TEXT}; }}

/* --- Подключения ------------------------------------------------------ */
#ConnectionCard {{ background: #151515; border: 1px solid #262626; border-radius: 12px; }}
#ConnectionTitle {{ font-size: 17px; font-weight: 600; }}
#ConnectionAbout {{ color: {TEXT_2}; }}
#ConnectionStatus {{ color: {TEXT_3}; }}
#ConnectionStatus[connected="true"] {{ color: #6fcf6f; }}
#ConnectionStatus[dead="true"] {{ color: {LIKE}; }}
#ErrorText {{ color: {LIKE}; }}
#ChoiceButton {{ background: transparent; border: 1px solid #4a4a4a; border-radius: 16px; padding: 7px 14px; }}
#ChoiceButton:hover {{ background: {HOVER}; }}
#ChoiceButton:checked {{ background: {TEXT}; color: #000000; border-color: {TEXT}; }}
#PhotoThumb {{ background: #151515; border: 1px solid #262626; border-radius: 8px; padding: 3px; }}
#PhotoThumb:hover {{ border-color: {LIKE}; }}
#SidebarGroup {{ color: {TEXT_3}; }}

/* --- Эквалайзер -------------------------------------------------------- */
#EqualizerDialog {{ background: {SURFACE}; }}
#EqValue {{ color: {TEXT}; font-size: 12px; min-width: 34px; }}
#EqBand {{ color: {TEXT_2}; font-size: 12px; }}
#EqHint {{ color: {TEXT_3}; font-size: 12px; }}
/* Вертикальный ползунок: снизу (add-page) — заполненная часть. */
#EqSlider::groove:vertical {{ width: 4px; background: #4d4d4d; border: none; }}
#EqSlider::add-page:vertical {{ background: {TEXT}; }}
#EqSlider::sub-page:vertical {{ background: #4d4d4d; }}
#EqSlider::handle:vertical {{ background: {TEXT}; height: 14px; margin: 0 -5px; border-radius: 7px; }}
QComboBox {{ background: #2a2a2a; border: 1px solid #3a3a3a; border-radius: 6px; padding: 5px 10px; min-width: 120px; }}
QComboBox QAbstractItemView {{ background: {SURFACE}; selection-background-color: #3a3a3a; border: 1px solid #3a3a3a; }}
#PlayerBar QToolButton:checked {{ background: #3a3a3a; }}

#LyricsView {{ background: transparent; border: none; outline: 0; }}
#LyricsView::item {{ padding: 7px 14px; border: none; }}
#LyricsView::item:hover {{ background: transparent; }}

/* --- Общие мелочи ------------------------------------------------------ */
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
QScrollBar::handle:vertical {{ background: #3d3d3d; min-height: 30px; border-radius: 5px; }}
QScrollBar::handle:vertical:hover {{ background: #5a5a5a; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: none; }}
QScrollBar:horizontal {{ height: 0; }}

QMenu {{ background: {SURFACE}; border: 1px solid #333333; padding: 6px 0; }}
QMenu::item {{ padding: 7px 28px 7px 20px; }}
QMenu::item:selected {{ background: #3a3a3a; }}
QMenu::item:disabled {{ color: #5a5a5a; }}
QMenu::separator {{ height: 1px; background: #333333; margin: 5px 0; }}

QSplitter::handle {{ background: {BG}; }}
QStatusBar {{ background: {SURFACE}; color: {TEXT_2}; }}
QStatusBar::item {{ border: none; }}
"""


def apply_dark_theme(app: QApplication) -> None:
    app.setStyle("Fusion")

    palette = QPalette()
    roles = {
        QPalette.ColorRole.Window: BG,
        QPalette.ColorRole.WindowText: TEXT,
        QPalette.ColorRole.Base: "#121212",        # фон полей ввода в диалогах
        QPalette.ColorRole.AlternateBase: "#0f0f0f",
        QPalette.ColorRole.Text: TEXT,
        QPalette.ColorRole.Button: SURFACE,
        QPalette.ColorRole.ButtonText: TEXT,
        QPalette.ColorRole.Highlight: "#3ea6ff",   # выделение текста в полях — синее, как на сайте
        QPalette.ColorRole.HighlightedText: "#000000",
        QPalette.ColorRole.ToolTipBase: SURFACE,
        QPalette.ColorRole.ToolTipText: TEXT,
        QPalette.ColorRole.PlaceholderText: TEXT_3,
        QPalette.ColorRole.Link: "#3ea6ff",
        QPalette.ColorRole.Mid: "#3a3a3a",
        QPalette.ColorRole.Dark: "#1a1a1a",
        QPalette.ColorRole.Light: "#4a4a4a",
    }
    for role, color in roles.items():
        palette.setColor(role, QColor(color))
    # Неактивные (disabled) элементы — приглушённым серым.
    for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor("#5a5a5a"))
    app.setPalette(palette)

    font = app.font()
    font.setFamilies(["Segoe UI", "Noto Sans", "Ubuntu", "DejaVu Sans"])   # первого нет в Linux
    font.setPointSize(10)
    app.setFont(font)
    app.setStyleSheet(QSS)

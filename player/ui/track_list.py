"""Список треков с обложками — общий виджет для поиска, лайков, плейлистов и очереди.

Наследуемся от QListWidget и добавляем то, что нужно всем четырём спискам:
хранить Track в строке, показывать обложку, отдавать выделенные треки.
Так логика не копируется в четыре места, а окно занимается только тем,
ЧТО делать с треками, а не тем, как их рисовать.

Как рисуется строка — решает делегат (TrackDelegate). Стандартная строка
QListWidget — это «иконка + одна строка текста». Чтобы было как в YouTube
Music (название белым, под ним исполнитель серым, длительность справа),
строку рисуем сами. Данные при этом остаются в элементе списка — делегат
только читает их.
"""
from __future__ import annotations

from collections import Counter
from typing import Callable

from PySide6.QtCore import QItemSelectionModel, QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QListView, QListWidget,
    QListWidgetItem,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
)

from ..sources import Track
from . import theme
from .icons import icon
from .images import ImageLoader, sized
from .smooth import SmoothScroll

LIST_ICON = 44   # размер обложки в списках, px
HINT_DELAY_MS = 350  # мышь на строке дольше — готовим ссылку на трек заранее
ROW_HEIGHT = 60

# У строки списка есть «слоты» для своих данных (roles).
TRACK_ROLE = Qt.ItemDataRole.UserRole       # сам Track
COVER_ROLE = Qt.ItemDataRole.UserRole + 1   # URL обложки: по нему находим строки, когда картинка докачалась
MARK_ROLE = Qt.ItemDataRole.UserRole + 2    # True — этот трек сейчас играет


def fmt(seconds: float) -> str:
    m, s = divmod(int(seconds), 60)
    if m >= 60:
        h, m = divmod(m, 60)
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def track_text(track: Track) -> str:
    """Текст строки одной строкой — для подсказок, поиска по списку и тестов."""
    text = track.title + (f" — {track.artist}" if track.artist else "")
    if track.kind == "video":
        text = "🎬 " + text  # видео: ремиксы, каверы, лайвы
    if track.duration:
        text += f"   [{fmt(track.duration)}]"
    return text


def subtitle(track: Track) -> str:
    """Вторая строка, как на сайте: «Видео • Исполнитель • Альбом»."""
    parts = ["Видео"] if track.kind == "video" else []
    parts += [p for p in (track.artist, track.album) if p]
    return " • ".join(parts)


def placeholder(px: int) -> QPixmap:
    """Тёмный квадрат, пока обложка грузится (или если её нет) — чтобы текст
    в списке не прыгал, когда появится картинка."""
    pm = QPixmap(px, px)
    pm.fill(QColor("#2a2a2a"))
    return pm


class TrackDelegate(QStyledItemDelegate):
    PAD = 8

    def __init__(self, parent) -> None:
        super().__init__(parent)
        self._offline_icon = icon("downloaded", 16, theme.TEXT_2)

    def sizeHint(self, option, index) -> QSize:
        return QSize(option.rect.width(), ROW_HEIGHT)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:
        track: Track | None = index.data(TRACK_ROLE)
        if track is None:
            return super().paint(painter, option, index)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        # Фон строки (наведение, выделение) рисует стиль — тогда работают
        # правила TrackList::item:hover / :selected из темы.
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        widget = option.widget
        style = widget.style() if widget else None
        if style:
            style.drawPrimitive(QStyle.PrimitiveElement.PE_PanelItemViewItem, opt, painter, widget)

        rect = option.rect
        cover = QRect(rect.left() + self.PAD, rect.top() + (rect.height() - LIST_ICON) // 2, LIST_ICON, LIST_ICON)
        clip = QPainterPath()
        clip.addRoundedRect(cover, 4, 4)
        painter.setClipPath(clip)
        icon: QIcon | None = index.data(Qt.ItemDataRole.DecorationRole)
        if icon is not None:
            icon.paint(painter, cover)
        playing = bool(index.data(MARK_ROLE))
        if playing:
            # Играющий трек: затемнить обложку и нарисовать поверх ▶.
            painter.fillRect(cover, QColor(0, 0, 0, 140))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.TEXT))
            cx, cy = cover.center().x(), cover.center().y()
            tri = QPainterPath()
            tri.moveTo(cx - 6, cy - 8)
            tri.lineTo(cx + 9, cy)
            tri.lineTo(cx - 6, cy + 8)
            tri.closeSubpath()
            painter.drawPath(tri)
        painter.setClipping(False)

        # Справа — длительность.
        font = QFont(option.font)
        painter.setFont(font)
        duration = fmt(track.duration) if track.duration else ""
        dur_rect, mark, left, width = self._layout(rect, track, font)
        painter.setPen(QColor(theme.TEXT_2))
        painter.drawText(dur_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, duration)
        # Скачан для офлайна — значок слева от длительности.
        if mark is not None:
            self._offline_icon.paint(painter, mark)

        # Посередине — две строки текста, обрезанные «…», если не влезают.
        half = rect.height() // 2
        title_font = QFont(font)
        title_font.setWeight(QFont.Weight.Bold if playing else QFont.Weight.DemiBold)
        painter.setFont(title_font)
        painter.setPen(QColor(theme.TEXT))
        title = painter.fontMetrics().elidedText(track.title, Qt.TextElideMode.ElideRight, width)
        second = subtitle(track)
        if not second:
            # Нет второй строки — название по центру строки, а не сверху.
            painter.drawText(QRect(left, rect.top(), width, rect.height()),
                             Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, title)
            painter.restore()
            return
        painter.drawText(QRect(left, rect.top(), width, half - 1),
                         Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignLeft, title)
        painter.setFont(font)
        painter.setPen(QColor(theme.TEXT_2))
        sub = painter.fontMetrics().elidedText(second, Qt.TextElideMode.ElideRight, width)
        painter.drawText(QRect(left, rect.top() + half + 1, width, half),
                         Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft, sub)
        # Имя исполнителя под мышью — белым и подчёркнутым, как ссылка.
        hover = getattr(self.parent(), "hover_link", None)
        if hover is not None and hover[0] == index.row():
            for box, name, _ in self.artist_spans(rect, track, font, self.parent().links_for(track)):
                if name == hover[1]:
                    painter.setPen(QColor(theme.TEXT))
                    link_font = QFont(font)
                    link_font.setUnderline(True)
                    painter.setFont(link_font)
                    text = painter.fontMetrics().elidedText(name, Qt.TextElideMode.ElideRight, box.width())
                    painter.drawText(box, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
        painter.restore()

    def _layout(self, rect: QRect, track: Track, font: QFont) -> tuple[QRect, QRect | None, int, int]:
        """Где что в строке: длительность, значок «скачано», начало и ширина текста."""
        fm = QFontMetrics(font)
        dur_w = fm.horizontalAdvance("00:00:00") if track.duration else 0
        dur_rect = QRect(rect.right() - self.PAD - dur_w, rect.top(), dur_w, rect.height())
        text_right, mark = dur_rect.left(), None
        if (track.source, track.id) in getattr(self.parent(), "offline_keys", ()):
            size = 16
            mark = QRect(dur_rect.left() - 10 - size, rect.top() + (rect.height() - size) // 2, size, size)
            text_right = mark.left()
        left = rect.left() + self.PAD + LIST_ICON - 1 + 12  # = cover.right() + 12
        return dur_rect, mark, left, max(text_right - 12 - left, 10)

    def artist_spans(self, rect: QRect, track: Track, font: QFont,
                     links: list[tuple[str, str]]) -> list[tuple[QRect, str, str]]:
        """Прямоугольники имён исполнителей во второй строке: [(где, имя, id)].
        Имя, которого нет в подписи (в SoundCloud подпись — исполнитель из
        метаданных, а ссылка — на загрузившего), — вся подпись ведёт к первому."""
        if not links or not track.artist:
            return []
        fm = QFontMetrics(font)
        _, _, left, width = self._layout(rect, track, font)
        half = rect.height() // 2
        prefix = "Видео • " if track.kind == "video" else ""
        x0 = left + fm.horizontalAdvance(prefix)
        right = left + width
        spans, start = [], 0
        for name, aid in links:
            pos = track.artist.find(name, start)
            if pos < 0:
                continue
            start = pos + len(name)
            x = x0 + fm.horizontalAdvance(track.artist[:pos])
            w = min(fm.horizontalAdvance(name), right - x)
            if w > 4:
                spans.append((QRect(x, rect.top() + half + 1, w, fm.height()), name, aid))
        if not spans:
            name, aid = links[0]
            w = min(fm.horizontalAdvance(track.artist), right - x0)
            if w > 4:
                spans.append((QRect(x0, rect.top() + half + 1, w, fm.height()), name, aid))
        return spans


class TrackList(QListWidget):
    # Пользователь перетащил строки rows так, что они встают перед строкой
    # to_row (номер до переноса; count() — в конец). Сами строки список НЕ
    # двигает: переставляет владелец данных (очередь) и перерисовывает список.
    rows_moved = Signal(list, int)
    # Клик по имени исполнителя во второй строке: (трек, имя, id исполнителя или "").
    artist_clicked = Signal(object, str, str)
    # Мышь задержалась на строке (или строку выделили) — трек, скорее всего,
    # сейчас включат. Окно заранее готовит ссылку на звук: клик сыграет сразу.
    track_hinted = Signal(object)

    def __init__(self, images: ImageLoader) -> None:
        super().__init__()
        self._images = images
        self._placeholder = QIcon(placeholder(LIST_ICON))
        # (source, id) скачанных треков — общий набор окна; по нему делегат
        # рисует значок. Окно меняет набор и просит списки перерисоваться.
        self.offline_keys: set[tuple[str, str]] = set()
        self._rows_by_url: dict[str, list[int]] = {}  # URL ещё не загруженной обложки -> строки
        self._asked: set[str] = set()                 # уже запрошенные (одна обложка альбома — на много строк)
        self._covers_pending = False
        # Какие треки умеют вести к исполнителю (решает окно: локальные файлы — нет)
        # и куда ведут имена. Под мышью — (строка, имя) или None.
        self.link_filter: Callable[[Track], bool] = lambda track: False
        self.links_source: Callable[[Track], list[tuple[str, str]]] = lambda track: []
        self.hover_link: tuple[int, str] | None = None
        self._hint_row = -1
        self._hint_timer = QTimer(self, singleShot=True, interval=HINT_DELAY_MS)
        self._hint_timer.timeout.connect(self._emit_hint)
        self.currentRowChanged.connect(lambda row: self._hint(row, now=True))
        self._delegate = TrackDelegate(self)  # держим ссылку: setItemDelegate не владеет им
        self.setItemDelegate(self._delegate)
        self.setResizeMode(QListView.ResizeMode.Adjust)   # иначе длительность уходит под полосу прокрутки
        self.setUniformItemSizes(True)        # все строки одной высоты — Qt не меряет каждую
        self.setMouseTracking(True)           # чтобы подсветка под мышью работала
        # Выделение нескольких строк через Ctrl/Shift — чтобы действовать пачкой.
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        SmoothScroll(self)
        self.setIconSize(QSize(LIST_ICON, LIST_ICON))
        # Меню по правому клику строит окно (оно знает про плейлисты и лайки).
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)

    def set_tracks(self, tracks: list[Track], marked_row: int | None = None, markers: bool = False,
                   keep_selection: bool = False) -> bool:
        """Заполнить список; False — песни те же, и сменилась только метка: строки,
        выделение и прокрутка остались на месте. marked_row — строка играющего трека (▶ на обложке).
        keep_selection — это тот же список, только дополненный: выделенное снова выделить.
        markers оставлен для совместимости: метка теперь рисуется на обложке."""
        shown = [self.item(row).data(TRACK_ROLE) for row in range(self.count())]
        if shown and shown == tracks:
            for row in range(self.count()):
                item = self.item(row)
                if item.data(MARK_ROLE) != (row == marked_row):
                    item.setData(MARK_ROLE, row == marked_row)
            self._asked.clear()   # не загрузилась обложка (не было сети) — спросим снова
            self._schedule_covers()
            return False
        # В «Скачанном» песни приходят по одной, и выделение не должно пропадать. Песню, которая
        # в списке дважды, не выделяем: неясно, какую из них выбрали.
        times = Counter((t.source, t.id) for t in tracks) if keep_selection else {}
        keys = {k for k in ((shown[i.row()].source, shown[i.row()].id) for i in self.selectedIndexes()) if times.get(k) == 1}
        current = shown[self.currentRow()] if 0 <= self.currentRow() < len(shown) else None
        scroll = self.verticalScrollBar().value()
        self.setUpdatesEnabled(False)  # не перерисовывать после каждой из тысяч строк
        self.clear()
        self._rows_by_url = {}
        self._asked = set()
        for row, track in enumerate(tracks):
            item = QListWidgetItem(track_text(track))
            item.setData(TRACK_ROLE, track)
            item.setData(MARK_ROLE, row == marked_row)
            if track.album:
                item.setToolTip(f"Альбом: {track.album}")
            self.addItem(item)
            self._set_cover(item, row, track)
        if keys:
            flags = QItemSelectionModel.SelectionFlag
            blocked = self.blockSignals(True)
            for row, track in enumerate(tracks):
                if (track.source, track.id) in keys:
                    self.item(row).setSelected(True)
            if current in tracks:
                self.selectionModel().setCurrentIndex(self.model().index(tracks.index(current), 0), flags.NoUpdate)
            self.blockSignals(blocked)
        self.setUpdatesEnabled(True)
        self.verticalScrollBar().setValue(scroll)  # чтобы список не прыгал наверх
        self._schedule_covers()
        return True

    # --- Ссылки на исполнителей ------------------------------------------------

    def links_for(self, track: Track) -> list[tuple[str, str]]:
        return self.links_source(track) if self.link_filter(track) else []

    def _link_at(self, pos: QPoint) -> tuple[int, Track, str, str] | None:
        index = self.indexAt(pos)
        track = index.data(TRACK_ROLE) if index.isValid() else None
        if track is None:
            return None
        for box, name, aid in self._delegate.artist_spans(self.visualRect(index), track, self.font(),
                                                          self.links_for(track)):
            if box.contains(pos):
                return index.row(), track, name, aid
        return None

    def _set_hover(self, hover: tuple[int, str] | None) -> None:
        if hover != self.hover_link:
            self.hover_link = hover
            self.viewport().setCursor(Qt.CursorShape.PointingHandCursor if hover else Qt.CursorShape.ArrowCursor)
            self.viewport().update()

    def mouseMoveEvent(self, event) -> None:
        if not event.buttons():  # во время перетаскивания ссылки не подсвечиваем
            link = self._link_at(event.position().toPoint())
            self._set_hover((link[0], link[2]) if link else None)
            self._hint(self.indexAt(event.position().toPoint()).row())
        super().mouseMoveEvent(event)

    def _hint(self, row: int, now: bool = False) -> None:
        """Строка row «на прицеле»: подождать, не уйдёт ли мышь дальше (при
        пролистывании мимо строк ничего не готовим), и сообщить окну."""
        if row == self._hint_row and not now:
            return
        self._hint_row = row
        self._hint_timer.stop()
        if row < 0:
            return
        if now:
            self._emit_hint()
        else:
            self._hint_timer.start()

    def _emit_hint(self) -> None:
        item = self.item(self._hint_row) if self._hint_row >= 0 else None
        track = item.data(TRACK_ROLE) if item is not None else None
        if track is not None:
            self.track_hinted.emit(track)

    def leaveEvent(self, event) -> None:
        self._set_hover(None)
        self._hint(-1)
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            link = self._link_at(event.position().toPoint())
            if link:
                event.accept()
                self._set_hover(None)
                self.artist_clicked.emit(link[1], link[2], link[3])
                return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if self._link_at(event.position().toPoint()):
            event.accept()  # двойной клик по имени — не «играть трек»
            return
        super().mouseDoubleClickEvent(event)

    # --- Перетаскивание строк ---------------------------------------------------

    def enable_reorder(self) -> None:
        """Разрешить перетаскивать строки мышкой (только внутри этого списка).

        Перетаскивание объявлено как «копирование», а не «перемещение»: при
        перемещении Qt после броска сам удаляет исходные строки — а мы к тому
        моменту уже перерисовали список из очереди, и он удалил бы не те.
        Строки переставляет очередь (rows_moved), списку остаётся показать.
        """
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.setDefaultDropAction(Qt.DropAction.CopyAction)
        self.setDropIndicatorShown(True)  # линия, куда встанет трек

    def startDrag(self, supported_actions) -> None:
        super().startDrag(Qt.DropAction.CopyAction)

    def dragEnterEvent(self, event) -> None:
        if event.source() is not self:
            event.ignore()  # чужое (файлы из проводника и т.п.) не принимаем
            return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event) -> None:
        if event.source() is not self:
            event.ignore()
            return
        super().dragMoveEvent(event)

    def dropEvent(self, event) -> None:
        if event.source() is not self:
            event.ignore()
            return
        pos = event.position().toPoint()
        item = self.itemAt(pos)
        if item is None:
            to_row = self.count()  # ниже последней строки — в конец
        else:
            row = self.row(item)
            # Над серединой строки — встаём перед ней, под серединой — после.
            to_row = row if pos.y() < self.visualItemRect(item).center().y() else row + 1
        rows = self.selected_rows()
        event.setDropAction(Qt.DropAction.CopyAction)  # см. enable_reorder
        event.accept()
        if rows and not (len(rows) == 1 and to_row in (rows[0], rows[0] + 1)):  # бросили на место
            self.rows_moved.emit(rows, to_row)

    def select_rows(self, rows: list[int]) -> None:
        self.clearSelection()
        for row in rows:
            self.item(row).setSelected(True)
        if rows:
            self.setCurrentRow(rows[0], self.selectionModel().SelectionFlag.NoUpdate)
            self.scrollToItem(self.item(rows[0]))

    def tracks(self) -> list[Track]:
        return [self.item(row).data(TRACK_ROLE) for row in range(self.count())]

    def selected_rows(self) -> list[int]:
        # selectedItems() отдаёт в порядке клика — сортируем по строкам.
        return sorted(self.row(item) for item in self.selectedItems())

    def selected_tracks(self) -> list[Track]:
        return [self.item(row).data(TRACK_ROLE) for row in self.selected_rows()]

    # --- Обложки ---------------------------------------------------------------

    # Обложки грузятся только для строк, которые видно (плюс запас), — а не для
    # всех сразу: в плейлисте на 1000+ треков запрос каждой картинки при
    # открытии занимал секунды и подвешивал окно. Прокрутил — догрузились.

    COVER_MARGIN = 15  # сколько строк выше и ниже видимых грузить заранее

    def _set_cover(self, item: QListWidgetItem, row: int, track: Track) -> None:
        """Обложка строки: из кэша сразу, иначе заглушка до прокрутки к строке."""
        url = sized(track.thumbnail, 120)  # 120px хватает для 44px, в т.ч. на HiDPI
        item.setData(COVER_ROLE, url)
        cached = self._images.cached(url)
        item.setIcon(QIcon(cached) if cached else self._placeholder)
        if url and not cached:
            self._rows_by_url.setdefault(url, []).append(row)

    def _schedule_covers(self) -> None:
        # Одна загрузка на «пачку» событий: прокрутка шлёт их десятками.
        if not self._covers_pending:
            self._covers_pending = True
            QTimer.singleShot(0, self._load_visible_covers)

    def _load_visible_covers(self) -> None:
        self._covers_pending = False
        if not self._rows_by_url or not self.isVisible():
            return
        viewport = self.viewport().rect()
        first = self.indexAt(viewport.topLeft()).row()
        last = self.indexAt(viewport.bottomLeft()).row()
        if first < 0:
            first = 0
        if last < 0:
            last = self.count() - 1
        for row in range(max(0, first - self.COVER_MARGIN), min(self.count(), last + self.COVER_MARGIN + 1)):
            url = self.item(row).data(COVER_ROLE)
            if url in self._rows_by_url and url not in self._asked:
                self._asked.add(url)
                self._images.load(url, lambda pm, url=url: self._on_cover_loaded(url, pm))

    def scrollContentsBy(self, dx: int, dy: int) -> None:
        super().scrollContentsBy(dx, dy)
        self._schedule_covers()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self.scheduleDelayedItemsLayout()   # сам Qt раскладывает строки заново, только если сменилась высота
        self._schedule_covers()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._schedule_covers()

    def _on_cover_loaded(self, url: str, pixmap: QPixmap) -> None:
        # Сам элемент в callback не держим: к моменту ответа список могли
        # заполнить заново (новый поиск). Номера строк берём из СВЕЖЕГО
        # словаря и сверяем URL — без перебора всех строк на каждую картинку.
        icon = QIcon(pixmap)
        for row in self._rows_by_url.pop(url, []):
            item = self.item(row)
            if item is not None and item.data(COVER_ROLE) == url:
                item.setIcon(icon)

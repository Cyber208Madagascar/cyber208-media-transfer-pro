"""Composants réutilisables."""
import os

from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QFrame, QHBoxLayout, QHeaderView, QLabel,
                               QProgressBar, QPushButton, QSizePolicy, QTableWidget, QTableWidgetItem,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from ..core.library import Library
from . import theme


def human(n) -> str:
    n = float(n)
    for unit in ("o", "Ko", "Mo", "Go", "To"):
        if n < 1024 or unit == "To":
            return f"{n:.0f} {unit}" if unit in ("o", "Ko") else f"{n:.1f} {unit}".replace(".", ",")
        n /= 1024


def duration(seconds) -> str:
    if seconds is None:
        return "—"
    s = int(seconds)
    return f"{s // 3600} h {s % 3600 // 60:02d}" if s >= 3600 else f"{s // 60} min {s % 60:02d} s"


def label(text="", name=None, wrap=False) -> QLabel:
    w = QLabel(text)
    w.setTextFormat(Qt.PlainText)
    w.setWordWrap(wrap)
    if name:
        w.setObjectName(name)
    return w


def button(text, slot=None, name=None, icon=None) -> QPushButton:
    b = QPushButton(text)
    b.setCursor(Qt.PointingHandCursor)
    if name:
        b.setObjectName(name)
    if icon:
        b.setIcon(theme.icon(icon))
    if slot:
        b.clicked.connect(lambda *_: slot())
    return b


def row(*widgets, spacing=10) -> QHBoxLayout:
    h = QHBoxLayout()
    h.setSpacing(spacing)
    for w in widgets:
        if w is None:
            h.addStretch()
        else:
            h.addWidget(w)
    return h


class Card(QFrame):
    def __init__(self, title=None):
        super().__init__()
        self.setObjectName("card")
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(16, 14, 16, 16)
        self.box.setSpacing(10)
        if title:
            self.box.addWidget(label(title, "h2"))


class Stat(Card):
    def __init__(self, caption, icon, color):
        super().__init__()
        chip = QLabel()
        chip.setPixmap(theme.pixmap(icon, color))
        chip.setFixedSize(40, 40)
        chip.setAlignment(Qt.AlignCenter)
        chip.setStyleSheet(f"background: #22{color[1:]}; border-radius: 11px;")
        self.value = label("0", "value")
        text = QVBoxLayout()
        text.setSpacing(0)
        text.addWidget(self.value)
        text.addWidget(label(caption, "muted"))
        line = row(chip, spacing=12)
        line.addLayout(text)
        line.addStretch()
        self.box.addLayout(line)


class DriveCard(Card):
    def __init__(self, volume, slot=None):
        super().__init__()
        self.volume = volume
        color = theme.BLUE if volume["removable"] else theme.VIOLET
        ic = QLabel()
        ic.setPixmap(theme.pixmap("usb" if volume["removable"] else "disk", color))
        name = label(f"{volume['name']}  ·  {volume['mount']}", "h2")
        name.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        name.setToolTip(volume["mount"])
        head = row(ic)
        head.addWidget(name, 1)
        dot = label("●  Connecté")
        dot.setStyleSheet(f"color: {theme.GREEN}; font-size: 11px;")
        head.addWidget(dot)
        self.box.addLayout(head)
        bar = QProgressBar()
        bar.setTextVisible(False)
        bar.setRange(0, 1000)
        bar.setValue(int(1000 * volume["used"] / volume["total"]) if volume["total"] else 0)
        self.box.addWidget(bar)
        info = label(f"{human(volume['free'])} libres · {human(volume['used'])} utilisés · "
                     f"{human(volume['total'])} au total · {volume['fstype']}", "muted", True)
        self.box.addWidget(info)
        if slot:
            self.box.addWidget(button("Choisir comme destination", lambda: slot(volume)))


def table(headers, stretch=0) -> QTableWidget:
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.verticalHeader().hide()
    t.verticalHeader().setDefaultSectionSize(36)
    t.setEditTriggers(QAbstractItemView.NoEditTriggers)
    t.setSelectionBehavior(QAbstractItemView.SelectRows)
    t.setShowGrid(False)
    t.setAlternatingRowColors(True)
    h = t.horizontalHeader()
    h.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
    h.setSectionResizeMode(QHeaderView.ResizeToContents)
    h.setSectionResizeMode(stretch, QHeaderView.Stretch)
    return t


def fill(t, rows, colors=None):
    """rows : liste de listes ; colors : {colonne: {texte: couleur}}."""
    t.setRowCount(len(rows))
    for i, values in enumerate(rows):
        for j, value in enumerate(values):
            item = QTableWidgetItem(str(value))
            item.setToolTip(str(value))
            color = (colors or {}).get(j, {}).get(str(value))
            if color:
                pill = QLabel(f"●  {value}")
                pill.setStyleSheet(f"color: {color}; font-weight: 700; padding-left: 8px;")
                item.setText("")
                item.setData(Qt.UserRole, str(value))
                t.setItem(i, j, item)
                t.setCellWidget(i, j, pill)
                t.horizontalHeader().setSectionResizeMode(j, QHeaderView.Fixed)
                t.setColumnWidth(j, 160)
            else:
                t.removeCellWidget(i, j)
                t.setItem(i, j, item)


class MediaTree(QTreeWidget):
    """Arbre à cases à cocher : films, puis série > saison > épisodes."""
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.setHeaderLabels(["Titre", "Taille", "Ajouté le", "Emplacement"])
        self.setAlternatingRowColors(True)
        h = self.header()
        h.setSectionResizeMode(0, QHeaderView.Interactive)
        h.resizeSection(0, 310)
        h.resizeSection(1, 90)
        h.resizeSection(2, 100)
        self.itemChanged.connect(lambda *_: self.changed.emit())

    def _node(self, parent, text, size=None, added="", where="", file=None):
        node = QTreeWidgetItem(parent, [text, human(size) if size is not None else "", added, where])
        node.setFlags(node.flags() | Qt.ItemIsUserCheckable | Qt.ItemIsAutoTristate)
        node.setCheckState(0, Qt.Unchecked)
        node.setToolTip(0, text)
        node.setToolTip(3, where)
        if file:
            node.setData(0, Qt.UserRole, file)
        return node

    def load(self, files, sort="alpha"):
        self.blockSignals(True)
        self.clear()
        films = [f for f in files if f["kind"] == "film"]
        keys = {"alpha": lambda f: f["key"], "taille": lambda f: -f["size"],
                "date": lambda f: f["added"]}
        films.sort(key=keys[sort], reverse=sort == "date")
        if films:
            top = self._node(self, f"Films ({len(films)})", sum(f["size"] for f in films))
            top.setIcon(0, theme.icon("film", theme.BLUE))
            for f in films:
                year = f" ({f['year']})" if f["year"] else ""
                self._node(top, f["title"] + year, f["size"], f["added"][:10],
                           os.path.dirname(f["path"]), f)
            top.setExpanded(True)
        tree = Library.series_tree(files)

        def all_eps(name):
            return [e for s in tree[name].values() for e in s["episodes"]]
        names = sorted(tree, key=str.lower)
        if sort == "taille":
            names.sort(key=lambda n: -sum(e["size"] for e in all_eps(n)))
        elif sort == "date":
            names.sort(key=lambda n: max(e["added"] for e in all_eps(n)), reverse=True)
        for name in names:
            serie = self._node(self, name, sum(e["size"] for e in all_eps(name)))
            serie.setIcon(0, theme.icon("tv", theme.VIOLET))
            serie.setData(0, Qt.UserRole + 1, all_eps(name))
            for number, season in tree[name].items():
                missing = season["missing"]
                note = (" · manquants : " + ", ".join(f"E{n:02d}" for n in missing)) if missing else ""
                node = self._node(serie, f"Saison {number:02d} — {len(season['episodes'])} fichier(s)",
                                  sum(e["size"] for e in season["episodes"]), where=note.strip(" ·"))
                node.setData(0, Qt.UserRole + 1, season["episodes"])
                if missing:
                    node.setForeground(3, QColor(theme.ORANGE))
                for e in season["episodes"]:
                    self._node(node, f"S{number:02d}E{e['episode']:02d}", e["size"], e["added"][:10],
                               os.path.dirname(e["path"]), e)
            serie.setExpanded(True)
        self.blockSignals(False)
        self.changed.emit()

    def current_group(self) -> list:
        """Épisodes de la saison ou de la série en surbrillance."""
        node = self.currentItem()
        if node and node.data(0, Qt.UserRole) and node.parent():
            node = node.parent()
        return (node.data(0, Qt.UserRole + 1) or []) if node else []

    def selected(self) -> list:
        out = []

        def walk(node):
            data = node.data(0, Qt.UserRole)
            if data and node.checkState(0) == Qt.Checked:
                out.append(data)
            for i in range(node.childCount()):
                walk(node.child(i))
        walk(self.invisibleRootItem())
        return out


class Task(QThread):
    """Exécute fn(progress) hors du fil d'interface."""
    progress = Signal(object)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self.fn = fn

    def run(self):
        try:
            self.done.emit(self.fn(self.progress.emit))
        except Exception as exc:  # affiché à l'opérateur et journalisé
            self.failed.emit(f"{type(exc).__name__} : {exc}")


def page(title, subtitle):
    w = QWidget()
    w.setObjectName("page")
    box = QVBoxLayout(w)
    box.setContentsMargins(26, 20, 26, 22)
    box.setSpacing(14)
    head = QVBoxLayout()
    head.setSpacing(2)
    head.addWidget(label(title, "h1"))
    head.addWidget(label(subtitle, "muted"))
    box.addLayout(head)
    return w, box

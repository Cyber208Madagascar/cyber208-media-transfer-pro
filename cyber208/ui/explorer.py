"""Écran « Recherche instantanée » : résultats pendant la frappe."""
import os
from datetime import datetime

from PySide6.QtCore import QAbstractTableModel, QTimer, QUrl, Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QHeaderView,
                               QLineEdit, QMenu, QTableView)

from ..core import instant
from . import theme
from .widgets import button, human, label, page, row


class ResultModel(QAbstractTableModel):
    """Modèle virtuel : seules les lignes visibles sont dessinées."""
    HEADERS = ["Nom", "Emplacement", "Taille", "Modifié le"]
    KEYS = [lambda e: e.low_name, lambda e: e.low_path, lambda e: e.size, lambda e: e.mtime]

    def __init__(self):
        super().__init__()
        self.rows = []
        self.order = (0, Qt.AscendingOrder)
        self.icons = {True: theme.icon("folder", theme.ORANGE), False: theme.icon("film", theme.BLUE)}

    def rowCount(self, parent=None):
        return 0 if parent is not None and parent.isValid() else len(self.rows)

    def columnCount(self, parent=None):
        return 0 if parent is not None and parent.isValid() else len(self.HEADERS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return self.HEADERS[section]

    def data(self, index, role=Qt.DisplayRole):
        e, col = self.rows[index.row()], index.column()
        if role == Qt.DisplayRole:
            if col == 0:
                return e.name
            if col == 1:
                return os.path.dirname(e.path)
            if col == 2:
                return f"{human(e.size)}  ({e.count})" if e.is_dir else human(e.size)
            return datetime.fromtimestamp(e.mtime).strftime("%d/%m/%Y %H:%M")
        if role == Qt.DecorationRole and col == 0:
            return self.icons[e.is_dir]
        if role == Qt.ToolTipRole:
            return e.path

    def _sorted(self, rows):
        column, order = self.order
        rows = sorted(rows, key=self.KEYS[column], reverse=order == Qt.DescendingOrder)
        rows.sort(key=lambda e: not e.is_dir)  # dossiers toujours en tête
        return rows

    def set_rows(self, rows):
        self.beginResetModel()
        self.rows = self._sorted(rows)
        self.endResetModel()

    def sort(self, column, order=Qt.AscendingOrder):
        self.order = (column, order)
        self.set_rows(self.rows)


class Explorer:
    """Construit la page et délègue les copies à la fenêtre principale."""

    def __init__(self, window):
        self.window = window
        self.entries = []
        self.stale = True
        self.loading = False
        self.widget, box = page("Recherche instantanée",
                                "Tapez : les fichiers et dossiers vidéo s'affichent aussitôt")
        self.input = QLineEdit()
        self.input.setPlaceholderText('Exemple : prison saison 1    ·    avatar ext:mkv    ·    dossier: lupin')
        self.input.setClearButtonEnabled(True)
        self.input.setMinimumHeight(42)
        self.input.setToolTip("espace = ET · a|b = OU · !mot = SAUF · \"deux mots\" · * ? jokers\n"
                              "ext:mkv;mp4 · size:>1gb · size:<700mb · dossier: · fichier:")
        self.kind = QComboBox()
        self.kind.addItem("Tout", "tout")
        self.kind.addItem("Dossiers", "dossiers")
        self.kind.addItem("Fichiers", "fichiers")
        self.match_path = QCheckBox("Chercher aussi dans le chemin")
        self.match_path.setChecked(True)
        line = row(self.input, self.kind, self.match_path)
        line.setStretch(0, 1)
        box.addLayout(line)

        self.model = ResultModel()
        self.view = QTableView()
        self.view.setModel(self.model)
        self.view.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.view.setShowGrid(False)
        self.view.setAlternatingRowColors(True)
        self.view.verticalHeader().hide()
        self.view.verticalHeader().setDefaultSectionSize(34)
        header = self.view.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        header.resizeSection(0, 330)
        header.resizeSection(2, 130)
        header.resizeSection(3, 140)
        header.setSortIndicator(0, Qt.AscendingOrder)
        self.view.setSortingEnabled(True)
        self.view.setContextMenuPolicy(Qt.CustomContextMenu)
        self.view.customContextMenuRequested.connect(self.menu)
        self.view.doubleClicked.connect(lambda index: self.open(self.model.rows[index.row()].path))
        box.addWidget(self.view, 1)

        self.count = label("", "muted")
        self.central = button("Copier vers la bibliothèque centrale", self.to_central)
        self.send = button("TRANSFÉRER LA SÉLECTION", self.to_basket, "primary", "usb")
        box.addLayout(row(self.count, None, self.central, self.send))

        self.timer = QTimer(self.widget)
        self.timer.setSingleShot(True)
        self.timer.setInterval(120)
        self.timer.timeout.connect(self.apply)
        self.input.textChanged.connect(lambda *_: self.timer.start())
        self.kind.currentIndexChanged.connect(lambda *_: self.apply())
        self.match_path.toggled.connect(lambda *_: self.apply())
        self.view.selectionModel().selectionChanged.connect(lambda *_: self.update_count())
        self.update_count()

    # --- données ---
    def reload(self):
        """Recharge l'index en mémoire, hors du fil d'interface."""
        if self.loading:
            return
        self.loading, self.stale = True, False
        library = self.window.library

        def done(entries):
            self.loading = False
            self.entries = entries
            self.apply()
            if self.stale:
                self.reload()
        task = self.window.run_task(
            lambda progress: instant.build_index(library.files(), library.roots()), done)
        task.failed.connect(lambda *_: setattr(self, "loading", False))

    def invalidate(self, visible):
        self.stale = True
        if visible:
            self.reload()

    def apply(self):
        keep = {e.path for e in self.selected()}
        self.model.set_rows(instant.search(self.entries, self.input.text(),
                                           self.match_path.isChecked(), self.kind.currentData()))
        if keep:  # la sélection survit à l'actualisation de l'index
            selection = self.view.selectionModel()
            for i, e in enumerate(self.model.rows):
                if e.path in keep:
                    selection.select(self.model.index(i, 0), selection.SelectionFlag.Select
                                     | selection.SelectionFlag.Rows)
        self.update_count()

    def selected(self):
        model = self.view.selectionModel()
        return [self.model.rows[i.row()] for i in model.selectedRows()] if model else []

    def update_count(self):
        chosen = self.selected()
        text = f"{len(self.model.rows):,}".replace(",", " ") + " résultat(s)"
        if chosen:
            text += f"   ·   {len(chosen)} sélectionné(s)"
        self.count.setText(text)
        self.send.setEnabled(bool(chosen))
        self.central.setEnabled(bool(chosen))

    # --- actions ---
    def to_basket(self):
        chosen = self.selected()
        self.window.add_to_basket([e.path for e in chosen if e.is_dir],
                                  [e.media for e in chosen if not e.is_dir])

    def to_central(self):
        chosen = self.selected()
        self.window.copy_folders_to_central([e.path for e in chosen if e.is_dir],
                                            [e.media for e in chosen if not e.is_dir])

    def open(self, path):
        if not os.path.exists(path) or not QDesktopServices.openUrl(QUrl.fromLocalFile(path)):
            self.window.side_status.setText("Ouverture impossible")

    def menu(self, pos):
        index = self.view.indexAt(pos)
        if not index.isValid():
            return
        if not self.view.selectionModel().isRowSelected(index.row()):
            self.view.selectRow(index.row())
        e = self.model.rows[index.row()]
        menu = QMenu(self.view)
        menu.addAction("Transférer vers un support", self.to_basket)
        menu.addAction("Copier vers la bibliothèque centrale", self.to_central)
        menu.addSeparator()
        menu.addAction("Ouvrir", lambda: self.open(e.path))
        menu.addAction("Ouvrir le dossier contenant", lambda: self.open(os.path.dirname(e.path)))
        menu.addAction("Copier le chemin", lambda: QApplication.clipboard().setText(e.path))
        menu.exec(self.view.viewport().mapToGlobal(pos))

"""Fenêtre principale et les six écrans."""
import csv
import logging
import os

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QFileDialog, QFrame, QGridLayout,
                               QHBoxLayout, QInputDialog, QLineEdit, QListWidget, QListWidgetItem,
                               QMainWindow, QMessageBox, QPlainTextEdit, QProgressBar, QScrollArea,
                               QSplitter, QStackedWidget, QSystemTrayIcon, QVBoxLayout,
                               QWidget)

from ..core import devices
from ..core.folders import folder_payload, season_folder
from ..core.copier import Item, TransferJob, library_rel, preflight, retry_items, with_subtitles
from ..core.library import CHECK, FOUND, MISSING, MULTIPLE, inside
from . import theme
from .explorer import Explorer
from .widgets import (Card, DriveCard, MediaTree, Stat, Task, button, duration, fill, human, label,
                      page, row, table)

STATUS_COLORS = {FOUND: theme.GREEN, MISSING: theme.RED, MULTIPLE: theme.ORANGE,
                 CHECK: theme.ORANGE, "EN COURS": theme.BLUE, "RECHERCHE…": theme.BLUE,
                 "RÉUSSI": theme.GREEN, "PARTIEL": theme.ORANGE, "INTERROMPU": theme.ORANGE,
                 "ANNULÉ": theme.MUTED, "ÉCHEC": theme.RED}


def csv_safe(value):
    text = str(value if value is not None else "")
    return "'" + text if text[:1] in ("=", "+", "-", "@") else text


class MainWindow(QMainWindow):
    def __init__(self, db, config, library):
        super().__init__()
        self.db, self.config, self.library = db, config, library
        self.job = None
        self.job_task = None
        self.tasks = set()
        self.volumes = []
        self.basket = []            # fichiers préparés pour un support
        self.destination = None     # (chemin, type de système de fichiers)
        self.setWindowTitle("CYBER 208 – Media Transfer Pro")
        self.setWindowIcon(theme.icon("transfer", theme.BLUE))
        self.resize(1320, 820)
        self.setMinimumSize(1060, 700)
        self.tray = QSystemTrayIcon(self.windowIcon(), self)
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray.show()

        root = QWidget()
        layout = QHBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        side = QFrame()
        side.setObjectName("sidebar")
        side.setFixedWidth(228)
        nav = QVBoxLayout(side)
        nav.setContentsMargins(16, 22, 16, 16)
        nav.setSpacing(6)
        nav.addWidget(label("CYBER 208", "brand"))
        nav.addWidget(label("MEDIA TRANSFER PRO", "tagline"))
        nav.addSpacing(24)
        self.stack = QStackedWidget()
        self.group = QButtonGroup(self)
        entries = [("Tableau de bord", "dashboard", self._dashboard),
                   ("Recherche rapide", "search", self._explorer),
                   ("Recherche par liste", "file", self._search),
                   ("Bibliothèque", "library", self._library),
                   ("Transferts", "transfer", self._transfers),
                   ("Historique", "history", self._history),
                   ("Paramètres", "settings", self._settings)]
        for i, (text, ic, build) in enumerate(entries):
            b = button("  " + text, name="nav", icon=ic)
            b.setCheckable(True)
            b.clicked.connect(lambda _=False, i=i: self.show_page(i))
            self.group.addButton(b, i)
            nav.addWidget(b)
            self.stack.addWidget(build())
        nav.addStretch()
        self.side_status = label("Prêt", "muted", True)
        nav.addWidget(self.side_status)
        layout.addWidget(side)
        layout.addWidget(self.stack, 1)
        self.setCentralWidget(root)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh_volumes)
        self.timer.start(3000)
        self.refresh_volumes()
        self.show_page(0)

        QShortcut(QKeySequence("Ctrl+F"), self, activated=lambda: self.show_page(1))
        # index tenu à jour en arrière-plan : au démarrage puis toutes les 5 minutes
        self.scanning = False
        self.index_timer = QTimer(self)
        self.index_timer.timeout.connect(self.background_scan)
        self.index_timer.start(5 * 60 * 1000)
        QTimer.singleShot(800, self.background_scan)

    # ------------------------------------------------------------ utilitaires
    def run_task(self, fn, done, progress=None):
        task = Task(fn, self)
        if progress:
            task.progress.connect(progress)
        task.done.connect(done)
        task.failed.connect(self.error)
        task.finished.connect(lambda: self.tasks.discard(task))
        self.tasks.add(task)
        task.start()
        return task

    def error(self, message):
        logging.error(message)
        self.db.log(message, "ERREUR")
        self.side_status.setText("Une erreur est survenue")
        self.search_button.setEnabled(True)
        self.refresh_button.setEnabled(True)
        QMessageBox.warning(self, "Erreur", message)

    def confirm(self, title, text) -> bool:
        box = QMessageBox(QMessageBox.Question, title, text, parent=self)
        yes = box.addButton("Confirmer", QMessageBox.AcceptRole)
        box.addButton("Annuler", QMessageBox.RejectRole)
        box.exec()
        return box.clickedButton() is yes

    def show_page(self, index):
        if index == 6 and self.config["admin_hash"]:
            text, ok = QInputDialog.getText(self, "Administrateur", "Mot de passe :", QLineEdit.Password)
            if not ok or not self.config.check_password(text):
                if ok:
                    QMessageBox.warning(self, "Administrateur", "Mot de passe incorrect.")
                self.group.button(self.stack.currentIndex()).setChecked(True)
                return
        self.group.button(index).setChecked(True)
        self.stack.setCurrentIndex(index)
        {0: self.refresh_dashboard, 1: self.open_explorer, 2: self.load_roots,
         3: self.refresh_library, 4: self.refresh_basket, 5: self.refresh_history,
         6: self.load_settings}[index]()

    def refresh_volumes(self):
        volumes = devices.list_volumes()
        key = [(v["mount"], v["name"], v["free"] >> 20) for v in volumes]
        if key == getattr(self, "_volume_key", None):
            return
        self._volume_key, self.volumes = key, volumes
        for box, slot in ((self.dash_drives, None), (self.transfer_drives, self.choose_volume)):
            while box.count():
                item = box.takeAt(0)
                if item.widget():
                    item.widget().deleteLater()
            for v in volumes:
                box.addWidget(DriveCard(v, slot))
            box.addStretch()

    @staticmethod
    def _scroll():
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        inner = QWidget()
        box = QVBoxLayout(inner)
        box.setContentsMargins(0, 0, 4, 0)
        area.setWidget(inner)
        return area, box

    # ------------------------------------------------------------ recherche rapide
    def _explorer(self):
        self.explorer = Explorer(self)
        return self.explorer.widget

    def open_explorer(self):
        self.explorer.input.setFocus()
        if self.explorer.stale:
            self.explorer.reload()

    def background_scan(self):
        if self.scanning or not self.library.roots() or (self.job_task and self.job_task.isRunning()):
            return
        self.scanning = True

        def done(s):
            self.scanning = False
            if s["ajoutés"] or s["modifiés"] or s["disparus"]:
                self.index_changed()
        task = self.run_task(lambda progress: self.library.scan(), done)
        task.failed.connect(lambda *_: setattr(self, "scanning", False))

    def index_changed(self):
        self.explorer.invalidate(self.stack.currentIndex() == 1)

    # ------------------------------------------------------------ dossiers
    def folder_files(self, folders, files):
        """Développe les dossiers choisis et ajoute les fichiers isolés, sans doublon."""
        central = self.config["central"]
        out, seen, excluded = [], set(), 0
        try:
            for folder in sorted(set(folders), key=len):  # le dossier parent l'emporte
                found, skipped = folder_payload(folder, self.library.roots(), self.config["extensions"])
                excluded += skipped
                for f in found:
                    if f["path"] not in seen:
                        seen.add(f["path"])
                        out.append(f)
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, "Dossier", str(exc))
            return []
        for f in files:
            if f["path"] not in seen:
                seen.add(f["path"])
                rel = (os.path.relpath(f["path"], central).replace(os.sep, "/")
                       if inside(f["path"], central) else library_rel(f, self.config))
                out.append({"path": f["path"], "name": f["name"], "size": f["size"], "rel": rel})
        if excluded:
            self.side_status.setText(f"{excluded} fichier(s) exclu(s) (programmes, raccourcis, système)")
        return out

    def add_to_basket(self, folders, files):
        new = self.folder_files(folders, files)
        if not new:
            return
        known = {f["path"] for f in self.basket}
        self.basket += [f for f in new if f["path"] not in known]
        self.show_page(4)

    def copy_folders_to_central(self, folders, files):
        central = self.config["central"]
        items = [Item(f["path"], f["rel"], f["size"]) for f in self.folder_files(folders, files)
                 if not inside(f["path"], central)]
        if not items:
            return QMessageBox.information(self, "Copie", "Rien à copier vers la bibliothèque centrale.")
        self.start_job(items, central)

    def send_season_folder(self):
        episodes = self.lib_tree.current_group()
        if not episodes:
            return QMessageBox.information(self, "Dossier",
                                           "Cliquez d'abord sur le nom d'une saison ou d'une série.")
        everything = self.library.files()
        seasons = {}
        for e in episodes:
            seasons.setdefault(e["season"], []).append(e)
        folders, loose = [], []
        for eps in seasons.values():
            folder = season_folder(eps, everything)
            if folder and os.path.basename(folder):
                folders.append(folder)
            else:  # dossier partagé avec d'autres vidéos : seulement les épisodes
                loose += self.library.unique_episodes(eps)
        self.add_to_basket(folders, loose)

    # ------------------------------------------------------------ tableau de bord
    def _dashboard(self):
        w, box = page("Tableau de bord", "Vue d'ensemble de la médiathèque et des opérations")
        self.stats = {}
        grid = QGridLayout()
        grid.setSpacing(12)
        specs = [("films", "Films", "film", theme.BLUE), ("series", "Séries", "tv", theme.VIOLET),
                 ("saisons", "Saisons", "layers", theme.BLUE), ("episodes", "Épisodes", "layers", theme.VIOLET),
                 ("fichiers", "Fichiers disponibles", "file", theme.BLUE),
                 ("taille", "Espace occupé", "disk", theme.VIOLET),
                 ("recherches", "Recherches", "search", theme.BLUE),
                 ("transferts", "Transferts", "transfer", theme.VIOLET)]
        for i, (key, text, ic, color) in enumerate(specs):
            self.stats[key] = Stat(text, ic, color)
            grid.addWidget(self.stats[key], i // 4, i % 4)
        box.addLayout(grid)
        ops = Card("Dernières opérations")
        self.ops_table = table(["Date", "Niveau", "Opération"], stretch=2)
        ops.box.addWidget(self.ops_table)
        drives = Card("Supports connectés")
        area, self.dash_drives = self._scroll()
        drives.box.addWidget(area)
        line = QHBoxLayout()
        line.setSpacing(12)
        line.addWidget(ops, 3)
        line.addWidget(drives, 2)
        box.addLayout(line, 1)
        return w

    def refresh_dashboard(self):
        for key, value in self.library.stats().items():
            self.stats[key].value.setText(human(value) if key == "taille" else f"{value:,}".replace(",", " "))
        fill(self.ops_table, [[r["ts"], r["level"], r["message"]] for r in
                              self.db.query("SELECT * FROM oplog ORDER BY id DESC LIMIT 30")])

    # ------------------------------------------------------------ recherche
    def _search(self):
        w, box = page("Recherche intelligente", "Saisissez un titre par ligne, puis lancez la recherche")
        split = QSplitter()
        split.setChildrenCollapsible(False)
        left = Card("Titres recherchés")
        self.query = QPlainTextEdit()
        self.query.setPlaceholderText("Fast & Furious 7\nAvatar 2\nPrison Break\nThe Walking Dead")
        left.box.addWidget(self.query, 2)
        left.box.addWidget(label("Emplacements à analyser", "h2"))
        self.root_list = QListWidget()
        left.box.addWidget(self.root_list, 1)
        self.search_button = button("RECHERCHER", self.do_search, "primary", "search")
        left.box.addWidget(self.search_button)
        left.setMinimumWidth(280)
        right = QWidget()
        rbox = QVBoxLayout(right)
        rbox.setContentsMargins(6, 0, 0, 0)
        rbox.setSpacing(10)
        self.report = table(["Titre recherché", "Résultat", "Emplacement"], stretch=2)
        rbox.addWidget(self.report, 2)
        self.results = MediaTree()
        rbox.addWidget(self.results, 3)
        self.search_count = label("Aucune sélection", "muted")
        self.copy_button = button("COPIER VERS CYBER 208 - FILMS ET SÉRIES",
                                  lambda: self.copy_to_central(self.results.selected()), "primary", "transfer")
        self.copy_button.setEnabled(False)
        rbox.addLayout(row(self.search_count, None, self.copy_button))
        self.results.changed.connect(lambda: self._count(self.results, self.search_count, self.copy_button))
        split.addWidget(left)
        split.addWidget(right)
        split.setSizes([310, 760])
        box.addWidget(split, 1)
        return w

    def _count(self, tree, text, *buttons):
        files = tree.selected()
        text.setText(f"{len(files)} fichier(s) sélectionné(s) · {human(sum(f['size'] for f in files))}"
                     if files else "Aucune sélection")
        for b in buttons:
            b.setEnabled(bool(files))

    def load_roots(self):
        unchecked = {self.root_list.item(i).text() for i in range(self.root_list.count())
                     if self.root_list.item(i).checkState() != Qt.Checked}
        self.root_list.clear()
        for r in self.library.roots():
            item = QListWidgetItem(r)
            item.setToolTip(r)
            item.setCheckState(Qt.Unchecked if r in unchecked else Qt.Checked)
            self.root_list.addItem(item)

    def do_search(self):
        queries = [q.strip() for q in self.query.toPlainText().splitlines() if q.strip()]
        roots = [self.root_list.item(i).text() for i in range(self.root_list.count())
                 if self.root_list.item(i).checkState() == Qt.Checked]
        if not queries:
            return QMessageBox.information(self, "Recherche", "Saisissez au moins un titre.")
        if not roots:
            return QMessageBox.information(self, "Recherche",
                                           "Ajoutez ou cochez un dossier à analyser (Paramètres).")
        self.search_button.setEnabled(False)
        self.results.load([])
        fill(self.report, [[q, "RECHERCHE…", "…"] for q in queries], {1: STATUS_COLORS})

        def work(progress):
            stats = self.library.scan(roots, lambda n, folder: progress(folder))
            return stats, self.library.search(queries, roots)

        def done(out):
            stats, results = out
            fill(self.report, [[r.query, r.status, r.location] for r in results], {1: STATUS_COLORS})
            files = {f["path"]: f for r in results for f in r.files}
            self.results.load(list(files.values()))
            self.index_changed()
            self.search_button.setEnabled(True)
            found = sum(r.status != MISSING for r in results)
            text = f"{found}/{len(results)} titre(s) avec résultat"
            if stats["inaccessibles"]:
                text += f" · {len(stats['inaccessibles'])} dossier(s) inaccessible(s)"
            self.side_status.setText(text)

        self.run_task(work, done, lambda folder: self.side_status.setText(f"Analyse : {os.path.basename(folder)}"))

    # ------------------------------------------------------------ bibliothèque
    def _library(self):
        w, box = page("Bibliothèque", "Films et séries indexés — cochez les contenus à préparer")
        self.lib_filter = QLineEdit()
        self.lib_filter.setPlaceholderText("Recherche instantanée…")
        self.lib_filter.setClearButtonEnabled(True)
        self.lib_source = QComboBox()
        self.lib_source.addItems(["Bibliothèque centrale", "Tous les dossiers"])
        self.lib_kind = QComboBox()
        self.lib_kind.addItems(["Films et séries", "Films", "Séries"])
        self.lib_sort = QComboBox()
        self.lib_sort.addItems(["Tri alphabétique", "Tri par taille", "Tri par date d'ajout"])
        self.lib_filter.textChanged.connect(lambda *_: self.refresh_library())
        for combo in (self.lib_source, self.lib_kind, self.lib_sort):
            combo.currentIndexChanged.connect(lambda *_: self.refresh_library())
        self.refresh_button = button("Actualiser l'index", self.rescan)
        line = row(self.lib_filter, self.lib_source, self.lib_kind, self.lib_sort, self.refresh_button)
        line.setStretch(0, 1)
        box.addLayout(line)
        self.lib_tree = MediaTree()
        box.addWidget(self.lib_tree, 1)
        self.lib_count = label("Aucune sélection", "muted")
        central = button("Copier vers la bibliothèque centrale",
                         lambda: self.copy_to_central(self.lib_tree.selected()))
        send = button("PRÉPARER LE TRANSFERT", self.prepare_transfer, "primary", "usb")
        central.setEnabled(False)
        send.setEnabled(False)
        folder_button = button("Transférer le dossier de la saison", self.send_season_folder, icon="folder")
        box.addLayout(row(self.lib_count, None, button("Doublons", self.show_duplicates),
                          button("Fichiers manquants", self.show_missing)))
        box.addLayout(row(None, folder_button, central, send))
        self.lib_tree.changed.connect(lambda: self._count(self.lib_tree, self.lib_count, central, send))
        return w

    def refresh_library(self):
        only_central = self.lib_source.currentIndex() == 0
        files = self.library.files()
        if only_central:
            files = [f for f in files if inside(f["path"], self.config["central"])]
        needle = self.lib_filter.text().strip().lower()
        kind = {1: "film", 2: "serie"}.get(self.lib_kind.currentIndex())
        files = [f for f in files if (not kind or f["kind"] == kind)
                 and needle in f"{f['title']} {f['name']}".lower()]
        self.lib_tree.load(files, ["alpha", "taille", "date"][self.lib_sort.currentIndex()])

    def rescan(self):
        self.refresh_button.setEnabled(False)

        def done(s):
            self.refresh_button.setEnabled(True)
            self.side_status.setText(f"Index : {s['ajoutés']} ajouté(s), {s['modifiés']} modifié(s), "
                                     f"{s['disparus']} disparu(s)")
            self.db.log(self.side_status.text())
            self.refresh_library()
            self.index_changed()
        self.run_task(lambda progress: self.library.scan(progress=lambda n, f: progress(n)), done,
                      lambda n: self.side_status.setText(f"Analyse… {n} vidéo(s)"))

    def show_list(self, title, lines):
        box = QMessageBox(QMessageBox.Information, title, f"{title} : {len(lines)}", parent=self)
        if lines:
            box.setDetailedText("\n".join(lines))
        box.exec()

    def show_duplicates(self):
        self.side_status.setText("Recherche des doublons…")

        def done(groups):
            self.side_status.setText("Prêt")
            self.show_list("Groupes de doublons (aucun fichier n'est supprimé)",
                           ["\n".join(f["path"] for f in g) + "\n" for g in groups])
        self.run_task(lambda progress: self.library.duplicates(), done)

    def show_missing(self):
        self.show_list("Fichiers manquants depuis la dernière analyse",
                       [f["path"] for f in self.library.files(present=False)])

    # ------------------------------------------------------------ copie
    def copy_to_central(self, files):
        files = self.library.unique_episodes(files)
        files = [f for f in files if not inside(f["path"], self.config["central"])]
        if not files:
            return QMessageBox.information(self, "Copie", "Ces contenus sont déjà dans la bibliothèque centrale.")
        items = [Item(f["path"], library_rel(f, self.config), f["size"]) for f in files]
        self.start_job(items, self.config["central"])

    def prepare_transfer(self):
        self.basket = self.library.unique_episodes(self.lib_tree.selected())
        self.show_page(4)

    def start_job(self, items, dest, fstype=""):
        if self.job_task and self.job_task.isRunning():
            return QMessageBox.information(self, "Transfert", "Un transfert est déjà en cours.")
        try:
            if self.config["subtitles"]:
                items = with_subtitles(items)
            if not fstype:
                matches = [v for v in self.volumes if inside(dest, v["mount"])]
                fstype = max(matches, key=lambda v: len(v["mount"]))["fstype"] if matches else ""
            info = preflight(items, dest, fstype)
        except OSError as exc:
            return self.error(f"Vérification impossible : {exc}")
        if info["problems"]:
            return QMessageBox.warning(self, "Copie impossible", "\n".join(info["problems"]))
        text = (f"Fichiers : {info['files']}\nTaille totale : {human(info['total'])}\n"
                f"Espace disponible : {human(info['free'])}\nNoms déjà présents : {info['conflicts']}\n"
                f"Destination : {dest}\n\nLes fichiers identiques sont ignorés ; rien n'est écrasé ni supprimé.")
        if not self.confirm("Confirmer la copie", text):
            return
        self.job = TransferJob(self.db, items, dest, self.config["workers"], self.config["speed_limit_mb"])
        job = self.job

        def work(progress):
            job.on_progress = progress
            return job.run()
        self.show_page(4)
        self.job_buttons(True)
        self.job_task = self.run_task(work, self.job_done, self.job_progress)
        self.job_task.failed.connect(lambda *_: self.job_buttons(False))

    def job_buttons(self, running):
        self.pause_button.setEnabled(running)
        self.cancel_button.setEnabled(running)
        self.pause_button.setText("Mettre en pause")
        self.retry_button.setEnabled(not running and bool(self.job) and
                                     any(i.status in ("ÉCHEC", "ANNULÉ") for i in self.job.items))
        self.send_button.setEnabled(not running and bool(self.basket) and bool(self.destination))

    def job_progress(self, s):
        self.progress.setValue(int(s["percent"] * 10))
        self.percent.setText(f"{s['percent']:.0f} %")
        self.job_name.setText(("En pause — " if s["paused"] else "") + s["current"])
        self.job_detail.setText(
            f"{human(s['done'])} sur {human(s['total'])}   ·   {human(s['speed'])}/s   ·   "
            f"Temps restant : {duration(s['eta'])}   ·   {s['finished']} terminé(s), {s['remaining']} restant(s)")

    def job_done(self, status):
        self.job_buttons(False)
        self.job_name.setText(f"Transfert terminé : {status}")
        self.side_status.setText(f"Dernier transfert : {status}")
        errors = [f"{os.path.basename(i.src)} : {i.error}" for i in self.job.items if i.error]
        if self.config["notifications"]:
            self.tray.showMessage("CYBER 208", f"Transfert : {status}")
            text = f"Résultat : {status}"
            if errors:
                text += "\n\n" + "\n".join(errors[:10])
            QMessageBox.information(self, "Transfert", text)
        dest = self.job.dest

        def done(_):
            self.refresh_basket()
            self._volume_key = None
            self.refresh_volumes()
        if inside(dest, self.config["central"]):
            def scanned(result):
                self.index_changed()
                done(result)
            self.run_task(lambda p: self.library.scan([self.config["central"]]), scanned)
        else:
            done(None)

    def toggle_pause(self):
        if not self.job:
            return
        if self.job.paused:
            self.job.resume()
            self.pause_button.setText("Mettre en pause")
        else:
            self.job.pause()
            self.pause_button.setText("Reprendre")
            self.job_name.setText("En pause")

    def cancel_job(self):
        if self.job and self.confirm("Annuler", "Annuler le transfert en cours ?"):
            self.job.cancel()

    def retry_job(self):
        self.start_job(retry_items(self.db, self.job.transfer_id), self.job.dest)

    # ------------------------------------------------------------ transferts
    def _transfers(self):
        w, box = page("Transferts", "Copiez les contenus préparés vers une clé, un disque ou une carte")
        line = QHBoxLayout()
        line.setSpacing(12)
        drives = Card("Supports détectés")
        area, self.transfer_drives = self._scroll()
        drives.box.addWidget(area)
        drives.box.addWidget(button("Choisir un autre dossier…", self.choose_folder))
        drives.box.addWidget(label("Téléphones en mode MTP (sans lettre de lecteur) : non pris en charge. "
                                   "Utilisez la carte mémoire ou une clé OTG.", "muted", True))
        line.addWidget(drives, 2)
        basket = Card("Contenus préparés")
        self.basket_table = table(["Fichier", "Taille"])
        basket.box.addWidget(self.basket_table)
        self.dest_label = label("Destination : aucune", "muted", True)
        basket.box.addWidget(self.dest_label)
        self.send_button = button("TRANSFÉRER", self.send, "primary", "transfer")
        self.send_button.setEnabled(False)
        basket.box.addLayout(row(button("Vider la liste", self.clear_basket), None, self.send_button))
        line.addWidget(basket, 3)
        box.addLayout(line, 1)
        card = Card()
        self.job_name = label("Aucun transfert en cours", "h2")
        self.percent = label("0 %", "value")
        card.box.addLayout(row(self.job_name, None, self.percent))
        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setTextVisible(False)
        card.box.addWidget(self.progress)
        self.job_detail = label("—", "muted")
        self.pause_button = button("Mettre en pause", self.toggle_pause)
        self.cancel_button = button("Annuler", self.cancel_job, "danger")
        self.retry_button = button("Recommencer les échecs", self.retry_job)
        for b in (self.pause_button, self.cancel_button, self.retry_button):
            b.setEnabled(False)
        card.box.addLayout(row(self.job_detail, None, self.pause_button, self.cancel_button, self.retry_button))
        box.addWidget(card)
        return w

    def choose_volume(self, volume):
        folder = os.path.join(volume["mount"], self.config["device_folder"])
        self.destination = (folder, volume["fstype"])
        self.refresh_basket()

    def choose_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Destination")
        if folder:
            self.destination = (folder, "")
            self.refresh_basket()

    def refresh_basket(self):
        fill(self.basket_table, [[f.get("rel") or f["name"], human(f["size"])] for f in self.basket])
        total = human(sum(f["size"] for f in self.basket))
        dest = self.destination[0] if self.destination else "aucune (choisissez un support)"
        self.dest_label.setText(f"{len(self.basket)} fichier(s) · {total}\nDestination : {dest}")
        running = bool(self.job_task and self.job_task.isRunning())
        self.send_button.setEnabled(bool(self.basket and self.destination) and not running)

    def clear_basket(self):
        self.basket = []
        self.refresh_basket()

    def send(self):
        central = self.config["central"]
        items = [Item(f["path"], f.get("rel") or (os.path.relpath(f["path"], central).replace(os.sep, "/")
                      if inside(f["path"], central) else library_rel(f, self.config)), f["size"])
                 for f in self.basket]
        self.start_job(items, *self.destination)

    # ------------------------------------------------------------ historique
    def _history(self):
        w, box = page("Historique des transferts", "Consultez, filtrez, exportez et reprenez les opérations")
        self.hist_filter = QLineEdit()
        self.hist_filter.setPlaceholderText("Filtrer par date, destination ou nom de fichier…")
        self.hist_status = QComboBox()
        self.hist_status.addItems(["Tous les résultats", "RÉUSSI", "PARTIEL", "ÉCHEC", "ANNULÉ", "INTERROMPU"])
        self.hist_filter.textChanged.connect(lambda *_: self.refresh_history())
        self.hist_status.currentIndexChanged.connect(lambda *_: self.refresh_history())
        line = row(self.hist_filter, self.hist_status, button("Exporter en CSV", self.export_history))
        line.setStretch(0, 1)
        box.addLayout(line)
        self.hist_table = table(["N°", "Date", "Destination", "Taille", "Durée", "Résultat"], stretch=2)
        self.hist_table.itemSelectionChanged.connect(self.history_details)
        box.addWidget(self.hist_table, 3)
        self.hist_items = table(["Fichier", "Résultat", "Erreur"], stretch=0)
        box.addWidget(self.hist_items, 2)
        box.addLayout(row(None, button("Reprendre les fichiers non copiés", self.resume_history, "primary")))
        return w

    def history_rows(self):
        sql = ("SELECT * FROM transfers t WHERE (t.ts||' '||t.dest LIKE ? OR EXISTS(SELECT 1 FROM "
               "transfer_items i WHERE i.transfer_id=t.id AND i.src LIKE ?))")
        args = [f"%{self.hist_filter.text().strip()}%"] * 2
        if self.hist_status.currentIndex():
            sql += " AND status=?"
            args.append(self.hist_status.currentText())
        return self.db.query(sql + " ORDER BY id DESC", args)

    def refresh_history(self):
        fill(self.hist_table, [[r["id"], r["ts"], r["dest"], human(r["total_bytes"]),
                                duration(r["duration"]), r["status"]] for r in self.history_rows()],
             {5: STATUS_COLORS})
        self.hist_items.setRowCount(0)

    def selected_transfer(self):
        rows = self.hist_table.selectionModel().selectedRows()
        return int(self.hist_table.item(rows[0].row(), 0).text()) if rows else None

    def history_details(self):
        tid = self.selected_transfer()
        if tid:
            fill(self.hist_items, [[os.path.basename(r["src"]), r["status"], r["error"] or ""] for r in
                 self.db.query("SELECT * FROM transfer_items WHERE transfer_id=?", (tid,))],
                 {1: STATUS_COLORS})

    def resume_history(self):
        tid = self.selected_transfer()
        items = retry_items(self.db, tid) if tid else []
        if not items:
            return QMessageBox.information(self, "Historique",
                                           "Sélectionnez un transfert ayant des fichiers non copiés.")
        dest = self.db.query("SELECT dest FROM transfers WHERE id=?", (tid,))[0]["dest"]
        parent = os.path.dirname(dest)
        if not os.path.isdir(parent):
            return QMessageBox.warning(self, "Historique", "Rebranchez d'abord le support de destination.")
        self.start_job(items, dest)

    def export_history(self):
        path, _ = QFileDialog.getSaveFileName(self, "Exporter", "historique_cyber208.csv", "CSV (*.csv)")
        if not path:
            return
        try:
            with open(path, "w", newline="", encoding="utf-8-sig") as f:
                out = csv.writer(f, delimiter=";")
                out.writerow(["N°", "Date", "Destination", "Fichier", "Octets", "Résultat",
                              "Durée transfert (s)", "Résultat transfert", "Erreur"])
                for t in self.history_rows():
                    for i in self.db.query("SELECT * FROM transfer_items WHERE transfer_id=?", (t["id"],)):
                        out.writerow(map(csv_safe, [t["id"], t["ts"], t["dest"], os.path.basename(i["src"]),
                                                    i["size"], i["status"], round(t["duration"] or 0),
                                                    t["status"], i["error"]]))
            self.side_status.setText("Historique exporté")
        except OSError as exc:
            self.error(f"Export impossible : {exc}")

    # ------------------------------------------------------------ paramètres
    def _settings(self):
        w, box = page("Paramètres", "Réservés à l'administrateur")
        area, inner = self._scroll()
        inner.setSpacing(12)
        folders = Card("Dossiers et lecteurs autorisés à l'analyse")
        self.set_roots = QListWidget()
        self.set_roots.setMinimumHeight(120)
        folders.box.addWidget(self.set_roots)
        folders.box.addLayout(row(button("Ajouter un dossier ou un lecteur", self.add_root),
                                  button("Retirer de la liste", self.remove_root), None))
        inner.addWidget(folders)
        general = Card("Bibliothèque et copie")
        grid = QGridLayout()
        grid.setColumnStretch(1, 1)
        self.f = {}
        for i, (key, text) in enumerate([("central", "Dossier central"), ("device_folder", "Dossier sur les supports"),
                                         ("film_template", "Organisation des films"),
                                         ("series_template", "Organisation des séries"),
                                         ("extensions", "Extensions vidéo")]):
            self.f[key] = QLineEdit()
            grid.addWidget(label(text), i, 0)
            grid.addWidget(self.f[key], i, 1)
        grid.addWidget(button("Parcourir…", self.pick_central), 0, 2)
        self.f_rule = QComboBox()
        self.f_rule.addItems(["Même titre / épisode", "Contenu identique (SHA-256)"])
        self.f_workers = QComboBox()
        for n in (1, 2, 3, 4):
            self.f_workers.addItem(str(n), n)
        self.f_speed = QComboBox()
        for n in (0, 5, 10, 20, 50, 100, 200):
            self.f_speed.addItem(f"{n} Mo/s" if n else "Illimitée", n)
        for i, (text, widget) in enumerate([("Détection des doublons", self.f_rule),
                                            ("Copies simultanées", self.f_workers),
                                            ("Vitesse maximale", self.f_speed)], start=5):
            grid.addWidget(label(text), i, 0)
            grid.addWidget(widget, i, 1)
        general.box.addLayout(grid)
        self.f_subs = QCheckBox("Copier aussi les sous-titres de même nom")
        self.f_notify = QCheckBox("Notifications de fin de transfert")
        general.box.addWidget(self.f_subs)
        general.box.addWidget(self.f_notify)
        inner.addWidget(general)
        aliases = Card("Règles de reconnaissance des titres")
        aliases.box.addWidget(label("Une règle par ligne : titre recherché = autre nom utilisé par le fichier", "muted"))
        self.f_alias = QPlainTextEdit()
        self.f_alias.setPlaceholderText("Fast & Furious 7 = Furious 7\nLa Casa de Papel = Money Heist")
        self.f_alias.setFixedHeight(90)
        aliases.box.addWidget(self.f_alias)
        inner.addWidget(aliases)
        security = Card("Sécurité et sauvegarde")
        security.box.addLayout(row(button("Définir le mot de passe administrateur", self.set_password),
                                   button("Sauvegarder la base maintenant", self.backup), None))
        inner.addWidget(security)
        inner.addStretch()
        box.addWidget(area, 1)
        box.addLayout(row(None, button("ENREGISTRER LES PARAMÈTRES", self.save_settings, "primary")))
        return w

    def load_settings(self):
        self.set_roots.clear()
        self.set_roots.addItems(self.config["roots"])
        for key, widget in self.f.items():
            value = self.config[key]
            widget.setText(", ".join(value) if key == "extensions" else value)
        self.f_rule.setCurrentIndex(int(self.config["duplicate_rule"] == "contenu"))
        self.f_workers.setCurrentIndex(max(0, self.f_workers.findData(self.config["workers"])))
        self.f_speed.setCurrentIndex(max(0, self.f_speed.findData(self.config["speed_limit_mb"])))
        self.f_subs.setChecked(self.config["subtitles"])
        self.f_notify.setChecked(self.config["notifications"])
        self.f_alias.setPlainText("\n".join(f"{k} = {v}" for k, v in self.config["aliases"].items()))

    def add_root(self):
        folder = QFileDialog.getExistingDirectory(self, "Dossier ou lecteur à analyser")
        if folder:
            folder = os.path.abspath(folder)
            if folder not in self.config["roots"]:
                self.config["roots"] = self.config["roots"] + [folder]
                self.db.log(f"Dossier autorisé : {folder}")
            self.set_roots.clear()
            self.set_roots.addItems(self.config["roots"])

    def remove_root(self):
        item = self.set_roots.currentItem()
        if item:  # retire l'autorisation ; ne touche à aucun fichier
            self.config["roots"] = [r for r in self.config["roots"] if r != item.text()]
            self.db.log(f"Dossier retiré : {item.text()}")
            self.set_roots.takeItem(self.set_roots.row(item))

    def pick_central(self):
        folder = QFileDialog.getExistingDirectory(self, "Dossier central")
        if folder:
            self.f["central"].setText(os.path.abspath(folder))

    def save_settings(self):
        values = {k: w.text().strip() for k, w in self.f.items()}
        try:
            values["film_template"].format(titre="x")
            values["series_template"].format(serie="x", saison=1)
        except (KeyError, ValueError, IndexError):
            return QMessageBox.warning(self, "Paramètres", "Modèle d'organisation invalide. "
                                       "Variables admises : {titre}, {serie}, {saison:02d}.")
        folder = values["device_folder"]
        if not values["central"] or not os.path.isabs(values["central"]) or ".." in folder \
                or os.path.isabs(folder):
            return QMessageBox.warning(self, "Paramètres", "Dossier central ou dossier sur support invalide.")
        values["extensions"] = ["." + e.strip().lstrip(".").lower()
                                for e in values["extensions"].split(",") if e.strip()]
        for key, value in values.items():
            self.config[key] = value
        self.config["duplicate_rule"] = "contenu" if self.f_rule.currentIndex() else "titre"
        self.config["workers"] = self.f_workers.currentData()
        self.config["speed_limit_mb"] = self.f_speed.currentData()
        self.config["subtitles"] = self.f_subs.isChecked()
        self.config["notifications"] = self.f_notify.isChecked()
        self.config["aliases"] = {k.strip(): v.strip() for k, _, v in
                                  (line.partition("=") for line in self.f_alias.toPlainText().splitlines())
                                  if k.strip() and v.strip()}
        self.db.log("Paramètres modifiés")
        self.index_changed()
        self.background_scan()
        self.side_status.setText("Paramètres enregistrés")

    def set_password(self):
        text, ok = QInputDialog.getText(self, "Mot de passe", "Nouveau mot de passe (vide = aucun) :",
                                        QLineEdit.Password)
        if ok:
            self.config.set_password(text)
            self.db.log("Mot de passe administrateur modifié")

    def backup(self):
        path = self.db.backup()
        QMessageBox.information(self, "Sauvegarde", f"Base sauvegardée :\n{path}")

    def closeEvent(self, event):
        if self.job_task and self.job_task.isRunning():
            if not self.confirm("Quitter", "Un transfert est en cours. L'interrompre et quitter ?"):
                return event.ignore()
            self.job.cancel()
        for task in list(self.tasks):
            task.wait()
        event.accept()

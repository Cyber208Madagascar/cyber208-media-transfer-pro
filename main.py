"""Point d'entrée de CYBER 208 – Media Transfer Pro."""
import logging
import sys
from logging.handlers import RotatingFileHandler

from PySide6.QtCore import QLockFile
from PySide6.QtWidgets import QApplication, QMessageBox

from cyber208.core.config import Config
from cyber208.core.db import Database, data_dir
from cyber208.core.library import Library
from cyber208.ui.main_window import MainWindow
from cyber208.ui.theme import STYLE


def main():
    handler = RotatingFileHandler(data_dir() / "cyber208.log", maxBytes=1_000_000, backupCount=3,
                                  encoding="utf-8")
    logging.basicConfig(handlers=[handler], level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    sys.excepthook = lambda *exc: logging.critical("Erreur non gérée", exc_info=exc)
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    lock = QLockFile(str(data_dir() / "instance.lock"))
    if not lock.tryLock(100):
        QMessageBox.information(None, "CYBER 208", "L'application est déjà ouverte.")
        return 0
    db = Database()
    db.recover()
    try:
        db.backup()
    except Exception:
        logging.exception("Sauvegarde automatique impossible")
    config = Config(db)
    window = MainWindow(db, config, Library(db, config))
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())

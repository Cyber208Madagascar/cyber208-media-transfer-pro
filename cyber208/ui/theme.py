"""Identité visuelle CYBER 208 : noir, bleu électrique, violet."""
from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

BG, SIDE, CARD, CARD2, LINE = "#090B14", "#0D101D", "#121628", "#181D33", "#252B48"
TEXT, MUTED, BLUE, VIOLET = "#E8EBF8", "#8B93B5", "#2F7BFF", "#8B5CF6"
GREEN, RED, ORANGE = "#2ED58A", "#FF5470", "#FFB020"
GRADIENT = f"qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 {BLUE},stop:1 {VIOLET})"

_PATHS = {
    "dashboard": '<rect x="3" y="3" width="7" height="9" rx="1.5"/><rect x="14" y="3" width="7" height="5" rx="1.5"/><rect x="14" y="12" width="7" height="9" rx="1.5"/><rect x="3" y="16" width="7" height="5" rx="1.5"/>',
    "search": '<circle cx="11" cy="11" r="7"/><path d="M21 21l-4.5-4.5"/>',
    "library": '<path d="M4 4v16M9 4v16M14 5l5 15"/>',
    "transfer": '<path d="M7 20V6M3 10l4-4 4 4M17 4v14M13 14l4 4 4-4"/>',
    "history": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3.5 2"/>',
    "settings": '<path d="M4 7h10M18 7h2M4 17h4M12 17h8"/><circle cx="16" cy="7" r="2"/><circle cx="10" cy="17" r="2"/>',
    "film": '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M8 4v16M16 4v16M3 9h5M3 15h5M16 9h5M16 15h5"/>',
    "tv": '<rect x="3" y="7" width="18" height="13" rx="2"/><path d="M8 3l4 4 4-4"/>',
    "layers": '<path d="M12 3l9 5-9 5-9-5 9-5zM3 13l9 5 9-5"/>',
    "disk": '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M3 13h18M7 16h.01M11 16h.01"/>',
    "usb": '<rect x="7" y="9" width="10" height="12" rx="2"/><path d="M9 9V3h6v6M11 6h.01M13 6h.01"/>',
    "folder": '<path d="M3 6h6l2 3h10v10H3z"/>',
    "file": '<path d="M6 3h8l5 5v13H6zM14 3v5h5"/>',
}


def pixmap(name, color=TEXT, size=22) -> QPixmap:
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
           f'stroke="{color}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
           f'{_PATHS[name]}</svg>')
    pm = QPixmap(size * 2, size * 2)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    QSvgRenderer(QByteArray(svg.encode())).render(p)
    p.end()
    pm.setDevicePixelRatio(2)
    return pm


def icon(name, color=TEXT) -> QIcon:
    return QIcon(pixmap(name, color))


STYLE = f"""
* {{ font-family: "Segoe UI", "Inter", "DejaVu Sans"; font-size: 13px; color: {TEXT}; outline: 0; }}
QMainWindow, QDialog, QMessageBox, #page {{ background: {BG}; }}
QLabel {{ background: transparent; }}
#sidebar {{ background: {SIDE}; border-right: 1px solid {LINE}; }}
#brand {{ font-size: 21px; font-weight: 800; letter-spacing: 2px; }}
#tagline {{ color: {VIOLET}; font-size: 10px; font-weight: 700; letter-spacing: 3px; }}
#nav {{ text-align: left; padding: 11px 14px; border: 0; border-radius: 10px; color: {MUTED};
        background: transparent; font-size: 14px; }}
#nav:hover {{ background: {CARD}; color: {TEXT}; }}
#nav:checked {{ background: {GRADIENT}; color: white; font-weight: 600; }}
QMenu {{ background: {CARD2}; border: 1px solid {LINE}; padding: 6px; }}
QMenu::item {{ padding: 7px 22px; border-radius: 6px; }}
QMenu::item:selected {{ background: {BLUE}; }}
#h1 {{ font-size: 24px; font-weight: 700; }}
#h2 {{ font-size: 15px; font-weight: 600; }}
#muted {{ color: {MUTED}; }}
#card {{ background: {CARD}; border: 1px solid {LINE}; border-radius: 14px; }}
#value {{ font-size: 26px; font-weight: 700; }}
QPushButton {{ background: {CARD2}; border: 1px solid {LINE}; border-radius: 9px; padding: 8px 14px; }}
QPushButton:hover {{ border-color: {BLUE}; }}
QPushButton:pressed {{ background: {LINE}; }}
QPushButton:disabled {{ color: #525a7c; border-color: {LINE}; background: {CARD}; }}
QPushButton#primary {{ background: {GRADIENT}; border: 0; color: white; font-weight: 700; padding: 11px 20px; }}
QPushButton#primary:hover {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #4a8dff,stop:1 #a077ff); }}
QPushButton#primary:disabled {{ background: {CARD2}; color: #525a7c; }}
QPushButton#danger:enabled {{ color: {RED}; }}
QLineEdit, QPlainTextEdit, QComboBox, QSpinBox {{ background: {SIDE}; border: 1px solid {LINE};
        border-radius: 9px; padding: 7px 10px; selection-background-color: {BLUE}; }}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus {{ border-color: {BLUE}; }}
QComboBox QAbstractItemView {{ background: {CARD2}; selection-background-color: {BLUE}; }}
QTableView, QTreeWidget, QListWidget {{ background: {CARD}; border: 1px solid {LINE};
        border-radius: 12px; alternate-background-color: #141930; gridline-color: transparent; }}
QTableView::item, QTreeWidget::item, QListWidget::item {{ padding: 6px; border: 0; }}
QTableView::item:selected, QTreeWidget::item:selected, QListWidget::item:selected {{ background: #243060; }}
QHeaderView {{ background: transparent; }}
QHeaderView::section {{ background: {CARD2}; color: {MUTED}; border: 0; padding: 9px 8px; font-weight: 600; }}
QCheckBox {{ spacing: 8px; background: transparent; }}
QCheckBox::indicator, QTreeWidget::indicator, QListWidget::indicator {{ width: 15px; height: 15px;
        border: 1px solid #47507a; border-radius: 4px; background: {SIDE}; }}
QCheckBox::indicator:checked, QTreeWidget::indicator:checked, QListWidget::indicator:checked {{
        background: {BLUE}; border-color: {BLUE}; }}
QTreeWidget::indicator:indeterminate {{ background: {VIOLET}; border-color: {VIOLET}; }}
QProgressBar {{ background: {SIDE}; border: 0; border-radius: 5px; max-height: 10px; min-height: 10px; }}
QProgressBar::chunk {{ background: {GRADIENT}; border-radius: 5px; }}
QScrollBar:vertical {{ background: transparent; width: 9px; }}
QScrollBar::handle:vertical {{ background: {LINE}; border-radius: 4px; min-height: 30px; }}
QScrollBar:horizontal {{ background: transparent; height: 9px; }}
QScrollBar::handle:horizontal {{ background: {LINE}; border-radius: 4px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ width: 0; height: 0; background: none; }}
QScrollArea {{ border: 0; background: transparent; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QSplitter::handle {{ background: transparent; width: 12px; }}
"""

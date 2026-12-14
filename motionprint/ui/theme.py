LIGHT = dict(bg="#f4f6fa", card="#ffffff", text="#14213d", muted="#5b6478", border="#dbe1ec", accent="#0a5bd6",
             accent_text="#ffffff", side="#0b1f4d", side_text="#dfe7fa", alt="#f0f4fb", sel="#d6e4ff", input="#ffffff")
DARK = dict(bg="#10141c", card="#182030", text="#e6ecf8", muted="#9aa6bf", border="#2a3550", accent="#3b8bff",
            accent_text="#ffffff", side="#0a1020", side_text="#c9d5f2", alt="#1c2638", sel="#27406e", input="#121a29")


def stylesheet(name: str) -> str:
    c = DARK if name == "dark" else LIGHT
    return f"""
* {{ font-family: 'Segoe UI', 'Noto Sans', Arial; font-size: 10pt; }}
QMainWindow, QDialog, QWidget#page {{ background: {c['bg']}; color: {c['text']}; }}
QWidget {{ color: {c['text']}; }}
QLabel {{ background: transparent; }}
QLabel#h1 {{ font-size: 18pt; font-weight: 700; }}
QLabel#muted {{ color: {c['muted']}; }}
QFrame#card, QGroupBox {{ background: {c['card']}; border: 1px solid {c['border']}; border-radius: 8px; }}
QGroupBox {{ margin-top: 14px; padding: 10px; font-weight: 600; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 12px; padding: 0 4px; }}
QFrame#sidebar {{ background: {c['side']}; }}
QListWidget#nav {{ background: transparent; border: none; color: {c['side_text']}; outline: 0; }}
QListWidget#nav::item {{ padding: 10px 14px; border-radius: 6px; margin: 1px 8px; }}
QListWidget#nav::item:selected {{ background: {c['accent']}; color: white; }}
QListWidget#nav::item:hover:!selected {{ background: rgba(255,255,255,0.08); }}
QPushButton {{ background: {c['card']}; border: 1px solid {c['border']}; border-radius: 6px; padding: 6px 14px; }}
QPushButton:hover {{ border-color: {c['accent']}; }}
QPushButton:disabled {{ color: {c['muted']}; }}
QPushButton#primary {{ background: {c['accent']}; color: {c['accent_text']}; border: none; font-weight: 600; padding: 8px 18px; }}
QPushButton#primary:hover {{ background: #0849ad; }}
QPushButton#danger {{ color: #e04646; }}
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit, QDateEdit {{ background: {c['input']}; border: 1px solid {c['border']};
   border-radius: 5px; padding: 4px 6px; }}
QTableWidget, QTreeWidget, QListWidget {{ background: {c['card']}; alternate-background-color: {c['alt']}; border: 1px solid {c['border']};
   border-radius: 6px; gridline-color: {c['border']}; selection-background-color: {c['sel']}; selection-color: {c['text']}; }}
QHeaderView::section {{ background: {c['alt']}; border: none; border-bottom: 1px solid {c['border']}; padding: 6px; font-weight: 600; }}
QProgressBar {{ border: 1px solid {c['border']}; border-radius: 6px; text-align: center; background: {c['alt']}; height: 18px; }}
QProgressBar::chunk {{ background: {c['accent']}; border-radius: 5px; }}
QStatusBar {{ background: {c['card']}; border-top: 1px solid {c['border']}; }}
QScrollArea {{ border: none; background: transparent; }}
QTabWidget::pane {{ border: 1px solid {c['border']}; border-radius: 6px; }}
"""

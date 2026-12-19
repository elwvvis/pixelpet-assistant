STYLE = """
QFrame#card, QFrame#bubble {
    background: #fff9ef;
    border: 2px solid #d5ab87;
    border-radius: 20px;
}
QFrame#bubble { border-radius: 14px; }
QLabel, QTextEdit, QPushButton {
    font-family: 'Segoe UI';
    font-size: 15px;
    background: transparent;
    color: #442d27;
    border: none;
}
QTextEdit {
    selection-color: #331e1a;
    selection-background-color: #ffdaac;
}
QTextEdit#details {
    background: #faebdb;
    color: #693e2d;
    border-radius: 10px;
    padding: 8px 11px;
    font-size: 14px;
}
QTextEdit#questionInput {
    background: #fffdf9;
    color: #442d27;
    border: 1px solid #d5ab87;
    border-radius: 10px;
    padding: 7px 10px;
}
QTextEdit#questionInput:focus { border: 1px solid #a34b23; }
QPushButton:disabled, QPushButton#primary:disabled { background: #f0e5d9; color: #897262; }
QLabel#brand { font-size: 18px; font-weight: 700; }
QLabel#filename { font-size: 13px; color: #795c51; }
QLabel#badge {
    font-size: 12px;
    font-weight: 600;
    color: #922f50;
    background: #ffd9df;
    border-radius: 10px;
    padding: 3px 9px;
}
QLabel#question { font-size: 21px; font-weight: 700; }
QFrame#line { background: #eddcca; border: 0; }
QPushButton {
    font-weight: 600;
    border-radius: 11px;
    padding: 9px 16px;
    background: #f0dfce;
}
QPushButton:hover { background: #e6ceb8; }
QPushButton:pressed { background: #d9b795; }
QPushButton#primary {
    background: #f4c283;
    border: 1px solid #daa267;
    color: #482b19;
}
QPushButton#primary:hover { background: #ffcd8b; }
QPushButton#primary:pressed { background: #e9aa63; }
QPushButton#close {
    font-size: 21px;
    font-weight: 400;
    padding: 0 0 3px 0;
    background: #faebdb;
    border-radius: 14px;
}
QPushButton#close:hover { background: #ffd9df; }
QPushButton:focus, QPushButton#primary:focus { border: 2px solid #965330; }
QScrollBar:vertical { width: 7px; background: transparent; margin: 0; }
QScrollBar::handle:vertical { min-height: 28px; background: #e3c4a4; border-radius: 3px; }
QScrollBar::handle:vertical:hover { background: #c69367; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
"""

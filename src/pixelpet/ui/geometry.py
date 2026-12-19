from PySide6.QtCore import QPoint, QRect
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QWidget


def available(point: QPoint) -> QRect:
    screen = QGuiApplication.screenAt(point) or QGuiApplication.primaryScreen()
    return screen.availableGeometry()


def fit(point: QPoint, area: QRect, widget: QWidget) -> QPoint:
    return QPoint(
        max(area.left(), min(point.x(), area.right() + 1 - widget.width())),
        max(area.top(), min(point.y(), area.bottom() + 1 - widget.height())),
    )


def beside(widget: QWidget, pet: QWidget, *, above: bool = False) -> None:
    rect = pet.frameGeometry()
    center = rect.center()
    area = available(center)
    y = center.y() - widget.height() // 2
    x = center.x() - widget.width() // 2
    side = [
        QPoint(rect.left() - widget.width() - 6, y),
        QPoint(rect.right() + 6, y),
    ]
    vertical = [
        QPoint(x, rect.top() - widget.height() - 2),
        QPoint(x, rect.bottom() + 2),
    ]
    choices = vertical + side if above else side + vertical
    for point in choices:
        position = fit(point, area, widget)
        if not QRect(position, widget.size()).intersects(rect):
            widget.move(position)
            return
    widget.move(fit(choices[0], area, widget))

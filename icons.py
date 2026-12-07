# icons.py — минималистичные векторные иконки PhPlayer (рисуются кодом, без эмодзи и картинок)
import math
from PySide6.QtCore import Qt, QRectF, QPointF
from PySide6.QtGui import QPainter, QPixmap, QColor, QPen, QPainterPath, QIcon


def poly(pts, close=True):
    p = QPainterPath()
    p.moveTo(*pts[0])
    for q in pts[1:]:
        p.lineTo(*q)
    if close:
        p.closeSubpath()
    return p


def _stroke(p, c, w=1.8):
    pen = QPen(c, w)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)


def _fill(p, c):
    pen = QPen(c, 1.4)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(c)


def _line(p, x1, y1, x2, y2):
    p.drawLine(QPointF(x1, y1), QPointF(x2, y2))


def _dot(p, c, x, y, r=1.3):
    p.setPen(Qt.NoPen)
    p.setBrush(c)
    p.drawEllipse(QPointF(x, y), r, r)


_HEART = QPainterPath()
_HEART.moveTo(12, 20.5)
_HEART.cubicTo(5, 15, 2.5, 11.5, 2.5, 8.2)
_HEART.cubicTo(2.5, 5.2, 4.8, 3.2, 7.6, 3.2)
_HEART.cubicTo(9.6, 3.2, 11.1, 4.2, 12, 5.8)
_HEART.cubicTo(12.9, 4.2, 14.4, 3.2, 16.4, 3.2)
_HEART.cubicTo(19.2, 3.2, 21.5, 5.2, 21.5, 8.2)
_HEART.cubicTo(21.5, 11.5, 19, 15, 12, 20.5)
_HEART.closeSubpath()


def _star_path():
    pts = []
    for i in range(10):
        ang = math.radians(-90 + i * 36)
        r = 8.6 if i % 2 == 0 else 3.7
        pts.append((12.0 + r * math.cos(ang), 12.4 + r * math.sin(ang)))
    return poly(pts, True)


_STAR = _star_path()


def _play(p, c, w):
    _fill(p, c)
    p.drawPath(poly([(8, 5.5), (18.5, 12), (8, 18.5)]))


def _pause(p, c, w):
    _fill(p, c)
    p.drawRoundedRect(QRectF(6.6, 5.0, 3.5, 14.0), 0.6, 0.6)
    p.drawRoundedRect(QRectF(13.9, 5.0, 3.5, 14.0), 0.6, 0.6)


def _prev(p, c, w):
    _fill(p, c)
    p.drawPath(poly([(18.2, 5.5), (18.2, 18.5), (8.6, 12)]))
    p.drawRoundedRect(QRectF(5.2, 5.5, 2.3, 13), 0.5, 0.5)


def _next(p, c, w):
    _fill(p, c)
    p.drawPath(poly([(5.8, 5.5), (5.8, 18.5), (15.4, 12)]))
    p.drawRoundedRect(QRectF(16.5, 5.5, 2.3, 13), 0.5, 0.5)


def _shuffle(p, c, w):
    _stroke(p, c, w)
    a = QPainterPath()
    a.moveTo(3, 7)
    a.lineTo(7, 7)
    a.cubicTo(12, 7, 11, 17, 16, 17)
    a.lineTo(20, 17)
    p.drawPath(a)
    b = QPainterPath()
    b.moveTo(3, 17)
    b.lineTo(7, 17)
    b.cubicTo(12, 17, 11, 7, 16, 7)
    b.lineTo(20, 7)
    p.drawPath(b)
    p.drawPath(poly([(17.5, 14.5), (20, 17), (17.5, 19.5)], False))
    p.drawPath(poly([(17.5, 4.5), (20, 7), (17.5, 9.5)], False))


def _repeat(p, c, w):
    _stroke(p, c, w)
    a = QPainterPath()
    a.moveTo(4, 12)
    a.lineTo(4, 10.5)
    a.quadTo(4, 7, 7.5, 7)
    a.lineTo(19.5, 7)
    p.drawPath(a)
    p.drawPath(poly([(17, 4.5), (19.5, 7), (17, 9.5)], False))
    b = QPainterPath()
    b.moveTo(20, 12)
    b.lineTo(20, 13.5)
    b.quadTo(20, 17, 16.5, 17)
    b.lineTo(4.5, 17)
    p.drawPath(b)
    p.drawPath(poly([(7, 14.5), (4.5, 17), (7, 19.5)], False))


def _repeat1(p, c, w):
    _repeat(p, c, w)
    _stroke(p, c, 1.5)
    p.drawPath(poly([(10.8, 10.9), (12.3, 9.8), (12.3, 14.2)], False))


def _heart(p, c, w):
    _stroke(p, c, w)
    p.drawPath(_HEART)


def _heart_fill(p, c, w):
    _fill(p, c)
    p.drawPath(_HEART)


def _star(p, c, w):
    _stroke(p, c, w)
    p.drawPath(_STAR)


def _star_fill(p, c, w):
    _fill(p, c)
    p.drawPath(_STAR)


def _settings(p, c, w):
    p.setPen(Qt.NoPen)
    p.setBrush(c)
    path = QPainterPath()
    path.setFillRule(Qt.OddEvenFill)
    path.addEllipse(QPointF(12, 12), 6.2, 6.2)
    path.addEllipse(QPointF(12, 12), 2.9, 2.9)
    p.drawPath(path)
    pen = QPen(c, 2.5)
    pen.setCapStyle(Qt.FlatCap)
    p.setPen(pen)
    for i in range(8):
        ang = math.radians(i * 45)
        x1, y1 = 12.0 + 5.6 * math.cos(ang), 12.0 + 5.6 * math.sin(ang)
        x2, y2 = 12.0 + 8.9 * math.cos(ang), 12.0 + 8.9 * math.sin(ang)
        _line(p, x1, y1, x2, y2)


def _notes(p, c, w):
    _fill(p, c)
    p.drawEllipse(QPointF(7.2, 17.6), 2.7, 2.1)
    p.drawEllipse(QPointF(16.4, 16.2), 2.7, 2.1)
    _stroke(p, c, w)
    _line(p, 9.6, 17.2, 9.6, 6.2)
    _line(p, 18.8, 15.8, 18.8, 4.8)
    _fill(p, c)
    p.drawPath(poly([(9.4, 5.4), (19.0, 4.0), (19.0, 6.6), (9.4, 8.0)]))


def _speaker(p, c):
    _fill(p, c)
    p.drawPath(poly([(4, 9.5), (8, 9.5), (12.5, 5.5), (12.5, 18.5), (8, 14.5), (4, 14.5)]))


def _volume(p, c, w):
    _speaker(p, c)
    _stroke(p, c, w)
    for r in (4.2, 7.5):
        rect = QRectF(12.5 - r, 12 - r, 2 * r, 2 * r)
        a = QPainterPath()
        a.arcMoveTo(rect, -45)
        a.arcTo(rect, -45, 90)
        p.drawPath(a)


def _volume_off(p, c, w):
    _speaker(p, c)
    _stroke(p, c, w)
    _line(p, 16, 9.5, 21, 14.5)
    _line(p, 21, 9.5, 16, 14.5)


def _mini(p, c, w):
    _stroke(p, c, w)
    p.drawRoundedRect(QRectF(3.5, 5.5, 17, 13), 2.0, 2.0)
    _fill(p, c)
    p.drawRoundedRect(QRectF(12, 12, 6, 4), 0.8, 0.8)


def _folder(p, c, w):
    _stroke(p, c, w)
    p.drawPath(poly([(3.5, 6.5), (9.5, 6.5), (11.5, 9), (20.5, 9), (20.5, 18), (3.5, 18)]))


def _keyboard(p, c, w):
    _stroke(p, c, w)
    p.drawRoundedRect(QRectF(2.5, 6.5, 19, 11), 2.0, 2.0)
    for x in (7, 11, 15, 17.5):
        _dot(p, c, x, 10.3)
    _stroke(p, c, w)
    _line(p, 8, 14.2, 16, 14.2)


def _queue(p, c, w):
    _stroke(p, c, w)
    _line(p, 9, 7, 20, 7)
    _line(p, 9, 12, 20, 12)
    _line(p, 9, 17, 15, 17)
    for y in (7, 12, 17):
        _dot(p, c, 4.5, y, 1.4)


def _lyrics(p, c, w):
    _stroke(p, c, w)
    _line(p, 6, 7, 18, 7)
    _line(p, 4, 12, 20, 12)
    _line(p, 8, 17, 16, 17)


def _eq(p, c, w):
    _stroke(p, c, w)
    for x in (6, 12, 18):
        _line(p, x, 4, x, 20)
    for x, y in ((6, 15), (12, 8), (18, 13)):
        _dot(p, c, x, y, 2.4)


def _search(p, c, w):
    _stroke(p, c, w)
    p.drawEllipse(QPointF(10.5, 10.5), 6, 6)
    _line(p, 15, 15, 20, 20)


def _close(p, c, w):
    _stroke(p, c, w)
    _line(p, 6, 6, 18, 18)
    _line(p, 18, 6, 6, 18)


def _grid(p, c, w):
    _stroke(p, c, w)
    for x, y in ((4, 4), (13.5, 4), (4, 13.5), (13.5, 13.5)):
        p.drawRoundedRect(QRectF(x, y, 6.5, 6.5), 1.2, 1.2)


def _list(p, c, w):
    _stroke(p, c, w)
    for y in (6, 12, 18):
        _line(p, 4, y, 20, y)


def _sparkle(p, c, w):
    _fill(p, c)
    s = QPainterPath()
    s.moveTo(12, 3)
    s.quadTo(12, 12, 21, 12)
    s.quadTo(12, 12, 12, 21)
    s.quadTo(12, 12, 3, 12)
    s.quadTo(12, 12, 12, 3)
    p.drawPath(s)


def _back(p, c, w):
    _stroke(p, c, w)
    p.drawPath(poly([(14.5, 5.5), (8, 12), (14.5, 18.5)], False))


def _focus(p, c, w):
    _stroke(p, c, w)
    for pts in ([(4, 9), (4, 4), (9, 4)], [(15, 4), (20, 4), (20, 9)],
                [(20, 15), (20, 20), (15, 20)], [(9, 20), (4, 20), (4, 15)]):
        p.drawPath(poly(pts, False))


def _note(p, c, w):
    _fill(p, c)
    p.drawEllipse(QPointF(9, 17.5), 3.8, 3)
    _stroke(p, c, w)
    _line(p, 12.6, 17, 12.6, 5.5)
    f = QPainterPath()
    f.moveTo(12.6, 5.5)
    f.cubicTo(14.5, 8, 18, 8.2, 18, 12.5)
    p.drawPath(f)


def _disc(p, c, w):
    _stroke(p, c, w)
    p.drawEllipse(QPointF(12, 12), 8.5, 8.5)
    p.drawEllipse(QPointF(12, 12), 2.2, 2.2)
    rect = QRectF(6.5, 6.5, 11, 11)
    a = QPainterPath()
    a.arcMoveTo(rect, 110)
    a.arcTo(rect, 110, 55)
    p.drawPath(a)


def _font(p, c, w):
    _stroke(p, c, w)
    p.drawPath(poly([(4.5, 19), (12, 5), (19.5, 19)], False))
    _line(p, 7.8, 14, 16.2, 14)


def _plus(p, c, w):
    _stroke(p, c, w)
    _line(p, 12, 5, 12, 19)
    _line(p, 5, 12, 19, 12)


def _refresh(p, c, w):
    _stroke(p, c, w)
    rect = QRectF(4.5, 4.5, 15, 15)
    a = QPainterPath()
    a.arcMoveTo(rect, -25)
    a.arcTo(rect, -25, -290)
    p.drawPath(a)
    p.drawPath(poly([(17.3, 3.2), (17.3, 6.7), (13.8, 6.7)], False))


def _check(p, c, w):
    _stroke(p, c, w)
    p.drawPath(poly([(4.5, 12.8), (9.8, 18), (19.5, 6.5)], False))

def _edit(p, c, w):
    _stroke(p, c, w)
    p.drawPath(poly([(15.5, 5), (19, 8.5), (8.5, 19), (4.5, 19.5), (5, 15.5)]))
    _line(p, 13, 7.5, 16.5, 11)

def _cassette(p, c, w):
    _stroke(p, c, w)
    p.drawRoundedRect(QRectF(2.5, 5.5, 19, 13), 1.8, 1.8)
    _line(p, 2.5, 8.8, 21.5, 8.8)
    p.drawEllipse(QPointF(8.3, 13.6), 2.1, 2.1)
    p.drawEllipse(QPointF(15.7, 13.6), 2.1, 2.1)
    _line(p, 10.4, 13.6, 13.6, 13.6)


def _tv_expand(p, c, w):
    _stroke(p, c, w)
    p.drawPath(poly([(14, 4.5), (19.5, 4.5), (19.5, 10)], False))
    _line(p, 19.2, 4.8, 13.5, 10.5)
    p.drawPath(poly([(10, 19.5), (4.5, 19.5), (4.5, 14)], False))
    _line(p, 4.8, 19.2, 10.5, 13.5)


def _tv_shrink(p, c, w):
    _stroke(p, c, w)
    p.drawPath(poly([(13.5, 5), (13.5, 10.5), (19, 10.5)], False))
    _line(p, 19.5, 4.5, 13.8, 10.2)
    p.drawPath(poly([(10.5, 19), (10.5, 13.5), (5, 13.5)], False))
    _line(p, 4.5, 19.5, 10.2, 13.8)


def _link(p, c, w):
    _stroke(p, c, w)
    a = QPainterPath()
    a.moveTo(10.2, 13.8)
    a.lineTo(8.1, 15.9)
    a.arcTo(QRectF(4.2, 12.0, 7.8, 7.8), 225, 180)
    a.lineTo(13.8, 14.2)
    p.drawPath(a)
    b = QPainterPath()
    b.moveTo(13.8, 10.2)
    b.lineTo(15.9, 8.1)
    b.arcTo(QRectF(12.0, 4.2, 7.8, 7.8), 45, 180)
    b.lineTo(10.2, 9.8)
    p.drawPath(b)
    _line(p, 9.5, 14.5, 14.5, 9.5)

def _tv_169(p, c, w):
    _stroke(p, c, w)
    p.drawRoundedRect(QRectF(2.5, 5.5, 19, 11.5), 2.0, 2.0)
    _line(p, 12, 17, 12, 20)
    _line(p, 8, 20, 16, 20)


def _tv_43(p, c, w):
    _stroke(p, c, w)
    p.drawRoundedRect(QRectF(4, 4.5, 16, 13), 2.0, 2.0)
    _line(p, 12, 17.5, 12, 20)
    _line(p, 8, 20, 16, 20)

ICONS = {
    'play': _play, 'pause': _pause, 'prev': _prev, 'next': _next, 'shuffle': _shuffle,
    'repeat': _repeat, 'repeat1': _repeat1, 'heart': _heart, 'heart_fill': _heart_fill,
    'star': _star, 'star_fill': _star_fill, 'settings': _settings, 'notes': _notes,
    'volume': _volume, 'volume_off': _volume_off, 'mini': _mini, 'folder': _folder,
    'keyboard': _keyboard, 'queue': _queue, 'lyrics': _lyrics, 'eq': _eq, 'search': _search,
    'close': _close, 'grid': _grid, 'list': _list, 'sparkle': _sparkle, 'back': _back,
    'focus': _focus, 'note': _note, 'disc': _disc, 'plus': _plus, 'font': _font,
    'refresh': _refresh, 'check': _check, 'edit': _edit,
    'cassette': _cassette, 'tv_expand': _tv_expand, 'tv_shrink': _tv_shrink, 'link': _link,
    'tv_169': _tv_169, 'tv_43': _tv_43,
}


def paint_icon(p, name, rect, color, width=1.8):
    fn = ICONS.get(name)
    if fn is None:
        return
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    p.translate(rect.x(), rect.y())
    s = min(rect.width(), rect.height()) / 24.0
    p.scale(s, s)
    fn(p, QColor(color), width)
    p.restore()


def make_icon(name, color='#ffffff', size=96):
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    paint_icon(p, name, QRectF(0, 0, size, size), QColor(color), 1.9)
    p.end()
    return QIcon(pm)

# theme.py — цвет программы и full-black тема.
# Состояние читается из state.json при импорте (как язык), поэтому смена цвета применяется перезапуском.
# Для Purple без full black модуль ничего не меняет: фиолетовая тема остаётся ровно такой, как была.
import json
import re

from PySide6.QtGui import QColor

import i18n

PURPLE = '#8469b8'
NAMES = ('Purple', 'Pink', 'Red', 'Blue', 'Cyan', 'Green', 'Yellow', 'Orange', 'Custom')
_HUES = {'Pink': 325, 'Red': 355, 'Blue': 215, 'Cyan': 186, 'Green': 140, 'Yellow': 48, 'Orange': 24}
_PURPLE_H, _PURPLE_S = None, None


def _read():
    try:
        with open(i18n.STATE_FILE, encoding='utf-8') as f:
            d = json.load(f).get('theme', {})
    except Exception:
        d = {}
    name = d.get('name', 'Purple')
    cu = d.get('custom', PURPLE)
    return {'name': name if name in NAMES else 'Purple',
            'custom': cu if QColor(str(cu)).isValid() else PURPLE,
            'black': bool(d.get('black', False))}


_st = _read()


def state():
    return dict(_st)


def set_state(name=None, custom=None, black=None):
    """Возвращает True, если что-то изменилось."""
    old = dict(_st)
    if name in NAMES:
        _st['name'] = name
    if custom is not None and QColor(str(custom)).isValid():
        _st['custom'] = QColor(str(custom)).name()
    if black is not None:
        _st['black'] = bool(black)
    return old != _st


def black():
    return _st['black']


def base():
    n = _st['name']
    if n == 'Purple':
        return QColor(PURPLE)
    if n == 'Custom':
        return QColor(_st['custom'])
    return QColor.fromHsvF(_HUES[n] / 360.0, 0.50, 0.76)


def is_default():
    return base().name() == QColor(PURPLE).name() and not _st['black']


_pc = QColor(PURPLE)
_PURPLE_H, _PURPLE_S = _pc.hsvHueF(), _pc.hsvSaturationF()


def tint(c):
    """Фиолетовый оттенок интерфейса -> оттенок выбранного цвета (для Purple возвращает как есть)."""
    c = QColor(c)
    b = base()
    if b.name() == _pc.name():
        return c
    h, s, v, a = c.getHsvF()
    if h < 0:
        return c
    hb = b.hsvHueF()
    if hb >= 0:
        h = (h + (hb - _PURPLE_H)) % 1.0
    s = max(0.0, min(1.0, s * (b.hsvSaturationF() / _PURPLE_S)))
    return QColor.fromHsvF(h, s, v, a)


def dark(r, g, b, a=255):
    """Тёмная заливка панелей: в full black — чистый чёрный."""
    return QColor(0, 0, 0, a) if _st['black'] else QColor(r, g, b, a)


def rgba(r, g, b, a):
    c = tint(QColor(r, g, b))
    return f'rgba({c.red()},{c.green()},{c.blue()},{a})'


# ---------------------------------------------------------------- перекраска таблиц стилей
_HEX = re.compile(r'#([0-9a-fA-F]{6})\b')
_RGBA = re.compile(r'rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*(,\s*[\d.]+\s*)?\)')


def _purple_hue(c):
    h, s, v, _ = c.getHsvF()
    return h >= 0 and s >= 0.12 and 240 <= h * 360 <= 285


def _conv(c):
    if not _purple_hue(c):
        return c
    if _st['black'] and c.valueF() <= 0.15:
        v = 0.0 if c.valueF() <= 0.09 else c.valueF() * 0.55
        return QColor.fromHsvF(0, 0, v)
    return tint(c)


def recolor(text):
    if not isinstance(text, str) or not text:
        return text

    def hx(m):
        c = _conv(QColor('#' + m.group(1)))
        return c.name()

    def rg(m):
        r, g, b = int(m.group(1)), int(m.group(2)), int(m.group(3))
        c = _conv(QColor(r, g, b))
        tail = m.group(4) or ''
        return f'rgba({c.red()},{c.green()},{c.blue()}{tail})' if tail else f'rgb({c.red()},{c.green()},{c.blue()})'
    return _RGBA.sub(rg, _HEX.sub(hx, text))


def install():
    """Подмена setStyleSheet — только если тема не стандартная."""
    if is_default():
        return
    from PySide6.QtWidgets import QWidget, QApplication
    ow, oa = QWidget.setStyleSheet, QApplication.setStyleSheet

    def sw(self, s):
        ow(self, recolor(s))

    def sa(self, s):
        oa(self, recolor(s))
    QWidget.setStyleSheet = sw
    QApplication.setStyleSheet = sa


install()

import os
import webbrowser
from urllib.parse import quote_plus
import math
import time
import random
import numpy as np

from PySide6.QtCore import Qt, QTimer, QRectF, QPointF, QRect, QLineF, QEasingCurve, Signal, QEvent
from PySide6.QtGui import (QPainter, QPixmap, QImage, QColor, QFont, QFontMetrics, QPainterPath, QPainterPathStroker, QLinearGradient,
                           QRadialGradient, QConicalGradient, QPen, QCursor, QTextCursor, QTextBlockFormat,
                           QShortcut, QKeySequence)
from PySide6.QtWidgets import (QWidget, QAbstractButton, QScrollArea, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QTextEdit, QStackedWidget, QVBoxLayout, QHBoxLayout, QSlider,
                               QCheckBox, QComboBox, QPushButton, QMenu, QFrame, QGraphicsDropShadowEffect,
                               QScrollBar, QStyle, QStyleOptionButton, QStyleOptionSlider, QApplication,
                               QMessageBox)

from icons import paint_icon, make_icon, poly
import i18n
from i18n import tr

FONT = 'Segoe UI'
DEFAULT_ACCENT = '#8469b8'
FAV_DIR = '__favs__'
PITCH_SNAP = 2.5  # «магнит» фейдера скорости к нулю, в процентах

BG_MAIN = QColor('#08070b')
BG_SIDE = QColor('#0a090e')
COL_TEXT = QColor('#e6e1f0')
COL_SUB = QColor('#90899e')
COL_DIM = QColor('#5c5669')


# ---------------------------------------------------------------- вспомогательное
def lerp(a, b, t):
    return a + (b - a) * t


def lerp_color(c1, c2, t):
    return QColor(int(lerp(c1.red(), c2.red(), t)), int(lerp(c1.green(), c2.green(), t)),
                  int(lerp(c1.blue(), c2.blue(), t)), int(lerp(c1.alpha(), c2.alpha(), t)))


def with_alpha(c, a):
    x = QColor(c)
    x.setAlpha(int(max(0, min(255, a))))
    return x


def plural_ru(n, one, few, many):
    n = abs(int(n))
    m10, m100 = n % 10, n % 100
    if m10 == 1 and m100 != 11:
        return f'{n} {one}'
    if 2 <= m10 <= 4 and not (12 <= m100 <= 14):
        return f'{n} {few}'
    return f'{n} {many}'


def plural_tracks(n):
    if i18n.LANG == 'en':
        return f"{int(n)} track" + ('' if int(n) == 1 else 's')
    return plural_ru(n, 'трек', 'трека', 'треков')


def plural_folders(n):
    if i18n.LANG == 'en':
        return f"{int(n)} folder" + ('' if int(n) == 1 else 's')
    return plural_ru(n, 'папка', 'папки', 'папок')


class CheckBox(QCheckBox):
    """QCheckBox с видимой галочкой в квадратике (рисуется поверх стиля)."""

    def paintEvent(self, e):
        super().paintEvent(e)
        if not self.isChecked():
            return
        opt = QStyleOptionButton()
        self.initStyleOption(opt)
        r = self.style().subElementRect(QStyle.SE_CheckBoxIndicator, opt, self)
        if r.width() < 8:
            r = QRect(0, (self.height() - 15) // 2, 15, 15)
        p = QPainter(self)
        paint_icon(p, 'check', QRectF(r).adjusted(1.0, 1.0, -1.0, -1.0), QColor('#ffffff'), 3.4)
        p.end()


def apply_soft_text(widget, color=QColor(174, 158, 214, 92), blur=6.5):
    eff = QGraphicsDropShadowEffect(widget)
    eff.setBlurRadius(blur)
    eff.setOffset(0.0, 0.0)
    eff.setColor(color)
    widget.setGraphicsEffect(eff)


def draw_glow_text(p, rect, flags, text, color, glow_col=None, spread=1.3, glow_alpha=32):
    if not text:
        return
    p.save()
    p.setRenderHint(QPainter.TextAntialiasing, True)
    base_col = QColor(color)
    if glow_alpha > 0 and spread > 0:
        gc = with_alpha(glow_col if glow_col is not None else base_col, glow_alpha * 1.15)
        p.setPen(gc)
        d = spread * 0.85
        for dx, dy in ((-d, -d), (d, -d), (-d, d), (d, d)):
            p.drawText(rect.translated(dx, dy), flags, text)
    p.setPen(with_alpha(base_col, int(base_col.alpha() * 0.96)))
    p.drawText(rect, flags, text)
    p.restore()


def draw_glow_icon(p, name, rect, color, glow_col=None, spread=1.4, width=1.8):
    gc = with_alpha(glow_col if glow_col is not None else color, 42)
    for dx, dy in ((-spread, 0), (spread, 0), (0, -spread), (0, spread)):
        paint_icon(p, name, rect.translated(dx, dy), gc, width=width + 0.5)
    paint_icon(p, name, rect, color, width=width)


class Anim:
    def __init__(self, owner, key, start, end, ms, curve, on_value, on_done):
        self.owner, self.key = owner, key
        self.start, self.end = float(start), float(end)
        self.dur = max(0.001, ms / 1000.0)
        self.curve = QEasingCurve(curve)
        self.on_value, self.on_done = on_value, on_done
        self.t0 = time.perf_counter()
        self.dead = False

    def step(self, now):
        if self.dead:
            return False
        t = min(1.0, (now - self.t0) / self.dur)
        v = self.start + (self.end - self.start) * self.curve.valueForProgress(t)
        try:
            if self.on_value:
                self.on_value(v)
            if t >= 1.0:
                if self.on_done:
                    self.on_done()
                return False
        except RuntimeError:
            return False
        return True


class Clock:
    """Единые часы: анимации и кадры тикают на частоте монитора, сами подстраиваются под нагрузку."""

    def __init__(self):
        self.timer = QTimer()
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.timeout.connect(self._tick)
        self.anims = []
        self.hook = None
        self.base = 1000.0 / 60
        self.slow = 1.0
        self.cost = 0.0
        self.cur = 0
        self.last = time.perf_counter()
        self.tps = 0.0
        self.pps = 0.0
        self.paint_acc = 0.0
        self._pc = 0
        self._pt = self.last

    def set_hz(self, hz):
        self.base = 1000.0 / max(30.0, min(360.0, float(hz or 60.0)))

    def add(self, a):
        self.anims.append(a)
        self.kick()

    def kick(self):
        target = int(round(self.base))
        if not self.timer.isActive():
            self.last = time.perf_counter()
            self.cur = target
            self.timer.start(self.cur)
        elif self.cur > target:
            self.cur = target
            self.timer.setInterval(self.cur)

    def note_paint(self, ms):
        self.paint_acc += ms
        self._pc += 1

    def _tick(self):
        now = time.perf_counter()
        dt = max(1e-4, min(0.05, now - self.last))
        self.last = now
        self.tps += (1.0 / dt - self.tps) * 0.1
        if now - self._pt >= 1.0:
            self.pps = self._pc / (now - self._pt)
            self._pc, self._pt = 0, now
        self.cost += (self.paint_acc - self.cost) * 0.2
        self.paint_acc = 0.0
        late = dt * 1000.0 > self.cur * 1.8 + 4.0
        self.slow = min(self.slow * 1.08, 2.5) if late else max(1.0, self.slow * 0.94)
        cur, self.anims = self.anims, []
        for a in cur:
            if a.step(now):
                self.anims.append(a)
        busy = bool(self.anims)
        if self.hook is not None:
            try:
                busy = bool(self.hook(dt)) or busy
            except RuntimeError:
                self.hook = None
        want = 33.0
        if busy:
            want = min(33.0, max(self.base, self.base * self.slow, self.cost * 1.15))
        if abs(want - self.cur) >= 1:
            self.cur = int(round(want))
            self.timer.setInterval(self.cur)
        if not self.anims and self.hook is None:
            self.timer.stop()


_CLOCK = None


def clock():
    global _CLOCK
    if _CLOCK is None:
        _CLOCK = Clock()
    return _CLOCK


def animate(owner, key, start, end, ms, curve=QEasingCurve.OutCubic, on_value=None, on_done=None):
    anims = owner.__dict__.setdefault('_anims', {})
    old = anims.get(key)
    if old is not None:
        old.dead = True
    a = Anim(owner, key, start, end, ms, curve, on_value, on_done)
    anims[key] = a
    clock().add(a)
    return a


def square_thumb(pix, size):
    if pix is None or pix.isNull():
        return None
    s = pix.scaled(size, size, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    return s.copy((s.width() - size) // 2, (s.height() - size) // 2, size, size)


# ---------------------------------------------------------------- процедурный гранж / визуальный мусор
_GRAIN_TILE = None
_TEX_FILL_CACHE = {}
_TORN_PATH_CACHE = {}


def _blur_tile(a):
    return (
        a * 0.28 +
        (np.roll(a, 1, 0) + np.roll(a, -1, 0) + np.roll(a, 1, 1) + np.roll(a, -1, 1)) * 0.12 +
        (np.roll(np.roll(a, 1, 0), 1, 1) + np.roll(np.roll(a, 1, 0), -1, 1) +
         np.roll(np.roll(a, -1, 0), 1, 1) + np.roll(np.roll(a, -1, 0), -1, 1)) * 0.06
    )


def _make_grain_tile(size=320):
    global _GRAIN_TILE
    if _GRAIN_TILE is not None:
        return _GRAIN_TILE
    rng = np.random.default_rng(727)
    # мягкое органическое плёночное зерно (бесшовное сглаживание, без ряби)
    fine = rng.normal(0.0, 1.0, (size, size)).astype(np.float32)
    soft = _blur_tile(_blur_tile(fine))
    grain = soft * 0.72 + fine * 0.28
    arr = np.zeros((size, size, 4), dtype=np.uint8)
    pos = grain > 0.32
    neg = grain < -0.32
    arr[pos, 0] = 216
    arr[pos, 1] = 210
    arr[pos, 2] = 228
    arr[pos, 3] = np.clip((grain[pos] - 0.32) * 8.5, 2, 10).astype(np.uint8)
    arr[neg, 0] = 6
    arr[neg, 1] = 5
    arr[neg, 2] = 10
    arr[neg, 3] = np.clip((-grain[neg] - 0.32) * 10.5, 3, 13).astype(np.uint8)
    # редкие мягкие пылинки бумаги
    dust_y = rng.integers(0, size, size=68)
    dust_x = rng.integers(0, size, size=68)
    arr[dust_y, dust_x, 0] = 226
    arr[dust_y, dust_x, 1] = 220
    arr[dust_y, dust_x, 2] = 236
    arr[dust_y, dust_x, 3] = rng.integers(10, 26, size=68, dtype=np.uint8)
    for _ in range(10):
        cy = int(rng.integers(1, size - 2))
        cx = int(rng.integers(1, size - 2))
        a = int(rng.integers(12, 26))
        arr[cy:cy + 2, cx:cx + 2, :3] = (218, 212, 228)
        arr[cy:cy + 2, cx:cx + 2, 3] = a
    buf = arr.tobytes()
    img = QImage(buf, size, size, size * 4, QImage.Format_RGBA8888)
    _GRAIN_TILE = QPixmap.fromImage(img)
    return _GRAIN_TILE


def make_grunge_frame(w, h):
    w, h = max(1, int(w)), max(1, int(h))
    pm = QPixmap(w, h)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    tile = _make_grain_tile()
    p.setOpacity(0.76)
    p.drawTiledPixmap(0, 0, w, h, tile)
    p.setOpacity(1.0)

    # неравномерно распределённые локальные зоны микроцарапин и потёртостей плёнки
    rng = np.random.default_rng(1997)
    zones = [
        (w * 0.08, h * 0.14), (w * 0.91, h * 0.22), (w * 0.15, h * 0.84),
        (w * 0.86, h * 0.80), (w * 0.56, h * 0.11), (w * 0.34, h * 0.68),
    ]
    for zx, zy in zones:
        # мягкое локальное пятно потёртости эмульсии
        sr = float(rng.uniform(34, 96))
        sg = QRadialGradient(zx, zy, sr)
        sg.setColorAt(0.0, QColor(206, 198, 222, int(rng.integers(5, 12))))
        sg.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.fillRect(QRectF(zx - sr, zy - sr, sr * 2, sr * 2), sg)
        # кластер из 2–4 тонких изогнутых микроцарапин
        for _ in range(int(rng.integers(2, 5))):
            x1 = zx + float(rng.uniform(-75, 75))
            y1 = zy + float(rng.uniform(-65, 65))
            ang = float(rng.uniform(-math.pi, math.pi))
            ln = float(rng.uniform(14, 62))
            x2 = x1 + math.cos(ang) * ln
            y2 = y1 + math.sin(ang) * ln
            cx = (x1 + x2) * 0.5 + float(rng.uniform(-5.5, 5.5))
            cy = (y1 + y2) * 0.5 + float(rng.uniform(-5.5, 5.5))
            path = QPainterPath(QPointF(x1, y1))
            path.quadTo(QPointF(cx, cy), QPointF(x2, y2))
            light = bool(rng.random() > 0.32)
            col = QColor(226, 220, 238, int(rng.integers(9, 22))) if light else QColor(6, 5, 10, int(rng.integers(14, 28)))
            p.setPen(QPen(col, float(rng.uniform(0.45, 0.85))))
            p.setBrush(Qt.NoBrush)
            p.drawPath(path)

    # 3 едва заметные вертикальные плёночные «нитки»
    for _ in range(3):
        lx = float(rng.uniform(w * 0.08, w * 0.92))
        y1 = float(rng.uniform(0, h * 0.65))
        y2 = y1 + float(rng.uniform(45, 140))
        p.setPen(QPen(QColor(222, 216, 234, int(rng.integers(7, 15))), 0.55))
        p.drawLine(QPointF(lx, y1), QPointF(lx + float(rng.uniform(-1.5, 1.5)), y2))

    # мягкая виньетка по периметру
    vg = QRadialGradient(w * 0.5, h * 0.5, max(w, h) * 0.74)
    vg.setColorAt(0.0, QColor(0, 0, 0, 0))
    vg.setColorAt(0.74, QColor(0, 0, 0, 20))
    vg.setColorAt(1.0, QColor(0, 0, 0, 106))
    p.fillRect(0, 0, w, h, vg)
    p.setPen(QPen(QColor(215, 208, 230, 14), 1))
    p.setBrush(Qt.NoBrush)
    p.drawRect(QRectF(0.5, 0.5, w - 1, h - 1))
    p.end()
    return pm


def _torn_photo_path(rect, seed=1, roughness=1.0):
    key = (round(rect.x(), 1), round(rect.y(), 1), round(rect.width(), 1),
           round(rect.height(), 1), int(seed), round(roughness, 2))
    cached = _TORN_PATH_CACHE.get(key)
    if cached is not None:
        return cached
    if len(_TORN_PATH_CACHE) > 256:
        _TORN_PATH_CACHE.clear()
    rng = np.random.default_rng(int(seed) & 0xffffffff)
    x0, y0, w, h = rect.x(), rect.y(), rect.width(), rect.height()
    x1, y1 = x0 + w, y0 + h
    step = max(4.0, min(6.5, min(w, h) / 28.0))
    k = max(0.35, min(1.5, float(roughness)))
    # мягко помятые и выщербленные кромки строго внутри rect (pixel-perfect габариты)
    pts = []

    def edge_points(ax, ay, bx, by, nx, ny):
        dist = math.hypot(bx - ax, by - ay)
        n = max(6, int(round(dist / step)))
        ph1, ph2 = float(rng.uniform(0, 6.28)), float(rng.uniform(0, 6.28))
        out = []
        for i in range(n):
            t = i / float(n)
            # уголки чуть сильнее скруглены/потёрты
            corner = max(0.0, 1.0 - min(t, 1.0 - t) * 14.0)
            wave = (0.45 * math.sin(t * 15.0 + ph1) + 0.30 * math.sin(t * 37.0 + ph2) + 0.75)
            jitter = float(rng.uniform(0.0, 0.65))
            notch = float(rng.uniform(0.8, 1.65)) if (0.06 < t < 0.94 and rng.random() < 0.085) else 0.0
            inset = (0.35 + wave * 0.45 + jitter + notch + corner * 1.15) * k
            out.append(QPointF(ax + (bx - ax) * t + nx * inset,
                               ay + (by - ay) * t + ny * inset))
        return out

    pts += edge_points(x0, y0, x1, y0, 0.0, 1.0)
    pts += edge_points(x1, y0, x1, y1, -1.0, 0.0)
    pts += edge_points(x1, y1, x0, y1, 0.0, -1.0)
    pts += edge_points(x0, y1, x0, y0, 1.0, 0.0)
    path = QPainterPath(pts[0])
    for pt in pts[1:]:
        path.lineTo(pt)
    path.closeSubpath()
    _TORN_PATH_CACHE[key] = path
    return path


def _paint_cover_grain(p, rect, strength=1.0):
    tile = _make_grain_tile()
    p.save()
    # лёгкое аналоговое выцветание теней + тёплая пыльная вуаль
    p.fillRect(rect, QColor(28, 22, 36, int(24 * strength)))
    p.fillRect(rect, QColor(226, 214, 200, int(12 * strength)))
    p.setOpacity(0.56 * strength)
    p.drawTiledPixmap(rect.toRect(), tile)
    p.setOpacity(1.0)
    # мягкие потёртости по углам
    r_cor = max(rect.width(), rect.height()) * 0.34
    for cx, cy, al in (
        (rect.left(), rect.top(), int(22 * strength)),
        (rect.right(), rect.top(), int(16 * strength)),
        (rect.left(), rect.bottom(), int(18 * strength)),
        (rect.right(), rect.bottom(), int(24 * strength)),
    ):
        cg = QRadialGradient(cx, cy, r_cor)
        cg.setColorAt(0.0, QColor(218, 208, 224, al))
        cg.setColorAt(0.5, QColor(18, 14, 24, int(28 * strength)))
        cg.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.fillRect(rect, cg)
    # тёмная виньетка старой фотокарточки
    cx, cy = rect.center().x(), rect.center().y()
    g = QRadialGradient(cx, cy, max(rect.width(), rect.height()) * 0.68)
    g.setColorAt(0.0, QColor(0, 0, 0, 0))
    g.setColorAt(0.62, QColor(0, 0, 0, int(24 * strength)))
    g.setColorAt(0.86, QColor(6, 4, 10, int(76 * strength)))
    g.setColorAt(1.0, QColor(4, 3, 7, int(138 * strength)))
    p.fillRect(rect, g)
    p.restore()


_COVER_FX_CACHE = {}


def _vintage_cover_pm(pix, w, h, dpr=1.0, seed=1, strength=1.0, roughness=1.0, frayed=True):
    dpr = max(1.0, float(dpr))
    pw, ph = max(8, int(round(w * dpr))), max(8, int(round(h * dpr)))
    ck = pix.cacheKey() if (pix is not None and not pix.isNull()) else 0
    key = (ck, pw, ph, int(seed), round(float(strength), 2), round(float(roughness), 2), bool(frayed))
    cached = _COVER_FX_CACHE.get(key)
    if cached is not None:
        return cached
    if len(_COVER_FX_CACHE) >= 256:
        del _COVER_FX_CACHE[next(iter(_COVER_FX_CACHE))]

    if ck:
        sc = pix.scaled(pw, ph, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        sx, sy = (sc.width() - pw) // 2, (sc.height() - ph) // 2
        img = sc.copy(sx, sy, pw, ph).toImage().convertToFormat(QImage.Format_RGBA8888)
        bpl_px = img.bytesPerLine() // 4
        arr = np.frombuffer(img.constBits(), dtype=np.uint8).reshape((ph, bpl_px, 4))[:, :pw, :].astype(np.float32)
    else:
        arr = np.empty((ph, pw, 4), dtype=np.float32)
        arr[:, :, :3] = (16.0, 13.0, 22.0)
        arr[:, :, 3] = 255.0

    rng = np.random.default_rng((int(seed) * 131 + 17) & 0xffffffff)
    # неоднородная карта выцветания и потёртостей эмульсии
    gh, gw = max(4, ph // 14 + 2), max(4, pw // 14 + 2)
    coarse = rng.random((gh, gw), dtype=np.float32)
    for _ in range(2):
        coarse = (coarse + np.roll(coarse, 1, 0) + np.roll(coarse, -1, 0) +
                  np.roll(coarse, 1, 1) + np.roll(coarse, -1, 1)) * 0.2
    ys = np.linspace(0.0, gh - 1.001, ph, dtype=np.float32)
    xs = np.linspace(0.0, gw - 1.001, pw, dtype=np.float32)
    yi = np.minimum(ys.astype(np.int32), gh - 2)
    xi = np.minimum(xs.astype(np.int32), gw - 2)
    yf = (ys - yi)[:, None]
    xf = (xs - xi)[None, :]
    blotch = (
        (coarse[yi[:, None], xi[None, :]] * (1.0 - xf) + coarse[yi[:, None], xi[None, :] + 1] * xf) * (1.0 - yf) +
        (coarse[yi[:, None] + 1, xi[None, :]] * (1.0 - xf) + coarse[yi[:, None] + 1, xi[None, :] + 1] * xf) * yf
    )

    # аналоговая обработка самой обложки: выцветание, мягкий подъём чёрного, пыльные пятна, зерно, виньетка
    rgb = arr[:, :, :3]
    lum = rgb[:, :, 0:1] * 0.299 + rgb[:, :, 1:2] * 0.587 + rgb[:, :, 2:3] * 0.114
    desat = min(0.45, 0.28 * strength)
    rgb = rgb * (1.0 - desat) + lum * desat
    rgb = rgb * (1.0 - 0.14 * strength) + np.array([15.0, 12.0, 19.0], dtype=np.float32) * strength
    fade = np.clip((blotch - 0.48) * 1.65, 0.0, 1.0)[:, :, None] * (0.26 * strength)
    rgb = rgb * (1.0 - fade) + np.array([202.0, 192.0, 210.0], dtype=np.float32) * fade
    g = rng.normal(0.0, 1.0, (ph, pw)).astype(np.float32)
    g = g * 0.52 + (np.roll(g, 1, 0) + np.roll(g, -1, 0) + np.roll(g, 1, 1) + np.roll(g, -1, 1)) * 0.12
    rgb = rgb + g[:, :, None] * (9.0 * strength)

    yy = np.linspace(-1.0, 1.0, ph, dtype=np.float32)[:, None]
    xx = np.linspace(-1.0, 1.0, pw, dtype=np.float32)[None, :]
    r2 = np.sqrt(xx * xx + yy * yy)
    vig = np.clip(1.0 - np.clip((r2 - 0.50) / 0.92, 0.0, 1.0) ** 1.5 * (0.54 * strength), 0.34, 1.0)
    rgb = rgb * vig[:, :, None]

    # раскрошившиеся рваные края без какой-либо белой обводки
    alpha = arr[:, :, 3] / 255.0
    if frayed:
        k = max(0.35, min(1.5, float(roughness))) * dpr
        tx = np.linspace(0.0, 1.0, pw, dtype=np.float32)
        ty = np.linspace(0.0, 1.0, ph, dtype=np.float32)

        def _edge(t_arr, s_off):
            e = (1.0 + 0.85 * np.sin(t_arr * 17.0 + seed + s_off) +
                 0.55 * np.sin(t_arr * 43.0 + seed * 1.7 + s_off) +
                 rng.uniform(0.0, 0.95, len(t_arr)).astype(np.float32))
            notch_m = (t_arr > 0.05) & (t_arr < 0.95) & (rng.random(len(t_arr)) < 0.028)
            if notch_m.any():
                n_arr = np.where(notch_m, rng.uniform(1.4, 3.2, len(t_arr)).astype(np.float32), 0.0)
                e = e + (n_arr + np.roll(n_arr, 1) * 0.65 + np.roll(n_arr, -1) * 0.65)
            return e * k

        et = _edge(tx, 0.1)[None, :]
        eb = _edge(tx, 1.9)[None, :]
        el = _edge(ty, 3.3)[:, None]
        er = _edge(ty, 5.1)[:, None]
        py = np.arange(ph, dtype=np.float32)[:, None]
        px = np.arange(pw, dtype=np.float32)[None, :]
        crumb = (blotch - 0.45) * (1.8 * k) + g * (0.65 * k)
        soft = max(1.6, 2.4 * k)
        em = (np.clip((py - et + crumb) / soft, 0.0, 1.0) *
              np.clip(((ph - 1.0 - py) - eb + crumb) / soft, 0.0, 1.0) *
              np.clip((px - el + crumb) / soft, 0.0, 1.0) *
              np.clip(((pw - 1.0 - px) - er + crumb) / soft, 0.0, 1.0))
        rgb = rgb * (0.74 + 0.26 * em[:, :, None])
        alpha = alpha * em

    out = np.empty((ph, pw, 4), dtype=np.uint8)
    out[:, :, :3] = np.clip(rgb, 0.0, 255.0).astype(np.uint8)
    out[:, :, 3] = np.clip(alpha * 255.0, 0.0, 255.0).astype(np.uint8)
    buf = out.tobytes()
    pm = QPixmap.fromImage(QImage(buf, pw, ph, pw * 4, QImage.Format_RGBA8888))
    pm.setDevicePixelRatio(dpr)

    # локальные микроцарапины и пылинки строго поверх обложки (SourceAtop не вылезает за рваные края)
    qp = QPainter(pm)
    qp.setRenderHint(QPainter.Antialiasing)
    qp.setCompositionMode(QPainter.CompositionMode_SourceAtop)
    for _ in range(3):
        x1 = float(rng.uniform(0.08, 0.92)) * w
        y1 = float(rng.uniform(0.08, 0.92)) * h
        ang = float(rng.uniform(-math.pi, math.pi))
        ln = float(rng.uniform(0.06, 0.22)) * min(w, h)
        qp.setPen(QPen(QColor(226, 218, 236, int(rng.integers(14, 28))), 0.6))
        qp.drawLine(QPointF(x1, y1), QPointF(x1 + math.cos(ang) * ln, y1 + math.sin(ang) * ln))
    for _ in range(7):
        dx = float(rng.uniform(0.06, 0.94)) * w
        dy = float(rng.uniform(0.06, 0.94)) * h
        qp.setPen(Qt.NoPen)
        qp.setBrush(QColor(228, 222, 236, int(rng.integers(16, 36))))
        dr = float(rng.uniform(0.5, 1.15))
        qp.drawEllipse(QPointF(dx, dy), dr, dr)
    qp.end()

    _COVER_FX_CACHE[key] = pm
    return pm


def _paint_vintage_photo(p, rect, pix, seed=1, strength=1.0, roughness=1.0, draw_edge=False):
    dpr = float(p.device().devicePixelRatioF()) if p.device() is not None else 1.0
    pm = _vintage_cover_pm(pix, rect.width(), rect.height(), dpr=dpr,
                           seed=seed, strength=strength, roughness=roughness, frayed=True)
    p.drawPixmap(rect.topLeft(), pm)
    return _torn_photo_path(rect, seed, roughness)


def _textured_fill_pm(w, h, color, seed=1, strength=1.0, fade_right=True):
    w, h = max(8, int(w)), max(6, int(h))
    key = (w, h, color.rgba(), int(seed), round(float(strength), 2), bool(fade_right))
    cached = _TEX_FILL_CACHE.get(key)
    if cached is not None:
        return cached
    if len(_TEX_FILL_CACHE) >= 128:
        del _TEX_FILL_CACHE[next(iter(_TEX_FILL_CACHE))]
    rng = np.random.default_rng(int(seed) & 0xffffffff)
    # неоднородные выцветшие пятна (билинейная интерполяция)
    gh, gw = max(4, h // 5 + 2), max(8, w // 10 + 2)
    coarse = rng.random((gh, gw), dtype=np.float32)
    for _ in range(2):
        coarse = (coarse + np.roll(coarse, 1, 0) + np.roll(coarse, -1, 0) +
                  np.roll(coarse, 1, 1) + np.roll(coarse, -1, 1)) * 0.2
    ys = np.linspace(0.0, gh - 1.001, h, dtype=np.float32)
    xs = np.linspace(0.0, gw - 1.001, w, dtype=np.float32)
    yi = np.minimum(ys.astype(np.int32), gh - 2)
    xi = np.minimum(xs.astype(np.int32), gw - 2)
    yf = (ys - yi)[:, None]
    xf = (xs - xi)[None, :]
    blotch = (
        (coarse[yi[:, None], xi[None, :]] * (1.0 - xf) + coarse[yi[:, None], xi[None, :] + 1] * xf) * (1.0 - yf) +
        (coarse[yi[:, None] + 1, xi[None, :]] * (1.0 - xf) + coarse[yi[:, None] + 1, xi[None, :] + 1] * xf) * yf
    )
    # органическое растворение в тёмный фон
    nx = np.linspace(0.0, 1.0, w, dtype=np.float32)[None, :]
    if fade_right:
        env = np.clip((1.0 - nx) ** 1.45, 0.0, 1.0) * (0.60 + 0.78 * blotch)
    else:
        env = np.clip(0.95 - 0.30 * nx, 0.0, 1.0) * (0.72 + 0.56 * blotch)
    # слегка рваные и истёртые края по периметру
    tx = np.linspace(0.0, 1.0, w, dtype=np.float32)
    ty = np.linspace(0.0, 1.0, h, dtype=np.float32)
    edge_top = 1.2 + 1.1 * np.sin(tx * 17.0 + seed) + 0.7 * np.sin(tx * 43.0 + seed * 2.1) + rng.uniform(0.0, 1.2, w).astype(np.float32)
    edge_bot = 1.2 + 1.1 * np.sin(tx * 19.0 + seed * 1.7) + 0.7 * np.sin(tx * 39.0 + seed * 0.7) + rng.uniform(0.0, 1.2, w).astype(np.float32)
    edge_left = 0.8 + 1.0 * np.sin(ty * 15.0 + seed * 0.5) + rng.uniform(0.0, 1.0, h).astype(np.float32)
    yy = np.arange(h, dtype=np.float32)[:, None]
    xx = np.arange(w, dtype=np.float32)[None, :]
    top_m = np.clip((yy - edge_top[None, :]) / 2.0, 0.0, 1.0)
    bot_m = np.clip(((h - 1.0 - yy) - edge_bot[None, :]) / 2.0, 0.0, 1.0)
    left_m = np.clip((xx - edge_left[:, None]) / 1.7, 0.0, 1.0)
    if fade_right:
        right_m = 1.0
    else:
        edge_right = 0.8 + 1.0 * np.sin(ty * 13.0 + seed * 1.3) + rng.uniform(0.0, 1.0, h).astype(np.float32)
        right_m = np.clip(((w - 1.0 - xx) - edge_right[:, None]) / 1.7, 0.0, 1.0)
    # зерно, потёртости и потёртая светлая каёмка на истёртых краях
    grain = rng.normal(0.0, 0.14, (h, w)).astype(np.float32)
    grain = (grain + np.roll(grain, 1, 1) * 0.45 + np.roll(grain, 1, 0) * 0.35) / 1.8
    scuff = np.clip((blotch - 0.14) / 0.86, 0.16, 1.15)
    fade_spot = np.clip((blotch - 0.60) * 2.2, 0.0, 1.0)
    rim = (np.exp(-((yy - edge_top[None, :] - 0.7) ** 2) / 1.3) +
           np.exp(-(((h - 1.0 - yy) - edge_bot[None, :] - 0.7) ** 2) / 1.3)) * (0.45 + 0.55 * blotch)
    # пыльно-фиолетовая цветовая основа
    r0 = color.red() * 0.66 + 116.0 * 0.34
    g0 = color.green() * 0.66 + 94.0 * 0.34
    b0 = color.blue() * 0.66 + 148.0 * 0.34
    lift = np.clip(fade_spot * 0.36 + rim * 0.24 + grain * 0.24, -0.22, 0.54)
    arr = np.empty((h, w, 4), dtype=np.uint8)
    arr[:, :, 0] = np.clip(r0 + (220.0 - r0) * lift, 0, 255).astype(np.uint8)
    arr[:, :, 1] = np.clip(g0 + (210.0 - g0) * lift, 0, 255).astype(np.uint8)
    arr[:, :, 2] = np.clip(b0 + (234.0 - b0) * lift, 0, 255).astype(np.uint8)
    alpha = np.clip(env * scuff * top_m * bot_m * left_m * right_m * (1.0 + grain * 0.65) + rim * env * 0.14, 0.0, 1.0)
    arr[:, :, 3] = np.clip(alpha * 138.0 * strength, 0, 255).astype(np.uint8)
    buf = arr.tobytes()
    img = QImage(buf, w, h, w * 4, QImage.Format_RGBA8888)
    pm = QPixmap.fromImage(img)
    _TEX_FILL_CACHE[key] = pm
    return pm


def paint_textured_fill(p, rect, color, seed=1, strength=1.0, fade_right=True):
    w, h = int(round(rect.width())), int(round(rect.height()))
    if w < 4 or h < 4:
        return
    tw = min(w, 360)
    th = min(h, 56)
    pm = _textured_fill_pm(tw, th, color, seed=seed, strength=strength, fade_right=fade_right)
    p.drawPixmap(rect, pm, QRectF(pm.rect()))


def name_placeholder(name, size=360):
    h = (sum(ord(c) * (i + 7) for i, c in enumerate(name)) * 37) % 360
    pm = QPixmap(size, size)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    g = QLinearGradient(0, 0, size, size)
    g.setColorAt(0, QColor.fromHsv(h, 55, 26))
    g.setColorAt(1, QColor.fromHsv((h + 28) % 360, 75, 58))
    p.fillRect(0, 0, size, size, g)
    _paint_cover_grain(p, QRectF(0, 0, size, size), 1.3)
    f = QFont(FONT, int(size * 0.22))
    f.setBold(True)
    p.setFont(f)
    ch = next((c for c in name if c.isalnum()), '♪').upper()
    draw_glow_text(p, QRectF(0, 0, size, size), Qt.AlignCenter, ch,
                   QColor(226, 220, 238, 175), QColor(140, 114, 196, 120), spread=2.2)
    p.end()
    return pm


def fav_placeholder(size=360):
    pm = QPixmap(size, size)
    pm.fill(QColor('#0b0812'))
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    # дымчатое фиолетово-серое облако как на обложке «Избранное»
    for cx, cy, rr, col in (
        (0.50, 0.52, 0.56, QColor(92, 66, 142, 165)),
        (0.36, 0.42, 0.36, QColor(68, 48, 108, 130)),
        (0.65, 0.62, 0.40, QColor(74, 52, 118, 125)),
        (0.50, 0.48, 0.28, QColor(145, 116, 198, 120)),
    ):
        g = QRadialGradient(size * cx, size * cy, size * rr)
        g.setColorAt(0.0, col)
        g.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.fillRect(0, 0, size, size, g)
    # размытое меловое сердце в центре
    m = size * 0.27
    hr = QRectF(m, m + size * 0.02, size - 2 * m, size - 2 * m)
    for sp, al in ((6.0, 22), (3.5, 42), (1.8, 70)):
        c = QColor(232, 222, 248, al)
        for dx, dy in ((-sp, 0), (sp, 0), (0, -sp), (0, sp), (-sp * 0.7, -sp * 0.7), (sp * 0.7, sp * 0.7)):
            paint_icon(p, 'heart_fill', hr.translated(dx, dy), c)
    paint_icon(p, 'heart_fill', hr, QColor(232, 224, 245, 220))
    # зернистая потёртость поверх сердца
    rng = np.random.default_rng(404)
    arr = np.zeros((size, size, 4), dtype=np.uint8)
    mask = rng.random((size, size))
    dark = mask < 0.30
    arr[dark, 0] = 10
    arr[dark, 1] = 8
    arr[dark, 2] = 16
    arr[dark, 3] = rng.integers(35, 115, size=int(dark.sum()), dtype=np.uint8)
    speck = mask > 0.94
    arr[speck, 0] = 228
    arr[speck, 1] = 220
    arr[speck, 2] = 242
    arr[speck, 3] = rng.integers(35, 90, size=int(speck.sum()), dtype=np.uint8)
    buf = arr.tobytes()
    img = QImage(buf, size, size, size * 4, QImage.Format_RGBA8888)
    p.drawImage(0, 0, img)
    _paint_cover_grain(p, QRectF(0, 0, size, size), 1.2)
    p.end()
    return pm


def dominant(pix):
    base = QColor(DEFAULT_ACCENT)
    try:
        img = pix.scaled(24, 24, Qt.IgnoreAspectRatio, Qt.SmoothTransformation).toImage()
        px = []
        for y in range(24):
            for x in range(24):
                c = img.pixelColor(x, y)
                _, s, v, _ = c.getHsvF()
                px.append((s * (0.4 + v), c.red(), c.green(), c.blue()))
        px.sort(reverse=True)
        top = px[:60]
        if top[0][0] < 0.14:
            return base
        n = len(top)
        col = QColor(sum(t[1] for t in top) // n, sum(t[2] for t in top) // n, sum(t[3] for t in top) // n)
        h, s, v, _ = col.getHsvF()
        if h < 0:
            return base
        mood = QColor.fromHsvF(h, min(0.55, max(0.25, s * 0.6)), min(0.76, max(0.55, v)))
        return lerp_color(base, mood, 0.38)
    except Exception:
        return base


def make_bg(src, w, h):
    w, h = max(1, w), max(1, h)
    out = QPixmap(w, h)
    out.fill(BG_MAIN)
    if src is not None and not src.isNull():
        t = square_thumb(src, 16)
        mid = t.scaled(max(8, w // 12), max(8, h // 12), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        p = QPainter(out)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.setOpacity(0.28)
        p.drawPixmap(QRectF(-w * 0.08, -h * 0.08, w * 1.16, h * 1.16), mid, QRectF(mid.rect()))
        p.setOpacity(1.0)
        p.fillRect(out.rect(), QColor(7, 6, 10, 195))
        g = QRadialGradient(w * 0.55, h * 0.35, max(w, h) * 0.78)
        g.setColorAt(0, QColor(42, 32, 64, 42))
        g.setColorAt(1, QColor(0, 0, 0, 195))
        p.fillRect(out.rect(), g)
        p.end()
    else:
        p = QPainter(out)
        g = QRadialGradient(w * 0.45, h * 0.2, max(w, h) * 0.85)
        g.setColorAt(0, with_alpha(QColor(DEFAULT_ACCENT), 34))
        g.setColorAt(1, QColor(0, 0, 0, 0))
        p.fillRect(out.rect(), g)
        p.end()
    return out


class Spectrum:
    """Спектр считается по самому звуку вокруг текущей позиции воспроизведения — обновляется каждый кадр."""

    N = 2048

    def __init__(self, n=48):
        self.n = n
        self.v = np.zeros(n)
        self.bass = 0.0
        self._key = None

    def _prep(self, sr):
        if self._key == sr:
            return
        self._key = sr
        self.win = np.hanning(self.N).astype(np.float32)
        freqs = np.fft.rfftfreq(self.N, 1.0 / sr)
        edges = np.geomspace(45, min(14000, sr / 2.2), self.n + 1)
        idx = np.searchsorted(freqs, edges)
        idx = np.maximum.accumulate(idx + np.arange(self.n + 1))
        self.idx = np.minimum(idx, len(freqs) - 1)
        self.tilt = np.linspace(0.85, 1.25, self.n)

    def update(self, data, pos, sr, playing, dt):
        new = np.zeros(self.n)
        N = self.N
        if playing and data is not None and pos > N and pos <= len(data):
            self._prep(sr)
            x = data[pos - N:pos].sum(axis=1, dtype=np.float32) * (1.0 / 65536.0)
            m = np.abs(np.fft.rfft(x * self.win)) / (N / 4)
            vals = np.maximum.reduceat(m, self.idx)[:self.n]
            db = 20 * np.log10(vals + 1e-5)
            new = np.clip(np.clip((db + 70) / 55, 0, 1) * self.tilt, 0, 1)
        ka = 1.0 - np.exp(-dt * 30.0)
        kd = 1.0 - np.exp(-dt * 7.0)
        self.v = np.where(new > self.v, self.v + (new - self.v) * ka, self.v + (new - self.v) * kd)
        self.bass += (float(self.v[:6].mean()) - self.bass) * (1.0 - np.exp(-dt * 12.0))


# ---------------------------------------------------------------- базовые виджеты
class GrungeOverlay(QWidget):
    """Неинтерактивный верхний слой визуального шума / потёртостей."""

    def __init__(self, v):
        super().__init__(v)
        self.v = v
        self._pm = None
        self._key = None
        self._rt = QTimer(self)
        self._rt.setSingleShot(True)
        self._rt.timeout.connect(self._rebuild)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)

    def _rebuild(self):
        w, h = self.width(), self.height()
        if w > 0 and h > 0 and self._key != (w, h):
            self._pm = make_grunge_frame(w, h)
            self._key = (w, h)
            self.update()

    def paintEvent(self, e):
        if not self.v.grunge:
            return
        w, h = self.width(), self.height()
        if w <= 0 or h <= 0:
            return
        if self._pm is None:
            self._pm = make_grunge_frame(w, h)
            self._key = (w, h)
        elif self._key != (w, h) and not self._rt.isActive():
            self._rt.start(140)
        p = QPainter(self)
        r = e.rect()
        if self._key == (w, h):
            p.drawPixmap(r.topLeft(), self._pm, r)
        else:
            p.drawPixmap(self.rect(), self._pm)
        p.end()


class Panel(QWidget):
    radius = 4

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(QColor(210, 202, 226, 36), 1))
        p.setBrush(QColor(11, 10, 15, 240))
        p.drawRoundedRect(r, self.radius, self.radius)
        clip = QPainterPath()
        clip.addRoundedRect(r, self.radius, self.radius)
        p.save()
        p.setClipPath(clip)
        p.setOpacity(0.28)
        paint_textured_fill(p, QRectF(r.left(), r.top(), r.width(), min(140.0, r.height() * 0.4)),
                            QColor(125, 98, 178), seed=41, strength=0.75, fade_right=False)
        p.restore()


class IconButton(QAbstractButton):
    def __init__(self, v, name, tip='', size=32, parent=None, checkable=False, alt=None, pad=0.24):
        super().__init__(parent)
        self.v, self.name, self.alt, self.pad = v, name, alt, pad
        self.hov = 0.0
        self.setToolTip(tip)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(size, size)
        self.setCheckable(checkable)

    def enterEvent(self, e):
        animate(self, 'h', self.hov, 1.0, 130, on_value=self._h)
        super().enterEvent(e)

    def leaveEvent(self, e):
        animate(self, 'h', self.hov, 0.0, 180, on_value=self._h)
        super().leaveEvent(e)

    def _h(self, x):
        self.hov = x
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        on = self.isChecked()
        if self.hov > 0.01 or on:
            p.setPen(Qt.NoPen)
            a = int(26 * self.hov) + (28 if on else 0)
            p.setBrush(with_alpha(self.v.accent_light() if on else QColor(220, 214, 232), a))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(2, 2, -2, -2), 3, 3)
        col = self.v.accent_light() if on else lerp_color(QColor(186, 180, 200, 165), QColor(242, 238, 250, 255), self.hov)
        m = self.width() * self.pad * (1.10 if self.isDown() else 1.0 - 0.05 * self.hov)
        ico_name = self.alt if (on and self.alt) else self.name
        if on or self.hov > 0.25:
            draw_glow_icon(p, ico_name, QRectF(self.rect()).adjusted(m, m, -m, -m), col, col, spread=1.0)
        else:
            paint_icon(p, ico_name, QRectF(self.rect()).adjusted(m, m, -m, -m), col)


class TransportButton(QAbstractButton):
    """Ветхие, полуразрушенные и слегка расфокусированные кнопки управления (|◀  ||  ▶|)."""

    def __init__(self, v, name, tip='', size=44, parent=None, morph_play=False):
        super().__init__(parent)
        self.v, self.name, self.morph_play = v, name, morph_play
        self.hov = 0.0
        self.t = 0.0
        self._cache = {}
        self.setToolTip(tip)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(size, size)

    def set_playing(self, playing):
        if self.morph_play:
            animate(self, 'm', self.t, 1.0 if playing else 0.0, 220, on_value=self._m)

    def _m(self, x):
        self.t = x
        self.update()

    def _h(self, x):
        self.hov = x
        self.update()

    def enterEvent(self, e):
        animate(self, 'h', self.hov, 1.0, 130, on_value=self._h)
        super().enterEvent(e)

    def leaveEvent(self, e):
        animate(self, 'h', self.hov, 0.0, 180, on_value=self._h)
        super().leaveEvent(e)

    @staticmethod
    def _blur2d(a, passes=2):
        for _ in range(max(1, int(passes))):
            p = np.pad(a, 1, mode='edge')
            a = (
                p[1:-1, 1:-1] * 0.28 +
                (p[:-2, 1:-1] + p[2:, 1:-1] + p[1:-1, :-2] + p[1:-1, 2:]) * 0.12 +
                (p[:-2, :-2] + p[:-2, 2:] + p[2:, :-2] + p[2:, 2:]) * 0.06
            )
        return a

    def _weathered_pms(self, step):
        w, h = self.width(), self.height()
        dpr = max(1.0, float(self.devicePixelRatioF()))
        key = (w, h, round(dpr, 2), step)
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        if len(self._cache) > 32:
            self._cache.clear()

        pw, ph = max(8, int(round(w * dpr))), max(8, int(round(h * dpr)))
        t = step / 14.0 if self.morph_play else 0.0
        seed = (sum(ord(ch) * (i + 17) for i, ch in enumerate(self.name)) + 911) & 0xffffffff
        rng = np.random.default_rng(seed)

        # 1. Базовая форма иконки
        img = QImage(pw, ph, QImage.Format_RGBA8888)
        img.fill(0)
        qp = QPainter(img)
        qp.setRenderHint(QPainter.Antialiasing)
        qp.scale(dpr, dpr)
        if self.morph_play:
            ov = 0.36 * (1.0 - t)
            dy = ov * (4.0 / 6.8)
            PLAY = (
                [(7.2, 4.5), (12.8 + ov, 8.0 + dy), (12.8 + ov, 16.0 - dy), (7.2, 19.5)],
                [(12.8, 8.0), (19.6, 12.0), (19.6, 12.0), (12.8, 16.0)],
            )
            PAUSE = (
                [(6.2, 4.2), (10.3, 4.2), (10.3, 19.8), (6.2, 19.8)],
                [(13.7, 4.2), (17.8, 4.2), (17.8, 19.8), (13.7, 19.8)],
            )
            s = w * 0.72 / 24.0
            qp.translate(w * 0.5 - 12.0 * s, h * 0.5 - 12.0 * s)
            qp.scale(s, s)
            qp.setPen(Qt.NoPen)
            qp.setBrush(QColor(255, 255, 255, 255))
            for a, b in zip(PLAY, PAUSE):
                pts = [(lerp(x[0], y[0], t), lerp(x[1], y[1], t)) for x, y in zip(a, b)]
                qp.drawPath(poly(pts))
        else:
            m = w * 0.16
            paint_icon(qp, self.name, QRectF(m, m, w - 2 * m, h - 2 * m), QColor(255, 255, 255, 255))
        qp.end()

        bpl_px = img.bytesPerLine() // 4
        base_a = np.frombuffer(img.constBits(), dtype=np.uint8).reshape((ph, bpl_px, 4))[:, :pw, 3].astype(np.float32) / 255.0

        # 2. Пара тонких микротрещин по телу кнопки
        cimg = QImage(pw, ph, QImage.Format_RGBA8888)
        cimg.fill(0)
        cp = QPainter(cimg)
        cp.setRenderHint(QPainter.Antialiasing)
        cp.scale(dpr, dpr)
        cp.setBrush(Qt.NoBrush)
        for _ in range(2):
            x0 = float(rng.uniform(0.26, 0.74)) * w
            y0 = float(rng.uniform(0.26, 0.74)) * h
            ang = float(rng.uniform(-math.pi, math.pi))
            ln = float(rng.uniform(0.18, 0.36)) * min(w, h)
            path = QPainterPath(QPointF(x0, y0))
            for seg in range(1, 4):
                frac = seg / 3.0
                px = x0 + math.cos(ang) * ln * frac + float(rng.uniform(-1.4, 1.4))
                py = y0 + math.sin(ang) * ln * frac + float(rng.uniform(-1.4, 1.4))
                path.lineTo(QPointF(px, py))
            cp.setPen(QPen(QColor(255, 255, 255, int(rng.integers(125, 195))), float(rng.uniform(0.55, 0.95))))
            cp.drawPath(path)
        cp.end()
        cbpl = cimg.bytesPerLine() // 4
        crack_a = np.frombuffer(cimg.constBits(), dtype=np.uint8).reshape((ph, cbpl, 4))[:, :pw, 3].astype(np.float32) / 255.0
        crack_a = self._blur2d(crack_a, max(1, int(round(dpr))))

        # 3. Умеренное выкрашивание краёв, сколы и потёртости
        def _up(g):
            gh, gw = g.shape
            ys = np.linspace(0.0, gh - 1.001, ph, dtype=np.float32)
            xs = np.linspace(0.0, gw - 1.001, pw, dtype=np.float32)
            yi = np.minimum(ys.astype(np.int32), gh - 2)
            xi = np.minimum(xs.astype(np.int32), gw - 2)
            yf, xf = (ys - yi)[:, None], (xs - xi)[None, :]
            return (
                (g[yi[:, None], xi[None, :]] * (1.0 - xf) + g[yi[:, None], xi[None, :] + 1] * xf) * (1.0 - yf) +
                (g[yi[:, None] + 1, xi[None, :]] * (1.0 - xf) + g[yi[:, None] + 1, xi[None, :] + 1] * xf) * yf
            )

        coarse = _up(rng.random((max(5, ph // 7 + 2), max(5, pw // 7 + 2)), dtype=np.float32))
        mid = _up(rng.random((max(8, ph // 3 + 2), max(8, pw // 3 + 2)), dtype=np.float32))
        fine = rng.random((ph, pw), dtype=np.float32)

        soft_a = self._blur2d(base_a, max(1, int(round(1.0 * dpr))))
        inner = self._blur2d(base_a, max(3, int(round(3.2 * dpr))))

        edge_zone = np.clip(1.0 - inner * 1.15, 0.0, 1.0)
        bite = edge_zone * np.clip((coarse * 0.62 + mid * 0.38 - 0.46) * 1.55, 0.0, 1.0)
        gouge = np.clip((coarse - 0.74) * 2.4, 0.0, 1.0) * np.clip(1.10 - inner * 1.12, 0.0, 1.0)
        pit = np.clip((mid - 0.66) * 1.4, 0.0, 1.0) * (0.30 + 0.70 * coarse) * 0.30
        wear = 0.74 + 0.26 * np.clip(1.0 - coarse * 0.55, 0.0, 1.0)

        # редкая мелкая крошка у потёртых краёв
        specks = ((inner > 0.12) & (inner < 0.40) & (base_a < 0.15) &
                  (fine > 0.90) & (coarse > 0.52)).astype(np.float32) * rng.uniform(0.14, 0.32, (ph, pw)).astype(np.float32)

        body_a = np.clip((soft_a - bite - gouge - pit) * wear - crack_a * 0.48, 0.0, 1.0)
        body_a = np.clip(body_a * (0.91 + 0.18 * fine) + specks, 0.0, 1.0)
        # лёгкое смягчение без лишнего мыла
        body_a = body_a * 0.55 + self._blur2d(body_a, max(1, int(round(dpr)))) * 0.45

        tone = np.clip(0.76 + 0.20 * (1.0 - coarse) + (fine - 0.5) * 0.16 - crack_a * 0.16, 0.54, 0.98)
        out = np.empty((ph, pw, 4), dtype=np.uint8)
        out[:, :, 0] = np.clip(tone * 222.0, 0, 255).astype(np.uint8)
        out[:, :, 1] = np.clip(tone * 216.0, 0, 255).astype(np.uint8)
        out[:, :, 2] = np.clip(tone * 232.0, 0, 255).astype(np.uint8)
        out[:, :, 3] = np.clip(body_a * 236.0, 0, 255).astype(np.uint8)
        buf1 = out.tobytes()
        body_pm = QPixmap.fromImage(QImage(buf1, pw, ph, pw * 4, QImage.Format_RGBA8888))
        body_pm.setDevicePixelRatio(dpr)

        # мягкий приглушённый ореол
        halo_a = self._blur2d(body_a, max(3, int(round(3.5 * dpr))))
        hout = np.empty((ph, pw, 4), dtype=np.uint8)
        hout[:, :, 0] = 204
        hout[:, :, 1] = 196
        hout[:, :, 2] = 224
        hout[:, :, 3] = np.clip(halo_a * 84.0, 0, 255).astype(np.uint8)
        buf2 = hout.tobytes()
        halo_pm = QPixmap.fromImage(QImage(buf2, pw, ph, pw * 4, QImage.Format_RGBA8888))
        halo_pm.setDevicePixelRatio(dpr)

        self._cache[key] = (body_pm, halo_pm)
        return body_pm, halo_pm

    def paintEvent(self, e):
        if self.width() <= 0 or self.height() <= 0:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(self.rect())
        c = r.center()
        k = (1.0 + 0.06 * self.hov) * (0.94 if self.isDown() else 1.0)
        p.translate(c)
        p.scale(k, k)
        p.translate(-c)

        if self.hov > 0.01:
            g = QRadialGradient(c, r.width() * 0.46)
            g.setColorAt(0.0, with_alpha(self.v.accent_light(), int(46 * self.hov)))
            g.setColorAt(1.0, QColor(0, 0, 0, 0))
            p.fillRect(r, g)

        step = int(round(self.t * 14)) if self.morph_play else 0
        body_pm, halo_pm = self._weathered_pms(step)
        p.setOpacity(0.55 + 0.45 * self.hov)
        p.drawPixmap(QPointF(0, 0), halo_pm)
        p.setOpacity(0.82 + 0.18 * self.hov)
        p.drawPixmap(QPointF(0, 0), body_pm)
        if self.hov > 0.05:
            p.setOpacity(0.20 * self.hov)
            p.drawPixmap(QPointF(0, 0), body_pm)


class Bar(QWidget):
    changed = Signal(float)
    released = Signal(float)

    def __init__(self, v, parent=None):
        super().__init__(parent)
        self.v, self.val, self.hov, self.drag = v, 0.0, 0.0, False
        self.setFixedHeight(16)
        self.setCursor(Qt.PointingHandCursor)
        self.setMouseTracking(True)

    def set_value(self, x):
        if not self.drag:
            x = max(0.0, min(1.0, x))
            px = int(x * max(1, self.width() - 8))
            self.val = x
            if px != getattr(self, '_px', -1):
                self._px = px
                self.update()

    def _x(self, e):
        return max(0.0, min(1.0, (e.position().x() - 4) / max(1.0, self.width() - 8)))

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.drag = True
            self.val = self._x(e)
            self.changed.emit(self.val)
            self.update()

    def mouseMoveEvent(self, e):
        if self.drag:
            self.val = self._x(e)
            self.changed.emit(self.val)
            self.update()

    def mouseReleaseEvent(self, e):
        if self.drag:
            self.drag = False
            self.released.emit(self.val)
            self.update()

    def _h(self, x):
        self.hov = x
        self.update()

    def enterEvent(self, e):
        animate(self, 'h', self.hov, 1.0, 140, on_value=self._h)
        super().enterEvent(e)

    def leaveEvent(self, e):
        animate(self, 'h', self.hov, 0.0, 200, on_value=self._h)
        super().leaveEvent(e)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        m = 4
        w = max(1.0, self.width() - 2 * m)
        cy = self.height() / 2.0
        h = 2.6 + 2.2 * self.hov
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 36))
        p.drawRect(QRectF(m, cy - h / 2, w, h))
        fw = w * self.val
        if fw > 0.5:
            al = self.v.accent_light()
            # лёгкое свечение заполненной полоски
            p.setBrush(with_alpha(al, 55))
            p.drawRect(QRectF(m, cy - h / 2 - 1.5, fw, h + 3.0))
            g = QLinearGradient(m, 0, m + fw, 0)
            g.setColorAt(0.0, with_alpha(self.v.accent, 215))
            g.setColorAt(1.0, lerp_color(al, QColor(235, 228, 248), 0.35))
            p.setBrush(g)
            p.drawRect(QRectF(m, cy - h / 2, fw, h))
        if self.hov > 0.02 or self.drag:
            r = 3.5 + 1.8 * self.hov
            p.setBrush(QColor(238, 234, 248))
            p.drawEllipse(QPointF(m + fw, cy), r, r)


class ScrollBar(QScrollBar):
    def __init__(self, v, parent=None):
        super().__init__(Qt.Vertical, parent)
        self.v = v
        self.hov = 0.0
        self.setCursor(Qt.PointingHandCursor)
        self.setStyleSheet("""
            QScrollBar:vertical { background: transparent; width: 10px; margin: 2px 0; border: none; }
            QScrollBar::add-line, QScrollBar::sub-line { height: 0; }
            QScrollBar::add-page, QScrollBar::sub-page { background: none; }
        """)

    def _h(self, x):
        self.hov = x
        self.update()

    def enterEvent(self, e):
        animate(self, 'h', self.hov, 1.0, 140, on_value=self._h)
        super().enterEvent(e)

    def leaveEvent(self, e):
        animate(self, 'h', self.hov, 0.0, 200, on_value=self._h)
        super().leaveEvent(e)

    def mousePressEvent(self, e):
        super().mousePressEvent(e)
        self.update()

    def mouseReleaseEvent(self, e):
        super().mouseReleaseEvent(e)
        self.update()

    def paintEvent(self, e):
        if self.maximum() <= self.minimum():
            return
        opt = QStyleOptionSlider()
        self.initStyleOption(opt)
        sr = self.style().subControlRect(QStyle.CC_ScrollBar, opt, QStyle.SC_ScrollBarSlider, self)
        if sr.height() <= 0:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        k = 1.0 if self.isSliderDown() else self.hov
        cx = self.width() / 2.0

        # тонкая направляющая, проявляется при наведении
        if k > 0.01:
            p.setPen(QPen(QColor(215, 208, 232, int(24 * k)), 1.0))
            p.drawLine(QPointF(cx, 4.0), QPointF(cx, self.height() - 4.0))

        # сам ползунок
        bw = 3.0 + 2.2 * k
        bh = max(26.0, float(sr.height()))
        by = min(float(sr.top()), max(0.0, self.height() - bh))
        r = QRectF(cx - bw / 2.0, by, bw, bh)
        p.setPen(Qt.NoPen)

        al = self.v.accent_light()
        if k > 0.02:
            p.setBrush(with_alpha(al, int(48 * k)))
            p.drawRoundedRect(r.adjusted(-1.5, -1.0, 1.5, 1.0), 2.0, 2.0)

        base = lerp_color(QColor(186, 178, 206, 85), with_alpha(al, 215), k)
        p.setBrush(base)
        p.drawRoundedRect(r, 1.5, 1.5)

        if k > 0.05:
            p.save()
            p.setOpacity(0.75 * k)
            paint_textured_fill(p, r, self.v.accent, seed=31, strength=1.1, fade_right=False)
            p.restore()
        p.end()


class ActionButton(QAbstractButton):
    def __init__(self, v, text, icon, parent=None, filled=True):
        super().__init__(parent)
        self.v, self.icon, self.filled, self.hov, self.sc = v, icon, filled, 0.0, 1.0
        self.setText(text)
        self.apply_scale(1.0)
        self.setCursor(Qt.PointingHandCursor)

    def apply_scale(self, z=1.0):
        self.sc = z
        f = QFont(FONT, max(8, int(round(10 * z))))
        h = max(28, int(round(36 * z)))
        ico = max(12, int(round(16 * z)))
        p1, gap, p2 = int(round(12 * z)), int(round(8 * z)), int(round(16 * z))
        self.setFixedSize(p1 + ico + gap + QFontMetrics(f).horizontalAdvance(self.text()) + p2, h)
        self.update()

    def _h(self, x):
        self.hov = x
        self.update()

    def enterEvent(self, e):
        animate(self, 'h', self.hov, 1.0, 140, on_value=self._h)
        super().enterEvent(e)

    def leaveEvent(self, e):
        animate(self, 'h', self.hov, 0.0, 200, on_value=self._h)
        super().leaveEvent(e)

    def paintEvent(self, e):
        z = self.sc
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        seed = sum(ord(c) * (i + 5) for i, c in enumerate(self.text())) & 0xffff
        if self.filled:
            p.save()
            p.setOpacity(0.84 + 0.16 * self.hov)
            paint_textured_fill(p, r, self.v.accent, seed=seed, strength=1.15, fade_right=False)
            p.restore()
            p.setPen(QPen(with_alpha(self.v.accent_light(), int(78 + 86 * self.hov)), 1.0))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(r, 2.5, 2.5)
            fg = QColor(246, 242, 255)
        else:
            if self.hov > 0.01:
                p.save()
                p.setOpacity(self.hov * 0.48)
                paint_textured_fill(p, r, QColor(184, 174, 210), seed=seed + 13, strength=0.72, fade_right=False)
                p.restore()
            p.setPen(QPen(QColor(215, 208, 230, int(44 + 74 * self.hov)), 1.0))
            p.setBrush(QColor(255, 255, 255, int(8 + 8 * self.hov)))
            p.drawRoundedRect(r, 2.5, 2.5)
            fg = QColor(225, 220, 236)
        isz = max(12.0, 16.0 * z)
        ico = QRectF(r.left() + 12.0 * z, r.center().y() - isz / 2, isz, isz)
        paint_icon(p, self.icon, ico, fg)
        f = QFont(FONT, max(8, int(round(10 * z))))
        p.setFont(f)
        draw_glow_text(p, QRectF(ico.right() + 8.0 * z, r.top(), r.width() - ico.right() - 10.0 * z, r.height()),
                       Qt.AlignVCenter | Qt.AlignLeft, self.text(), fg, self.v.accent_light(),
                       spread=0.95, glow_alpha=28 if self.filled else 20)


class Appear(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.app = 0.0

    def appear(self, delay=0):
        t = QTimer(self)
        t.setSingleShot(True)
        t.timeout.connect(lambda: animate(self, 'a', 0.0, 1.0, 340, on_value=self._a))
        t.start(int(delay))

    def _a(self, x):
        self.app = x
        self.update()


# ---------------------------------------------------------------- левая боковая панель
class NavButton(QAbstractButton):
    def __init__(self, v, text, icon, parent=None):
        super().__init__(parent)
        self.v, self.icon_name, self.hov = v, icon, 0.0
        self.setText(text)
        self.setCheckable(True)
        self.setFixedHeight(44)
        self.setCursor(Qt.PointingHandCursor)

    def _h(self, x):
        self.hov = x
        self.update()

    def enterEvent(self, e):
        animate(self, 'h', self.hov, 1.0, 130, on_value=self._h)
        super().enterEvent(e)

    def leaveEvent(self, e):
        animate(self, 'h', self.hov, 0.0, 180, on_value=self._h)
        super().leaveEvent(e)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect())
        on = self.isChecked()
        seed = sum(ord(c) * (i + 3) for i, c in enumerate(self.text())) & 0xffff
        fill_r = r.adjusted(6, 1, -4, -1)
        if on:
            paint_textured_fill(p, fill_r, self.v.accent, seed=seed, strength=1.12, fade_right=True)
            # слегка потёртая светлая левая риска
            p.setPen(Qt.NoPen)
            p.setBrush(with_alpha(self.v.accent_light(), 165))
            p.drawRect(QRectF(7.5, 5.0, 2.0, r.height() - 10.0))
        elif self.hov > 0.01:
            p.save()
            p.setOpacity(self.hov * 0.44)
            paint_textured_fill(p, fill_r, QColor(186, 176, 212), seed=seed + 19, strength=0.68, fade_right=True)
            p.restore()
        col = QColor(248, 244, 255) if on else lerp_color(QColor(178, 172, 192), QColor(238, 234, 248), self.hov)
        ico = QRectF(24, (r.height() - 18) / 2.0, 18, 18)
        if on:
            draw_glow_icon(p, self.icon_name, ico, col, self.v.accent_light(), spread=1.1)
        else:
            paint_icon(p, self.icon_name, ico, col)
        f = QFont(FONT, 12)
        if on:
            f.setBold(True)
        p.setFont(f)
        tr = QRectF(56, 0, r.width() - 64, r.height())
        draw_glow_text(p, tr, Qt.AlignVCenter | Qt.AlignLeft, self.text(),
                       col, self.v.accent_light() if on else col,
                       spread=1.15 if on else 0.95, glow_alpha=36 if on else int(18 + 12 * self.hov))


class LogoButton(QAbstractButton):
    def __init__(self, v, parent=None):
        super().__init__(parent)
        self.v = v
        self.hov = 0.0
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(tr('В корень библиотеки'))

    def _h(self, x):
        self.hov = x
        self.update()

    def enterEvent(self, e):
        animate(self, 'h', self.hov, 1.0, 150, on_value=self._h)
        super().enterEvent(e)

    def leaveEvent(self, e):
        animate(self, 'h', self.hov, 0.0, 200, on_value=self._h)
        super().leaveEvent(e)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect())
        f = QFont(FONT, 30)
        f.setBold(True)
        p.setFont(f)
        glow = lerp_color(QColor(210, 200, 232), self.v.accent_light(), self.hov)
        fg = lerp_color(QColor(218, 212, 228), QColor(250, 246, 255), self.hov)
        draw_glow_text(p, r, Qt.AlignCenter, 'PhMP3', fg, glow, spread=2.2, glow_alpha=int(44 + 34 * self.hov))


class Sidebar(QWidget):
    WIDTH = 214

    def __init__(self, v):
        super().__init__(v)
        self.v = v
        self.logo = LogoButton(v, self)
        self.n_player = NavButton(v, tr('Плеер'), 'play', self)
        self.n_lib = NavButton(v, tr('Библиотека'), 'notes', self)
        self.n_fav = NavButton(v, tr('Избранное'), 'heart_fill', self)
        self.n_set = NavButton(v, tr('Настройки'), 'settings', self)
        self.navs = [self.n_player, self.n_lib, self.n_fav, self.n_set]

        # тихие утилиты в самом низу сайдбара
        self.b_search = IconButton(v, 'search', tr('Поиск (Ctrl+F)'), 32, self)
        self.b_refresh = IconButton(v, 'refresh', tr('Обновить папку (F5)'), 32, self)
        self.b_lyr = IconButton(v, 'lyrics', tr('Текст песни'), 32, self, True)
        self.b_que = IconButton(v, 'queue', tr('Очередь'), 32, self, True)
        self.b_eq = IconButton(v, 'eq', tr('Эквалайзер'), 32, self, True)
        self.b_vol = IconButton(v, 'volume', tr('Выключить / включить звук'), 28, self)
        self.vol = Bar(v, self)

    def set_active(self, mode):
        self.n_player.setChecked(mode == 'player')
        self.n_lib.setChecked(mode == 'library')
        self.n_fav.setChecked(mode == 'favs')
        self.n_set.setChecked(mode == 'settings')

    def resizeEvent(self, e):
        self._layout_children()

    def _layout_children(self):
        W, H = self.width(), self.height()
        self.logo.setGeometry(10, 14, W - 20, 82)
        y = 114
        for nb in self.navs:
            nb.setGeometry(0, y, W, 44)
            y += 50
        # нижний блок утилит
        vy = H - 34
        self.b_vol.move(14, vy - 6)
        self.vol.setGeometry(46, vy, max(40, W - 62), 16)
        uy = vy - 46
        btns = (self.b_search, self.b_refresh, self.b_lyr, self.b_que, self.b_eq)
        gap = max(2, (W - 28 - len(btns) * 32) // max(1, len(btns) - 1))
        x = 14
        for b in btns:
            b.move(x, uy)
            x += 32 + gap

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), BG_SIDE)
        # тонкий правый разделитель как на скрине
        p.setPen(QPen(QColor(220, 214, 236, 26), 1))
        p.drawLine(self.width() - 1, 0, self.width() - 1, self.height())
        # слабая линия над нижними утилитами
        p.setPen(QPen(QColor(220, 214, 236, 16), 1))
        p.drawLine(14, self.height() - 92, self.width() - 14, self.height() - 92)


# ---------------------------------------------------------------- компактная верхняя навигация (мини-режим)
class CompactNav(QWidget):
    def __init__(self, v):
        super().__init__(v)
        self.v = v
        self.b_player = IconButton(v, 'play', tr('Плеер'), 30, self, True)
        self.b_lib = IconButton(v, 'notes', tr('Библиотека'), 30, self, True)
        self.b_fav = IconButton(v, 'heart_fill', tr('Избранное'), 30, self, True)
        self.b_set = IconButton(v, 'settings', tr('Настройки'), 30, self, True)
        self.b_search = IconButton(v, 'search', tr('Поиск (Ctrl+F)'), 30, self)
        self.b_refresh = IconButton(v, 'refresh', tr('Обновить папку (F5)'), 30, self)
        self.b_lyr = IconButton(v, 'lyrics', tr('Текст песни'), 30, self, True)
        self.b_que = IconButton(v, 'queue', tr('Очередь'), 30, self, True)
        self.b_eq = IconButton(v, 'eq', tr('Эквалайзер'), 30, self, True)

    def set_active(self, mode):
        self.b_player.setChecked(mode == 'player')
        self.b_lib.setChecked(mode == 'library')
        self.b_fav.setChecked(mode == 'favs')
        self.b_set.setChecked(mode == 'settings')

    def resizeEvent(self, e):
        W = self.width()
        left = (self.b_player, self.b_lib, self.b_fav, self.b_set)
        right = (self.b_eq, self.b_que, self.b_lyr, self.b_refresh, self.b_search)
        x = 8
        for b in left:
            b.move(x, 3)
            x += 34
        r = W - 8
        for b in right:
            r -= 30
            b.move(r, 3)
            r -= 4

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), BG_SIDE)
        p.setPen(QPen(QColor(220, 214, 236, 22), 1))
        p.drawLine(0, self.height() - 1, self.width(), self.height() - 1)


# ---------------------------------------------------------------- верхняя панель плеера (как на скрине)
class TopCover(QWidget):
    clicked = Signal()

    def __init__(self, v, parent=None):
        super().__init__(parent)
        self.v = v
        self.hov = 0.0
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(tr('Открыть / скрыть «Плеер»'))

    def enterEvent(self, e):
        animate(self, 'h', self.hov, 1.0, 140, on_value=self._h)
        super().enterEvent(e)

    def leaveEvent(self, e):
        animate(self, 'h', self.hov, 0.0, 180, on_value=self._h)
        super().leaveEvent(e)

    def _h(self, x):
        self.hov = x
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.clicked.emit()

    def paintEvent(self, e):
        v = self.v
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        th = v.scaled(v.cover, int(r.width()))
        if self.hov > 0.002:
            c = r.center()
            sc = 1.0 + 0.03 * self.hov
            p.translate(c)
            p.scale(sc, sc)
            p.translate(-c)
        _paint_vintage_photo(p, r, th, seed=71, strength=0.95, roughness=0.72)


class TopBar(QWidget):
    HEIGHT = 122
    HEIGHT_COMPACT = 108

    def __init__(self, v):
        super().__init__(v)
        self.v = v
        self.seek = Bar(v, self)
        dim = 'color: rgba(205, 198, 220, 145); font-size: 11px; background: transparent;'
        self.t_cur, self.t_tot = QLabel('0:00', self), QLabel('0:00', self)
        self.t_cur.setStyleSheet(dim)
        self.t_tot.setStyleSheet(dim)
        apply_soft_text(self.t_cur, QColor(175, 162, 212, 85), 5.5)
        apply_soft_text(self.t_tot, QColor(175, 162, 212, 85), 5.5)
        self.t_cur.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.t_tot.setAlignment(Qt.AlignRight | Qt.AlignVCenter)

        self.b_prev = TransportButton(v, 'prev', tr('Предыдущий (Ctrl+←)'), 42, self)
        self.b_play = TransportButton(v, 'play', tr('Играть / пауза (Пробел)'), 50, self, morph_play=True)
        self.b_next = TransportButton(v, 'next', tr('Следующий (Ctrl+→)'), 42, self)

        self.b_shuf = IconButton(v, 'shuffle', tr('Перемешать (Ctrl+S)'), 28, self, True)
        self.b_rep = IconButton(v, 'repeat', tr('Повтор (Ctrl+R): выкл / трек / альбом'), 28, self, True)
        self.b_fav = IconButton(v, 'heart', tr('В избранное (Ctrl+L)'), 28, self, True, 'heart_fill')
        self.b_focus = IconButton(v, 'focus', tr('Режим фокуса (F11)'), 28, self, True)
        self.b_mini = IconButton(v, 'mini', tr('Мини-режим (Ctrl+M)'), 28, self)
        self._title_rect = QRectF()
        self._sub_rect = QRectF()

    def wheelEvent(self, e):
        m = self.v.main
        m.vol.setValue(m.vol.value() + (3 if e.angleDelta().y() > 0 else -3))

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.LeftButton and self.v.main.cur and self._title_rect.contains(e.position()):
            self.v.main.reveal_current()
        else:
            super().mouseDoubleClickEvent(e)

    def resizeEvent(self, e):
        self.layout_children()

    def layout_children(self):
        W, H = self.width(), self.height()
        comp = self.v.compact
        mg = 14 if comp else 28
        cy = (H - (66 if comp else 84)) // 2

        # правый блок: крупные кнопки |◀ || ▶| и тихие доп. кнопки снизу
        tr_w = 42 + 12 + 50 + 12 + 42
        tx = W - mg - tr_w
        ty = 12 if comp else 18
        self.b_prev.move(tx, ty + 4)
        self.b_play.move(tx + 42 + 12, ty)
        self.b_next.move(tx + 42 + 12 + 50 + 12, ty + 4)

        aux = (self.b_shuf, self.b_rep, self.b_fav) if comp else (self.b_shuf, self.b_rep, self.b_fav, self.b_focus, self.b_mini)
        for b in (self.b_focus, self.b_mini):
            b.setVisible(b in aux)
        aw = len(aux) * 28 + max(0, len(aux) - 1) * 4
        ax = tx + (tr_w - aw) // 2
        ay = ty + 56
        for b in aux:
            b.move(ax, ay)
            ax += 32

        # центральный блок: название, подзаголовок, прогресс-бар и таймкоды
        cx = mg
        cw = max(80, tx - cx - (14 if comp else 28))
        self._title_rect = QRectF(cx, cy + (0 if comp else 2), cw, 28 if comp else 32)
        self._sub_rect = QRectF(cx, cy + (26 if comp else 34), cw, 20)
        by = cy + (48 if comp else 58)
        self.seek.setGeometry(cx - 4, by, cw + 8, 16)
        self.t_cur.setGeometry(cx, by + 16, 60, 16)
        self.t_tot.setGeometry(cx + cw - 60, by + 16, 60, 16)

    def paintEvent(self, e):
        v = self.v
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        # тёмный полупрозрачный верхний градиент
        g = QLinearGradient(0, 0, 0, self.height())
        g.setColorAt(0.0, QColor(11, 10, 15, 225))
        g.setColorAt(1.0, QColor(8, 7, 11, 180))
        p.fillRect(self.rect(), g)
        # название трека с лёгким свечением
        f1 = QFont(FONT, 14 if v.compact else 18)
        f1.setBold(True)
        p.setFont(f1)
        t_elided = QFontMetrics(f1).elidedText(v.title, Qt.ElideRight, int(self._title_rect.width()))
        draw_glow_text(p, self._title_rect, Qt.AlignLeft | Qt.AlignVCenter,
                       t_elided, COL_TEXT, v.accent_light(), spread=1.3)
        # подзаголовок
        f2 = QFont(FONT, 9 if v.compact else 10)
        p.setFont(f2)
        sub_txt = v.sub or (plural_tracks(len(v.main.items)) if v.main.items else tr('Выбери папку с музыкой'))
        s_elided = QFontMetrics(f2).elidedText(sub_txt, Qt.ElideRight, int(self._sub_rect.width()))
        draw_glow_text(p, self._sub_rect, Qt.AlignLeft | Qt.AlignVCenter,
                       s_elided, COL_SUB, v.accent_light(), spread=0.9, glow_alpha=20)
        # нижний разделитель
        p.setPen(QPen(QColor(220, 214, 236, 20), 1))
        p.drawLine(0, self.height() - 1, self.width(), self.height() - 1)


# ---------------------------------------------------------------- боковая выдвижная панель (текст / очередь / EQ)
class ClickLabel(QLabel):
    clicked = Signal()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(e)


class LyricEdit(QTextEdit):
    """Редактор текста: Ctrl+S — сохранить, Esc — отмена (работает и на русской раскладке)."""
    saveReq = Signal()
    cancelReq = Signal()
    _WIN_KEYS = {0x53, 0x4C, 0x52, 0x4D, 0x46, 0x4F}  # S L R M F O — чтобы не срабатывали горячие клавиши окна

    @staticmethod
    def _is_s(e):
        return bool(e.modifiers() & Qt.ControlModifier) and (e.key() == Qt.Key_S or e.nativeVirtualKey() == 0x53)

    def event(self, e):
        if e.type() == QEvent.ShortcutOverride:
            ctrl = bool(e.modifiers() & Qt.ControlModifier)
            if e.key() == Qt.Key_Escape or (ctrl and (e.nativeVirtualKey() in self._WIN_KEYS
                                                      or e.key() in (Qt.Key_S, Qt.Key_L, Qt.Key_R,
                                                                     Qt.Key_M, Qt.Key_F, Qt.Key_O))):
                e.accept()
                return True
        return super().event(e)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.cancelReq.emit()
        elif self._is_s(e):
            self.saveReq.emit()
        else:
            super().keyPressEvent(e)

class SidePanel(Panel):
    radius = 4

    def __init__(self, v):
        super().__init__(v)
        self.v = v
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 14)
        lay.setSpacing(8)
        head = QHBoxLayout()
        self.title = QLabel('')
        self.title.setStyleSheet('font-size:16px;font-weight:600;color:#e6e1f0;background:transparent')
        apply_soft_text(self.title, QColor(180, 162, 224, 110), 7.5)
        close = IconButton(v, 'close', tr('Закрыть (Esc)'), 30, self, pad=0.28)
        close.clicked.connect(v.close_side)
        self.b_edit = IconButton(v, 'edit', tr('Править текст'), 30, self, pad=0.28)
        self.b_edit.clicked.connect(self.start_edit)
        head.addWidget(self.title)
        head.addWidget(self.b_edit)
        head.addStretch()
        head.addWidget(close)
        lay.addLayout(head)
        self.stack = QStackedWidget()
        lay.addWidget(self.stack, 1)

        self.editing = False
        self._edit_path = None
        self._orig = ''
        self.lyr = QTextEdit()
        self.lyr.setReadOnly(True)
        self.lyr.setVerticalScrollBar(ScrollBar(v, self.lyr))

        empty = QWidget()
        el = QVBoxLayout(empty)
        el.setContentsMargins(4, 4, 4, 0)
        el.setSpacing(6)
        none = ClickLabel(tr('Текста для этого трека нет'))
        none.setWordWrap(True)
        none.setCursor(Qt.PointingHandCursor)
        none.setStyleSheet('color:rgba(232,226,244,0.42);font-size:16px;background:transparent')
        none.clicked.connect(self.start_edit)
        self.hint = ClickLabel(tr('Вы можете вставить текст'))
        self.hint.setObjectName('lyrHint')
        self.hint.setCursor(Qt.PointingHandCursor)
        self.hint.clicked.connect(self.start_edit)
        el.addWidget(none)
        el.addWidget(self.hint)
        el.addStretch()

        ew = QWidget()
        evl = QVBoxLayout(ew)
        evl.setContentsMargins(0, 0, 0, 0)
        evl.setSpacing(8)
        self.ed = LyricEdit()
        self.ed.setObjectName('lyrEd')
        self.ed.setAcceptRichText(False)
        self.ed.setPlaceholderText(tr('Вставь текст песни сюда…'))
        self.ed.setVerticalScrollBar(ScrollBar(v, self.ed))
        self.ed.saveReq.connect(self.save_edit)
        self.ed.cancelReq.connect(self.cancel_edit)
        evl.addWidget(self.ed, 1)
        r1 = QHBoxLayout()
        b_paste = QPushButton(tr('Вставить из буфера'))
        b_paste.clicked.connect(self.paste_clip)
        b_web = QPushButton(tr('Искать в интернете'))
        b_web.clicked.connect(self.search_web)
        r1.addWidget(b_paste)
        r1.addWidget(b_web)
        evl.addLayout(r1)
        r2 = QHBoxLayout()
        b_cancel = QPushButton(tr('Отмена'))
        b_cancel.clicked.connect(self.cancel_edit)
        b_save = QPushButton(tr('Сохранить (Ctrl+S)'))
        b_save.clicked.connect(self.save_edit)
        r2.addStretch()
        r2.addWidget(b_cancel)
        r2.addWidget(b_save)
        evl.addLayout(r2)

        self.lyr_stack = QStackedWidget()
        self.lyr_stack.addWidget(self.lyr)    # 0 — текст
        self.lyr_stack.addWidget(empty)       # 1 — текста нет
        self.lyr_stack.addWidget(ew)          # 2 — редактор
        self.stack.addWidget(self.lyr_stack)

        qw = QWidget()
        ql = QVBoxLayout(qw)
        ql.setContentsMargins(0, 0, 0, 0)
        self.qlist = QListWidget()
        self.qlist.setVerticalScrollBar(ScrollBar(v, self.qlist))
        self.qlist.setContextMenuPolicy(Qt.CustomContextMenu)
        self.qlist.itemDoubleClicked.connect(self._qplay)
        self.qlist.customContextMenuRequested.connect(self._qmenu)
        self.b_clear = QPushButton(tr('Очистить очередь'))
        self.b_clear.clicked.connect(lambda: v.main.clear_queue())
        ql.addWidget(self.qlist, 1)
        ql.addWidget(self.b_clear)
        self.stack.addWidget(qw)
        self.stack.addWidget(self._build_eq())
        self.restyle()

    def _build_eq(self):
        m = self.v.main
        w = QWidget()
        l = QVBoxLayout(w)
        l.setContentsMargins(0, 0, 0, 0)
        top = QHBoxLayout()
        self.eq_chk = CheckBox(tr('Включить'))
        self.eq_chk.setChecked(m.eq_on.isChecked())
        self.eq_chk.toggled.connect(m.eq_on.setChecked)
        m.eq_on.toggled.connect(self.eq_chk.setChecked)
        self.eq_box = QComboBox()
        self.eq_box.addItems([tr(m.eq_combo.itemText(i)) for i in range(m.eq_combo.count())])
        self.eq_box.activated.connect(self._preset)
        top.addWidget(self.eq_chk)
        top.addStretch()
        top.addWidget(self.eq_box)
        l.addLayout(top)
        row = QHBoxLayout()
        for f, s in zip(self.v.lib.EQ_FREQS, m.eq_sliders):
            col = QVBoxLayout()
            sl = QSlider(Qt.Vertical)
            sl.setRange(-12, 12)
            sl.setValue(s.value())
            sl.valueChanged.connect(lambda val, s=s: s.setValue(val))
            s.valueChanged.connect(lambda val, sl=sl: sl.setValue(val))
            lab = QLabel(f'{f // 1000}k' if f >= 1000 else str(f))
            lab.setAlignment(Qt.AlignCenter)
            lab.setStyleSheet('color:rgba(205,198,220,150);font-size:11px;background:transparent')
            col.addWidget(sl, 1, Qt.AlignHCenter)
            col.addWidget(lab)
            row.addLayout(col)
        l.addLayout(row, 1)
        return w

    def _preset(self, i):
        m = self.v.main
        m.set_eq(list(self.v.lib.EQ_PRESETS.values())[i])

    def set_title(self, i):
        if i == 0 and self.editing:
            t = tr('Редактирование текста')
        else:
            t = (tr('Текст песни'), tr('Очередь'), tr('Эквалайзер'))[i]
        self.title.setText(t)
        self.b_edit.setVisible(i == 0 and not self.editing)

    def show_lyrics(self, text):
        if not self.editing:
            self.lyr_stack.setCurrentIndex(0 if text.strip() else 1)

    def start_edit(self):
        p = getattr(self.v.main, 'cur', None)
        if not p or self.editing:
            return
        self.editing, self._edit_path = True, p
        self.ed.setPlainText(self.v.main.lyrics_text(p))
        self._orig = self.ed.toPlainText()
        self.lyr_stack.setCurrentIndex(2)
        self.set_title(0)
        self.ed.setFocus()

    def confirm_discard(self):
        if self.ed.toPlainText() == self._orig:
            return True
        mb = QMessageBox(self.v)
        mb.setWindowTitle(tr('Не сохранять изменения?'))
        mb.setText(tr('Есть несохранённые правки. Выйти без сохранения?'))
        yes = mb.addButton(tr('Выйти без сохранения'), QMessageBox.DestructiveRole)
        mb.addButton(tr('Продолжить правку'), QMessageBox.RejectRole)
        mb.exec()
        return mb.clickedButton() is yes

    def save_edit(self):
        if self.editing and self.v.main.save_lyrics(self._edit_path, self.ed.toPlainText()):
            self.end_edit()

    def cancel_edit(self):
        if self.editing and self.confirm_discard():
            self.end_edit()

    def end_edit(self):
        self.editing = False
        self._edit_path = None
        p = getattr(self.v.main, 'cur', None)
        if p:
            self.v._set_lyrics(p)
        else:
            self.lyr_stack.setCurrentIndex(1)
        self.set_title(max(0, self.v.side_idx))
        self.v.setFocus()

    def paste_clip(self):
        t = QApplication.clipboard().text()
        if t:
            self.ed.insertPlainText(t)
        self.ed.setFocus()

    def search_web(self):
        p = self._edit_path
        if not p:
            return
        try:
            artist = self.v.lib.read_meta(p)[0] or ''
        except Exception:
            artist = ''
        q = f'{artist} {self.v.main.name_of(p)} {tr("текст песни")}'.strip()
        webbrowser.open('https://www.google.com/search?q=' + quote_plus(q))

    def restyle(self):
        a = self.v.accent_light().name()
        self.setStyleSheet(f"""
            QTextEdit {{ background: transparent; border: none; color: rgba(232,226,244,0.92); font-size: 16px;
                        selection-background-color: {a}; }}
            QTextEdit#lyrEd {{ background: rgba(255,255,255,0.05); border: 1px solid rgba(255,255,255,0.14);
                              border-radius: 3px; padding: 6px; }}
            QLabel#lyrHint {{ color: {a}; font-size: 13px; background: transparent; }}
            QListWidget {{ background: transparent; border: none; outline: none; }}
            QListWidget::item {{ padding: 8px 8px; border-radius: 2px; color: rgba(226,220,238,0.88); }}
            QListWidget::item:hover {{ background: rgba(255,255,255,0.06); }}
            QListWidget::item:selected {{ background: rgba(124,96,178,0.34); }}
            QPushButton {{ background: rgba(255,255,255,0.06); border: 1px solid rgba(255,255,255,0.14);
                          border-radius: 3px; padding: 7px; color: #e6e1f0; }}
            QPushButton:hover {{ background: rgba(132,105,184,0.22); border-color: {a}; }}
            QCheckBox {{ color: #e6e1f0; background: transparent; }}
            QCheckBox::indicator {{ width: 15px; height: 15px; border-radius: 2px; background: #14111b; border: 1px solid #383148; }}
            QCheckBox::indicator:checked {{ background: {a}; border-color: {a}; }}
            QComboBox {{ background: #14111b; border: 1px solid #302a3d; border-radius: 3px; padding: 4px 10px; color: #e6e1f0; }}
            QComboBox QAbstractItemView {{ background: #100e15; color: #e6e1f0; selection-background-color: {a}; }}
            QSlider::groove:vertical {{ width: 3px; background: rgba(255,255,255,0.18); border-radius: 1px; }}
            QSlider::handle:vertical {{ background: {a}; height: 12px; width: 12px; margin: 0 -4px; border-radius: 6px; }}
            QScrollBar:vertical {{ background: transparent; width: 7px; }}
            QScrollBar::handle:vertical {{ background: rgba(255,255,255,0.18); border-radius: 2px; min-height: 30px; }}
            QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
        """)

    def _qplay(self, it):
        d = it.data(Qt.UserRole)
        if not d:
            return
        path, kind = d
        m = self.v.main
        if kind == 'q' and path in m.queue:
            m.queue.remove(path)
            m.refresh_queue()
        m.play_path(path)

    def _qmenu(self, pos):
        it = self.qlist.itemAt(pos)
        d = it.data(Qt.UserRole) if it else None
        if not d:
            return
        path, kind = d
        m = self.v.main
        menu = QMenu(self)
        if kind == 'q':
            a1, a2 = menu.addAction(tr('Убрать из очереди')), menu.addAction(tr('Поставить первым'))
        else:
            a1, a2 = menu.addAction(tr('Добавить в очередь')), None
        r = menu.exec(self.qlist.viewport().mapToGlobal(pos))
        if r is None:
            return
        if kind == 'q':
            if path in m.queue:
                m.queue.remove(path)
                if r == a2:
                    m.queue.insert(0, path)
        else:
            m.queue.append(path)
        m.refresh_queue()


# ---------------------------------------------------------------- страница «Плеер»
class PlayerPage(QWidget):
    def __init__(self, v):
        super().__init__(v)
        self.v = v
        self._cover_rect = QRectF()
        self._scratch = False
        self._scratch_ang = 0.0
        self._pitch_drag = False
        self._pitch_off = 0.0
        self._fopen = False  # фейдер скорости по умолчанию спрятан
        self._ft = 0.0  # 0 — спрятан, 1 — показан (анимация)
        self._edge_hov = 0.0  # подсветка кнопки у края
        self._edge_on = False
        self.setMouseTracking(True)
        self._pitch = round((float(getattr(v.main.eng, 'speed', 1.0)) - 1.0) * 100.0, 1)
        self._cache = {}
        self._glow = None
        self._glow_key = None
        self._warm_key = None
        self._warm_timer = QTimer(self)
        self._warm_timer.setSingleShot(True)
        self._warm_timer.timeout.connect(self._warm)
        n = 96
        ang = np.pi / 2 + (np.arange(n) + 0.5) / n * 2 * np.pi
        self._cos, self._sin = np.cos(ang), np.sin(ang)
        self._band = np.array([i if i < 48 else n - 1 - i for i in range(n)])

    def _angle_at(self, pos):
        cx, cy, _, _, _ = self.params()
        return math.degrees(math.atan2(pos.y() - cy, pos.x() - cx))

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and self._edge_hit(e.position()):
            self.toggle_fader()
            return
        if e.button() == Qt.LeftButton and self._fader_grab(e.position()):
            return
        if (e.button() == Qt.LeftButton and self.v.vinyl
                and self.v.main.eng.data is not None and self._cover_rect.contains(e.position())):
            self._scratch = True
            self._scratch_ang = self._angle_at(e.position())
            self.v.main.eng.start_scratch()
            self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, e):
        if self._pitch_drag:
            self.set_pitch(self._y_to_pitch(e.position().y() - self._pitch_off))
            return
        if not self._scratch:
            self._edge_probe(e.position())
        if self._scratch:
            cx, cy, _, _, _ = self.params()
            if math.hypot(e.position().x() - cx, e.position().y() - cy) < 18.0:
                return
            ang = self._angle_at(e.position())
            da = (ang - self._scratch_ang + 180.0) % 360.0 - 180.0
            self._scratch_ang = ang
            da = max(-70.0, min(70.0, da))
            self.v.main.eng.move_scratch(da / 280.0)

    def mouseReleaseEvent(self, e):
        if self._pitch_drag and e.button() == Qt.LeftButton:
            self._pitch_drag = False
            self.unsetCursor()
            self._fader_update()
            return
        if self._scratch and e.button() == Qt.LeftButton:
            self._scratch = False
            self.v.main.eng.end_scratch()
            self.unsetCursor()

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.LeftButton and self._edge_hit(e.position()):
            self.toggle_fader()
        elif e.button() == Qt.LeftButton and self._fader_hit(e.position()):
            self.reset_pitch()
        else:
            super().mouseDoubleClickEvent(e)

    def leaveEvent(self, e):
        self._edge_probe(QPointF(-9999.0, -9999.0))
        super().leaveEvent(e)

    # ---------- фейдер скорости (питч, как на виниловом проигрывателе)
    def fader_rect(self):
        cx, cy, size, ty, aw = self.params()
        pw = 54.0
        ph = max(180.0, min(size * 1.12, self.height() - 60.0))
        x = aw - pw - 30.0 + (1.0 - self._ft) * 26.0  # выезжает справа
        y = max(16.0, min(self.height() - ph - 16.0, cy - ph / 2.0))
        return QRectF(x, y, pw, ph)

    def _fader_track(self):
        r = self.fader_rect()
        return r, r.left() + 17.0, r.top() + 14.0, r.bottom() - 14.0

    def _pitch_to_y(self, val):
        r, sx, y0, y1 = self._fader_track()
        return y0 + (100.0 - val) / 200.0 * (y1 - y0)

    def _y_to_pitch(self, y):
        r, sx, y0, y1 = self._fader_track()
        val = 100.0 - (y - y0) / max(1.0, y1 - y0) * 200.0
        val = max(-100.0, min(100.0, val))
        if abs(val) < PITCH_SNAP:  # ползунок «цепляется» только за ноль
            val = 0.0
        return round(val, 1)

    def _cap_rect(self):
        r, sx, y0, y1 = self._fader_track()
        return QRectF(sx - 17.0, self._pitch_to_y(self._pitch) - 11.0, 34.0, 22.0)

    def _fader_hit(self, pos):
        if self.v.chrome < 0.5 or not self._fopen or self._ft < 0.9:
            return False
        r, sx, y0, y1 = self._fader_track()
        box = QRectF(r.left() - 6.0, r.top() - 6.0, r.width() + 12.0, r.height() + 12.0)
        return box.contains(pos) and (y0 - 14.0) <= pos.y() <= (y1 + 14.0)

    def _fader_region(self):
        cx, cy, size, ty, aw = self.params()
        r = self.fader_rect()
        top = min(r.top(), cy - 64.0) - 34.0
        bot = max(r.bottom(), cy + 64.0) + 34.0
        return QRectF(aw - 190.0, top, 194.0, bot - top).toAlignedRect()

    def _fader_update(self):
        self.update(self._fader_region())

    # ---------- кнопка у края (показать / спрятать фейдер)
    def _btn_center(self):
        cx, cy, size, ty, aw = self.params()
        r = self.fader_rect()
        t = self._ft
        return QPointF(lerp(aw - 22.0, aw - 110.0, t), lerp(cy, r.center().y(), t))

    def _edge_zone(self):
        c = self._btn_center()
        return QRectF(c.x() - 24.0, c.y() - 62.0, 48.0, 124.0)

    def _edge_hit(self, pos):
        return self.v.chrome >= 0.5 and self._edge_zone().contains(pos)

    def _set_eh(self, x):
        self._edge_hov = x
        self._fader_update()

    def _edge_probe(self, pos):
        on = self._edge_hit(pos)
        if on == self._edge_on:
            return
        self._edge_on = on
        animate(self, 'eh', self._edge_hov, 1.0 if on else 0.0, 160 if on else 240, on_value=self._set_eh)
        if not (self._scratch or self._pitch_drag):
            if on:
                self.setCursor(Qt.PointingHandCursor)
            else:
                self.unsetCursor()

    def toggle_fader(self):
        self._fopen = not self._fopen
        animate(self, 'fader', self._ft, 1.0 if self._fopen else 0.0, 300, QEasingCurve.OutCubic,
                on_value=self._set_ft)

    def _set_ft(self, x):
        self._ft = x
        self._fader_update()
        self._edge_probe(QPointF(self.mapFromGlobal(QCursor.pos())))  # кнопка уехала из-под курсора

    def _fader_grab(self, pos):
        if not self._fader_hit(pos):
            return False
        a = self.__dict__.get('_anims', {}).get('pitch')
        if a is not None:
            a.dead = True
        cap = self._cap_rect()
        self._pitch_off = pos.y() - cap.center().y() if cap.contains(pos) else 0.0
        self._pitch_drag = True
        self.setCursor(Qt.SizeVerCursor)
        self.set_pitch(self._y_to_pitch(pos.y() - self._pitch_off))
        return True

    def set_pitch(self, val):
        self._pitch = max(-100.0, min(100.0, float(val)))
        self.v.main.eng.speed = 1.0 + self._pitch / 100.0
        self._fader_update()

    def reset_pitch(self):
        a = self.__dict__.get('_anims', {}).get('pitch')
        if a is not None:
            a.dead = True
        if self._pitch == 0.0:
            return
        animate(self, 'pitch', self._pitch, 0.0, 260, QEasingCurve.OutCubic, on_value=self.set_pitch)

    def _paint_fader(self, p):
        v = self.v
        a = max(0.0, min(1.0, v.chrome))
        if a < 0.01:
            return
        acc = v.accent_light()
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        if self._ft > 0.01:
            self._paint_strip(p, a * self._ft, acc)
        if self._edge_hov > 0.01:
            self._paint_edge_btn(p, a * self._edge_hov, acc)
        p.restore()

    def _paint_strip(self, p, op, acc):
        v = self.v
        r, sx, y0, y1 = self._fader_track()
        p.save()
        p.setOpacity(op)
        # прорезь
        p.setPen(QPen(QColor(210, 202, 226, 44), 1))
        p.setBrush(QColor(8, 7, 11, 235))
        p.drawRoundedRect(QRectF(sx - 2.5, y0 - 5.0, 5.0, (y1 - y0) + 10.0), 2.5, 2.5)
        # «+» и «−»
        p.setFont(QFont(FONT, 8))
        p.setPen(COL_SUB)
        p.drawText(QRectF(sx - 10, y0 - 22, 20, 14), Qt.AlignCenter, '+')
        p.drawText(QRectF(sx - 10, y1 + 8, 20, 14), Qt.AlignCenter, '\u2212')
        # риски: -100 -75 -50 -25 0 25 50 75 100
        tf = QFont(FONT, 6)
        for val in (-100, -75, -50, -25, 0, 25, 50, 75, 100):
            y = self._pitch_to_y(val)
            major = val % 50 == 0
            ln = 11.0 if val == 0 else (8.0 if major else 5.0)
            col = acc if val == 0 else QColor(200, 194, 218, 160 if major else 95)
            p.setPen(QPen(col, 1.4 if val == 0 else 1.0))
            p.drawLine(QPointF(sx - 6.0 - ln, y), QPointF(sx - 6.0, y))
            p.drawLine(QPointF(sx + 6.0, y), QPointF(sx + 6.0 + ln, y))
            if major:
                p.setFont(tf)
                p.setPen(acc if val == 0 else COL_SUB)
                p.drawText(QRectF(sx + 20.0, y - 6.0, 20.0, 12.0), Qt.AlignLeft | Qt.AlignVCenter, str(abs(val)))
        # ползунок: потёртая заливка акцентом, как у кнопок программы
        cap = self._cap_rect()
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 110))
        p.drawRoundedRect(cap.translated(0, 2.0), 2.5, 2.5)
        p.setOpacity(op * 0.92)
        paint_textured_fill(p, cap, v.accent, seed=61, strength=1.1, fade_right=False)
        p.setOpacity(op)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(with_alpha(acc, 190 if self._pitch_drag else 130), 1.0))
        p.drawRoundedRect(cap.adjusted(0.5, 0.5, -0.5, -0.5), 2.5, 2.5)
        cyc = cap.center().y()
        p.setPen(QPen(QColor(0, 0, 0, 70), 1))
        for d in (-6.0, 6.0):
            p.drawLine(QPointF(cap.left() + 5.0, cyc + d), QPointF(cap.right() - 5.0, cyc + d))
        p.setPen(QPen(with_alpha(acc, 100 if self._pitch_drag else 58), 4.0))
        p.drawLine(QPointF(cap.left() + 3.0, cyc), QPointF(cap.right() - 3.0, cyc))
        p.setPen(QPen(QColor(246, 242, 255), 1.6))
        p.drawLine(QPointF(cap.left() + 3.0, cyc), QPointF(cap.right() - 3.0, cyc))
        p.restore()

    def _paint_edge_btn(self, p, op, acc):
        c = self._btn_center()
        sxf = 1.0 - 2.0 * self._ft  # «<» плавно разворачивается в «>»
        if abs(sxf) < 0.05:
            sxf = 0.05
        p.save()
        p.translate(c)
        p.scale(sxf, 1.0)
        path = QPainterPath()
        path.moveTo(7.0, -23.0)
        path.lineTo(-7.0, 0.0)
        path.lineTo(7.0, 23.0)
        st = QPainterPathStroker()
        st.setWidth(3.4)
        st.setCapStyle(Qt.RoundCap)
        st.setJoinStyle(Qt.RoundJoin)
        body = st.createStroke(path)
        p.setOpacity(op)
        p.setBrush(Qt.NoBrush)
        for w, al in ((9.0, 20), (5.5, 38)):  # мягкое свечение акцентом
            pen = QPen(with_alpha(acc, al), w)
            pen.setCapStyle(Qt.RoundCap)
            pen.setJoinStyle(Qt.RoundJoin)
            p.setPen(pen)
            p.drawPath(path)
        p.setClipPath(body)
        p.setOpacity(op * 0.8)
        p.fillPath(body, QColor(240, 236, 250, 120))
        # потёртая белая текстура программы по контуру стрелки
        paint_textured_fill(p, QRectF(-9.0, -25.0, 18.0, 50.0), QColor(246, 242, 255), seed=77,
                            strength=1.25, fade_right=False)
        p.restore()

    def wheelEvent(self, e):
        self.v._last_move = time.perf_counter()
        m = self.v.main
        m.vol.setValue(m.vol.value() + (3 if e.angleDelta().y() > 0 else -3))

    def _size_for(self, aw, ah):
        return max(120.0, min((ah - 96) / 1.48, aw * (0.64 if self.v.compact else 0.42)))

    def _build_size(self):
        """Размер, под который собираются кэши обложки: считается по ЦЕЛЕВОЙ раскладке,
        пока интерфейс выезжает/уезжает, чтобы не пересобирать текстуры на каждом кадре."""
        v = self.v
        W, H = v.width(), v.height()
        want = v.chrome_want
        sw = 0 if v.compact else int(Sidebar.WIDTH * want)
        aw = max(120.0, max(10, W - sw) - v.side_shift())
        ah = max(160.0, float(max(10, H - v._content_top(want))))
        return self._size_for(aw, ah)

    def params(self):
        v = self.v
        W, H = self.width(), self.height()
        aw = max(120.0, W - v.side_shift())
        ah = max(160.0, float(H))
        size = self._size_for(aw, ah)
        cx = aw / 2.0
        cy = (ah - (1.48 * size + 84)) / 2.0 + 0.70 * size
        return cx, cy, size, cy + 0.78 * size, aw

    def ring_rect(self):
        cx, cy, size, _, _ = self.params()
        r = size * 0.98
        return QRect(int(cx - r) - 2, int(cy - r) - 2, int(2 * r) + 6, int(2 * r) + 6)

    def _get(self, key, build):
        pm = self._cache.get(key)
        if pm is None:
            if len(self._cache) > 64:
                self._cache.clear()
            pm = build()
            self._cache[key] = pm
        return pm

    def _canvas(self, w, h):
        dpr = self.devicePixelRatioF()
        pm = QPixmap(max(1, int(w * dpr)), max(1, int(h * dpr)))
        pm.setDevicePixelRatio(dpr)
        pm.fill(Qt.transparent)
        return pm

    def _warm_want(self, size):
        pix = self.v.cover
        if pix is None or pix.isNull():
            return None
        return (pix.cacheKey(), int(size))

    def _warm(self):
        """Заранее готовит оба состояния обложки (квадрат и пластинка), чтобы переключение не тормозило."""
        pix = self.v.cover
        if pix is None or pix.isNull() or not self.isVisible():
            return
        size = self._build_size()
        self._cover(pix, size, 0.0)
        self._cover(pix, size, 1.0)
        self._warm_key = self._warm_want(size)

    def _shadow(self, size, vin):
        s = int(size)
        vin = round(vin * 8) / 8.0  # меньше вариантов тени -> меньше пересборок во время анимации

        def build():
            d = int(s * 1.45)
            pm = self._canvas(d, d)
            q = QPainter(pm)
            q.setRenderHint(QPainter.Antialiasing)
            q.setPen(Qt.NoPen)
            half = s / 2.0
            for i in range(1, 9):
                g = i * s * 0.012
                q.setBrush(QColor(0, 0, 0, int(26 * (1 - i / 9))))
                rad = lerp(2.0, half, vin) + g * vin
                q.drawRoundedRect(QRectF(d / 2 - half - g, d / 2 - half - g + s * 0.025 + g * 0.4,
                                         s + 2 * g, s + 2 * g), rad, rad)
            q.end()
            return pm
        return self._get(('sh', s, round(vin * 25)), build)

    def _disc(self, size):
        s = int(size)

        def build():
            pm = self._canvas(s, s)
            q = QPainter(pm)
            q.setRenderHint(QPainter.Antialiasing)
            c, half = QPointF(s / 2, s / 2), s / 2
            q.setPen(Qt.NoPen)
            q.setBrush(QColor(11, 10, 14))
            q.drawEllipse(c, half, half)
            q.setBrush(Qt.NoBrush)
            q.setPen(QPen(QColor(225, 220, 238, 18), 1))
            for k in range(9):
                rr = half * (0.52 + 0.45 * k / 8)
                q.drawEllipse(c, rr, rr)
            q.end()
            return pm
        return self._get(('disc', s), build)

    def _sheen(self, size):
        s = int(size)

        def build():
            pm = self._canvas(s, s)
            q = QPainter(pm)
            q.setRenderHint(QPainter.Antialiasing)
            cg = QConicalGradient(s / 2, s / 2, 30)
            for pos, a in ((0.0, 0), (0.08, 28), (0.16, 0), (0.5, 0), (0.58, 28), (0.66, 0)):
                cg.setColorAt(pos, QColor(235, 230, 248, a))
            q.setPen(Qt.NoPen)
            q.setBrush(cg)
            q.drawEllipse(QPointF(s / 2, s / 2), s / 2, s / 2)
            q.end()
            return pm
        return self._get(('sheen', s), build)

    def _cover(self, pix, size, vin):
        c = max(8, int(size * lerp(1.0, 0.46, vin)))

        def build():
            th = self.v.scaled(pix, c)
            pm = self._canvas(c, c)
            q = QPainter(pm)
            q.setRenderHint(QPainter.Antialiasing)
            q.setRenderHint(QPainter.SmoothPixmapTransform)
            seed = (pix.cacheKey() & 0xffff) if (pix is not None and not pix.isNull()) else 17
            if vin < 0.08:
                _paint_vintage_photo(q, QRectF(0, 0, c, c), th, seed=seed, strength=0.95, roughness=0.9)
            else:
                path = QPainterPath()
                rad = lerp(2.0, c / 2.0, vin)
                path.addRoundedRect(QRectF(0, 0, c, c), rad, rad)
                q.setClipPath(path)
                vpm = _vintage_cover_pm(th, c, c, dpr=self.devicePixelRatioF(),
                                        seed=seed, strength=0.9, roughness=0.8, frayed=False)
                q.drawPixmap(QPointF(0, 0), vpm)
            q.end()
            return pm
        return self._get(('cv', pix.cacheKey(), int(size), c, round(vin * 40)), build), c

    def _glow_pm(self):
        key = self.v.accent.rgb()
        if self._glow_key != key:
            pm = QPixmap(160, 160)
            pm.fill(Qt.transparent)
            q = QPainter(pm)
            q.setRenderHint(QPainter.Antialiasing)
            c0, c1 = QColor(self.v.accent), QColor(self.v.accent)
            c0.setAlpha(200)
            c1.setAlpha(0)
            g = QRadialGradient(80, 80, 80)
            g.setColorAt(0, c0)
            g.setColorAt(1, c1)
            q.setPen(Qt.NoPen)
            q.setBrush(g)
            q.drawEllipse(QPointF(80, 80), 80, 80)
            q.end()
            self._glow, self._glow_key = pm, key
        return self._glow

    def draw_cover(self, p, pix, cx, cy, size, alpha, k):
        v = self.v
        vin = v.vin
        sh = self._shadow(size, vin)
        sw = sh.width() / sh.devicePixelRatio()
        p.save()
        p.setOpacity(alpha)
        p.translate(cx, cy)
        p.scale(k, k)
        p.drawPixmap(QPointF(-sw / 2, -sw / 2), sh)
        if vin > 0.01:
            d = self._disc(size)
            dd = d.width() / d.devicePixelRatio()
            p.setOpacity(alpha * vin)
            p.drawPixmap(QPointF(-dd / 2, -dd / 2), d)
            p.setOpacity(alpha)
        p.save()
        if vin > 0.01:
            p.rotate((v.angle % 360) * vin)
        if 0.01 < vin < 0.99:
            # переход: не пересобираем текстурную обложку на каждом кадре, а плавно смешиваем два готовых состояния
            sq, c0 = self._cover(pix, size, 0.0)
            vi, c1 = self._cover(pix, size, 1.0)
            c = lerp(c0, c1, vin)
            rect = QRectF(-c / 2, -c / 2, c, c)
            path = QPainterPath()
            rad = lerp(2.0, c / 2.0, vin)
            path.addRoundedRect(rect, rad, rad)
            p.setClipPath(path)
            p.drawPixmap(rect, sq, QRectF(sq.rect()))
            p.setOpacity(alpha * vin)
            p.drawPixmap(rect, vi, QRectF(vi.rect()))
            p.setOpacity(alpha)
        else:
            cp, c = self._cover(pix, size, vin)
            p.drawPixmap(QPointF(-c / 2, -c / 2), cp)
        p.restore()
        if vin > 0.01:
            sp = self._sheen(size)
            sd = sp.width() / sp.devicePixelRatio()
            p.setOpacity(alpha * vin)
            p.drawPixmap(QPointF(-sd / 2, -sd / 2), sp)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(11, 10, 14))
            p.drawEllipse(QPointF(0, 0), size * 0.035, size * 0.035)
        p.restore()

    def _text(self, p, s, font, rect, color, alpha, glow=False):
        p.setOpacity(max(0.0, min(1.0, alpha)))
        p.setFont(font)
        el = QFontMetrics(font).elidedText(s, Qt.ElideRight, int(rect.width()))
        draw_glow_text(p, rect, Qt.AlignHCenter | Qt.AlignTop, el, color, self.v.accent_light(),
                       spread=1.5 if glow else 1.0, glow_alpha=34 if glow else 20)
        p.setOpacity(1.0)

    def paintEvent(self, e):
        t0 = time.perf_counter()
        v = self.v
        er = e.rect()
        cx, cy, size, ty, aw = self.params()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        spec = v.spec
        if er.intersects(self.ring_rect()):
            gr = size * 0.92
            p.setOpacity(min(1.0, (44 + 88 * spec.bass) / 255.0))
            p.drawPixmap(QRectF(cx - gr, cy - gr, 2 * gr, 2 * gr), self._glow_pm(), QRectF(0, 0, 160, 160))
            p.setOpacity(1.0)
            r0 = size * 0.56
            lv = spec.v[self._band]
            ln = size * (0.015 + 0.17 * lv)
            X0 = (cx + self._cos * r0).tolist()
            Y0 = (cy + self._sin * r0).tolist()
            X1 = (cx + self._cos * (r0 + ln)).tolist()
            Y1 = (cy + self._sin * (r0 + ln)).tolist()
            bucket = np.minimum(5, (lv * 6).astype(int))
            pen = QPen()
            pen.setCapStyle(Qt.FlatCap)
            pen.setWidthF(max(1.8, size * 0.016))
            al = lerp_color(v.accent_light(), QColor(225, 220, 238), 0.35)
            for b in range(6):
                idxs = np.nonzero(bucket == b)[0].tolist()
                if idxs:
                    pen.setColor(with_alpha(al, 45 + 155 * (b + 0.5) / 6))
                    p.setPen(pen)
                    p.drawLines([QLineF(X0[i], Y0[i], X1[i], Y1[i]) for i in idxs])
            bs = self._build_size()
            k = (1 + 0.028 * min(1.0, spec.bass * 1.5)) * (size / bs)
            t = v.trans
            if t < 1.0 and v.prev_cover is not None:
                self.draw_cover(p, v.prev_cover, cx - t * size * 0.22, cy, bs, 1 - t, k)
            self.draw_cover(p, v.cover, cx + (1 - t) * size * 0.22, cy, bs,
                            t if v.prev_cover is not None else 1.0, k)
            self._cover_rect = QRectF(cx - size / 2, cy - size / 2, size, size)
        maxw = min(760.0, aw * 0.82)
        if er.intersects(QRect(int(cx - maxw / 2), int(ty) - 12, int(maxw), 88)):
            t = v.trans
            f1 = QFont(FONT, 17 if v.compact else 22)
            f1.setBold(True)
            f2 = QFont(FONT, 10 if v.compact else 12)
            if t < 1.0 and v.prev_cover is not None:
                self._text(p, v.prev_title, f1, QRectF(cx - maxw / 2, ty - t * 8, maxw, 40), COL_TEXT, 1 - t, True)
                self._text(p, v.prev_sub, f2, QRectF(cx - maxw / 2, ty + 38 - t * 8, maxw, 26), COL_SUB, 1 - t)
            dy = (1 - t) * 10 if v.prev_cover is not None else 0
            a = t if v.prev_cover is not None else 1.0
            self._text(p, v.title, f1, QRectF(cx - maxw / 2, ty + dy, maxw, 40), COL_TEXT, a, True)
            self._text(p, v.sub, f2, QRectF(cx - maxw / 2, ty + 38 + dy, maxw, 26), COL_SUB, a)
        if er.intersects(self._fader_region()):
            self._paint_fader(p)
        p.end()
        if self._warm_key != self._warm_want(self._build_size()) and not self._warm_timer.isActive():
            self._warm_timer.start(250)
        clock().note_paint((time.perf_counter() - t0) * 1000.0)


# ---------------------------------------------------------------- полка библиотеки (Плейлист + Треки)
class SectionHeader(QWidget):
    """Заголовок секции («Плейлист», «Треки») со свечением и тонкой линией вправо, как на скрине."""

    def __init__(self, v, text, parent=None):
        super().__init__(parent)
        self.v = v
        self.text = text

    def paintEvent(self, e):
        z = self.v.shelf_scale
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        f = QFont(FONT, max(11, int(round(16 * z))))
        f.setBold(True)
        p.setFont(f)
        tw = QFontMetrics(f).horizontalAdvance(self.text)
        draw_glow_text(p, QRectF(0, 0, tw + 16, self.height()), Qt.AlignLeft | Qt.AlignVCenter,
                       self.text, COL_TEXT, self.v.accent_light(), spread=1.1)
        x0 = tw + int(round(16 * z))
        if x0 < self.width() - 8:
            cy = self.height() / 2.0 + 1
            lg = QLinearGradient(x0, 0, self.width(), 0)
            lg.setColorAt(0.0, QColor(220, 214, 236, 42))
            lg.setColorAt(0.8, QColor(220, 214, 236, 18))
            lg.setColorAt(1.0, QColor(220, 214, 236, 0))
            p.setPen(QPen(lg, 1.0))
            p.drawLine(QPointF(x0, cy), QPointF(self.width(), cy))


class Card(Appear):
    opened = Signal()
    played = Signal()

    def __init__(self, v, title, sub, pix, parent=None):
        super().__init__(parent)
        self.v, self.title, self.sub, self.pix, self.hov = v, title, sub, pix, 0.0
        self._cv = self._tx = None
        self._cvk = self._txk = None
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)

    def pad(self):
        return max(8, int(round(11 * self.v.shelf_scale)))

    def cover_size(self):
        return max(20, self.width() - 2 * self.pad())

    def set_pix(self, pix):
        self.pix = pix
        self._cvk = None
        self.update()

    def set_sub(self, sub):
        if self.sub != sub:
            self.sub = sub
            self._txk = None
            self.update()

    def invalidate_text(self):
        self._txk = None
        self.update()

    def _h(self, x):
        self.hov = x
        self.update()

    def enterEvent(self, e):
        if self.v.shelf._scrolling:
            super().enterEvent(e)
            return
        self.raise_()
        animate(self, 'h', self.hov, 1.0, 160, on_value=self._h)
        super().enterEvent(e)

    def leaveEvent(self, e):
        animate(self, 'h', self.hov, 0.0, 220, on_value=self._h)
        super().leaveEvent(e)

    def _play_rect(self):
        pad = self.pad()
        s = self.cover_size()
        z = self.v.shelf_scale
        ps = max(26, int(round(38 * z)))
        off = max(7, int(round(10 * z)))
        return QRectF(pad + s - ps - off, pad + s - ps - off, ps, ps)

    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        if self.hov > 0.4 and self._play_rect().contains(e.position()):
            self.played.emit()
        else:
            self.opened.emit()

    def _canvas(self, w, h):
        dpr = self.devicePixelRatioF()
        pm = QPixmap(max(1, int(w * dpr)), max(1, int(h * dpr)))
        pm.setDevicePixelRatio(dpr)
        pm.fill(Qt.transparent)
        return pm

    def _seed(self):
        return (sum(ord(ch) * (i + 11) for i, ch in enumerate(self.title)) + 37) & 0xffff

    def _cover_pm(self, s, pad):
        z = self.v.shelf_scale
        seed = self._seed()
        key = (self.pix.cacheKey(), s, pad, seed, round(z, 2), self.devicePixelRatioF())
        if self._cvk != key:
            pm = self._canvas(s + 2 * pad, s + 2 * pad + 4)
            q = QPainter(pm)
            q.setRenderHint(QPainter.Antialiasing)
            q.setRenderHint(QPainter.SmoothPixmapTransform)
            q.translate(pad, pad)
            # мягкая тень повторяет рваный контур фотокарточки
            torn = _torn_photo_path(QRectF(0, 0, s, s), seed=seed, roughness=1.0)
            q.setPen(Qt.NoPen)
            for i in range(1, 6):
                g = i * 1.15 * z
                q.save()
                q.translate(0, 1.8 * z + g * 0.45)
                q.setBrush(QColor(0, 0, 0, int(25 * (1 - i / 6))))
                q.drawPath(torn)
                q.restore()
            th = self.v.scaled(self.pix, s)
            _paint_vintage_photo(q, QRectF(0, 0, s, s), th, seed=seed, strength=1.05, roughness=1.0, draw_edge=True)
            q.end()
            self._cv, self._cvk = pm, key
        return self._cv

    def _text_pm(self, s):
        z = self.v.shelf_scale
        fs1 = max(8, int(round(11 * z)))
        fs2 = max(7, int(round(9 * z)))
        h1 = max(16, int(round(22 * z)))
        h2 = max(14, int(round(18 * z)))
        th = h1 + h2 + 4
        key = (self.title, self.sub, s, fs1, fs2, th, FONT, self.devicePixelRatioF())
        if self._txk != key:
            pm = self._canvas(s, th)
            q = QPainter(pm)
            q.setRenderHint(QPainter.Antialiasing)
            f1 = QFont(FONT, fs1)
            f1.setBold(True)
            q.setFont(f1)
            t_el = QFontMetrics(f1).elidedText(self.title, Qt.ElideRight, int(s))
            draw_glow_text(q, QRectF(0, 1, s, h1), Qt.AlignLeft | Qt.AlignVCenter,
                           t_el, COL_TEXT, QColor(186, 170, 222), spread=0.95, glow_alpha=26)
            f2 = QFont(FONT, fs2)
            q.setFont(f2)
            s_el = QFontMetrics(f2).elidedText(self.sub, Qt.ElideRight, int(s))
            draw_glow_text(q, QRectF(0, 1 + h1, s, h2), Qt.AlignLeft | Qt.AlignVCenter,
                           s_el, COL_SUB, QColor(168, 155, 205), spread=0.85, glow_alpha=18)
            q.end()
            self._tx, self._txk = pm, key
        return self._tx

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        pad = self.pad()
        s = self.cover_size()
        z = self.v.shelf_scale
        p.setOpacity(self.app)
        p.translate(0, (1 - self.app) * 16)
        p.save()
        if self.hov > 0.002:
            c = QPointF(pad + s / 2.0, pad + s / 2.0)
            sc = 1.0 + 0.034 * self.hov
            p.translate(c)
            p.scale(sc, sc)
            p.translate(-c)
        p.drawPixmap(QPointF(0, 0), self._cover_pm(s, pad))
        if self.hov > 0.01:
            pr = self._play_rect()
            pr.translate(0, (1 - self.hov) * 8)
            p.setOpacity(self.app * self.hov)
            p.setPen(QPen(with_alpha(self.v.accent_light(), 190), 1.0))
            p.setBrush(QColor(12, 10, 18, 225))
            p.drawRoundedRect(pr, 3, 3)
            ip = pr.width() * 0.25
            draw_glow_icon(p, 'play', pr.adjusted(ip, ip, -ip, -ip), QColor(245, 240, 255), self.v.accent_light(), spread=0.9)
        p.restore()
        p.setOpacity(self.app)
        p.drawPixmap(QPointF(pad, pad + s + max(5, int(round(6 * z)))), self._text_pm(s))


class TrackRow(Appear):
    def __init__(self, v, path, idx, parent=None, ctx_playlist=None):
        super().__init__(parent)
        self.v, self.path, self.idx, self.hov = v, path, idx, 0.0
        self.ctx_playlist = ctx_playlist
        self._pm = None
        self._pmk = None
        self.setFixedHeight(max(32, int(round(40 * v.shelf_scale))))
        self.setCursor(Qt.PointingHandCursor)

    def _h(self, x):
        self.hov = x
        self.update()

    def enterEvent(self, e):
        if self.v.shelf._scrolling:
            super().enterEvent(e)
            return
        animate(self, 'h', self.hov, 1.0, 120, on_value=self._h)
        super().enterEvent(e)

    def leaveEvent(self, e):
        if self.hov > 0.001:
            animate(self, 'h', self.hov, 0.0, 170, on_value=self._h)
        super().leaveEvent(e)

    def _heart_rect(self):
        z = self.v.shelf_scale
        sz = max(18, int(round(24 * z)))
        bh = self.height()
        return QRectF(self.width() - int(round(104 * z)), (bh - sz) / 2.0, sz, sz)

    def _plus_rect(self):
        z = self.v.shelf_scale
        sz = max(18, int(round(24 * z)))
        bh = self.height()
        return QRectF(self.width() - int(round(134 * z)), (bh - sz) / 2.0, sz, sz)

    def mousePressEvent(self, e):
        v = self.v
        if e.button() == Qt.RightButton:
            menu = QMenu(self)
            a1 = menu.addAction(tr('Играть'))
            a2 = menu.addAction(tr('Играть следующим'))
            a3 = menu.addAction(tr('Добавить в очередь'))
            a4 = menu.addAction(tr('В избранное / убрать'))
            r = menu.exec(e.globalPosition().toPoint())
            if r == a1:
                v.play_track(self.path, ctx_playlist=self.ctx_playlist)
            elif r == a2:
                v.queue_add([self.path], front=True)
            elif r == a3:
                v.queue_add([self.path])
            elif r == a4:
                v.main.toggle_fav(self.path)
        elif e.button() == Qt.LeftButton:
            if self._heart_rect().contains(e.position()):
                v.main.toggle_fav(self.path)
            elif self._plus_rect().contains(e.position()):
                v.queue_add([self.path])
            else:
                v.play_track(self.path, ctx_playlist=self.ctx_playlist)

    def _row_pm(self, w, h, now, heard, dur):
        v, m = self.v, self.v.main
        z = v.shelf_scale
        dpr = self.devicePixelRatioF()
        key = (w, h, round(z, 2), now, heard, dur, v.accent.rgb() if now else 0, FONT, dpr)
        if self._pmk != key:
            pm = QPixmap(max(1, int(w * dpr)), max(1, int(h * dpr)))
            pm.setDevicePixelRatio(dpr)
            pm.fill(Qt.transparent)
            q = QPainter(pm)
            q.setRenderHint(QPainter.Antialiasing)
            bh = float(h) - 2.0

            f0 = QFont(FONT, max(8, int(round(10 * z))))
            q.setFont(f0)
            draw_glow_text(q, QRectF(8 * z, 1, 32 * z, bh), Qt.AlignCenter, str(self.idx),
                           COL_TEXT if now else COL_SUB, v.accent_light() if now else COL_SUB,
                           spread=0.9, glow_alpha=28 if now else 16)

            f = QFont(FONT, max(9, int(round(11 * z))))
            if now:
                f.setBold(True)
            q.setFont(f)
            tx = 48 * z
            right_reserve = 148 * z
            tw = max(20, w - tx - right_reserve)
            t_el = QFontMetrics(f).elidedText(m.name_of(self.path), Qt.ElideRight, int(tw))
            if now:
                draw_glow_text(q, QRectF(tx, 1, tw, bh), Qt.AlignLeft | Qt.AlignVCenter,
                               t_el, QColor(246, 242, 255), v.accent_light(), spread=1.1, glow_alpha=36)
            else:
                tc = QColor(225, 220, 236, 130 if heard else 224)
                draw_glow_text(q, QRectF(tx, 1, tw, bh), Qt.AlignLeft | Qt.AlignVCenter,
                               t_el, tc, QColor(178, 165, 212), spread=0.9, glow_alpha=14 if heard else 22)

            if dur and dur > 0:
                fd = QFont(FONT, max(8, int(round(10 * z))))
                q.setFont(fd)
                draw_glow_text(q, QRectF(w - 76 * z, 1, 46 * z, bh), Qt.AlignRight | Qt.AlignVCenter,
                               v.lib.fmt(dur), COL_TEXT if now else COL_SUB,
                               v.accent_light() if now else COL_SUB, spread=0.85, glow_alpha=24 if now else 15)
            q.end()
            self._pm, self._pmk = pm, key
        return self._pm

    def paintEvent(self, e):
        v, m = self.v, self.v.main
        z = v.shelf_scale
        w, h = self.width(), self.height()
        bh = float(h) - 2.0
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if self.app < 0.999:
            p.setOpacity(self.app)
            p.translate(0, (1 - self.app) * 10)
        now = m.cur == self.path
        row_r = QRectF(0, 1, w, bh)
        if now:
            paint_textured_fill(p, row_r, v.accent, seed=(self.idx % 6) + 1,
                                strength=1.08, fade_right=True)
        elif self.hov > 0.01:
            p.save()
            p.setOpacity(self.app * self.hov * 0.44)
            paint_textured_fill(p, row_r, QColor(184, 174, 210), seed=(self.idx % 6) + 17,
                                strength=0.68, fade_right=True)
            p.restore()

        heard = self.path in m.heard and not now
        dur = v.dur_cache.get(self.path)
        p.drawPixmap(QPointF(0, 0), self._row_pm(w, h, now, heard, dur))

        fav = self.path in m.favs
        if self.hov > 0.05:
            pr = self._plus_rect()
            ip = pr.width() * 0.2
            paint_icon(p, 'plus', pr.adjusted(ip, ip, -ip, -ip), QColor(225, 220, 238, int(190 * self.hov)))
        if fav or self.hov > 0.05:
            hr = self._heart_rect()
            ih = hr.width() * 0.16
            paint_icon(p, 'heart_fill' if fav else 'heart', hr.adjusted(ih, ih, -ih, -ih),
                       v.accent_light() if fav else QColor(225, 220, 238, int(190 * self.hov)))

        if now:
            isz = max(12.0, 15.0 * z)
            ir = QRectF(w - 24 * z, 1 + (bh - isz) / 2.0, isz, isz)
            if m.eng.playing:
                draw_glow_icon(p, 'play', ir, QColor(236, 232, 246), v.accent_light(), spread=0.9)
            else:
                paint_icon(p, 'pause', ir, QColor(185, 178, 200))


class ShelfHeader(Appear):
    """Заголовок вложенной папки или «Избранного» с крошками, обложкой и кнопками."""

    def __init__(self, v, title, sub, pix, parent=None):
        super().__init__(parent)
        self.v, self.title, self.sub, self.pix = v, title, sub, pix
        self.b_back = ActionButton(v, tr('Назад'), 'back', self, False)
        self.b_play = ActionButton(v, tr('Играть'), 'play', self, True)
        self.b_shuf = ActionButton(v, tr('Вперемешку'), 'shuffle', self, False)
        self.b_back.clicked.connect(v.back)

    def size_px(self):
        base = 82 if self.v.compact else 108
        return max(58, int(round(base * self.v.shelf_scale)))

    def relayout(self):
        z = self.v.shelf_scale
        self.b_back.apply_scale(z)
        self.b_play.apply_scale(z)
        self.b_shuf.apply_scale(z)
        s = self.size_px()
        x = s + int(round(20 * z)) if self.pix is not None else 0
        y = max(int(round(68 * z)), s - self.b_play.height())
        self.b_back.move(x, y)
        bx = x + self.b_back.width() + int(round(8 * z))
        self.b_play.move(bx, y)
        self.b_shuf.move(bx + self.b_play.width() + int(round(8 * z)), y)
        self.setFixedHeight(max(s, y + self.b_play.height()) + int(round(12 * z)))

    def paintEvent(self, e):
        v = self.v
        z = v.shelf_scale
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.setOpacity(self.app)
        s = self.size_px()
        x = 0
        if self.pix is not None:
            th = v.scaled(self.pix, s)
            r = QRectF(0, 0, s, s)
            seed = (sum(ord(ch) * (i + 7) for i, ch in enumerate(self.title)) + 19) & 0xffff
            _paint_vintage_photo(p, r, th, seed=seed, strength=1.0, roughness=0.85, draw_edge=True)
            x = s + int(round(20 * z))
        f1 = QFont(FONT, max(12, int(round((17 if v.compact else 22) * z))))
        f1.setBold(True)
        p.setFont(f1)
        w = max(20, self.width() - x)
        t_el = QFontMetrics(f1).elidedText(self.title, Qt.ElideRight, int(w))
        draw_glow_text(p, QRectF(x, 2 * z, w, 38 * z), Qt.AlignLeft | Qt.AlignVCenter,
                       t_el, COL_TEXT, v.accent_light(), spread=1.15, glow_alpha=34)
        f2 = QFont(FONT, max(8, int(round(10 * z))))
        p.setFont(f2)
        draw_glow_text(p, QRectF(x, 38 * z, w, 22 * z), Qt.AlignLeft | Qt.AlignVCenter,
                       self.sub, COL_SUB, v.accent_light(), spread=0.9, glow_alpha=18)


class ShelfContent(QWidget):
    def __init__(self, v):
        super().__init__()
        self.v = v
        self.kids, self.cards, self.rows = [], [], []
        self.header = None
        self.sec1 = self.sec2 = None

    def _clear(self):
        for w in self.kids:
            w.hide()
            w.deleteLater()
        self.kids, self.cards, self.rows = [], [], []
        self.header = self.sec1 = self.sec2 = None

    def _add(self, w):
        self.kids.append(w)
        w.show()
        return w

    def populate_empty(self):
        self._clear()
        v = self.v
        lab = QLabel(tr('Выбери папку с музыкой'), self)
        lab.setStyleSheet('color:#e6e1f0;font-size:22px;font-weight:600;background:transparent')
        lab.setAlignment(Qt.AlignCenter)
        self.empty_lab = self._add(lab)
        b = ActionButton(v, tr('Выбрать папку'), 'folder', self, True)
        b.clicked.connect(v.main.choose_root)
        self.empty_btn = self._add(b)
        self.relayout()

    def populate(self, title, sub, hpix, dirs, tracks, path, is_root=False, tracks_title=tr('Треки'), tracks_ctx=None):
        self._clear()
        v = self.v
        if not is_root:
            self.header = self._add(ShelfHeader(v, title, sub, hpix, self))
            self.header.b_play.clicked.connect(lambda: v.play_dir(path, False))
            self.header.b_shuf.clicked.connect(lambda: v.play_dir(path, True))
            self.header.appear(0)
        self.sec1 = self._add(SectionHeader(v, tr('Плейлист'), self)) if dirs else None
        for i, (dpath, name, cnt, item) in enumerate(dirs):
            pix = fav_placeholder(360) if dpath == FAV_DIR else name_placeholder(name, 180)
            card = self._add(Card(v, name, plural_tracks(cnt), pix, self))
            card.opened.connect(lambda dp=dpath: v.open_folder(dp))
            card.played.connect(lambda dp=dpath: v.play_dir(dp, False))
            if i < 18:
                card.appear(min(40 + i * 24, 360))
            else:
                card.app = 1.0
            self.cards.append(card)
            if dpath != FAV_DIR:
                v.cover_queue.append((card, dpath, item))
        self.sec2 = self._add(SectionHeader(v, tracks_title, self)) if tracks else None
        for i, tp in enumerate(tracks):
            row = self._add(TrackRow(v, tp, i + 1, self, ctx_playlist=tracks_ctx))
            if i < 24:
                row.appear(min(40 + (min(len(dirs), 12) + i) * 14, 360))
            else:
                row.app = 1.0
            self.rows.append(row)
            if tp not in v.dur_cache:
                v.dur_queue.append((row, tp))
        self.relayout()
        if v.cover_queue:
            v.ct.start()
        if v.dur_queue:
            v.dt_timer.start()

    def invalidate_fonts(self):
        for c in self.cards:
            c.invalidate_text()
        self.relayout()
        self.update()

    def resizeEvent(self, e):
        self.relayout()

    def tick(self):
        for r in self.rows:
            if r.path == self.v.main.cur:
                r.update()

    def relayout(self):
        W = self.width()
        v = self.v
        if not self.kids:
            return
        if self.header is None and not self.cards and not self.rows:
            self.empty_lab.setGeometry(0, int(self.parent().height() * 0.28) if self.parent() else 100, W, 44)
            self.empty_btn.move((W - self.empty_btn.width()) // 2, self.empty_lab.y() + 62)
            return
        z = v.shelf_scale
        pad = max(8, int(round(11 * z)))
        mg = max(pad, int(round((14 if v.compact else 28) * min(1.15, z))))
        y = int(round(10 * z))
        if self.header is not None:
            self.header.relayout()
            self.header.setGeometry(mg, y, max(10, W - 2 * mg), self.header.height())
            y += self.header.height() + int(round(16 * z))
        gap = max(16, int(round(24 * z)))
        if self.cards:
            if self.sec1 is not None:
                sh = max(24, int(round(32 * z)))
                self.sec1.setGeometry(mg, int(y), max(10, W - 2 * mg), sh)
                self.sec1.update()
                y += sh + max(10, int(round(12 * z)))
            avail = max(80, W - 2 * mg)
            tgt = int(round((142 if v.compact else 184) * z))
            cols = max(1, (avail + gap) // max(1, tgt + gap))
            cw = max(64, min(int(round(224 * z)), (avail - (cols - 1) * gap) // cols))
            th = max(38, int(round(48 * z)))
            row_gap = max(14, int(round(18 * z)))
            step_x = cw + gap
            row_h = cw + th + row_gap
            y0 = int(y)
            for i, c in enumerate(self.cards):
                cx = mg + (i % cols) * step_x
                cy = y0 + (i // cols) * row_h
                c.setGeometry(cx - pad, cy - pad, cw + 2 * pad, cw + th + 2 * pad)
                c.update()
            y = y0 + ((len(self.cards) - 1) // cols + 1) * row_h + max(10, int(round(12 * z)))
        if self.rows:
            if self.sec2 is not None:
                sh = max(24, int(round(32 * z)))
                self.sec2.setGeometry(mg, int(y), max(10, W - 2 * mg), sh)
                self.sec2.update()
                y += sh + int(round(8 * z))
            rh = max(32, int(round(40 * z)))
            for r in self.rows:
                r.setFixedHeight(rh)
                r.setGeometry(mg, int(y), max(10, W - 2 * mg), rh)
                r.update()
                y += rh
        self.setMinimumHeight(int(y + 40))


class ShelfPage(QScrollArea):
    def __init__(self, v):
        super().__init__(v)
        self.v = v
        self.setWidgetResizable(True)
        self.setFrameShape(QScrollArea.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBar(ScrollBar(v, self))
        self.content = ShelfContent(v)
        self.setWidget(self.content)
        self.content.setAutoFillBackground(False)
        self.viewport().setAutoFillBackground(False)
        self.setStyleSheet("""
            QScrollArea { background: transparent; border: none; }
            QScrollBar:vertical { background: transparent; width: 8px; margin: 4px 2px; }
            QScrollBar::handle:vertical { background: rgba(215,208,232,0.18); border-radius: 2px; min-height: 40px; }
            QScrollBar::handle:vertical:hover { background: rgba(215,208,232,0.34); }
            QScrollBar::add-line, QScrollBar::sub-line { height: 0; }
        """)
        self._scrolling = False
        self._tgt = 0.0
        self._cur = 0.0
        self._last_set = None

    def wheelEvent(self, e):
        sb = self.verticalScrollBar()
        if not self._scrolling or sb.value() != self._last_set:
            self._cur = float(sb.value())
            self._tgt = self._cur
            self._last_set = sb.value()
        self._tgt = max(0.0, min(float(sb.maximum()), self._tgt - e.angleDelta().y() * 0.95))
        self._scrolling = True
        clock().kick()
        e.accept()

    def step_scroll(self, dt):
        if not self._scrolling:
            return False
        sb = self.verticalScrollBar()
        if sb.isSliderDown() or (self._last_set is not None and sb.value() != self._last_set):
            self._scrolling = False
            return False
        diff = self._tgt - self._cur
        if abs(diff) < 0.6:
            self._cur = self._tgt
            self._scrolling = False
            v = int(round(self._tgt))
            self._last_set = v
            sb.setValue(v)
            return False
        self._cur += diff * (1.0 - math.exp(-dt * 18.0))
        v = int(round(self._cur))
        self._last_set = v
        sb.setValue(v)
        return True


# ---------------------------------------------------------------- страница «Настройки»
class SettingsPage(QScrollArea):
    def __init__(self, v):
        super().__init__(v)
        self.v = v
        self.setWidgetResizable(True)
        self.setFrameShape(QScrollArea.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBar(ScrollBar(v, self))
        self.inner = QWidget()
        self.setWidget(self.inner)  # setWidget включает заливку серым — отключаем уже после него
        self.inner.setAutoFillBackground(False)
        self.viewport().setAutoFillBackground(False)

        lay = QVBoxLayout(self.inner)
        lay.setContentsMargins(28, 18, 28, 32)
        lay.setSpacing(14)

        def section(name):
            h = SectionHeader(v, name)
            h.setFixedHeight(32)
            lay.addWidget(h)

        # Библиотека
        section(tr('Библиотека'))
        self.lbl_dir = QLabel('')
        self.lbl_dir.setWordWrap(True)
        self.lbl_dir.setStyleSheet('color:#968fa6; background:transparent;')
        lay.addWidget(self.lbl_dir)
        row_dir = QHBoxLayout()
        row_dir.setSpacing(8)
        b_ch = QPushButton(tr('Выбрать папку (Ctrl+O)'))
        b_ch.clicked.connect(v.main.choose_root)
        b_rf = QPushButton(tr('Обновить папку (F5)'))
        b_rf.clicked.connect(v.main.reload_root)
        row_dir.addWidget(b_ch)
        row_dir.addWidget(b_rf)
        row_dir.addStretch()
        lay.addLayout(row_dir)

        # Шрифт
        section(tr('Шрифт'))
        self.lbl_font = QLabel('')
        self.lbl_font.setStyleSheet('color:#968fa6; background:transparent;')
        lay.addWidget(self.lbl_font)
        row_f = QHBoxLayout()
        row_f.setSpacing(8)
        bf_def = QPushButton(tr("По умолчанию (Mom's Typewriter)"))
        bf_def.clicked.connect(v.main.apply_default_font)
        bf_pick = QPushButton(tr('Выбрать шрифт…'))
        bf_pick.clicked.connect(v.main.choose_font)
        row_f.addWidget(bf_def)
        row_f.addWidget(bf_pick)
        row_f.addStretch()
        lay.addLayout(row_f)

        # Оформление
        section(tr('Оформление'))
        self.chk_grunge = CheckBox(tr('Визуальный шум, зерно и потёртости'))
        self.chk_grunge.setChecked(v.grunge)
        self.chk_grunge.toggled.connect(v.set_grunge)
        lay.addWidget(self.chk_grunge)

        self.chk_vinyl = CheckBox(tr('Пластинка (винил) на экране «Плеер»'))
        self.chk_vinyl.setChecked(v.vinyl)
        self.chk_vinyl.toggled.connect(v.set_vinyl)
        lay.addWidget(self.chk_vinyl)

        row_z = QHBoxLayout()
        row_z.setSpacing(8)
        lab_z = QLabel(tr('Масштаб папок (Ctrl+ / Ctrl− / Ctrl+0):'))
        lab_z.setStyleSheet('color:#cfc9dc; background:transparent;')
        self.lbl_zoom = QLabel('100%')
        self.lbl_zoom.setStyleSheet('color:#a891d6; min-width:44px; background:transparent;')
        bz_m = QPushButton('−')
        bz_m.setFixedWidth(34)
        bz_m.clicked.connect(lambda: v.zoom_shelf(-0.1))
        bz_p = QPushButton('+')
        bz_p.setFixedWidth(34)
        bz_p.clicked.connect(lambda: v.zoom_shelf(0.1))
        bz_0 = QPushButton(tr('Сброс'))
        bz_0.clicked.connect(lambda: v.zoom_shelf(0))
        for w in (lab_z, bz_m, self.lbl_zoom, bz_p, bz_0):
            row_z.addWidget(w)
        row_z.addStretch()
        lay.addLayout(row_z)

        # Режимы и справка
        section(tr('Интерфейс и управление'))
        row_m = QHBoxLayout()
        row_m.setSpacing(8)
        bm_mini = QPushButton(tr('Мини-режим (Ctrl+M)'))
        bm_mini.clicked.connect(v.main.toggle_mini)
        bm_foc = QPushButton(tr('Режим фокуса (F11)'))
        bm_foc.clicked.connect(v.toggle_focus)
        bm_hlp = QPushButton(tr('Горячие клавиши'))
        bm_hlp.clicked.connect(v.main.show_help)
        for w in (bm_mini, bm_foc, bm_hlp):
            row_m.addWidget(w)
        row_m.addStretch()
        lay.addLayout(row_m)

        # Язык
        section(tr('Язык'))
        row_l = QHBoxLayout()
        row_l.setSpacing(8)
        self.cmb_lang = QComboBox()
        self.cmb_lang.addItem('English', 'en')
        self.cmb_lang.addItem('Русский', 'ru')
        self.cmb_lang.setCurrentIndex(0 if i18n.LANG == 'en' else 1)
        self.cmb_lang.activated.connect(self._on_lang)
        row_l.addWidget(self.cmb_lang)
        hint = QLabel(tr('Приложение перезапустится, чтобы применить язык'))
        hint.setStyleSheet('color:#968fa6; background:transparent;')
        row_l.addWidget(hint)
        row_l.addStretch()
        lay.addLayout(row_l)

        lay.addStretch(1)
        self.lbl_ver = QLabel('v1.0.2 by Phrq')
        self.lbl_ver.setAlignment(Qt.AlignCenter)
        self.lbl_ver.setStyleSheet('color:#6f6882; background:transparent; font-size:11px;')
        lay.addWidget(self.lbl_ver)
        for lbl in self.inner.findChildren(QLabel):
            apply_soft_text(lbl, QColor(168, 154, 208, 85), 6.0)
        self.restyle()
        self.sync()

    def _on_lang(self, i):
        self.v.main.change_language(self.cmb_lang.itemData(i))

    def sync(self):
        m = self.v.main
        self.lbl_dir.setText(f"{tr('Папка: ')}{m.root}" if m.root else tr('Папка не выбрана'))
        self.lbl_font.setText(f"{tr('Текущий шрифт: ')}{m.font_family}")
        self.lbl_zoom.setText(f'{int(round(self.v.shelf_scale * 100))}%')
        if self.chk_grunge.isChecked() != self.v.grunge:
            self.chk_grunge.blockSignals(True)
            self.chk_grunge.setChecked(self.v.grunge)
            self.chk_grunge.blockSignals(False)
        if self.chk_vinyl.isChecked() != self.v.vinyl:
            self.chk_vinyl.blockSignals(True)
            self.chk_vinyl.setChecked(self.v.vinyl)
            self.chk_vinyl.blockSignals(False)

    def restyle(self):
        a = self.v.accent_light().name()
        self.setStyleSheet(f"""
            QScrollArea {{ background: transparent; border: none; }}
            QPushButton {{ background: rgba(255,255,255,0.05); border: 1px solid rgba(215,208,232,0.18);
                          border-radius: 3px; padding: 7px 12px; color: #e6e1f0; }}
            QPushButton:hover {{ background: rgba(132,105,184,0.22); border-color: {a}; }}
            QComboBox {{ background: #14111b; border: 1px solid #302a3d; border-radius: 3px; padding: 4px 10px; color: #e6e1f0; }}
            QComboBox QAbstractItemView {{ background: #100e15; color: #e6e1f0; selection-background-color: {a}; }}
            QCheckBox {{ color: #e6e1f0; background: transparent; spacing: 8px; }}
            QCheckBox::indicator {{ width: 15px; height: 15px; border-radius: 2px; background: #13111a; border: 1px solid #3c354c; }}
            QCheckBox::indicator:checked {{ background: {a}; border-color: {a}; }}
            QScrollBar:vertical {{ background: transparent; width: 8px; }}
            QScrollBar::handle:vertical {{ background: rgba(215,208,232,0.18); border-radius: 2px; min-height: 30px; }}
            QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
        """)


# ---------------------------------------------------------------- поиск
class SearchEdit(QLineEdit):
    def __init__(self, ov):
        super().__init__()
        self.ov = ov

    def keyPressEvent(self, e):
        k = e.key()
        if k == Qt.Key_Escape:
            self.ov.close_()
        elif k in (Qt.Key_Down, Qt.Key_Up):
            self.ov.move_sel(1 if k == Qt.Key_Down else -1)
        elif k in (Qt.Key_Return, Qt.Key_Enter):
            self.ov.activate_current()
        else:
            super().keyPressEvent(e)


class SearchOverlay(QWidget):
    def __init__(self, v):
        super().__init__(v)
        self.v, self.t = v, 0.0
        self.hide()
        self.panel = Panel(self)
        self.panel.radius = 4
        lay = QVBoxLayout(self.panel)
        lay.setContentsMargins(16, 14, 16, 14)
        row = QHBoxLayout()
        self.edit = SearchEdit(self)
        self.edit.setPlaceholderText(tr('Поиск по папкам и трекам…'))
        self.chk = CheckBox(tr('по текстам'))
        row.addWidget(self.edit, 1)
        row.addWidget(self.chk)
        self.list = QListWidget()
        self.list.setVerticalScrollBar(ScrollBar(v, self.list))
        self.list.itemActivated.connect(self._pick)
        self.list.itemClicked.connect(self._pick)
        lay.addLayout(row)
        lay.addWidget(self.list, 1)
        self.panel.setStyleSheet("""
            QLineEdit { background: rgba(255,255,255,0.06); border: 1px solid rgba(215,208,232,0.22);
                        border-radius: 3px; padding: 9px 12px; color: #e6e1f0; font-size: 15px; }
            QLineEdit:focus { border-color: #9e84cf; }
            QCheckBox { color: rgba(215,208,232,0.82); background: transparent; }
            QListWidget { background: transparent; border: none; outline: none; }
            QListWidget::item { padding: 8px 10px; border-radius: 2px; color: rgba(232,226,244,0.92); font-size: 14px; }
            QListWidget::item:hover { background: rgba(255,255,255,0.07); }
            QListWidget::item:selected { background: rgba(132,105,184,0.34); }
            QScrollBar:vertical { background: transparent; width: 7px; }
            QScrollBar::handle:vertical { background: rgba(215,208,232,0.2); border-radius: 2px; }
            QScrollBar::add-line, QScrollBar::sub-line { height: 0; }
        """)
        self.deb = QTimer(self)
        self.deb.setSingleShot(True)
        self.deb.timeout.connect(self.refresh)
        self.edit.textChanged.connect(lambda: self.deb.start(120))
        self.chk.toggled.connect(self.refresh)
        self._ico_dir, self._ico_trk = make_icon('folder', '#d8d2e6'), make_icon('note', '#d8d2e6')

    def place(self):
        W, H = self.v.width(), self.v.height()
        pw = min(640, W - 32)
        ph = min(500, H - 120)
        self.setGeometry(0, 0, W, H)
        self.panel.setGeometry(int((W - pw) / 2), int(H * 0.12 - (1 - self.t) * 20), pw, ph)

    def open(self):
        self.place()
        self.show()
        self.raise_()
        if hasattr(self.v, 'noise'):
            self.v.noise.raise_()
        self.edit.setFocus()
        self.edit.selectAll()
        animate(self, 't', self.t, 1.0, 220, on_value=self._t)
        self.refresh()

    def close_(self):
        def done():
            if self.t < 0.01:
                self.hide()
        animate(self, 't', self.t, 0.0, 180, on_value=self._t, on_done=done)
        self.v.setFocus()

    def _t(self, x):
        self.t = x
        self.place()
        self.update()

    def mousePressEvent(self, e):
        if not self.panel.geometry().contains(e.position().toPoint()):
            self.close_()

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(4, 3, 7, int(185 * self.t)))

    def refresh(self):
        v, m = self.v, self.v.main
        q = self.edit.text().strip().lower()
        self.list.clear()
        if not q:
            return
        n = 0
        for path in v.dirs:
            if path == m.root:
                continue
            if q in os.path.basename(path).lower():
                it = QListWidgetItem(self._ico_dir, os.path.basename(path) + tr('   —   папка'))
                it.setData(Qt.UserRole, ('dir', path))
                self.list.addItem(it)
                n += 1
                if n >= 8:
                    break
        cnt = 0
        lyr = self.chk.isChecked()
        for path, rel in v.rel.items():
            if q in rel or (lyr and q in m.lyrics_text(path).lower()):
                album = os.path.basename(os.path.dirname(path))
                it = QListWidgetItem(self._ico_trk, f'{m.name_of(path)}   ·   {album}')
                it.setData(Qt.UserRole, ('track', path))
                self.list.addItem(it)
                cnt += 1
                if cnt >= 40:
                    break
        if self.list.count():
            self.list.setCurrentRow(0)

    def move_sel(self, d):
        r = self.list.currentRow() + d
        if 0 <= r < self.list.count():
            self.list.setCurrentRow(r)

    def activate_current(self):
        it = self.list.currentItem()
        if it:
            self._pick(it)

    def _pick(self, it):
        kind, path = it.data(Qt.UserRole)
        self.close_()
        if kind == 'dir':
            self.v.open_folder(path)
        else:
            self.v.play_track(path)


# ---------------------------------------------------------------- главный иммерсивный вид
class ImmersiveView(QWidget):
    _side_snap = None
    _side_to = 0.0
    _acc_poll = 0.0
    _acc_rows = 0.0
    _latency = 0
    show_fps = False
    chrome_want = 1.0

    def __init__(self, main, lib):
        super().__init__()
        self.main, self.lib = main, lib
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.accent = QColor(DEFAULT_ACCENT)
        self.acc_from, self.acc_to = QColor(self.accent), QColor(self.accent)
        self.cover, self.prev_cover = main.cover_pix, None
        self.title, self.sub = main.lbl_title.text(), main.lbl_sub.text()
        self.prev_title = self.prev_sub = ''
        self.src_cur = self.src_prev = None
        self.bg_cur = self.bg_prev = None
        self.bg_mix = 1.0
        self.trans = 1.0
        self.page = 0.0
        self.view_mode = 'library'  # 'library' | 'favs' | 'player' | 'settings'
        self.spec = Spectrum()
        self.vinyl = bool(main.st.get('vinyl', False))
        main.eng.vinyl_brake = self.vinyl
        self.grunge = bool(main.st.get('grunge', True))
        self.vin = 1.0 if self.vinyl else 0.0
        self.angle = self.spin = 0.0
        self.focus = False
        self.chrome = 1.0
        self.compact = False
        self.side_t, self.side_idx = 0.0, -1
        self.dirs, self.rel, self.counts = {}, {}, {}
        self.cur_dir = ''
        self.cover_cache, self.cover_queue = {}, []
        self.dur_cache, self.dur_queue = {}, []
        self._sc = {}
        self._cur = None
        self._playing = None
        self._q = None
        self._lib_sig = None
        self._first_poll = True
        self._t = time.perf_counter()
        self._last_mouse, self._last_move = QCursor.pos(), time.perf_counter()
        self._was_max = False
        self.shelf_scale = max(0.6, min(1.8, float(main.st.get('shelf_scale', 1.0))))
        self._fav_sig = None
        self._last_root = ''

        self.sidebar = Sidebar(self)
        self.cnav = CompactNav(self)
        self.topbar = TopBar(self)
        self.shelf = ShelfPage(self)
        self.player = PlayerPage(self)
        self.settings = SettingsPage(self)
        self.side = SidePanel(self)
        self.search = SearchOverlay(self)
        self.noise = GrungeOverlay(self)

        # связи сайдбара
        sb = self.sidebar
        sb.logo.clicked.connect(lambda: self.open_folder(main.root))
        sb.n_player.clicked.connect(lambda: self.set_view('player'))
        sb.n_lib.clicked.connect(self._open_library_tab)
        sb.n_fav.clicked.connect(lambda: self.open_folder(FAV_DIR))
        sb.n_set.clicked.connect(lambda: self.set_view('settings'))
        sb.b_search.clicked.connect(self.search.open)
        sb.b_refresh.clicked.connect(main.reload_root)
        sb.b_lyr.clicked.connect(lambda: self.toggle_side(0))
        sb.b_que.clicked.connect(lambda: self.toggle_side(1))
        sb.b_eq.clicked.connect(lambda: self.toggle_side(2))
        sb.b_vol.clicked.connect(self._mute)
        sb.vol.changed.connect(lambda x: main.vol.setValue(int(round(x * 100))))
        sb.vol.set_value(main.vol.value() / 100)

        # связи компактной панели
        cn = self.cnav
        cn.b_player.clicked.connect(lambda: self.set_view('player'))
        cn.b_lib.clicked.connect(self._open_library_tab)
        cn.b_fav.clicked.connect(lambda: self.open_folder(FAV_DIR))
        cn.b_set.clicked.connect(lambda: self.set_view('settings'))
        cn.b_search.clicked.connect(self.search.open)
        cn.b_refresh.clicked.connect(main.reload_root)
        cn.b_lyr.clicked.connect(lambda: self.toggle_side(0))
        cn.b_que.clicked.connect(lambda: self.toggle_side(1))
        cn.b_eq.clicked.connect(lambda: self.toggle_side(2))

        # связи верхней панели плеера
        tb = self.topbar
        tb.b_prev.clicked.connect(main.prev_track)
        tb.b_play.clicked.connect(main.toggle_play)
        tb.b_next.clicked.connect(lambda: main.next_track())
        tb.b_shuf.clicked.connect(self._shuffle)
        tb.b_shuf.setChecked(main.shuffle)
        tb.b_rep.clicked.connect(main.toggle_repeat)
        tb.b_fav.clicked.connect(lambda: main.toggle_fav())
        tb.b_focus.clicked.connect(self.toggle_focus)
        tb.b_mini.clicked.connect(main.toggle_mini)
        tb.seek.released.connect(self._seek)

        self.ct = QTimer(self)
        self.ct.setInterval(26)
        self.ct.timeout.connect(self._cover_step)
        self.dt_timer = QTimer(self)
        self.dt_timer.setInterval(24)
        self.dt_timer.timeout.connect(self._dur_step)

        self.shelf.show()
        self.player.hide()
        self.settings.hide()
        self.side.hide()
        self.search.hide()
        self.noise.raise_()
        self._sync_nav()
        self._layout()

    # ---------- цвет и кэш
    def accent_light(self):
        return QColor(self.accent).lighter(118)

    def scaled(self, pix, size):
        if pix is None or pix.isNull():
            return None
        px = max(8, int(size * self.devicePixelRatioF()))
        key = (pix.cacheKey(), px)
        t = self._sc.get(key)
        if t is None:
            if len(self._sc) >= 160:
                del self._sc[next(iter(self._sc))]
            t = square_thumb(pix, px)
            self._sc[key] = t
        return t

    def side_width(self):
        return self.width() - 20 if self.compact else min(420, int(self.width() * 0.38))

    def side_shift(self):
        return 0 if self.compact else (self.side_width() + 14) * self.side_t

    def is_shelf_active(self):
        return self.view_mode in ('library', 'favs')

    # ---------- события окна
    def showEvent(self, e):
        super().showEvent(e)
        self.setAttribute(Qt.WA_OpaquePaintEvent, True)
        if not hasattr(self, '_f3'):
            self._f3 = QShortcut(QKeySequence('F3'), self, activated=self._toggle_fps)
        self._refresh_hz()
        c = clock()
        c.hook = self._frame
        c.kick()
        self._layout()
        self.sidebar.vol.set_value(self.main.vol.value() / 100)
        self.setFocus()

    def _refresh_hz(self):
        try:
            hz = self.screen().refreshRate()
        except Exception:
            hz = 60.0
        clock().set_hz(hz)

    def _toggle_fps(self):
        self.show_fps = not self.show_fps
        self.update()

    def hideEvent(self, e):
        c = clock()
        if c.hook == self._frame:
            c.hook = None
        super().hideEvent(e)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        w, h = self.width(), self.height()
        self.bg_cur = make_bg(self.src_cur, w, h)
        self.bg_prev = make_bg(self.src_prev, w, h) if self.src_prev is not None else None
        self._layout()
        if self.search.isVisible():
            self.search.place()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Backspace:
            self.back()
        else:
            super().keyPressEvent(e)

    def event(self, e):
        # нажатие любой клавиши (в т.ч. горячей) «будит» скрытый интерфейс
        if e.type() in (QEvent.ShortcutOverride, QEvent.KeyPress):
            self._last_move = time.perf_counter()
        return super().event(e)

    def paintEvent(self, e):
        t0 = time.perf_counter()
        p = QPainter(self)
        r = e.rect()
        if self.bg_cur is not None:
            if self.bg_prev is not None and self.bg_mix < 1.0:
                p.drawPixmap(r.topLeft(), self.bg_prev, r)
                p.setOpacity(self.bg_mix)
            p.drawPixmap(r.topLeft(), self.bg_cur, r)
            p.setOpacity(1.0)
        else:
            p.fillRect(r, BG_MAIN)
            g = QRadialGradient(self.width() * 0.45, self.height() * 0.2, max(self.width(), self.height()) * 0.85)
            g.setColorAt(0, with_alpha(self.accent, 34))
            g.setColorAt(1, QColor(0, 0, 0, 0))
            p.fillRect(r, g)
        if self._side_snap is not None:
            top_y = self._content_top() + 8
            p.drawPixmap(QPointF(self.width() - (self.side_width() + 14) * self.side_t, top_y), self._side_snap)
        if self.show_fps:
            c = clock()
            p.fillRect(QRectF(8, 8, 250, 24), QColor(0, 0, 0, 190))
            p.setPen(COL_TEXT)
            p.setFont(QFont(FONT, 9))
            p.drawText(QRectF(14, 8, 240, 24), Qt.AlignVCenter | Qt.AlignLeft,
                       f'тик {c.tps:.0f}/с · кадров {c.pps:.0f}/с · {c.cost:.1f} мс')
        p.end()
        clock().note_paint((time.perf_counter() - t0) * 1000.0)

    # ---------- раскладка
    def _content_top(self, c=None):
        c = self.chrome if c is None else c
        cn_h = 36 if self.compact else 0
        tb_h = TopBar.HEIGHT_COMPACT if self.compact else TopBar.HEIGHT
        return int((cn_h + tb_h) * c)

    def _layout(self):
        W, H = self.width(), self.height()
        if W <= 0 or H <= 0:
            return
        self.compact = W < 720
        c = self.chrome
        sw_left = 0 if self.compact else int(Sidebar.WIDTH * c)
        self.sidebar.setVisible(not self.compact and c > 0.02)
        if not self.compact:
            self.sidebar.setGeometry(sw_left - Sidebar.WIDTH, 0, Sidebar.WIDTH, H)
        self.cnav.setVisible(self.compact and c > 0.02)
        cn_h = 36 if self.compact else 0
        if self.compact:
            self.cnav.setGeometry(0, int(-(1 - c) * 40), W, cn_h)
        tb_h = TopBar.HEIGHT_COMPACT if self.compact else TopBar.HEIGHT
        tb_y = int(cn_h - (1 - c) * (tb_h + cn_h + 10))
        self.topbar.setVisible(c > 0.02)
        self.topbar.setGeometry(sw_left, tb_y, max(10, W - sw_left), tb_h)

        cy = max(0, tb_y + tb_h) if c > 0.02 else 0
        cw = max(10, W - sw_left)
        ch = max(10, H - cy)
        self.shelf.setGeometry(sw_left, cy, cw, ch)
        self.player.setGeometry(sw_left, cy, cw, ch)
        self.settings.setGeometry(sw_left, cy, cw, ch)

        dw = self.side_width()
        self.side.setGeometry(W - dw - 14, cy + 10, dw, max(120, ch - 20))
        self.noise.setGeometry(0, 0, W, H)
        self.noise.raise_()

    # ---------- переключение экранов
    def _sync_nav(self):
        self.sidebar.set_active(self.view_mode)
        self.cnav.set_active(self.view_mode)

    def set_view(self, mode):
        self.view_mode = mode
        self.page = 1.0 if mode == 'player' else 0.0
        self.shelf.setVisible(mode in ('library', 'favs'))
        self.player.setVisible(mode == 'player')
        self.settings.setVisible(mode == 'settings')
        if mode == 'settings':
            self.settings.sync()
        self._sync_nav()
        self._layout()
        self.update()

    def set_page(self, idx):
        self.set_view('player' if idx >= 0.5 else ('favs' if self.cur_dir == FAV_DIR else 'library'))

    def _open_library_tab(self):
        if self.view_mode == 'library' and self.cur_dir != self.main.root:
            self.open_folder(self.main.root)
        elif self.cur_dir == FAV_DIR or not self.cur_dir:
            self.open_folder(self.main.root)
        else:
            self.set_view('library')

    # ---------- библиотека
    def _index(self):
        m = self.main
        self.dirs, self.rel, self.counts = {m.root: m.tree.invisibleRootItem()}, {}, {}
        P, K = self.lib.PATH, self.lib.KIND

        def walk(it, path):
            n = 0
            for i in range(it.childCount()):
                ch = it.child(i)
                cp = ch.data(0, P)
                if ch.data(0, K) == 'dir':
                    self.dirs[cp] = ch
                    n += walk(ch, cp)
                else:
                    self.rel[cp] = os.path.relpath(cp, m.root).lower()
                    n += 1
            self.counts[path] = n
            return n
        walk(m.tree.invisibleRootItem(), m.root)

    def zoom_shelf(self, delta):
        ns = 1.0 if delta == 0 else round(max(0.6, min(1.8, self.shelf_scale + delta)), 2)
        if abs(ns - self.shelf_scale) < 1e-3:
            return
        self.shelf_scale = ns
        self.shelf.content.relayout()
        self.settings.sync()

    def set_grunge(self, on):
        self.grunge = bool(on)
        self.noise.update()
        self.settings.sync()

    def on_font_changed(self):
        self.shelf.content.invalidate_fonts()
        self.sidebar.update()
        self.topbar.update()
        self.player.update()
        self.settings.sync()
        self.update()

    def refresh_current_cover(self):
        m = self.main
        if not m.cur:
            return
        self.cover, self.title, self.sub = m.cover_pix, m.lbl_title.text(), m.lbl_sub.text()
        self.src_cur = self.cover
        self.bg_cur = make_bg(self.src_cur, self.width(), self.height())
        self.bg_prev = None
        self.bg_mix = 1.0
        self.accent = dominant(self.cover)
        self.side.restyle()
        self.settings.restyle()
        self._set_lyrics(m.cur)
        self.player._cache.clear()
        self._sc.clear()
        self.player.update()
        self.topbar.update()
        self.sidebar.update()
        self.update()

    def fav_tracks(self):
        m = self.main
        return [p for p in m.items if p in m.favs]

    def _on_library(self):
        prev_dir = self.cur_dir
        prev_root = self._last_root
        self._last_root = self.main.root
        self.cover_cache.clear()
        self.dur_cache.clear()
        self._sc.clear()
        if not self.main.root or not self.main.items:
            self.dirs, self.rel, self.counts, self.cur_dir = {}, {}, {}, ''
            self.cover_queue = []
            self.dur_queue = []
            self.shelf.content.populate_empty()
            self.settings.sync()
            self._layout()
            return
        self._index()
        if self.main.root == prev_root and (prev_dir == FAV_DIR or prev_dir in self.dirs):
            self.cur_dir = prev_dir
            self._fill_shelf()
        else:
            self.cur_dir = self.main.root
            self._fill_shelf()
        self.settings.sync()

    def _first_track(self, item):
        P, K = self.lib.PATH, self.lib.KIND
        for i in range(item.childCount()):
            ch = item.child(i)
            if ch.data(0, K) == 'track':
                return ch.data(0, P)
        for i in range(item.childCount()):
            t = self._first_track(item.child(i))
            if t:
                return t
        return None

    def tracks_of(self, item):
        P, K = self.lib.PATH, self.lib.KIND
        out = []
        for i in range(item.childCount()):
            ch = item.child(i)
            if ch.data(0, K) == 'track':
                out.append(ch.data(0, P))
            else:
                out += self.tracks_of(ch)
        return out

    def folder_cover(self, path, item):
        if path in self.cover_cache:
            return self.cover_cache[path]
        P, K = self.lib.PATH, self.lib.KIND
        pix = None
        cf = self.lib.find_cover_file(os.path.join(path, '_'))
        if cf:
            pix = QPixmap(cf)
        if pix is None or pix.isNull():
            pix = None
            for i in range(item.childCount()):
                ch = item.child(i)
                if ch.data(0, K) == 'dir':
                    cf = self.lib.find_cover_file(os.path.join(ch.data(0, P), '_'))
                    if cf:
                        pm = QPixmap(cf)
                        if not pm.isNull():
                            pix = pm
                            break
        if pix is None:
            t = self._first_track(item)
            if t:
                _, emb = self.lib.read_meta(t)
                if emb:
                    pm = QPixmap()
                    pm.loadFromData(emb)
                    if not pm.isNull():
                        pix = pm
        th = square_thumb(pix, 360) if pix is not None else None
        self.cover_cache[path] = th
        return th

    def _cover_step(self):
        if self.shelf._scrolling:
            return
        if not self.cover_queue:
            self.ct.stop()
            return
        card, path, item = self.cover_queue.pop(0)
        th = self.folder_cover(path, item)
        if th is not None:
            try:
                card.set_pix(th)
            except RuntimeError:
                pass

    def _dur_step(self):
        if self.shelf._scrolling:
            return
        for _ in range(2):
            if not self.dur_queue:
                self.dt_timer.stop()
                return
            row, path = self.dur_queue.pop(0)
            if path not in self.dur_cache:
                self.dur_cache[path] = self.lib.read_duration(path)
            try:
                row.update()
            except RuntimeError:
                pass

    def open_folder(self, path):
        if path != FAV_DIR and path not in self.dirs:
            path = self.main.root
        if path != FAV_DIR and path not in self.dirs:
            return
        self.cur_dir = path
        self._fill_shelf()
        self.set_view('favs' if path == FAV_DIR else 'library')

    def back(self):
        if self.view_mode in ('player', 'settings'):
            self.set_view('favs' if self.cur_dir == FAV_DIR else 'library')
            return
        if self.cur_dir == FAV_DIR:
            self.open_folder(self.main.root)
        elif self.cur_dir and self.cur_dir != self.main.root:
            self.open_folder(os.path.dirname(self.cur_dir))

    def _fill_shelf(self):
        m = self.main
        P, K = self.lib.PATH, self.lib.KIND
        self.cover_queue = []
        self.dur_queue = []
        self.ct.stop()
        self.dt_timer.stop()
        is_root = self.cur_dir == m.root
        tracks_title = tr('Треки')
        tracks_ctx = None
        if self.cur_dir == FAV_DIR:
            dirs = []
            tracks = self.fav_tracks()
            tracks_ctx = list(tracks)
            name = tr('Избранное')
            sub = plural_tracks(len(tracks))
            hpix = fav_placeholder(360)
        else:
            item = self.dirs[self.cur_dir]
            dirs, tracks = [], []
            for i in range(item.childCount()):
                ch = item.child(i)
                cp = ch.data(0, P)
                if ch.data(0, K) == 'dir':
                    dirs.append((cp, ch.text(0), self.counts.get(cp, 0), ch))
                else:
                    tracks.append(cp)
            # если в корне нет отдельных файлов, показываем треки текущего плейлиста (или первой папки)
            if is_root and not tracks:
                if m.playlist:
                    tracks = list(m.playlist)
                    tracks_ctx = list(m.playlist)
                else:
                    for dp, _, _, ditem in dirs:
                        if dp != FAV_DIR and ditem is not None:
                            tracks = self.tracks_of(ditem)[:40]
                            tracks_ctx = list(tracks)
                            break
            name = os.path.basename(self.cur_dir.rstrip('\\/')) or self.cur_dir
            total = self.counts.get(self.cur_dir, 0)
            real_dirs = sum(1 for d in dirs if d[0] != FAV_DIR)
            sub = plural_tracks(total) + (f' · {plural_folders(real_dirs)}' if real_dirs else '')
            hpix = None if is_root else self.folder_cover(self.cur_dir, item)
        self.shelf.content.populate(name, sub, hpix, dirs, tracks, self.cur_dir,
                                    is_root=is_root, tracks_title=tracks_title, tracks_ctx=tracks_ctx)
        self.shelf.verticalScrollBar().setValue(0)
        self._layout()

    def play_track(self, path, ctx_playlist=None):
        m = self.main
        if ctx_playlist:
            paths = list(ctx_playlist)
        elif self.cur_dir == FAV_DIR:
            paths = self.fav_tracks()
        else:
            it = m.items.get(path)
            paths = m.siblings(it) if it else [path]
        m.set_playlist(paths, path)
        m.play_path(path)
        for r in self.shelf.content.rows:
            r.update()

    def play_dir(self, path, shuffle):
        m = self.main
        if path == FAV_DIR:
            paths = self.fav_tracks()
        else:
            item = self.dirs.get(path)
            if item is None:
                return
            paths = self.tracks_of(item)
        if not paths:
            return
        if bool(shuffle) != bool(m.shuffle):
            m.b_shuf.setChecked(bool(shuffle))
            m.toggle_shuffle()
        start = random.choice(paths) if m.shuffle else paths[0]
        m.set_playlist(paths, start)
        m.play_path(start)

    def queue_add(self, paths, front=False):
        m = self.main
        m.queue = (list(paths) + m.queue) if front else (m.queue + list(paths))
        m.refresh_queue()

    # ---------- управление
    def _shuffle(self):
        m = self.main
        m.b_shuf.setChecked(not m.shuffle)
        m.toggle_shuffle()

    def _seek(self, x):
        e = self.main.eng
        if e.duration() > 0:
            e.seek(x * e.duration())

    def _mute(self):
        m = self.main
        if m.vol.value() > 0:
            self._prev_vol = m.vol.value()
            m.vol.setValue(0)
        else:
            m.vol.setValue(getattr(self, '_prev_vol', 80) or 80)

    def set_vinyl(self, on):
        self.vinyl = bool(on)
        self.main.eng.vinyl_brake = self.vinyl
        self.settings.sync()
        animate(self, 'vin', self.vin, 1.0 if self.vinyl else 0.0, 620, QEasingCurve.InOutCubic,
                on_value=self._set_vin)

    def _set_vin(self, x):
        self.vin = x
        self.player.update()

    def toggle_side(self, i):
        if self.side_idx == i and self.side_t > 0.5:
            self.close_side()
            return
        opening = self.side_t < 0.5 or self._side_snap is not None
        self.side_idx = i
        self.side.stack.setCurrentIndex(i)
        self.side.set_title(i)
        for k, (b1, b2) in enumerate(((self.sidebar.b_lyr, self.cnav.b_lyr),
                                      (self.sidebar.b_que, self.cnav.b_que),
                                      (self.sidebar.b_eq, self.cnav.b_eq))):
            b1.setChecked(k == i)
            b2.setChecked(k == i)
        if opening:
            self._slide_side(1.0)

    def close_side(self):
        if self.side.editing:
            if not self.side.confirm_discard():
                return
            self.side.end_edit()
        self.side_idx = -1
        for b in (self.sidebar.b_lyr, self.sidebar.b_que, self.sidebar.b_eq,
                  self.cnav.b_lyr, self.cnav.b_que, self.cnav.b_eq):
            b.setChecked(False)
        if self.side_t > 0.001 or self._side_snap is not None:
            self._slide_side(0.0)

    def _slide_side(self, target):
        self._finish_side()
        self._side_to = float(target)
        self._layout()
        self._side_snap = self.side.grab()
        self.side.hide()
        animate(self, 'side', self.side_t, target, 320, QEasingCurve.OutCubic,
                on_value=self._side_val, on_done=self._finish_side)

    def _side_val(self, x):
        self.side_t = x
        self.update()
        self.player.update()

    def _finish_side(self):
        a = self.__dict__.get('_anims', {}).get('side')
        if a is not None:
            a.dead = True
        if self._side_snap is not None:
            self.side_t = self._side_to
            self._side_snap = None
        self.side.setVisible(self.side_t > 0.5)
        if self.side.isVisible():
            self.side.raise_()
            self.noise.raise_()
        self._layout()
        self.update()
        self.player.update()

    def toggle_focus(self):
        m = self.main
        self.focus = not self.focus
        self.topbar.b_focus.setChecked(self.focus)
        if self.focus:
            self._was_max = m.isMaximized()
            m.showFullScreen()
            self.close_side()
            self.set_view('player')
        else:
            m.showMaximized() if self._was_max else m.showNormal()
            self._last_move = time.perf_counter()

    def escape(self):
        m = self.main
        if self.search.isVisible() and self.search.t > 0.05:
            self.search.close_()
        elif self.side_t > 0.05 and self.side.editing:
            self.side.cancel_edit()
        elif self.side_t > 0.05:
            self.close_side()
        elif self.focus:
            self.toggle_focus()
        elif m.isFullScreen():
            m.showNormal()
        else:
            self.back()

    # ---------- смена трека, фон, акцент
    def _on_track(self, p):
        m = self.main
        self._cur = p
        if p is None:
            return
        self.prev_cover, self.prev_title, self.prev_sub = self.cover, self.title, self.sub
        self.src_prev = self.src_cur
        self.cover, self.title, self.sub = m.cover_pix, m.lbl_title.text(), m.lbl_sub.text()
        self.src_cur = self.cover
        w, h = self.width(), self.height()
        self.bg_prev = self.bg_cur
        self.bg_cur = make_bg(self.src_cur, w, h)
        self.bg_mix = 0.0
        animate(self, 'bg', 0.0, 1.0, 680, QEasingCurve.InOutQuad, on_value=self._set_bg)
        self.acc_from, self.acc_to = QColor(self.accent), dominant(self.cover)
        animate(self, 'acc', 0.0, 1.0, 620, on_value=self._set_acc, on_done=self._after_acc)
        self.trans = 0.0
        animate(self, 'tr', 0.0, 1.0, 460, on_value=self._set_tr)
        self._set_lyrics(p)
        self._refresh_queue()
        if self._first_poll:
            self.trans = 1.0
            self.bg_mix = 1.0
            self.prev_cover = None
            self.accent = QColor(self.acc_to)
            self._after_acc()
        self.topbar.update()
        for r in self.shelf.content.rows:
            r.update()
        self.update()

    def _after_acc(self):
        self.side.restyle()
        self.settings.restyle()
        self.sidebar.update()
        self.topbar.update()

    def _set_bg(self, x):
        self.bg_mix = x
        if x >= 0.999:
            self.bg_prev = None
            self.src_prev = None
        self.update()

    def _set_acc(self, x):
        self.accent = lerp_color(self.acc_from, self.acc_to, x)
        self.player.update(self.player.ring_rect())
        self.topbar.update()
        self.sidebar.update()
        if x >= 0.999:
            self.update()

    def _set_tr(self, x):
        self.trans = x
        self.player.update()

    def _set_lyrics(self, p):
        if self.side.editing:
            return
        text = self.main.lyrics_text(p)
        self.side.show_lyrics(text)
        lines, _ = self.lib.parse_lyrics(text)
        ed = self.side.lyr
        ed.setPlainText('\n'.join(lines))
        cur = ed.textCursor()
        cur.select(QTextCursor.Document)
        bf = QTextBlockFormat()
        bf.setLineHeight(145, 1)
        cur.mergeBlockFormat(bf)
        cur.clearSelection()
        cur.movePosition(QTextCursor.Start)
        ed.setTextCursor(cur)
        ed.verticalScrollBar().setValue(0)

    def _refresh_queue(self):
        m = self.main
        ql = self.side.qlist
        ql.clear()

        def add(text, data=None):
            it = QListWidgetItem(text)
            if data is None:
                it.setFlags(Qt.NoItemFlags)
                it.setForeground(QColor(195, 188, 212, 120))
            else:
                it.setData(Qt.UserRole, data)
            ql.addItem(it)
        if m.queue:
            add(tr('ДАЛЬШЕ В ОЧЕРЕДИ'))
            for p in m.queue:
                add(m.name_of(p), (p, 'q'))
        nxt = []
        if m.playlist and m.order:
            nxt = [m.playlist[i] for i in m.order[m.opos + 1:m.opos + 26] if i < len(m.playlist)]
        if nxt:
            add(tr('ДАЛЕЕ В СПИСКЕ'))
            for p in nxt:
                add(m.name_of(p), (p, 'n'))
        if ql.count() == 0:
            add(tr('Очередь пуста'))

    # ---------- опрос состояния и кадр
    def _poll(self):
        m, tb, sb = self.main, self.topbar, self.sidebar
        sig = (m.root, m.lib_rev)
        if sig != self._lib_sig:
            self._lib_sig = sig
            self._on_library()
        fsig = frozenset(m.favs)
        if fsig != self._fav_sig:
            prev_f = self._fav_sig
            self._fav_sig = fsig
            if prev_f is not None:
                if self.cur_dir == FAV_DIR:
                    vsb = self.shelf.verticalScrollBar()
                    sv = vsb.value()
                    self._fill_shelf()
                    vsb.setValue(sv)
                for r in self.shelf.content.rows:
                    r.update()
        if m.cur != self._cur:
            self._on_track(m.cur)
        pl = m.eng.playing
        if pl != self._playing:
            self._playing = pl
            tb.b_play.set_playing(pl)
            for r in self.shelf.content.rows:
                if r.path == m.cur:
                    r.update()
        if m.shuffle != tb.b_shuf.isChecked():
            tb.b_shuf.setChecked(m.shuffle)
        if (m.repeat > 0) != tb.b_rep.isChecked():
            tb.b_rep.setChecked(m.repeat > 0)
        nm = 'repeat1' if m.repeat == 1 else 'repeat'
        if tb.b_rep.name != nm:
            tb.b_rep.name = nm
            tb.b_rep.update()
        fav = bool(m.cur) and m.cur in m.favs
        if fav != tb.b_fav.isChecked():
            tb.b_fav.setChecked(fav)
        q = (tuple(m.queue), tuple(m.order), m.opos)
        if q != self._q:
            self._q = q
            self._refresh_queue()
        val = m.vol.value() / 100
        if not sb.vol.drag and abs(sb.vol.val - val) > 0.004:
            sb.vol.set_value(val)
        vn = 'volume_off' if val == 0 else 'volume'
        if sb.b_vol.name != vn:
            sb.b_vol.name = vn
            sb.b_vol.update()
        self._first_poll = False

    def _frame(self, dt=0.016):
        m = self.main
        e = m.eng
        self._acc_poll += dt
        if self._acc_poll >= 0.05:
            self._acc_poll = 0.0
            self._poll()
            try:
                self._latency = int(max(0.0, float(e.stream.latency)) * e.sr)
            except Exception:
                self._latency = 0
        self._hz_t = getattr(self, '_hz_t', 0.0) + dt
        if self._hz_t > 2.0:
            self._hz_t = 0.0
            self._refresh_hz()
        playing = e.playing
        audible = playing or e.scratching or abs(e.rate) > 0.004
        player_vis = self.player.isVisible()
        if player_vis:
            self.spec.update(e.data, int(e.pos) - self._latency, e.sr, audible, dt)
            if e.scratching:
                self.spin = 140.0 * e.rate
                self.angle = (self.angle + self.spin * dt) % 360
            elif self.vinyl and e.vinyl_brake:
                self.spin = 140.0 * e.rate * e.spd
                self.angle = (self.angle + self.spin * dt) % 360
            else:
                self.spin += ((140.0 * e.spd if (playing and self.vinyl) else 0.0) - self.spin) * (1.0 - math.exp(-dt * 2.5))
                self.angle = (self.angle + self.spin * dt) % 360
        now = time.perf_counter()
        pos = QCursor.pos()
        active_win = self.isActiveWindow()
        if abs(pos.x() - self._last_mouse.x()) + abs(pos.y() - self._last_mouse.y()) >= 3:
            self._last_mouse = pos
            # движение засчитывается, только если окно активно и курсор над ним (второй монитор не будит)
            if active_win and self.rect().contains(self.mapFromGlobal(pos)):
                self._last_move = now
        if active_win and QApplication.mouseButtons() != Qt.NoButton:
            self._last_move = now  # зажатая кнопка (перемотка, фейдер) — не AFK
        want = 1.0
        if self.focus and now - self._last_move > 3.0 and not self.search.isVisible() and self.side_t < 0.05:
            want = 0.0
        self.chrome_want = want
        moving = abs(self.chrome - want) > 0.003
        if moving:
            self.chrome += (want - self.chrome) * (1.0 - math.exp(-dt * 7.0))
            self._layout()
            self.player.update()
        else:
            self.chrome = want
        if self.chrome < 0.05:
            if self.cursor().shape() != Qt.BlankCursor:
                self.setCursor(Qt.BlankCursor)
            if self.player.testAttribute(Qt.WA_SetCursor):
                self.player.unsetCursor()
        elif self.cursor().shape() == Qt.BlankCursor:
            self.unsetCursor()
        dur, ps = e.duration(), e.position()
        tb = self.topbar
        cur_s = int(max(0, tb.seek.val * dur if tb.seek.drag else ps))
        if not tb.seek.drag:
            tb.seek.set_value(ps / dur if dur > 0 else 0.0)
        if cur_s != getattr(self, '_last_cur_s', -1):
            self._last_cur_s = cur_s
            tb.t_cur.setText(self.lib.fmt(cur_s))
        tot_s = int(max(0, dur))
        if tot_s != getattr(self, '_last_tot_s', -1):
            self._last_tot_s = tot_s
            tb.t_tot.setText(self.lib.fmt(tot_s))
        scrolling = self.shelf.isVisible() and self.shelf.step_scroll(dt)
        active = player_vis and (audible or float(self.spec.v.max()) > 0.01 or abs(self.spin) > 0.5)
        if active and not moving:
            self.player.update(self.player.ring_rect())
        if self.show_fps:
            self.update(QRect(8, 8, 250, 24))
        return active or moving or scrolling or self.show_fps

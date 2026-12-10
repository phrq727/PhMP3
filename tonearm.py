# tonearm.py — тонарм для пластинки
import math
from PySide6.QtCore import Qt, QPointF, QRectF
from PySide6.QtGui import QPainter, QColor, QPen

R_OUT = 0.47     # внешний край канавок (в долях size; радиус диска 0.5)
R_IN = 0.265     # у наклейки (радиус наклейки 0.23)
PIVOT = (0.60, -0.62)   # ось тонарма относительно центра пластинки
ARM_L = 0.72            # длина от оси до иглы
HEAD = 0.095            # длина головки
HEAD_OFF = math.radians(14)
GROW = 0.07             # на сколько тонарм «вырастает», пока возвращается к началу

# цвета как у корпуса телевизора в video_vhs.py
COL_BODY = QColor(20, 18, 27)
COL_WELL = QColor(9, 8, 13)
COL_LINE = QColor(214, 206, 232, 150)


def _tip(r, piv=PIVOT):
    """Точка иглы для радиуса r — пересечение окружностей (рычаг вокруг оси и канавка вокруг центра)."""
    px, py = piv
    d = math.hypot(px, py)
    a = (ARM_L ** 2 - r ** 2 + d ** 2) / (2 * d)
    h = math.sqrt(max(0.0, ARM_L ** 2 - a ** 2))
    ux, uy = -px / d, -py / d
    return px + a * ux + h * uy, py + a * uy - h * ux


def angle_for(r, piv=PIVOT):
    tx, ty = _tip(r, piv)
    return math.degrees(math.atan2(ty - piv[1], tx - piv[0]))


A_OUT, A_IN = angle_for(R_OUT), angle_for(R_IN)   # начало трека (край) и конец (у наклейки)


class Tonearm:
    def __init__(self):
        self.ang = A_OUT
        self.grow = 0.0

    def target(self, progress):
        pr = max(0.0, min(1.0, progress))
        return A_OUT + (A_IN - A_OUT) * pr

    def step(self, dt, progress, hold):
        """hold=True — смена трека / нет трека: плавно уходит в начало (край пластинки). Возвращает True, пока движется."""
        tgt = A_OUT if hold else self.target(progress)
        d = tgt - self.ang
        self.ang += d * (1.0 - math.exp(-dt * (4.5 if abs(d) > 3 else 9.0)))
        g_t = min(1.0, abs(tgt - self.ang) / 7.0)        # чем дальше едет — тем больше «приподнят» (вид сверху)
        g_t = g_t * g_t * (3 - 2 * g_t)
        g0 = self.grow
        self.grow += (g_t - self.grow) * (1.0 - math.exp(-dt * 10.0))
        if abs(self.grow - g_t) < 0.003:
            self.grow = g_t
        return abs(d) > 0.02 or self.grow != g0

    def rect(self, cx, cy, s):
        px, py = cx + PIVOT[0] * s, cy + PIVOT[1] * s
        r = (ARM_L + 0.25) * s
        return QRectF(px - r, py - r, 2 * r, 2 * r)

    def paint(self, p, cx, cy, s, alpha, accent, bounds=None):
        # реальный радиус иглы по текущему углу
        a0 = math.radians(self.ang)
        tx0, ty0 = PIVOT[0] + ARM_L * math.cos(a0), PIVOT[1] + ARM_L * math.sin(a0)
        rr = math.hypot(tx0, ty0)
        # ось не должна выходить за видимую область: при необходимости сдвигаем её внутрь и пересчитываем иглу
        piv = PIVOT
        half = 0.07
        if bounds is not None:
            m = 4.0
            px = min(max(cx + piv[0] * s, bounds.left() + m + half * s), bounds.right() - m - half * s)
            py = min(max(cy + piv[1] * s, bounds.top() + m + half * s), bounds.bottom() - m - half * s)
            piv = ((px - cx) / s, (py - cy) / s)
        if piv != PIVOT:
            try:
                a = math.radians(angle_for(rr, piv))
            except Exception:
                a = a0
        else:
            a = a0
        px, py = cx + piv[0] * s, cy + piv[1] * s
        dx, dy = math.cos(a), math.sin(a)
        sc = 1.0 + GROW * self.grow
        # длина противовеса: не дальше края видимой области
        back = 0.15
        if bounds is not None:
            for _ in range(12):
                rx, ry = px - dx * (0.03 + back) * s * sc, py - dy * (0.03 + back) * s * sc
                if (bounds.left() + 3 <= rx <= bounds.right() - 3 and bounds.top() + 3 <= ry <= bounds.bottom() - 3) or back <= 0.04:
                    break
                back -= 0.012

        p.save()
        p.setOpacity(alpha)
        p.setRenderHint(QPainter.Antialiasing)
        p.translate(px, py)
        p.scale(sc, sc)
        ang = math.degrees(a)
        lw = max(1.0, s * 0.0042)
        # плоская тень (чем больше «приподнят», тем дальше и бледнее)
        so = s * (0.010 + 0.05 * self.grow)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, int(95 - 40 * self.grow)))

        def bar(x0, w, length, deg, fill, line=True, shadow=False):
            p.save()
            p.rotate(deg)
            r = QRectF(x0, -w / 2, length, w)
            if shadow:
                p.translate(-so, so)
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(0, 0, 0, int(95 - 40 * self.grow)))
                p.drawRoundedRect(r, 1.2, 1.2)
            else:
                p.setPen(QPen(COL_LINE, lw) if line else Qt.NoPen)
                p.setBrush(fill)
                p.drawRoundedRect(r, 1.2, 1.2)
            p.restore()
        L = ARM_L * s
        hl = HEAD * s
        hd = ang + math.degrees(HEAD_OFF)
        tipx, tipy = dx * L, dy * L
        hx, hy = tipx - math.cos(math.radians(hd)) * hl, tipy - math.sin(math.radians(hd)) * hl
        hlen = math.hypot(hx, hy)
        hang = math.degrees(math.atan2(hy, hx))
        # тени
        bar(-(0.03 + back) * s, 0.060 * s, back * s, ang, None, shadow=True)
        bar(0, 0.020 * s, hlen, hang, None, shadow=True)
        p.save()
        p.translate(hx, hy)
        bar(0, 0.040 * s, hl, hd, None, shadow=True)
        p.restore()
        # противовес-блок, рычаг, головка
        bar(-(0.03 + back) * s, 0.060 * s, back * s, ang, COL_BODY)
        bar(0, 0.020 * s, hlen, hang, COL_BODY)
        p.save()
        p.translate(hx, hy)
        bar(0, 0.040 * s, hl, hd, COL_BODY)
        # окошко на головке
        p.save()
        p.rotate(hd)
        p.setPen(Qt.NoPen)
        p.setBrush(COL_WELL)
        p.drawRect(QRectF(hl * 0.18, -0.011 * s, hl * 0.42, 0.022 * s))
        p.restore()
        p.restore()
        # игла — маленький квадрат акцентного цвета
        p.setPen(Qt.NoPen)
        p.setBrush(accent)
        n = 0.0125 * s
        p.drawRect(QRectF(tipx - n / 2, tipy - n / 2, n, n))
        # основание — квадратная плита с «колодцем» и точкой
        bs = 0.105 * s
        p.setPen(QPen(COL_LINE, lw * 1.1))
        p.setBrush(COL_BODY)
        p.drawRoundedRect(QRectF(-bs / 2, -bs / 2, bs, bs), 1.6, 1.6)
        ws = bs * 0.52
        p.setPen(QPen(QColor(214, 206, 232, 60), lw * 0.8))
        p.setBrush(COL_WELL)
        p.drawRect(QRectF(-ws / 2, -ws / 2, ws, ws))
        p.setPen(Qt.NoPen)
        p.setBrush(accent)
        ds = ws * 0.34
        p.drawRect(QRectF(-ds / 2, -ds / 2, ds, ds))
        p.restore()

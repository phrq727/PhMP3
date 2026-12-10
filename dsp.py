# dsp.py — компрессор и оценка громкости (LUFS)
import numpy as np
from scipy.signal import sosfilt
from scipy.ndimage import minimum_filter1d, uniform_filter1d

SUB = 16  # размер подблока детектора (сэмплов)


class Compressor:
    """Стерео-связанный компрессор с мягким коленом. Работает внутри трека."""

    def __init__(self):
        self.on = False
        self.thr = -20.0      # порог, дБ
        self.ratio = 3.0
        self.attack = 10.0    # мс
        self.release = 150.0  # мс
        self.makeup = 0.0     # дБ
        self.knee = 6.0       # дБ
        self.gr = 0.0         # текущее сжатие (дБ, >= 0) — для индикатора
        self._g = 0.0         # сглаженное усиление (дБ, <= 0)
        self._last = 0.0

    def reset(self):
        self._g = 0.0
        self._last = 0.0
        self.gr = 0.0

    def _static(self, lv):
        """Желаемое усиление (дБ, <= 0) для уровня lv (дБ), массив."""
        t, r, w = self.thr, max(1.0, self.ratio), self.knee
        over = lv - t
        out = np.zeros_like(lv)
        hi = over > w / 2
        out[hi] = -(over[hi]) * (1 - 1 / r)
        if w > 0:
            mid = (over > -w / 2) & ~hi
            out[mid] = -((over[mid] + w / 2) ** 2) / (2 * w) * (1 - 1 / r)
        return out

    def process(self, buf, sr):
        n = len(buf)
        if n == 0:
            return buf
        nb = (n + SUB - 1) // SUB
        pad = nb * SUB - n
        pk = np.abs(buf).max(axis=1)
        if pad:
            pk = np.concatenate([pk, np.zeros(pad)])
        pk = pk.reshape(nb, SUB).max(axis=1)
        lv = 20 * np.log10(np.maximum(pk, 1e-6))
        tgt = self._static(lv)
        dt = SUB / sr
        ca = np.exp(-dt / max(1e-4, self.attack / 1000.0))
        cr = np.exp(-dt / max(1e-4, self.release / 1000.0))
        g = self._g
        gs = np.empty(nb)
        for i in range(nb):
            t = tgt[i]
            c = ca if t < g else cr     # глубже — атака, мельче — релиз
            g = t + (g - t) * c
            gs[i] = g
        # линейная интерполяция усиления между подблоками (без щелчков)
        xs = (np.arange(nb) + 1) * SUB
        xs = np.concatenate([[0], xs])
        ys = np.concatenate([[self._last], gs])
        gdb = np.interp(np.arange(n), xs, ys)
        self._g, self._last = g, float(gs[-1])
        self.gr = float(-gs.min())
        buf *= (10 ** ((gdb + self.makeup) / 20))[:, None]
        return self._guard(buf, sr)

    @staticmethod
    def _guard(buf, sr, ceil=0.98):
        """Защита от клиппинга после makeup: короткий (≈1.5 мс) lookahead внутри блока, не настраивается."""
        pk = np.abs(buf).max(axis=1)
        if pk.max() <= ceil:
            return buf
        need = np.minimum(1.0, ceil / np.maximum(pk, 1e-9))
        w = max(9, int(0.0015 * sr)) | 1          # нечётное окно
        h = w // 2
        g = minimum_filter1d(need, size=w, origin=-h, mode='nearest')
        g = uniform_filter1d(g, size=w, origin=h, mode='nearest')
        buf *= g[:, None]
        return buf


# ---------------------------------------------------------------- громкость (BS.1770, как в pyloudnorm)
def _biquad_shelf(fs, f0=1681.974450955533, G=3.999843853973347, Q=0.7071752369554196):
    A = 10 ** (G / 40)
    w0 = 2 * np.pi * f0 / fs
    al = np.sin(w0) / (2 * Q)
    c = np.cos(w0)
    b0 = A * ((A + 1) + (A - 1) * c + 2 * np.sqrt(A) * al)
    b1 = -2 * A * ((A - 1) + (A + 1) * c)
    b2 = A * ((A + 1) + (A - 1) * c - 2 * np.sqrt(A) * al)
    a0 = (A + 1) - (A - 1) * c + 2 * np.sqrt(A) * al
    a1 = 2 * ((A - 1) - (A + 1) * c)
    a2 = (A + 1) - (A - 1) * c - 2 * np.sqrt(A) * al
    return [b0 / a0, b1 / a0, b2 / a0, 1.0, a1 / a0, a2 / a0]


def _biquad_hp(fs, f0=38.13547087602444, Q=0.5003270373238773):
    w0 = 2 * np.pi * f0 / fs
    al = np.sin(w0) / (2 * Q)
    c = np.cos(w0)
    b0, b1, b2 = (1 + c) / 2, -(1 + c), (1 + c) / 2
    a0, a1, a2 = 1 + al, -2 * c, 1 - al
    return [b0 / a0, b1 / a0, b2 / a0, 1.0, a1 / a0, a2 / a0]


def measure_lufs(data, sr):
    """Интегральная громкость (LUFS) для int16-массива (N, 2). None — если трек беззвучный."""
    if data is None or len(data) < sr:
        return None, 0.0
    x = data.astype(np.float32) * (1.0 / 32768.0)
    peak = float(np.abs(x).max())
    sos = np.array([_biquad_shelf(sr), _biquad_hp(sr)])
    y = sosfilt(sos, x, axis=0)
    blk, hop = int(0.4 * sr), int(0.1 * sr)
    sq = (y.astype(np.float64) ** 2).sum(axis=1)       # L+R, веса каналов 1.0
    cs = np.concatenate([[0.0], np.cumsum(sq)])
    starts = np.arange(0, len(sq) - blk, hop)
    if len(starts) == 0:
        return None, peak
    ms = (cs[starts + blk] - cs[starts]) / blk
    l = -0.691 + 10 * np.log10(np.maximum(ms, 1e-12))
    keep = l > -70
    if not keep.any():
        return None, peak
    rel = -0.691 + 10 * np.log10(ms[keep].mean()) - 10
    keep &= l > rel
    if not keep.any():
        return None, peak
    return float(-0.691 + 10 * np.log10(ms[keep].mean())), peak


def norm_gain(data, sr, target=-14.0, max_up=12.0, max_down=12.0):
    """Линейный множитель для выравнивания трека до target LUFS (без выхода за 0 дБFS)."""
    lufs, peak = measure_lufs(data, sr)
    if lufs is None:
        return 1.0
    g = max(-max_down, min(max_up, target - lufs))
    if peak > 1e-6:
        g = min(g, -20 * np.log10(peak))          # запас до клиппинга
    return float(10 ** (g / 20))


def simple_params(s):
    """Простой режим: одна ручка 0..1 -> (порог, ratio, атака, релиз, makeup)."""
    s = max(0.0, min(1.0, float(s)))
    thr = -12.0 - 24.0 * s
    ratio = 1.5 + 6.5 * s
    return thr, ratio, 8.0, 180.0, 0.8 * abs(thr) * (1 - 1 / ratio)

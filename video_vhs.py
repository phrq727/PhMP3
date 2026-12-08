# video_vhs.py — декодирование видео (PyAV) и плоский 2D-стейдж ЭЛТ-телевизора 4:3 + VHS-магнитофона для PhMP3
import os
import math
import time
import threading
import numpy as np

from PySide6.QtCore import Qt, QRectF, QPointF, QRect, QEasingCurve
from PySide6.QtGui import (QPainter, QPixmap, QImage, QColor, QFont, QFontMetrics,
                           QPainterPath, QLinearGradient, QRadialGradient, QPen)

from icons import paint_icon
from i18n import tr

VIDEO = {'.mp4', '.mkv', '.webm', '.mov', '.avi', '.m4v'}


def is_video(path):
    return bool(path) and os.path.splitext(path)[1].lower() in VIDEO


# ---------------------------------------------------------------- PyAV: аудио, длительность, превью
def decode_video_audio(path, sr):
    """Декодирует аудиодорожку видео в stereo int16 @ sr для Engine (работают EQ и питч-фейдер)."""
    import av
    resampler = av.AudioResampler(format='s16', layout='stereo', rate=int(sr))
    chunks = []
    with av.open(path) as container:
        if not container.streams.audio:
            dur = float(container.duration / av.time_base) if container.duration else 0.0
            return np.zeros((max(1, int(dur * sr)), 2), dtype=np.int16)
        stream = container.streams.audio[0]
        stream.thread_type = 'AUTO'
        for frame in container.decode(stream):
            for out in resampler.resample(frame):
                arr = out.to_ndarray()
                chunks.append(arr.T.copy() if out.format.is_planar else arr.reshape(-1, 2).copy())
        for out in resampler.resample(None):
            arr = out.to_ndarray()
            chunks.append(arr.T.copy() if out.format.is_planar else arr.reshape(-1, 2).copy())
    if not chunks:
        return np.zeros((1, 2), dtype=np.int16)
    return np.ascontiguousarray(np.concatenate(chunks, axis=0), dtype=np.int16)


def video_duration(path):
    try:
        import av
        with av.open(path) as container:
            if container.duration:
                return float(container.duration / av.time_base)
            for s in (container.streams.video or container.streams.audio):
                if s.duration and s.time_base:
                    return float(s.duration * s.time_base)
    except Exception:
        pass
    return 0.0

AUTO_RATIO_THRESHOLD = 1.55   # ширина/высота: >= → 16:9, меньше → 4:3
_ASPECT_CACHE = {}


def video_aspect(path):
    """Пропорции кадра (ширина/высота) из заголовка файла, без декодирования. None, если не вышло."""
    if path in _ASPECT_CACHE:
        return _ASPECT_CACHE[path]
    res = None
    try:
        import av
        with av.open(path) as container:
            vs = container.streams.video[0]
            w, h = float(vs.width), float(vs.height)
            sar = float(vs.sample_aspect_ratio) if vs.sample_aspect_ratio else 1.0
            try:
                rot = int(float(vs.metadata.get('rotate', 0))) % 360
            except Exception:
                rot = 0
            if rot in (90, 270):
                w, h = h, w
            if h > 0 and w > 0:
                res = (w * sar) / h
    except Exception:
        res = None
    _ASPECT_CACHE[path] = res
    return res


_ASPECT_BUSY = set()


def video_aspect_prefetch(path):
    """Читает пропорции видео в фоне, чтобы не фризить интерфейс."""
    if path in _ASPECT_CACHE or path in _ASPECT_BUSY:
        return
    _ASPECT_BUSY.add(path)

    def run():
        try:
            video_aspect(path)
        finally:
            _ASPECT_BUSY.discard(path)
    threading.Thread(target=run, daemon=True).start()

def video_thumb_image(path, max_side=480):
    """Достаёт один кадр-превью (QImage, безопасно из фонового потока), если у папки нет своей обложки."""
    try:
        import av
        with av.open(path) as container:
            if not container.streams.video:
                return None
            vs = container.streams.video[0]
            vs.thread_type = 'AUTO'
            if container.duration and container.duration > 3 * av.time_base:
                try:
                    t = min(container.duration * 0.12, 15.0 * av.time_base)
                    container.seek(int(t), backward=True, any_frame=False)
                except Exception:
                    pass
            vs.codec_context.skip_frame = 'NONKEY'
            for frame in container.decode(vs):
                w, h = frame.width, frame.height
                if w <= 0 or h <= 0:
                    continue
                k = min(1.0, float(max_side) / max(w, h))
                tw, th = max(16, int(w * k) & ~1), max(16, int(h * k) & ~1)
                rf = frame.reformat(width=tw, height=th, format='rgb24')
                arr = np.ascontiguousarray(rf.to_ndarray())
                return QImage(arr.data, tw, th, arr.strides[0], QImage.Format_RGB888).copy()
    except Exception:
        pass
    return None


# ---------------------------------------------------------------- фоновый декодер видеокадров
class VideoDecoder:
    """Фоновый поток декодирования видео, строго синхронизированный с Engine.position()."""

    MAX_W = 1024

    def __init__(self):
        self._lock = threading.Lock()
        self._ev = threading.Event()
        self._stop = False
        self._path = None
        self._gen = 0
        self._target = 0.0
        self._active = False
        self._scrubbing = False
        self._frame_img = None
        self._frame_pts = -1.0
        self._frame_seq = 0
        self._aspect = 16.0 / 9.0
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def open(self, path, start_pos=0.0):
        with self._lock:
            self._path = path
            self._gen += 1
            self._target = float(max(0.0, start_pos))
            self._frame_img = None
            self._frame_pts = -1.0
            self._frame_seq += 1
            self._active = True
            self._scrubbing = False
        self._ev.set()

    def set_active(self, on):
        with self._lock:
            self._active = bool(on)
        if on:
            self._ev.set()

    def sync(self, pos, scrubbing=False):
        with self._lock:
            self._target = float(max(0.0, pos))
            self._scrubbing = bool(scrubbing)
        self._ev.set()

    def close(self):
        with self._lock:
            self._path = None
            self._gen += 1
            self._active = False
            self._frame_img = None
            self._frame_pts = -1.0
        self._ev.set()

    def shutdown(self):
        with self._lock:
            self._stop = True
            self._path = None
            self._active = False
        self._ev.set()

    def get_frame(self):
        with self._lock:
            return self._frame_img, self._frame_seq, self._aspect

    def _run(self):
        try:
            import av
        except ImportError:
            return

        container = None
        vstream = None
        cur_gen = -1
        t0 = 0.0
        fps = 25.0
        last_pts = None
        dec_iter = None
        skip_nonkey = False
        seek_goal = None

        def drop():
            nonlocal container, vstream, dec_iter, last_pts, skip_nonkey, seek_goal
            dec_iter = None
            vstream = None
            last_pts = None
            skip_nonkey = False
            seek_goal = None
            if container is not None:
                try:
                    container.close()
                except Exception:
                    pass
                container = None

        while True:
            with self._lock:
                if self._stop:
                    drop()
                    return
                path = self._path
                gen = self._gen
                target = self._target
                active = self._active
                scrub = self._scrubbing

            if not path or not active:
                if gen != cur_gen:
                    drop()
                    cur_gen = gen
                self._ev.wait(0.08)
                self._ev.clear()
                continue

            if gen != cur_gen or container is None:
                drop()
                cur_gen = gen
                try:
                    container = av.open(path)
                    if not container.streams.video:
                        drop()
                        self._ev.wait(0.1)
                        self._ev.clear()
                        continue
                    vstream = container.streams.video[0]
                    vstream.thread_type = 'AUTO'
                    ar = float(vstream.average_rate) if vstream.average_rate else 25.0
                    fps = max(1.0, min(120.0, ar))
                    # выравниваем PTS видео относительно начала аудиодорожки
                    if container.streams.audio and container.streams.audio[0].start_time is not None:
                        as0 = container.streams.audio[0]
                        t0 = float(as0.start_time * as0.time_base)
                    elif vstream.start_time is not None:
                        t0 = float(vstream.start_time * vstream.time_base)
                    else:
                        t0 = 0.0
                    sar = float(vstream.sample_aspect_ratio) if vstream.sample_aspect_ratio else 1.0
                    if vstream.width and vstream.height:
                        with self._lock:
                            self._aspect = max(0.4, min(3.5, (vstream.width * sar) / float(vstream.height)))
                    last_pts = None
                    dec_iter = None
                except Exception:
                    drop()
                    self._ev.wait(0.15)
                    self._ev.clear()
                    continue

            # при перетаскивании ползунка декодируем только ключевые кадры (быстро и без лагов)
            if scrub != skip_nonkey and vstream is not None:
                skip_nonkey = scrub
                try:
                    vstream.codec_context.skip_frame = 'NONKEY' if scrub else 'DEFAULT'
                except Exception:
                    pass

            if dec_iter is None:
                if target <= 0.15:
                    dec_iter = container.decode(vstream)
                    last_pts = None
                    seek_goal = target
                    need_seek = False
                else:
                    need_seek = True
            elif seek_goal is not None:
                if 0.0 <= target - seek_goal <= 1.2:
                    seek_goal = target
                need_seek = (
                    (last_pts is not None and target < last_pts - 0.16)
                    or target < seek_goal - 0.5
                    or target > seek_goal + 2.5
                )
            else:
                need_seek = (
                    last_pts is None
                    or target < last_pts - 0.16
                    or target > last_pts + (0.28 if scrub else 1.5)
                )

            if need_seek:
                try:
                    ts = int(max(0.0, target + t0) * av.time_base)
                    container.seek(ts, backward=True, any_frame=False)
                except Exception:
                    pass
                try:
                    dec_iter = container.decode(vstream)
                    last_pts = None
                    seek_goal = target
                except Exception:
                    dec_iter = None
                    self._ev.wait(0.05)
                    self._ev.clear()
                    continue

            # если уже впереди target — ждём следующий тик
            if last_pts is not None and not scrub and last_pts >= target + 0.004:
                seek_goal = None
                wait_s = min(0.025, max(0.003, last_pts - target))
                self._ev.wait(wait_s)
                self._ev.clear()
                continue

            # декодируем до кадра, ближайшего к target
            got = None
            got_pts = None
            steps = 0
            max_steps = 4 if scrub else (48 if seek_goal is not None else 16)
            try:
                while steps < max_steps:
                    frame = next(dec_iter)
                    steps += 1
                    if frame.pts is not None and vstream.time_base:
                        pts = float(frame.pts * vstream.time_base) - t0
                    else:
                        pts = (last_pts + 1.0 / fps) if last_pts is not None else target
                    last_pts = pts
                    got = frame
                    got_pts = pts
                    if scrub or pts >= target - 0.015:
                        seek_goal = None
                        break
                    # прерываем догоняющий цикл, если пользователь уже переключил трек
                    with self._lock:
                        if self._gen != cur_gen or self._stop:
                            got = None
                            break
            except StopIteration:
                seek_goal = None
                self._ev.wait(0.05)
                self._ev.clear()
            except Exception:
                dec_iter = None
                seek_goal = None
                self._ev.wait(0.04)
                self._ev.clear()

            if got is not None:
                try:
                    w, h = got.width, got.height
                    k = min(1.0, float(self.MAX_W) / max(1, max(w, h)))
                    tw, th = max(16, int(w * k) & ~1), max(16, int(h * k) & ~1)
                    rf = got.reformat(width=tw, height=th, format='rgb24')
                    arr = np.ascontiguousarray(rf.to_ndarray())
                    img = QImage(arr.data, tw, th, arr.strides[0], QImage.Format_RGB888).copy()
                    with self._lock:
                        if self._gen == cur_gen:
                            self._frame_img = img
                            self._frame_pts = got_pts
                            self._frame_seq += 1
                except Exception:
                    pass


# ---------------------------------------------------------------- процедурные тайлы (сканлайны + VHS-шум)
_SCANLINE_TILE = None
_VHS_NOISE_TILES = None


def _scanline_tile():
    global _SCANLINE_TILE
    if _SCANLINE_TILE is None:
        arr = np.zeros((4, 4, 4), dtype=np.uint8)
        arr[1, :, 3] = 44
        arr[3, :, 3] = 44
        buf = arr.tobytes()
        _SCANLINE_TILE = QPixmap.fromImage(QImage(buf, 4, 4, 16, QImage.Format_RGBA8888))
    return _SCANLINE_TILE


def _vhs_noise_tiles():
    """4 лёгких полоски VHS-помех (кэшируются один раз, отрисовка < 0.1 мс)."""
    global _VHS_NOISE_TILES
    if _VHS_NOISE_TILES is not None:
        return _VHS_NOISE_TILES
    tiles = []
    w, h = 256, 22
    for seed in (101, 202, 303, 404):
        rng = np.random.default_rng(seed)
        arr = np.zeros((h, w, 4), dtype=np.uint8)
        yy = np.linspace(-1.0, 1.0, h, dtype=np.float32)[:, None]
        env = np.exp(-(yy * yy) * 3.8)
        # горизонтальные штрихи трекинга (как на реальной плёнке)
        streaks = rng.random((h, w // 4), dtype=np.float32)
        streaks = np.repeat(streaks, 4, axis=1)
        fine = rng.random((h, w), dtype=np.float32)
        val = streaks * 0.65 + fine * 0.35
        mask = val > 0.56
        lum = np.clip((val - 0.52) * 2.1, 0.0, 1.0)
        arr[:, :, 0] = np.where(mask, (185 + 65 * lum).astype(np.uint8), 18)
        arr[:, :, 1] = np.where(mask, (180 + 65 * lum).astype(np.uint8), 16)
        arr[:, :, 2] = np.where(mask, (198 + 54 * lum).astype(np.uint8), 24)
        alpha = np.where(mask, env * lum * 215.0, env * 58.0)
        arr[:, :, 3] = np.clip(alpha, 0, 235).astype(np.uint8)
        buf = arr.tobytes()
        tiles.append(QPixmap.fromImage(QImage(buf, w, h, w * 4, QImage.Format_RGBA8888)))
    _VHS_NOISE_TILES = tiles
    return tiles


# ---------------------------------------------------------------- сглаживание (кривые без дерганий)
def _clamp01(x):
    return 0.0 if x < 0.0 else (1.0 if x > 1.0 else x)


def _seg(t, a, b):
    if t <= a:
        return 0.0
    if t >= b:
        return 1.0
    return (t - a) / (b - a)


def _ease_out(x):
    x = _clamp01(x)
    return 1.0 - (1.0 - x) ** 3


def _ease_inout(x):
    x = _clamp01(x)
    return 4 * x * x * x if x < 0.5 else 1.0 - ((-2 * x + 2) ** 3) / 2.0


def _lerp(a, b, t):
    return a + (b - a) * t


# ---------------------------------------------------------------- стейдж ЭЛТ + VHS для PlayerPage
class VhsStage:
    """Управляет режимом видео, плоским 2D ЭЛТ-телевизором 4:3, магнитофоном и кассетой."""

    ENTER_DUR = 1.48   # сек: торможение пластинки -> уезд -> кассета -> вставка -> вспышка ЭЛТ
    EXIT_DUR = 1.05    # сек: схлопывание ЭЛТ -> выезд кассеты -> возврат пластинки
    SWAP_DUR = 0.96    # сек: выкл -> выезд старой кассеты -> заезд новой -> вкл ЭЛТ
    RATIO_DUR = 1.25   # сек: смена 16:9 <-> 4:3

    def __init__(self, view):
        self.v = view
        self.dec = VideoDecoder()
        self.state = 'idle'          # 'idle' | 'entering' | 'playing' | 'swapping' | 'exiting'
        self.t = 0.0                 # прогресс текущей анимации 0..1
        self._btn_hov = 0.0          # наведение на кнопку переключения в левом нижнем углу
        self._btn_on = False
        self._started_video = False
        self._restart_pos = False
        self._audio_ready = False
        self._want_autoplay = True
        self._resume_on_exit = False
        self._restart_on_exit = False
        self._prev_label = ''
        self._cur_label = ''
        self._frame_pm = None
        self._frame_seq = -1
        self._aspect = 16.0 / 9.0
        self._vhs_clock = 0.0
        self._seek_pulse = 0.0       # > 0 после перемотки (для VHS-помех и OSD)
        self._seek_dir = 1           # +1 FF, -1 REW
        self._scrubbing = False
        self._scrub_pos = 0.0
        self._body_cache = {}
        self._rb_u = 0.0             # выезд кнопки формата из кнопки кассеты
        self._rb_hov = 0.0
        self._rb_on = False
        self._ratio_old = '16:9'
        self._auto_pending = None
        self._pending_swap = None
        self._pend_want = False
        self._reshape_resume = False
        self._reshape_new = False    # смена формата идёт вместе со сменой кассеты
        self._dec_pending = False    # декодер нового клипа ещё не открыт
        self._old_path = None
        self._aspect_wait = None     # путь, пропорции которого читаются в фоне
        self._acc_key = None         # «устоявшийся» акцент для кэша корпуса ТВ

    # ---------- состояние
    def is_video_mode(self):
        return self.state in ('entering', 'playing', 'swapping', 'reshaping')

    def is_active(self):
        return self.state != 'idle'

    def blocks_vinyl(self):
        return self.state != 'idle'

    def hold_audio(self):
        if self._aspect_wait is not None:
            return True
        """Не даём Loader сразу запускать звук, пока кассета ещё едет при смене клипа."""
        if self.state == 'reshaping' and self._reshape_new:
            return not self._started_video
        return self.state in ('entering', 'swapping') and not self._started_video

    def on_audio_ready(self, autoplay=True):
        if self.state == 'reshaping' and self._pending_swap:
            self._pend_want = bool(autoplay)
        self._audio_ready = True
        self._want_autoplay = bool(autoplay)
        if self._started_video and (self.state in ('entering', 'swapping', 'playing')
                                    or (self.state == 'reshaping' and self._reshape_new)):
            if self._want_autoplay:
                eng = self.v.main.eng
                if self._restart_pos or eng.ended or (eng.data is not None and eng.pos >= len(eng.data)):
                    eng.play_from_start()
                else:
                    eng.rate = 1.0
                    eng.playing = True
            self._want_autoplay = False

    def spectrum_alpha(self):
        if self.state == 'idle':
            return 1.0
        if self.state == 'entering':
            return 1.0 - _ease_out(_seg(self.t, 0.0, 0.30))
        if self.state == 'exiting':
            return _ease_out(_seg(self.t, 0.62, 1.0))
        return 0.0

    def vinyl_transform(self):
        """Возвращает (dx_fraction, alpha) для пластинки / квадратной обложки."""
        if self.state == 'idle':
            return 0.0, 1.0
        if self.state == 'entering':
            p = _ease_inout(_seg(self.t, 0.24, 0.56))
            return -p * 0.85, 1.0 - p
        if self.state == 'exiting':
            p = _ease_inout(_seg(self.t, 0.56, 1.0))
            return -(1.0 - p) * 0.85, p
        return -1.0, 0.0

    def close(self):
        self.dec.shutdown()

    # ---------- входы / выходы / смена кассеты
    def toggle(self):
        m = self.v.main
        if self.state == 'reshaping':
            return
        if self.state in ('idle', 'exiting'):
            if not m.cur or not is_video(m.cur):
                return
            self.enter(m.cur, restart=self.v.vhs_restart)
        else:
            self.exit()

    def enter(self, path, autoplay=True, restart=True):
        m = self.v.main
        eng = m.eng
        self._cur_path = path
        self._cur_label = m.name_of(path)
        self._prev_label = self._cur_label
        self._started_video = False
        self._restart_pos = bool(restart)
        self._audio_ready = eng.data is not None
        self._want_autoplay = bool(autoplay)
        start_pos = 0.0 if self._restart_pos else max(0.0, eng.position())
        # пластинка плавно тормозит (если винил включён — срабатывает vinyl_brake)
        eng.vinyl_brake = bool(self.v.vinyl)
        eng.playing = False
        m.upd_play()
        self._auto_pending = None
        self._auto_apply_instant(path)
        self.state = 'entering'
        self.t = 0.0
        self.dec.open(path, start_pos=start_pos)
        self.v.player.update()

    def enter_instant(self, path):
        """Открывает кассету без задержки звука, если переключение случилось вне вкладки «Плеер»."""
        m = self.v.main
        self._cur_path = path
        self._cur_label = m.name_of(path)
        self._prev_label = self._cur_label
        self._started_video = True
        self._audio_ready = m.eng.data is not None
        self._want_autoplay = False
        self._scrubbing = False
        self._seek_pulse = 0.0
        m.eng.vinyl_brake = False
        self._auto_pending = None
        self._auto_apply_instant(path)
        self.state = 'playing'
        self.t = 1.0
        self.dec.open(path, start_pos=0.0)
        self.dec.set_active(False)
        self.v.player.update()

    def _finish_reshape(self):
        if self.state != 'reshaping':
            return
        eng = self.v.main.eng
        if self._reshape_resume and eng.data is not None:
            eng.playing = True
            self.v.main.upd_play()
        self._reshape_resume = False
        self._pending_swap = None
        if self._reshape_new:
            self._reshape_new = False
            self._dec_pending = False
            self._cur_path = self._old_path
            self._cur_label = self._prev_label
        self.state = 'playing'
        self.t = 1.0

    def _auto_ratio(self, path):
        """'16:9' / '4:3' для видео в режиме «Авто», иначе None."""
        if not getattr(self.v, 'tv_auto', False) or not path:
            return None
        a = video_aspect(path)
        if a is None:
            return None
        return '16:9' if a >= AUTO_RATIO_THRESHOLD else '4:3'

    def _auto_apply_instant(self, path):
        r = self._auto_ratio(path)
        if r and r != self.v.tv_ratio:
            self.v.tv_ratio = r
            self._body_cache.clear()

    def start_ratio_change(self, old_ratio):
        """Смена формата ТВ с анимацией (кассета стоит, плеер на экране)."""
        if self.state != 'playing' or not self.v.player.isVisible():
            return
        eng = self.v.main.eng
        self._ratio_old = old_ratio
        self._reshape_resume = bool(eng.playing)
        if eng.playing:
            eng.playing = False
            self.v.main.upd_play()
        self._scrubbing = False
        self._seek_pulse = 0.0
        self.state = 'reshaping'
        self.t = 0.0
        self.v.player.update()

    def exit(self, instant=False, from_track_change=False):
        m = self.v.main
        eng = m.eng
        self._finish_reshape()
        self._cur_path = None
        self._scrubbing = False
        if from_track_change:
            # переключились на аудио: новый трек уже грузится/играет, не ставим его на паузу
            self._resume_on_exit = False
            self._restart_on_exit = False
            eng.vinyl_brake = bool(self.v.vinyl)
            self.dec.set_active(False)
        else:
            self._resume_on_exit = bool(eng.playing)
            self._restart_on_exit = bool(self.v.vinyl_restart)
            eng.vinyl_brake = False
            eng.playing = False
            m.upd_play()
        if instant:
            self.state = 'idle'
            self.t = 0.0
            self.dec.close()
            eng.vinyl_brake = bool(self.v.vinyl)
            self.v.player.update()
            return
        self.state = 'exiting'
        self.t = 0.0
        self.v.player.update()

    def on_track_changed(self, path):
        self._aspect_wait = None
        if (path and is_video(path) and getattr(self.v, 'tv_auto', False)
                and path not in _ASPECT_CACHE
                and (self.state in ('entering', 'playing', 'swapping', 'reshaping') or self.v.auto_vhs)):
            # пропорции ещё не известны: читаем в фоне, а step() повторит вызов
            self._aspect_wait = path
            video_aspect_prefetch(path)
            return
        self._finish_reshape()
        self._pending_swap = None
        vis = self.v.player.isVisible()
        if self.state not in ('entering', 'playing', 'swapping'):
            if self.v.auto_vhs and is_video(path):
                if vis:
                    m = self.v.main
                    self.enter(path, autoplay=bool(m.eng.playing or m.pending[1]))
                else:
                    self.enter_instant(path)
            return
        if not path or not is_video(path):
            self.exit(instant=not vis, from_track_change=True)
            return
        if path == getattr(self, '_cur_path', None):
            return
        if not vis:
            self.enter_instant(path)
            return
        m = self.v.main
        r = self._auto_ratio(path)
        if self.state == 'playing' and r and r != self.v.tv_ratio:
            # сначала плавно меняем формат ТВ (старая кассета на месте), потом меняем кассету
            self._pending_swap = path
            self._pend_want = bool(m.eng.playing or m.pending[1])
            m.eng.vinyl_brake = False
            m.eng.playing = False
            m.upd_play()
            self._scrubbing = False
            self._seek_pulse = 0.0
            self._reshape_resume = False
            self._reshape_new = True
            self._dec_pending = True
            self._old_path = self._cur_path
            self._cur_path = path
            self._prev_label = self._cur_label or m.name_of(path)
            self._cur_label = m.name_of(path)
            self._started_video = False
            self._restart_pos = True
            self._audio_ready = m.eng.data is not None
            self._want_autoplay = self._pend_want
            self._ratio_old = self.v.tv_ratio
            self.v.tv_ratio = r
            self._body_cache.clear()
            self.state = 'reshaping'
            self.t = 0.0
            self.v.player.update()
            return
        self._auto_apply_instant(path)
        self._begin_swap(path, bool(m.eng.playing or m.pending[1]))

    def _begin_swap(self, path, want_autoplay):
        m = self.v.main
        self._cur_path = path
        self._prev_label = self._cur_label or m.name_of(path)
        self._cur_label = m.name_of(path)
        self._started_video = False
        self._restart_pos = True
        self._audio_ready = m.eng.data is not None
        self._want_autoplay = bool(want_autoplay)
        m.eng.vinyl_brake = False
        m.eng.playing = False
        m.upd_play()
        self._scrubbing = False
        self._seek_pulse = 0.0
        self.state = 'swapping'
        self.t = 0.0
        self.dec.open(path, start_pos=0.0)
        self.v.player.update()

    def on_seek_pulse(self, delta):
        if self.is_video_mode():
            self._seek_dir = 1 if delta >= 0 else -1
            self._seek_pulse = 0.48
            self.v.player.update()

    def on_seek_drag(self, pos_sec):
        if not self.is_video_mode():
            return
        if pos_sec != self._scrub_pos:
            self._seek_dir = 1 if pos_sec >= self._scrub_pos else -1
        self._scrub_pos = max(0.0, float(pos_sec))
        self._scrubbing = True
        self._seek_pulse = 0.35
        self.dec.sync(self._scrub_pos, scrubbing=True)

    def on_seek_end(self):
        if self._scrubbing:
            self._scrubbing = False
            self._seek_pulse = 0.30
            self.dec.sync(self.v.main.eng.position(), scrubbing=False)

    # ---------- тик кадра
    def step(self, dt, player_vis):
        m = self.v.main
        eng = m.eng
        self._vhs_clock += dt
        if self._aspect_wait is not None and self._aspect_wait in _ASPECT_CACHE:
            pw, self._aspect_wait = self._aspect_wait, None
            if pw == m.cur:
                self.on_track_changed(pw)
        if self._seek_pulse > 0.0:
            self._seek_pulse = max(0.0, self._seek_pulse - dt)

        # плавное наведение на кнопку переключения
        tgt = 1.0 if self._btn_on else 0.0
        hov_moving = abs(self._btn_hov - tgt) > 0.004
        if hov_moving:
            self._btn_hov += (tgt - self._btn_hov) * (1.0 - math.exp(-dt * 16.0))
        else:
            self._btn_hov = tgt

        # кнопка формата: выезжает из кнопки кассеты в режиме видео и въезжает обратно
        rb_tgt = 1.0 if (self.is_video_mode() and not self.v.tv_auto) else 0.0
        if abs(self._rb_u - rb_tgt) > 0.002:
            stp = dt / 0.45
            self._rb_u = min(rb_tgt, self._rb_u + stp) if rb_tgt > self._rb_u else max(rb_tgt, self._rb_u - stp)
            hov_moving = True
        else:
            self._rb_u = rb_tgt
        rh_tgt = 1.0 if self._rb_on else 0.0
        if abs(self._rb_hov - rh_tgt) > 0.004:
            self._rb_hov += (rh_tgt - self._rb_hov) * (1.0 - math.exp(-dt * 16.0))
            hov_moving = True
        else:
            self._rb_hov = rh_tgt

        if self.state == 'idle':
            return hov_moving

        self.dec.set_active(player_vis and self.state != 'exiting')

        animating = False
        if self.state == 'entering':
            animating = True
            self.t = min(1.0, self.t + dt / self.ENTER_DUR)
            if self.t >= 0.84 and not self._started_video:
                self._started_video = True
                eng.vinyl_brake = False
                if self._audio_ready and self._want_autoplay:
                    if self._restart_pos or eng.ended or (eng.data is not None and eng.pos >= len(eng.data)):
                        eng.play_from_start()
                    else:
                        eng.rate = 1.0
                        eng.playing = True
                    m.upd_play()
                    self._want_autoplay = False
            if self.t >= 1.0:
                self.state = 'playing'
                self.t = 1.0
        elif self.state == 'swapping':
            animating = True
            self.t = min(1.0, self.t + dt / self.SWAP_DUR)
            if self.t >= 0.82 and not self._started_video:
                self._started_video = True
                eng.vinyl_brake = False
                if self._audio_ready and self._want_autoplay:
                    eng.play_from_start()
                    m.upd_play()
                    self._want_autoplay = False
            if self.t >= 1.0:
                self.state = 'playing'
                self.t = 1.0
        elif self.state == 'reshaping':
            animating = True
            self.t = min(1.0, self.t + dt / self.RATIO_DUR)
            if self._reshape_new:
                if self._dec_pending and self.t >= 0.16:   # старый ЭЛТ уже погас
                    self._dec_pending = False
                    self.dec.open(self._cur_path, start_pos=0.0)
                if self.t >= 0.80 and not self._started_video:
                    self._started_video = True
                    eng.vinyl_brake = False
                    if self._audio_ready and self._want_autoplay:
                        eng.play_from_start()
                        m.upd_play()
                        self._want_autoplay = False
            if self.t >= 0.80 and self._reshape_resume:
                self._reshape_resume = False
                if eng.data is not None:
                    eng.playing = True
                    m.upd_play()
            if self.t >= 1.0:
                self.state = 'playing'
                self.t = 1.0
                if self._reshape_new:
                    self._reshape_new = False
                    self._pending_swap = None
        elif self.state == 'exiting':
            animating = True
            self.t = min(1.0, self.t + dt / self.EXIT_DUR)
            if self.t >= 1.0:
                self.state = 'idle'
                self.t = 0.0
                self.dec.close()
                eng.vinyl_brake = bool(self.v.vinyl)
                if self._restart_on_exit and eng.data is not None:
                    eng.seek(0)
                if self._resume_on_exit and eng.data is not None:
                    eng.playing = True
                    m.upd_play()
                self.v.player.update()
                return True

        # синхронизация видеокадров с аудиопозицией
        new_frame = False
        if player_vis and (self.state in ('entering', 'playing', 'swapping')
                           or (self.state == 'reshaping' and self._reshape_new and not self._dec_pending)):
            if self._scrubbing:
                self.dec.sync(self._scrub_pos, scrubbing=True)
            else:
                lat = self.v._latency / float(max(1, eng.sr))
                if not self._started_video:
                    pos = 0.0 if self._restart_pos else max(0.0, eng.position())
                else:
                    pos = max(0.0, eng.position() - lat)
                self.dec.sync(pos, scrubbing=False)
            img, seq, aspect = self.dec.get_frame()
            self._aspect = aspect
            if seq != self._frame_seq:
                self._frame_seq = seq
                self._frame_pm = QPixmap.fromImage(img) if img is not None else None
                new_frame = True

        vhs_fx = self.state == 'playing' and (not eng.playing or self._scrubbing or self._seek_pulse > 0.0)
        return animating or hov_moving or new_frame or vhs_fx

    # ---------- геометрия плоского ЭЛТ + магнитофона и кнопок
    def toggle_btn_rect(self):
        pl = self.v.player
        sz = 38.0 if self.v.compact else 42.0
        mg = 16.0 if self.v.compact else 24.0
        return QRectF(mg, pl.height() - mg - sz, sz, sz)

    def can_show_toggle(self):
        if self.v.chrome < 0.05:
            return False
        if self.state != 'idle':
            return True
        return is_video(self.v.main.cur)

    def ratio_btn_rect(self):
        """Кнопка 16:9 / 4:3: выезжает вправо из кнопки кассеты и встаёт рядом."""
        r = self.toggle_btn_rect()
        u = _ease_inout(self._rb_u)
        return QRectF(r.left() + (r.width() + 10.0) * u, r.top(), r.width(), r.height())

    def _rb_clickable(self):
        return self._rb_u > 0.97 and self.can_show_toggle() and not self.v.tv_auto

    def layout_rects(self, ratio=None):
        """Точная 2D-геометрия: ЭЛТ (16:9 или 4:3) сверху на плоском магнитофоне, по центру PlayerPage."""
        pl = self.v.player
        cx, cy, size, ty, aw = pl.params()
        is_43 = (ratio or getattr(self.v, 'tv_ratio', '16:9')) == '4:3'
        ratio = (4.0 / 3.0) if is_43 else (16.0 / 9.0)
        scr_h = size * (0.94 if is_43 else 0.91)
        scr_w = scr_h * ratio
        # запас по ширине (чтобы не налезть на фейдер) и по высоте (до названия трека)
        max_w = max(160.0, aw - (44.0 if self.v.compact else 164.0))
        if scr_w * 1.16 > max_w:
            k = max_w / (scr_w * 1.16)
            scr_w *= k
            scr_h *= k
        max_h = max(110.0, ty - 24.0)
        if scr_h * 1.535 > max_h:
            k = max_h / (scr_h * 1.535)
            scr_w *= k
            scr_h *= k

        pad_x = scr_w * 0.052
        pad_top = scr_h * 0.08
        pad_bot = scr_h * 0.13
        tv_w = scr_w + 2.0 * pad_x
        tv_h = scr_h + pad_top + pad_bot
        neck_w = tv_w * 0.68
        neck_h = scr_h * 0.055
        vcr_w = tv_w * 1.04
        vcr_h = scr_h * 0.27
        tot_h = tv_h + neck_h + vcr_h

        top = max(10.0, min(cy - tot_h * 0.50, ty - 14.0 - tot_h))
        tv_r = QRectF(cx - tv_w * 0.5, top, tv_w, tv_h)
        scr_r = QRectF(tv_r.left() + pad_x, tv_r.top() + pad_top, scr_w, scr_h)
        neck_r = QRectF(cx - neck_w * 0.5, tv_r.bottom() - 1.0, neck_w, neck_h + 1.0)
        vcr_r = QRectF(cx - vcr_w * 0.5, neck_r.bottom() - 1.0, vcr_w, vcr_h)
        slot_w = vcr_w * 0.42
        slot_h = vcr_h * 0.38
        slot_r = QRectF(cx - slot_w * 0.5, vcr_r.top() + vcr_h * 0.18, slot_w, slot_h)
        return tv_r, scr_r, neck_r, vcr_r, slot_r

    # ---------- мышь
    def hit_move(self, pos):
        pl = self.v.player
        b_on = self.can_show_toggle() and self.toggle_btn_rect().contains(pos)
        rb_on = self._rb_clickable() and self.ratio_btn_rect().contains(pos)
        if b_on != self._btn_on:
            self._btn_on = b_on
            pl.update()
        if rb_on != self._rb_on:
            self._rb_on = rb_on
            pl.update()
        if b_on or rb_on:
            pl.setCursor(Qt.PointingHandCursor)
            return True
        return False

    def leave(self):
        if self._btn_on or self._rb_on:
            self._btn_on = False
            self._rb_on = False
            self.v.player.update()

    def hit_press(self, pos):
        if self.can_show_toggle() and self.toggle_btn_rect().contains(pos):
            self.toggle()
            return True
        if self._rb_clickable() and self.ratio_btn_rect().contains(pos):
            if self.state == 'playing':  # пока идёт анимация — клики игнорируем
                self.v.set_tv_ratio('4:3' if self.v.tv_ratio == '16:9' else '16:9')
            return True
        return False

    # ---------- кэш плоского корпуса ЭЛТ + магнитофона (без 3D, тёмный но различимый на фоне)
    def _body_pm(self, tv_r, scr_r, neck_r, vcr_r, slot_r, power_on):
        import ui_immersive as ui
        dpr = max(1.0, float(self.v.player.devicePixelRatioF()))
        bx0 = min(tv_r.left(), vcr_r.left()) - 6.0
        by0 = tv_r.top() - 6.0
        bw = max(tv_r.right(), vcr_r.right()) - bx0 + 6.0
        bh = vcr_r.bottom() - by0 + 10.0
        acc_k = self._acc_key if self._acc_key is not None else self.v.accent.rgb()
        key = (int(round(bw)), int(round(bh)), bool(power_on), acc_k, round(dpr, 2))
        cached = self._body_cache.get(key)
        if cached is not None:
            return cached, QPointF(bx0, by0)
        if len(self._body_cache) > 24:
            self._body_cache.clear()

        pm = QPixmap(max(1, int(round(bw * dpr))), max(1, int(round(bh * dpr))))
        pm.setDevicePixelRatio(dpr)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.translate(-bx0, -by0)

        col_body = QColor(20, 18, 27)          # тёмный матовый корпус, читаемый на #08070b
        col_vcr = QColor(17, 15, 24)           # магнитофон на тон темнее
        col_well = QColor(9, 8, 13)            # углубления (экран / слот)
        col_line = QColor(214, 206, 232, 62)   # тонкий приглушённый контур
        col_line2 = QColor(214, 206, 232, 32)
        acc = self.v.accent_light()

        # плоская мягкая тень под магнитофоном
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 120))
        p.drawRoundedRect(vcr_r.translated(0, 4.0).adjusted(6, 0, -6, 2), 3, 3)

        # ножки магнитофона
        fw = max(12.0, vcr_r.width() * 0.07)
        fh = max(3.5, vcr_r.height() * 0.08)
        p.setPen(QPen(col_line2, 1.0))
        p.setBrush(QColor(13, 11, 18))
        p.drawRect(QRectF(vcr_r.left() + vcr_r.width() * 0.08, vcr_r.bottom() - 0.5, fw, fh))
        p.drawRect(QRectF(vcr_r.right() - vcr_r.width() * 0.08 - fw, vcr_r.bottom() - 0.5, fw, fh))

        # корпус магнитофона
        p.setPen(QPen(col_line, 1.25))
        p.setBrush(col_vcr)
        p.drawRoundedRect(vcr_r, 5.0, 5.0)

        # внутренняя тонкая рамка кассетоприёмника
        p.setPen(QPen(col_line2, 1.0))
        p.setBrush(col_well)
        p.drawRoundedRect(slot_r, 2.5, 2.5)

        # минималистичные детали на деке: маленькое окно индикатора слева и пара крошечных кнопок справа
        ind_w = vcr_r.width() * 0.085
        ind_h = slot_r.height() * 0.56
        ind_r = QRectF(vcr_r.left() + vcr_r.width() * 0.065, slot_r.center().y() - ind_h * 0.5, ind_w, ind_h)
        p.setPen(QPen(col_line2, 0.9))
        p.setBrush(col_well)
        p.drawRoundedRect(ind_r, 2.0, 2.0)

        # полоска-подставка под слотом
        sub_r = QRectF(slot_r.left(), slot_r.bottom() + vcr_r.height() * 0.14,
                       slot_r.width(), vcr_r.height() * 0.14)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(11, 10, 16))
        p.drawRoundedRect(sub_r, 2.0, 2.0)
        # 2 тихие точки на нижней планке
        p.setBrush(ui.with_alpha(acc, 115) if power_on else QColor(72, 66, 88))
        p.drawEllipse(QPointF(sub_r.left() + 10.0, sub_r.center().y()), 2.0, 2.0)
        p.setBrush(QColor(72, 66, 88))
        p.drawEllipse(QPointF(sub_r.left() + 20.0, sub_r.center().y()), 2.0, 2.0)

        # две короткие плоские риски-кнопки справа на деке
        bx = vcr_r.right() - vcr_r.width() * 0.16
        by = vcr_r.bottom() - vcr_r.height() * 0.24
        p.setPen(QPen(col_line2, 1.6))
        p.drawLine(QPointF(bx, by), QPointF(bx + vcr_r.width() * 0.04, by))
        p.drawLine(QPointF(bx + vcr_r.width() * 0.06, by), QPointF(bx + vcr_r.width() * 0.10, by))

        # плоская подставка (перешеек) между телеком и магнитофоном
        p.setPen(QPen(col_line, 1.15))
        p.setBrush(QColor(15, 13, 21))
        p.drawRoundedRect(neck_r, 3.0, 3.0)

        # корпус ЭЛТ-телевизора
        p.setPen(QPen(col_line, 1.3))
        p.setBrush(col_body)
        p.drawRoundedRect(tv_r, 8.0, 8.0)

        # лёгкое плёночное зерно строго поверх корпуса (без 3D-градиентов)
        if self.v.grunge:
            tile = ui._make_grain_tile()
            p.save()
            clip = QPainterPath()
            clip.addRoundedRect(tv_r, 8.0, 8.0)
            clip.addRoundedRect(vcr_r, 5.0, 5.0)
            p.setClipPath(clip)
            p.setOpacity(0.28)
            p.drawTiledPixmap(QRect(int(bx0), int(by0), int(bw), int(bh)), tile)
            p.restore()

        # прозрачный вырез под экран (видео рисуется слоем ниже, корпус аккуратно перекрывает углы)
        win_r = scr_r.adjusted(-2.5, -2.5, 2.5, 2.5)
        p.save()
        p.setCompositionMode(QPainter.CompositionMode_Clear)
        p.setPen(Qt.NoPen)
        p.setBrush(Qt.black)
        p.drawRoundedRect(win_r, 11.0, 11.0)
        p.restore()

        # тонкая внутренняя кромка рамки экрана
        p.setPen(QPen(QColor(214, 206, 232, 46), 1.2))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(win_r, 11.0, 11.0)

        # единственный крошечный светодиод питания на нижней рамке ТВ
        led_x = scr_r.right() - 10.0
        led_y = (scr_r.bottom() + tv_r.bottom()) * 0.5
        p.setPen(Qt.NoPen)
        if power_on:
            g = QRadialGradient(led_x, led_y, 7.5)
            g.setColorAt(0.0, ui.with_alpha(acc, 145))
            g.setColorAt(1.0, QColor(0, 0, 0, 0))
            p.setBrush(g)
            p.drawEllipse(QPointF(led_x, led_y), 7.5, 7.5)
            p.setBrush(ui.lerp_color(acc, QColor(248, 244, 255), 0.35))
        else:
            p.setBrush(QColor(54, 49, 68))
        p.drawEllipse(QPointF(led_x, led_y), 2.3, 2.3)

        p.end()
        self._body_cache[key] = pm
        return pm, QPointF(bx0, by0)

    # ---------- плоская видеокассета (полная при заезде/выезде и корешок в слоте)
    def _paint_cassette_full(self, p, rect, label, alpha=1.0):
        import ui_immersive as ui
        if alpha < 0.01 or rect.height() < 2.0:
            return
        p.save()
        p.setOpacity(alpha)
        p.setRenderHint(QPainter.Antialiasing)

        # тёмный плоский корпус VHS-кассеты
        p.setPen(QPen(QColor(214, 206, 232, 82), 1.2))
        p.setBrush(QColor(24, 21, 33))
        p.drawRoundedRect(rect, 4.0, 4.0)

        # верхняя полоса крышки ленты
        top_h = rect.height() * 0.16
        p.setPen(QPen(QColor(214, 206, 232, 36), 0.9))
        p.setBrush(QColor(15, 13, 21))
        p.drawRoundedRect(QRectF(rect.left() + 3, rect.top() + 3, rect.width() - 6, top_h), 2.0, 2.0)

        # окошко с двумя катушками
        win_h = rect.height() * 0.28
        win_y = rect.top() + top_h + rect.height() * 0.08
        win_r = QRectF(rect.left() + rect.width() * 0.12, win_y, rect.width() * 0.76, win_h)
        p.setPen(QPen(QColor(214, 206, 232, 34), 0.9))
        p.setBrush(QColor(10, 9, 15))
        p.drawRoundedRect(win_r, 2.5, 2.5)

        rad = min(win_r.height() * 0.36, win_r.width() * 0.12)
        for fx in (0.28, 0.72):
            rc = QPointF(win_r.left() + win_r.width() * fx, win_r.center().y())
            p.setPen(QPen(QColor(196, 188, 216, 110), 1.1))
            p.setBrush(QColor(28, 24, 38))
            p.drawEllipse(rc, rad, rad)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(10, 9, 15))
            p.drawEllipse(rc, rad * 0.42, rad * 0.42)

        # бумажная наклейка с названием трека/клипа
        lbl_y = win_r.bottom() + rect.height() * 0.09
        lbl_h = max(8.0, rect.bottom() - lbl_y - rect.height() * 0.10)
        lbl_r = QRectF(rect.left() + rect.width() * 0.09, lbl_y, rect.width() * 0.82, lbl_h)
        p.setPen(QPen(QColor(160, 152, 178, 95), 0.9))
        p.setBrush(QColor(208, 202, 218))
        p.drawRoundedRect(lbl_r, 2.0, 2.0)

        # тонкая акцентная полоска сверху наклейки
        p.setPen(Qt.NoPen)
        p.setBrush(ui.with_alpha(self.v.accent, 185))
        p.drawRect(QRectF(lbl_r.left() + 1, lbl_r.top() + 1, lbl_r.width() - 2, max(2.0, lbl_r.height() * 0.14)))

        fs = max(7, min(12, int(lbl_r.height() * 0.42)))
        f = QFont(ui.FONT, fs)
        f.setBold(True)
        p.setFont(f)
        txt_r = lbl_r.adjusted(6, max(2.0, lbl_r.height() * 0.14), -6, -1)
        el = QFontMetrics(f).elidedText(label, Qt.ElideRight, max(10, int(txt_r.width())))
        p.setPen(QColor(18, 15, 25))
        p.drawText(txt_r, Qt.AlignCenter, el)
        p.restore()

    def _paint_slot_label(self, p, slot_r, label, alpha=1.0):
        """Корешок вставленной кассеты с названием, видный внутри щели магнитофона."""
        import ui_immersive as ui
        if alpha < 0.01:
            return
        p.save()
        p.setOpacity(alpha)
        p.setRenderHint(QPainter.Antialiasing)
        ir = slot_r.adjusted(5.0, 4.0, -5.0, -4.0)
        p.setPen(QPen(QColor(170, 162, 190, 80), 0.8))
        p.setBrush(QColor(204, 198, 214, 215))
        p.drawRoundedRect(ir, 1.5, 1.5)
        fs = max(6, min(10, int(ir.height() * 0.56)))
        f = QFont(ui.FONT, fs)
        f.setBold(True)
        p.setFont(f)
        el = QFontMetrics(f).elidedText(label, Qt.ElideRight, max(10, int(ir.width() - 10)))
        p.setPen(QColor(18, 15, 25))
        p.drawText(ir.adjusted(4, 0, -4, 0), Qt.AlignCenter, el)
        p.restore()

    # ---------- экран ЭЛТ: вспышка включения, видео 4:3, VHS-пауза/перемотка, кнопка угла
    def _crt_open_state(self):
        """Возвращает (beam_w, beam_h, flash_alpha, video_alpha)."""
        if self.state == 'playing':
            return 1.0, 1.0, 0.0, 1.0
        if self.state == 'entering':
            if self.t < 0.80:
                return 0.0, 0.0, 0.0, 0.0
            u = _seg(self.t, 0.80, 1.0)
            if u < 0.35:
                k = _ease_out(u / 0.35)
                return k, 0.012, 0.95, 0.0
            k = _ease_out((u - 0.35) / 0.65)
            return 1.0, 0.012 + 0.988 * k, (1.0 - k) * 0.72, k
        if self.state == 'swapping':
            if self.t < 0.22:
                # быстрое схлопывание при смене кассеты
                u = _seg(self.t, 0.0, 0.22)
                if u < 0.65:
                    k = 1.0 - _ease_out(u / 0.65)
                    return 1.0, max(0.012, k), (1.0 - k) * 0.55, k
                k = 1.0 - _ease_out((u - 0.65) / 0.35)
                return k, 0.012, k * 0.85, 0.0
            if self.t < 0.78:
                return 0.0, 0.0, 0.0, 0.0
            u = _seg(self.t, 0.78, 1.0)
            if u < 0.35:
                k = _ease_out(u / 0.35)
                return k, 0.012, 0.92, 0.0
            k = _ease_out((u - 0.35) / 0.65)
            return 1.0, 0.012 + 0.988 * k, (1.0 - k) * 0.68, k
        if self.state == 'exiting':
            if self.t >= 0.28:
                return 0.0, 0.0, 0.0, 0.0
            u = _seg(self.t, 0.0, 0.28)
            if u < 0.58:
                k = 1.0 - _ease_out(u / 0.58)
                return 1.0, max(0.012, k), (1.0 - k) * 0.60, k
            k = 1.0 - _ease_out((u - 0.58) / 0.42)
            return k, 0.012, k * 0.95, 0.0
        return 0.0, 0.0, 0.0, 0.0

    def _paint_video_frame(self, p, scr_r, bw, bh, flash_a, vid_a):
        import ui_immersive as ui
        base_op = p.opacity()
        scr_r = scr_r.adjusted(-2.5, -2.5, 2.5, 2.5)
        bleed = scr_r.adjusted(-1.0, -1.0, 1.0, 1.0)
        clip = QPainterPath()
        clip.addRoundedRect(bleed, 11.0, 11.0)
        p.save()
        p.setClipPath(clip)

        # тёмное стекло выключенного кинескопа
        p.fillRect(bleed, QColor(8, 7, 12))

        if bw > 0.005 and bh > 0.005:
            cx, cy = scr_r.center().x(), scr_r.center().y()
            rw, rh = max(2.0, scr_r.width() * bw), max(2.0, scr_r.height() * bh)
            vr = QRectF(cx - rw * 0.5, cy - rh * 0.5, rw, rh)

            eng = self.v.main.eng
            seeking = self._scrubbing or self._seek_pulse > 0.0
            paused = (self.state == 'playing') and (not eng.playing) and not seeking

            if vid_a > 0.01 and self._frame_pm is not None and not self._frame_pm.isNull():
                pm = self._frame_pm
                pw, ph = float(pm.width()), float(pm.height())
                s_fit = min(vr.width() / pw, vr.height() / ph)
                s_fill = max(vr.width() / pw, vr.height() / ph)
                near_aspect = abs((pw / ph) - (vr.width() / vr.height())) < 0.28
                sc = (s_fill if near_aspect else s_fit) * 1.03
                dw, dh = pw * sc, ph * sc
                # лёгкое подёргивание кадра на реальной VHS-паузе
                jy = 0.0
                if paused:
                    tick = int(self._vhs_clock * 14.0)
                    jy = 1.4 if (tick % 5 == 0) else (-0.8 if (tick % 7 == 0) else 0.0)
                dst = QRectF(vr.center().x() - dw * 0.5, vr.center().y() - dh * 0.5 + jy, dw, dh)

                p.save()
                p.setClipRect(vr, Qt.IntersectClip)
                p.setOpacity(base_op * vid_a)
                if seeking:
                    # VHS-перемотка: 6 горизонтальных полос с лёгким смещением трекинга
                    n_slices = 6
                    clk = int(self._vhs_clock * 32.0)
                    for i in range(n_slices):
                        sy0 = ph * i / n_slices
                        sy1 = ph * (i + 1) / n_slices
                        dy0 = dst.top() + dh * i / n_slices
                        dy1 = dst.top() + dh * (i + 1) / n_slices
                        jitter = ((math.sin(clk * 1.7 + i * 2.9) * 5.5) if (i % 2 == clk % 2) else 0.0)
                        p.drawPixmap(QRectF(dst.left() + jitter, dy0, dw, dy1 - dy0 + 0.6),
                                     pm, QRectF(0, sy0, pw, sy1 - sy0))
                else:
                    p.drawPixmap(dst, pm, QRectF(0, 0, pw, ph))

                # полосы VHS-трекинга при паузе и перемотке
                if paused or seeking:
                    tiles = _vhs_noise_tiles()
                    idx = int(self._vhs_clock * (28.0 if seeking else 16.0)) % len(tiles)
                    tile = tiles[idx]
                    ox = int((self._vhs_clock * 410.0) % tile.width())
                    if seeking:
                        # 2 бегущие полосы помех (вверх на FF, вниз на REW)
                        for off, thick in ((0.0, 18.0), (0.52, 13.0)):
                            phase = (self._vhs_clock * (1.8 if self._seek_dir > 0 else -1.8) + off) % 1.0
                            ny = scr_r.top() + phase * scr_r.height() - thick * 0.5
                            p.setOpacity(0.88 * vid_a)
                            p.drawTiledPixmap(QRect(int(scr_r.left()), int(ny), int(scr_r.width()), int(thick)),
                                              tile, QPointF(ox, 0).toPoint())
                    elif paused:
                        # классическая полоса трекинга на паузе VHS + тонкая дрожащая линия снизу
                        ny1 = scr_r.top() + scr_r.height() * (0.76 + 0.015 * math.sin(self._vhs_clock * 11.0))
                        p.setOpacity(0.76 * vid_a)
                        p.drawTiledPixmap(QRect(int(scr_r.left()), int(ny1), int(scr_r.width()), 14),
                                          tile, QPointF(ox, 0).toPoint())
                        if int(self._vhs_clock * 9.0) % 4 == 0:
                            ny2 = scr_r.top() + scr_r.height() * 0.18
                            p.setOpacity(0.45 * vid_a)
                            p.drawTiledPixmap(QRect(int(scr_r.left()), int(ny2), int(scr_r.width()), 8),
                                              tile, QPointF((ox + 90) % tile.width(), 0).toPoint())

                # минималистичный ретро-OSD (только при паузе или перемотке)
                if seeking or paused:
                    osd = ('>> FF' if self._seek_dir > 0 else '<< REW') if seeking else 'II PAUSE'
                    f = QFont(ui.FONT, max(9, int(scr_r.height() * 0.052)))
                    f.setBold(True)
                    p.setFont(f)
                    p.setOpacity(0.86 * vid_a)
                    or_ = QRectF(scr_r.left() + 14, scr_r.top() + 10, scr_r.width() - 28, 24)
                    p.setPen(QColor(8, 7, 12, 190))
                    p.drawText(or_.translated(1.2, 1.2), Qt.AlignLeft | Qt.AlignVCenter, osd)
                    p.setPen(QColor(236, 232, 248, 225))
                    p.drawText(or_, Qt.AlignLeft | Qt.AlignVCenter, osd)
                p.restore()
            elif vid_a > 0.01:
                # пока декодер готовит самый первый кадр — тонкий серый шум вместо пустоты
                tiles = _vhs_noise_tiles()
                tile = tiles[int(self._vhs_clock * 20.0) % len(tiles)]
                p.setOpacity(0.30 * vid_a)
                p.drawTiledPixmap(vr.toRect(), tile)
                p.setOpacity(1.0)

            # вспышка/полоса включения и выключения кинескопа
            if flash_a > 0.01:
                p.setPen(Qt.NoPen)
                c_fl = ui.lerp_color(self.v.accent_light(), QColor(246, 242, 255), 0.72)
                p.setBrush(ui.with_alpha(c_fl, int(245 * flash_a)))
                p.drawRect(vr)

        # тонкие сканлайны + мягкая виньетка стекла ЭЛТ
        p.setOpacity(base_op * 0.55)
        p.drawTiledPixmap(scr_r.toRect(), _scanline_tile())
        p.setOpacity(base_op)
        vg = QRadialGradient(scr_r.center(), max(scr_r.width(), scr_r.height()) * 0.68)
        vg.setColorAt(0.0, QColor(0, 0, 0, 0))
        vg.setColorAt(0.72, QColor(0, 0, 0, 18))
        vg.setColorAt(1.0, QColor(4, 3, 8, 125))
        p.fillRect(scr_r, vg)

        p.restore()

        # ---------- смена формата 16:9 <-> 4:3: кассета остаётся на месте, телевизоры меняются
    def _paint_reshape(self, p):
        t = self.t
        old_lbl = self._prev_label if self._reshape_new else self._cur_label
        n_tv, n_scr, n_neck, n_vcr, n_slot = self.layout_rects()
        o_tv, o_scr, o_neck, o_vcr, o_slot = self.layout_rects(self._ratio_old)

        cx, cy = n_tv.center().x(), (n_tv.top() + n_vcr.bottom()) * 0.5
        gr = max(n_tv.width(), n_vcr.bottom() - n_tv.top()) * 0.72
        p.save()
        p.setOpacity(0.20)
        p.drawPixmap(QRectF(cx - gr, cy - gr, 2 * gr, 2 * gr),
                     self.v.player._glow_pm(), QRectF(0, 0, 160, 160))
        p.restore()

        # ЭЛТ: старый гаснет в начале, новый включается в конце
        if t < 0.16:
            u = _seg(t, 0.0, 0.16)
            if u < 0.65:
                k = 1.0 - _ease_out(u / 0.65)
                old_cfg = (1.0, max(0.012, k), (1.0 - k) * 0.55, k)
            else:
                k = 1.0 - _ease_out((u - 0.65) / 0.35)
                old_cfg = (k, 0.012, k * 0.85, 0.0)
        else:
            old_cfg = (0.0, 0.0, 0.0, 0.0)
        if t < 0.78:
            new_cfg = (0.0, 0.0, 0.0, 0.0)
        else:
            u = _seg(t, 0.78, 1.0)
            if u < 0.35:
                k = _ease_out(u / 0.35)
                new_cfg = (k, 0.012, 0.92, 0.0)
            else:
                k = _ease_out((u - 0.35) / 0.65)
                new_cfg = (1.0, 0.012 + 0.988 * k, (1.0 - k) * 0.68, k)

        # телевизоры двигаются между собой: старый уезжает влево, новый приезжает справа
        s = _ease_inout(_seg(t, 0.28, 0.62))
        o_dx = -s * o_tv.width() * 0.62
        n_dx = (1.0 - s) * n_tv.width() * 0.62

        if s < 0.99:
            p.save()
            p.translate(o_dx, 0.0)
            p.setOpacity(1.0 - s)
            self._paint_video_frame(p, o_scr, *old_cfg)
            pm, pos = self._body_pm(o_tv, o_scr, o_neck, o_vcr, o_slot, t < 0.14)
            p.drawPixmap(pos, pm)
            if t < 0.28:
                self._paint_slot_label(p, o_slot, old_lbl, 1.0 - _ease_out(_seg(t, 0.12, 0.28)))
            p.restore()
        if s > 0.01:
            p.save()
            p.translate(n_dx, 0.0)
            p.setOpacity(s)
            self._paint_video_frame(p, n_scr, *new_cfg)
            pm, pos = self._body_pm(n_tv, n_scr, n_neck, n_vcr, n_slot, t >= 0.78)
            p.drawPixmap(pos, pm)
            p.restore()

        # кассета: выезжает из старой щели -> (старая уезжает, новая едет) -> входит в новую щель
        cw = o_slot.width() * 1.18
        ch = cw * 0.62
        ex = QRectF(o_slot.center().x() - cw * 0.5, o_slot.center().y() - ch * 0.5 + 14.0, cw, ch)
        nex = QRectF(n_slot.center().x() - cw * 0.5, n_slot.center().y() - ch * 0.5 + 14.0, cw, ch)
        new_cass = self._reshape_new
        src = nex if new_cass else ex
        if 0.12 <= t < 0.28:
            u = _ease_out(_seg(t, 0.12, 0.28))
            h_cur = _lerp(o_slot.height() * 0.72, ch, u)
            w_cur = _lerp(o_slot.width() - 8.0, cw, u)
            y = _lerp(o_slot.center().y() - h_cur * 0.5, ex.top(), u)
            self._paint_cassette_full(p, QRectF(o_slot.center().x() - w_cur * 0.5, y, w_cur, h_cur),
                                      old_lbl, 0.25 + 0.75 * u)
        elif 0.28 <= t < 0.62:
            if not new_cass:
                self._paint_cassette_full(p, ex, self._cur_label, 1.0)
            elif t < 0.44:
                # старая кассета уезжает влево
                u = _ease_inout(_seg(t, 0.28, 0.44))
                x = _lerp(ex.left(), o_vcr.left() - cw - 60.0, u)
                self._paint_cassette_full(p, QRectF(x, ex.top(), cw, ch), old_lbl, 1.0 - u)
            else:
                # новая кассета приезжает справа к новому магнитофону
                u = _ease_out(_seg(t, 0.44, 0.62))
                x = _lerp(n_vcr.right() + 60.0, nex.left(), u)
                self._paint_cassette_full(p, QRectF(x, nex.top(), cw, ch), self._cur_label, u)
        elif 0.62 <= t < 0.80:
            u = _ease_inout(_seg(t, 0.62, 0.80))
            h_cur = _lerp(ch, n_slot.height() * 0.72, u)
            w_cur = _lerp(cw, n_slot.width() - 8.0, u)
            y = _lerp(src.top(), n_slot.center().y() - h_cur * 0.5, u)
            self._paint_cassette_full(p, QRectF(n_slot.center().x() - w_cur * 0.5, y, w_cur, h_cur),
                                      self._cur_label, 1.0 - u * 0.85)
            self._paint_slot_label(p, n_slot, self._cur_label, _seg(u, 0.45, 1.0))
        elif t >= 0.80:
            self._paint_slot_label(p, n_slot, self._cur_label, 1.0)

    # ---------- главная отрисовка стейджа
    def paint_stage(self, p):
        import ui_immersive as ui
        if self.state == 'idle':
            return
        if self.state == 'reshaping':
            self._paint_reshape(p)
            return
        tv_r, scr_r, neck_r, vcr_r, slot_r = self.layout_rects()

        # выезд/заезд всего блока ТВ+магнитофон
        if self.state == 'entering':
            u = _ease_out(_seg(self.t, 0.26, 0.56))
            stage_a = u
            dy = (1.0 - u) * 26.0
        elif self.state == 'exiting':
            u = 1.0 - _ease_inout(_seg(self.t, 0.54, 0.88))
            stage_a = u
            dy = (1.0 - u) * 22.0
        else:
            stage_a = 1.0
            dy = 0.0

        if stage_a < 0.01:
            return

        p.save()
        p.setOpacity(stage_a)
        p.translate(0.0, dy)

        # мягкое приглушённое свечение акцентом позади корпуса (как у пластинки)
        cx, cy = tv_r.center().x(), (tv_r.top() + vcr_r.bottom()) * 0.5
        gr = max(tv_r.width(), vcr_r.bottom() - tv_r.top()) * 0.72
        p.setOpacity(stage_a * 0.20)
        p.drawPixmap(QRectF(cx - gr, cy - gr, 2 * gr, 2 * gr),
                     self.v.player._glow_pm(), QRectF(0, 0, 160, 160))
        p.setOpacity(stage_a)

        power_on = (
            self.state == 'playing'
            or (self.state == 'entering' and self.t >= 0.78)
            or (self.state == 'swapping' and (self.t < 0.20 or self.t >= 0.76))
            or (self.state == 'exiting' and self.t < 0.22)
        )
        # сначала видео и стекло (нижний слой), затем корпус ТВ с вырезом поверх
        bw, bh, flash_a, vid_a = self._crt_open_state()
        self._paint_video_frame(p, scr_r, bw, bh, flash_a, vid_a)

        body_pm, body_pos = self._body_pm(tv_r, scr_r, neck_r, vcr_r, slot_r, power_on)
        p.drawPixmap(body_pos, body_pm)

        # кассета: в слоте или в процессе заезда/вставки/выезда
        cw = slot_r.width() * 1.18
        ch = cw * 0.62
        if self.state == 'playing':
            self._paint_slot_label(p, slot_r, self._cur_label, 1.0)
        elif self.state == 'entering':
            if 0.34 <= self.t < 0.58:
                # кассета приезжает справа к магнитофону
                u = _ease_out(_seg(self.t, 0.34, 0.58))
                x = _lerp(vcr_r.right() + 70.0, slot_r.center().x() - cw * 0.5, u)
                y = slot_r.center().y() - ch * 0.5 + 14.0
                self._paint_cassette_full(p, QRectF(x, y, cw, ch), self._cur_label, u)
            elif 0.58 <= self.t < 0.80:
                # кассета сжимается по высоте и уходит прямо в щель магнитофона
                u = _ease_inout(_seg(self.t, 0.58, 0.80))
                h_cur = _lerp(ch, slot_r.height() * 0.72, u)
                w_cur = _lerp(cw, slot_r.width() - 8.0, u)
                x = slot_r.center().x() - w_cur * 0.5
                y = _lerp(slot_r.center().y() - ch * 0.5 + 14.0, slot_r.center().y() - h_cur * 0.5, u)
                self._paint_cassette_full(p, QRectF(x, y, w_cur, h_cur), self._cur_label, 1.0 - u * 0.85)
                self._paint_slot_label(p, slot_r, self._cur_label, _seg(u, 0.45, 1.0))
            elif self.t >= 0.80:
                self._paint_slot_label(p, slot_r, self._cur_label, 1.0)
        elif self.state == 'swapping':
            if self.t < 0.22:
                self._paint_slot_label(p, slot_r, self._prev_label, 1.0)
            elif self.t < 0.36:
                # старая кассета выезжает из щели
                u = _ease_out(_seg(self.t, 0.22, 0.36))
                h_cur = _lerp(slot_r.height() * 0.72, ch, u)
                w_cur = _lerp(slot_r.width() - 8.0, cw, u)
                x = slot_r.center().x() - w_cur * 0.5
                y = _lerp(slot_r.center().y() - h_cur * 0.5, slot_r.center().y() - ch * 0.5 + 14.0, u)
                self._paint_slot_label(p, slot_r, self._prev_label, 1.0 - u)
                self._paint_cassette_full(p, QRectF(x, y, w_cur, h_cur), self._prev_label, 0.25 + 0.75 * u)
            elif self.t < 0.50:
                # старая кассета уезжает влево
                u = _ease_inout(_seg(self.t, 0.36, 0.50))
                x = _lerp(slot_r.center().x() - cw * 0.5, vcr_r.left() - cw - 60.0, u)
                y = slot_r.center().y() - ch * 0.5 + 14.0
                self._paint_cassette_full(p, QRectF(x, y, cw, ch), self._prev_label, 1.0 - u)
            elif self.t < 0.64:
                # новая кассета приезжает справа
                u = _ease_out(_seg(self.t, 0.50, 0.64))
                x = _lerp(vcr_r.right() + 60.0, slot_r.center().x() - cw * 0.5, u)
                y = slot_r.center().y() - ch * 0.5 + 14.0
                self._paint_cassette_full(p, QRectF(x, y, cw, ch), self._cur_label, u)
            elif self.t < 0.78:
                # новая кассета вставляется в щель
                u = _ease_inout(_seg(self.t, 0.64, 0.78))
                h_cur = _lerp(ch, slot_r.height() * 0.72, u)
                w_cur = _lerp(cw, slot_r.width() - 8.0, u)
                x = slot_r.center().x() - w_cur * 0.5
                y = _lerp(slot_r.center().y() - ch * 0.5 + 14.0, slot_r.center().y() - h_cur * 0.5, u)
                self._paint_cassette_full(p, QRectF(x, y, w_cur, h_cur), self._cur_label, 1.0 - u * 0.85)
                self._paint_slot_label(p, slot_r, self._cur_label, _seg(u, 0.45, 1.0))
            else:
                self._paint_slot_label(p, slot_r, self._cur_label, 1.0)
        elif self.state == 'exiting':
            if self.t < 0.24:
                self._paint_slot_label(p, slot_r, self._cur_label, 1.0)
            elif self.t < 0.44:
                u = _ease_out(_seg(self.t, 0.24, 0.44))
                h_cur = _lerp(slot_r.height() * 0.72, ch, u)
                w_cur = _lerp(slot_r.width() - 8.0, cw, u)
                x = slot_r.center().x() - w_cur * 0.5
                y = _lerp(slot_r.center().y() - h_cur * 0.5, slot_r.center().y() - ch * 0.5 + 14.0, u)
                self._paint_slot_label(p, slot_r, self._cur_label, 1.0 - u)
                self._paint_cassette_full(p, QRectF(x, y, w_cur, h_cur), self._cur_label, 0.25 + 0.75 * u)
            elif self.t < 0.64:
                u = _ease_inout(_seg(self.t, 0.44, 0.64))
                x = _lerp(slot_r.center().x() - cw * 0.5, vcr_r.right() + 70.0, u)
                y = slot_r.center().y() - ch * 0.5 + 14.0
                self._paint_cassette_full(p, QRectF(x, y, cw, ch), self._cur_label, 1.0 - u)

        p.restore()

    def paint_ratio_btn(self, p):
        """Кнопка 16:9 / 4:3 слева внизу, выезжает из-под кнопки кассеты."""
        import ui_immersive as ui
        if self._rb_u < 0.01:
            return
        r = self.ratio_btn_rect()
        tr = self.toggle_btn_rect()
        pl = self.v.player
        a = max(0.0, min(1.0, self.v.chrome)) * min(1.0, self._rb_u * 1.6)
        h = self._rb_hov
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        whole = QPainterPath()
        whole.addRect(QRectF(0, 0, pl.width(), pl.height()))
        hole = QPainterPath()
        hole.addRoundedRect(tr, 4.0, 4.0)
        p.setClipPath(whole.subtracted(hole))  # кнопка «вылезает» из-под кнопки кассеты
        if h > 0.01:
            p.save()
            p.setOpacity(a * (0.28 + 0.52 * h))
            ui.paint_textured_fill(p, r, QColor(184, 174, 210), seed=89, strength=0.95, fade_right=False)
            p.restore()
        p.setOpacity(a)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(12, 10, 18, int(175 + 45 * h)))
        p.drawRoundedRect(r, 4.0, 4.0)
        ico = 'tv_43' if self.v.tv_ratio == '16:9' else 'tv_169'
        col = ui.lerp_color(QColor(200, 194, 216, 205), QColor(248, 244, 255, 255), h)
        m = r.width() * 0.22
        ir = r.adjusted(m, m, -m, -m)
        if h > 0.25:
            ui.draw_glow_icon(p, ico, ir, col, self.v.accent_light(), spread=0.9)
        else:
            paint_icon(p, ico, ir, col)
        p.restore()

    def paint_toggle_btn(self, p):
        """Кнопка кассета <-> пластинка в левом нижнем углу экрана PlayerPage."""
        import ui_immersive as ui
        if not self.can_show_toggle():
            return
        self.paint_ratio_btn(p)
        r = self.toggle_btn_rect()
        a = max(0.0, min(1.0, self.v.chrome))
        h = self._btn_hov
        in_vid = self.is_video_mode()
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.setOpacity(a)
        if h > 0.01 or in_vid:
            p.save()
            p.setOpacity(a * (0.28 + 0.52 * h))
            ui.paint_textured_fill(p, r, self.v.accent if in_vid else QColor(184, 174, 210),
                                   seed=83, strength=0.95, fade_right=False)
            p.restore()
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(12, 10, 18, int(175 + 45 * h)))
        p.drawRoundedRect(r, 4.0, 4.0)
        ico = 'disc' if in_vid else 'cassette'
        col = ui.lerp_color(QColor(200, 194, 216, 205), QColor(248, 244, 255, 255), max(h, 0.5 if in_vid else 0.0))
        m = r.width() * 0.22
        ir = r.adjusted(m, m, -m, -m)
        if h > 0.25 or in_vid:
            ui.draw_glow_icon(p, ico, ir, col, self.v.accent_light(), spread=0.9)
        else:
            paint_icon(p, ico, ir, col)
        p.restore()
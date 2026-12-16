# PhMP3 — плеер для папочной библиотеки
# pip install PySide6 numpy scipy miniaudio sounddevice mutagen
import sys, os, re, json, random, threading, bisect, base64, time, subprocess

import numpy as np
import numpy.random.bit_generator  # noqa: F401
import numpy.random._mt19937  # noqa: F401
import numpy.random._pcg64  # noqa: F401
import numpy.random._philox  # noqa: F401
import numpy.random._sfc64  # noqa: F401
import sounddevice as sd
import miniaudio
import mutagen
from mutagen.flac import FLAC, Picture
from mutagen.mp4 import MP4, MP4Cover
from scipy.signal import sosfilt

from PySide6.QtCore import Qt, QTimer, Signal, QObject, QRectF, QSize, QEvent, QUrl
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtGui import (QPixmap, QPainter, QColor, QFont, QPainterPath, QLinearGradient,
                           QKeySequence, QShortcut, QTextCursor, QTextFormat, QTextCharFormat, QBrush, QIcon,
                           QCursor, QFontDatabase, QDesktopServices, QGuiApplication)
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QSplitter,
                               QTreeWidget, QTreeWidgetItem, QLineEdit, QPushButton, QLabel, QSlider,
                               QTabWidget, QTextEdit, QCheckBox, QListWidget, QListWidgetItem, QComboBox,
                               QFileDialog, QMenu, QStyle, QDialog, QMessageBox, QFrame, QSizePolicy, QStackedWidget, QFontDialog)

from icons import make_icon
from dsp import Compressor, norm_gain, simple_params
from smtc import Smtc, set_app_id
import theme
import i18n
from i18n import tr
import ui_immersive
from ui_immersive import ImmersiveView
import updater
from video_vhs import VIDEO, is_video, decode_video_audio, video_duration, video_thumb_image

AUDIO = {'.mp3', '.flac', '.ogg', '.wav'}
MEDIA = AUDIO | VIDEO
PATH, KIND = Qt.UserRole, Qt.UserRole + 1
STATE_FILE = i18n.STATE_FILE
DEFAULT_FONT_FILE = 'font.ttf'
LOG_FILE = os.path.join(os.path.dirname(STATE_FILE), 'error.log')
SINGLE_NAME = 'PhMP3.SingleInstance.v1'


def resource(rel):
    base = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, rel)


def default_font_path():
    for cand in (
        resource(os.path.join('assets', DEFAULT_FONT_FILE)),
        os.path.join(os.path.dirname(os.path.abspath(__file__)), 'assets', DEFAULT_FONT_FILE),
        resource(DEFAULT_FONT_FILE),
    ):
        if os.path.isfile(cand):
            return cand
    return ''


EQ_FREQS = [31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000]
EQ_PRESETS = {
    'Плоский': [0] * 10,
    'Бас +': [6, 5, 4, 2, 0, 0, 0, 0, 0, 0],
    'Вокал': [-2, -2, -1, 1, 3, 4, 3, 1, 0, -1],
    'Высокие +': [0, 0, 0, 0, 0, 1, 2, 4, 5, 6],
    'Рок': [4, 3, 1, -1, -2, -1, 2, 3, 4, 4],
}

QSS = """
* { font-family: "Segoe UI"; font-size: 13px; color: #ddd8e6; }
QMainWindow, QDialog, QWidget#root { background: #08070b; }
QTreeWidget, QListWidget, QTextEdit, QLineEdit, QComboBox { background: #100e15; border: 1px solid #25212f; border-radius: 3px; padding: 4px; }
QTreeWidget::item { padding: 4px; } QTreeWidget::item:selected, QListWidget::item:selected { background: #3e3059; border-radius: 2px; }
QTreeWidget::item:hover, QListWidget::item:hover { background: #1a1722; }
QLineEdit:focus { border: 1px solid #7d65ad; }
QPushButton { background: #16131d; border: none; border-radius: 3px; padding: 6px 10px; }
QPushButton:hover { background: #221d2d; } QPushButton:checked { background: #4b3970; color: white; }
QPushButton#play { background: #e6e1f0; border: none; border-radius: 20px; min-width: 42px; min-height: 42px; }
QPushButton#play:hover { background: #ffffff; }
QPushButton#flat { font-size: 15px; padding: 4px 8px; }
QTabWidget::pane { border: none; } QTabBar::tab { background: #100e15; border: 1px solid #221e2b; padding: 7px 14px; border-radius: 3px; margin-right: 4px; }
QTabBar::tab:selected { background: #3e3059; color: white; border-color: #7d65ad; }
QSlider::groove:horizontal { height: 3px; background: #262230; border-radius: 1px; }
QSlider::sub-page:horizontal { background: #8469b8; border-radius: 1px; }
QSlider::handle:horizontal { background: #cfc5e3; width: 10px; height: 10px; margin: -4px 0; border-radius: 5px; }
QSlider::groove:vertical { width: 3px; background: #262230; border-radius: 1px; }
QSlider::handle:vertical { background: #cfc5e3; width: 10px; height: 10px; margin: 0 -4px; border-radius: 5px; }
QScrollBar:vertical { background: transparent; width: 8px; } QScrollBar::handle:vertical { background: #2c2738; border-radius: 2px; min-height: 30px; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; } QScrollBar::add-page, QScrollBar::sub-page { background: none; } QScrollBar:horizontal { height: 0; }
QCheckBox::indicator { width: 14px; height: 14px; border-radius: 2px; background: #16131d; border: 1px solid #352e45; }
QCheckBox::indicator:checked { background: #7d65ad; border-color: #a68ed4; }
QMenu { background: #0e0c13; border: 1px solid #2c2738; padding: 4px 0; } QMenu::item { padding: 7px 22px; color: #ddd8e6; } QMenu::item:selected { background: #3a2d54; color: #ffffff; }
"""


def nat(s):
    return [int(t) if t.isdigit() else t for t in re.split(r'(\d+)', s.lower())]


def fmt(sec):
    sec = int(max(0, sec))
    h, m, s = sec // 3600, (sec % 3600) // 60, sec % 60
    return f'{h}:{m:02d}:{s:02d}' if h > 0 else f'{m}:{s:02d}'


# ---------------------------------------------------------------- аудио-движок
class Engine:
    def __init__(self, device_name='', analog_fx=False):
        self.device_name = device_name or ''
        self.device_idx = self._find_device(self.device_name)
        try:
            info = sd.query_devices(self.device_idx) if self.device_idx is not None else sd.query_devices(kind='output')
            self.sr = int(info['default_samplerate'])
        except Exception:
            self.sr = 44100
        self.data = None
        self.pos = 0.0
        self.playing = False
        self.ended = False
        self.rate = 0.0
        self.speed = 1.0  # множитель скорости с фейдера: 0…2, 1.0 = норма
        self.spd = 1.0  # сглаженное значение speed (внутреннее)
        self.hit_start = False  # реверс дошёл до начала трека
        self.vinyl_brake = False
        self.brake_down = 2.5
        self.brake_up = 12.0
        self.scratching = False
        self.scratch_raw = False  # без сглаживания и лимита скорости
        self.scratch_cap = 2.4    # потолок скорости скретча (при удержании стрелок временно выше)
        self.scratch_pos = 0.0
        self.tap = None
        self.volume = 0.8
        self.eq_on = False
        self.comp = Compressor()
        self.norm_on = False
        self.norm_gain = 1.0
        self.gains = [0.0] * 10
        self.analog_fx = bool(analog_fx)
        self.analog_mode = 'vinyl'  # 'vinyl' | 'vhs'
        self._rng = np.random.default_rng(727)
        self.lock = threading.Lock()
        self.zi = np.zeros((10, 2, 2))
        self._calc()
        self.stream = None
        self.audio_error = ''
        self.open_stream()

    @staticmethod
    def list_output_devices():
        """Список выходных аудиоустройств текущего системного Host API без дублей."""
        try:
            devs = sd.query_devices()
            try:
                def_host = sd.query_devices(kind='output')['hostapi']
            except Exception:
                def_host = None
            out, seen = [], set()
            for idx, d in enumerate(devs):
                if d.get('max_output_channels', 0) <= 0:
                    continue
                if def_host is not None and d.get('hostapi') != def_host:
                    continue
                name = str(d.get('name', '')).strip()
                if not name or name in seen:
                    continue
                low = name.lower()
                if 'sound mapper' in low or 'primary sound driver' in low or 'переназначение' in low:
                    continue
                seen.add(name)
                out.append((idx, name))
            return out
        except Exception:
            return []

    def _find_device(self, name):
        if not name:
            return None
        for idx, nm in self.list_output_devices():
            if nm == name:
                return idx
        return None

    def open_stream(self):
        """Открывает (или переоткрывает) аудиовыход. True — получилось."""
        if self.stream is not None:
            try:
                self.stream.close()
            except Exception:
                pass
            self.stream = None
        dev = self.device_idx
        try:
            self.stream = sd.OutputStream(samplerate=self.sr, channels=2, dtype='float32',
                                          blocksize=2048, device=dev, callback=self._cb)
            self.stream.start()
            self.audio_error = ''
            return True
        except Exception as e:
            if dev is not None:
                try:
                    info = sd.query_devices(dev)
                    sr2 = int(info['default_samplerate'])
                    if sr2 != self.sr:
                        self.stream = sd.OutputStream(samplerate=sr2, channels=2, dtype='float32',
                                                      blocksize=2048, device=dev, callback=self._cb)
                        self.sr = sr2
                        with self.lock:
                            self._calc()
                        self.stream.start()
                        self.audio_error = ''
                        return True
                except Exception as e2:
                    e = e2
            self.stream = None
            self.audio_error = str(e)
            return False

    def set_device(self, name):
        self.device_name = name or ''
        self.device_idx = self._find_device(self.device_name)
        return self.open_stream()

    def stream_alive(self):
        try:
            return self.stream is not None and bool(self.stream.active)
        except Exception:
            return False

    def _calc(self):
        rows = []
        for f, g in zip(EQ_FREQS, self.gains):
            A = 10 ** (g / 40)
            w = 2 * np.pi * f / self.sr
            al = np.sin(w) / (2 * 1.41)
            c = np.cos(w)
            b0, b1, b2 = 1 + al * A, -2 * c, 1 - al * A
            a0, a1, a2 = 1 + al / A, -2 * c, 1 - al / A
            rows.append([b0 / a0, b1 / a0, b2 / a0, 1, a1 / a0, a2 / a0])
        self.sos = np.array(rows)
        self.pre = 10 ** (-max(0, max(self.gains)) / 20)

    def set_gains(self, gains):
        with self.lock:
            self.gains = list(gains)
            self._calc()

    def _cb(self, out, frames, t, status):
        with self.lock:
            buf = np.zeros((frames, 2), np.float64)
            has_audio = False
            d = self.data
            if d is None:
                self.rate = 0.0
            else:
                total = len(d)
                if self.scratching:
                    has_audio = True
                    if self.scratch_raw:
                        # без сглаживания: за блок звук ровно доезжает до позиции мыши
                        next_rate = (self.scratch_pos - self.pos) / max(1, frames)
                        rates = np.full(frames, next_rate, dtype=np.float64)
                    else:
                        tau = 0.14 * self.sr
                        diff = self.scratch_pos - self.pos
                        cap = self.scratch_cap
                        target_rate = cap * np.tanh((diff / tau) / cap)
                        next_rate = self.rate + (target_rate - self.rate) * 0.65
                        if abs(next_rate) < 0.002 and abs(target_rate) < 0.002:
                            next_rate = 0.0
                        rates = np.linspace(self.rate, next_rate, frames, dtype=np.float64)
                    positions = np.clip(self.pos + np.cumsum(rates) - rates, 0.0, total - 1.0001)
                    idx = positions.astype(np.int64)
                    frac = (positions - idx)[:, None]
                    s0 = d[idx].astype(np.float64)
                    s1 = d[idx + 1].astype(np.float64)
                    samples = (s0 + (s1 - s0) * frac) * (1.0 / 32768.0)
                    env = np.clip(np.abs(rates) / 0.06, 0.0, 1.0)
                    samples *= (env * env)[:, None]
                    buf[:] = samples
                    self.pos = float(np.clip(self.pos + float(np.sum(rates)), 0.0, total - 1.0001))
                    self.rate = float(next_rate)
                else:
                    target = 1.0 if self.playing else 0.0
                    if not self.vinyl_brake:
                        self.rate = target

                    if self.rate <= 0.004 and target == 0.0:
                        self.rate = 0.0
                    else:
                        has_audio = True
                        spd0 = self.spd
                        spd1 = spd0 + (self.speed - spd0) * 0.5
                        if abs(spd1 - self.speed) < 0.0005:
                            spd1 = self.speed
                        self.spd = spd1

                        if self.playing and (self.rate >= 0.999 or self.brake_up <= 0) and spd0 == 1.0 and spd1 == 1.0:
                            self.rate = 1.0
                            p = int(self.pos)
                            chunk = d[p:p + frames]
                            n = len(chunk)
                            if n:
                                buf[:n] = chunk * (1.0 / 32768.0)
                            self.pos = float(p + n)
                            if n < frames:
                                self.playing = False
                                self.ended = True
                                self.rate = 0.0
                        else:
                            steps = np.arange(frames, dtype=np.float64)
                            if target == 0.0:
                                decay = np.exp(-self.brake_down / self.sr)
                                rates = self.rate * (decay ** steps)
                                next_rate = self.rate * (decay ** frames)
                                if next_rate < 0.004:
                                    next_rate = 0.0
                            else:
                                decay = np.exp(-self.brake_up / self.sr)
                                rates = 1.0 - (1.0 - self.rate) * (decay ** steps)
                                next_rate = 1.0 - (1.0 - self.rate) * (decay ** frames)
                                if next_rate > 0.999:
                                    next_rate = 1.0

                            if spd0 != 1.0 or spd1 != 1.0:
                                rates = rates * (np.linspace(spd0, spd1, frames) if spd0 != spd1 else spd1)
                            offsets = np.cumsum(rates) - rates
                            positions = self.pos + offsets
                            bad = (positions < 0.0) | (positions >= (total - 1))
                            n = int(np.argmax(bad)) if bad.any() else frames

                            if n > 0:
                                pos_v = positions[:n]
                                idx = pos_v.astype(np.int64)
                                frac = (pos_v - idx)[:, None]
                                s0 = d[idx].astype(np.float64)
                                s1 = d[idx + 1].astype(np.float64)
                                samples = (s0 + (s1 - s0) * frac) * (1.0 / 32768.0)
                                if target == 0.0 or abs(spd0) < 0.12 or abs(spd1) < 0.12:
                                    samples *= np.clip(np.abs(rates[:n]) / 0.12, 0.0, 1.0)[:, None]
                                buf[:n] = samples

                            at_start = n < frames and positions[n] < 0.0   # реверс упёрся в начало
                            if n == frames:
                                self.pos = self.pos + float(np.sum(rates))
                            else:
                                self.pos = 0.0 if at_start else float(total)
                            self.rate = next_rate

                            if n < frames:
                                if self.playing:
                                    self.playing = False
                                    if at_start:
                                        self.hit_start = True
                                    else:
                                        self.ended = True
                                self.rate = 0.0

            if has_audio and self.norm_on:
                buf *= self.norm_gain

            if has_audio and self.eq_on:
                buf, self.zi = sosfilt(self.sos, buf, axis=0, zi=self.zi)
                buf *= self.pre

            if has_audio and self.comp.on:
                buf = self.comp.process(buf, self.sr)

            if has_audio and self.analog_fx:
                w = self._rng.standard_normal((frames, 2))
                w = 0.25 * np.roll(w, 1, axis=0) + 0.5 * w + 0.25 * np.roll(w, -1, axis=0)
                w = 0.25 * np.roll(w, 1, axis=0) + 0.5 * w + 0.25 * np.roll(w, -1, axis=0)
                gain = min(1.0, max(0.2, abs(self.rate)))
                if self.analog_mode == 'vhs':
                    buf += w * (0.0042 * gain)
                else:
                    buf += w * (0.0028 * gain)
                    spd = min(1.6, abs(self.rate * self.spd))
                    if spd > 0.05:
                        n_ticks = int(self._rng.poisson(1.4 * spd))
                        for _ in range(min(n_ticks, 6)):
                            ix = int(self._rng.integers(0, max(1, frames - 16)))
                            big = self._rng.random() < 0.14
                            amp = float(self._rng.uniform(0.055, 0.11) if big else self._rng.uniform(0.012, 0.042))
                            sign = 1.0 if self._rng.random() < 0.5 else -1.0
                            ln = 14 if big else 6
                            env = sign * amp * np.exp(-np.arange(ln) / (3.2 if big else 1.4))
                            bal = float(self._rng.uniform(0.35, 1.0))
                            if self._rng.random() < 0.5:
                                buf[ix:ix + ln, 0] += env
                                buf[ix:ix + ln, 1] += env * bal
                            else:
                                buf[ix:ix + ln, 0] += env * bal
                                buf[ix:ix + ln, 1] += env

            if not has_audio:
                out.fill(0)
                return

            buf *= self.volume
            np.clip(buf, -1, 1, out=buf)
            out[:] = buf

    def start_scratch(self):
        with self.lock:
            if self.data is None:
                return
            self.scratching = True
            self.scratch_pos = float(self.pos)
            self.ended = False

    def move_scratch(self, sec_delta):
        with self.lock:
            if self.data is not None and self.scratching:
                self.scratch_pos = max(0.0, min(float(len(self.data) - 2), self.scratch_pos + sec_delta * self.sr))

    def end_scratch(self):
        with self.lock:
            self.scratching = False
            self.rate = max(0.0, min(1.5, self.rate))

    def set_data(self, arr):
        with self.lock:
            self.data = arr
            self.pos = 0.0
            self.rate = 0.0
            self.scratching = False
            self.scratch_pos = 0.0
            self.comp.reset()
            self.zi = np.zeros((10, 2, 2))
            self.playing = False
            self.ended = False
            self.hit_start = False

    def clear(self):
        self.set_data(None)

    def seek(self, sec):
        with self.lock:
            if self.data is not None:
                self.pos = float(max(0, min(int(sec * self.sr), len(self.data))))
                self.ended = False
                self.comp.reset()
                self.zi = np.zeros((10, 2, 2))
                if not self.playing:
                    self.rate = 0.0

    def play_from_start(self):
        with self.lock:
            if self.data is not None:
                self.pos = 0.0
                self.ended = False
                self.zi = np.zeros((10, 2, 2))
                self.rate = 1.0
                self.playing = True

    def position(self):
        return self.pos / self.sr

    def duration(self):
        return len(self.data) / self.sr if self.data is not None else 0.0


class Loader(QObject):
    done = Signal(int, object, str)
    thumb = Signal(int, object)
    measure = False   # считать громкость трека (нормализация)
    gains = {}        # token -> множитель
    gcache = {}       # (путь, mtime, sr) -> множитель

    def _gain(self, token, path, arr, sr):
        if not self.measure:
            return
        try:
            key = (path, os.path.getmtime(path), sr)
            g = self.gcache.get(key)
            if g is None:
                g = norm_gain(arr, sr)
                self.gcache[key] = g
            self.gains[token] = g
        except Exception:
            pass

    def load(self, token, path, sr, want_thumb=False):
        def work():
            try:
                if is_video(path):
                    arr = decode_video_audio(path, sr)
                    self._gain(token, path, arr, sr)
                    self.done.emit(token, arr, '')
                    if want_thumb:
                        img = video_thumb_image(path)
                        if img is not None:
                            self.thumb.emit(token, img)
                else:
                    with open(path, 'rb') as f:
                        raw = f.read()
                    dec = miniaudio.decode(raw, output_format=miniaudio.SampleFormat.SIGNED16,
                                           nchannels=2, sample_rate=sr)
                    arr = np.frombuffer(dec.samples, dtype=np.int16).reshape(-1, 2)
                    self._gain(token, path, arr, sr)
                    self.done.emit(token, arr, '')
            except ImportError:
                self.done.emit(token, None, tr('Для видео нужен пакет PyAV (pip install av)'))
            except Exception as e:
                if isinstance(e, OSError) and not os.path.exists(path):
                    msg = tr('файл не найден')
                else:
                    msg = tr('файл не поддерживается или повреждён')
                self.done.emit(token, None, msg)
        threading.Thread(target=work, daemon=True).start()


# ---------------------------------------------------------------- метаданные, обложки, тексты
def read_meta(path):
    artist, cover = '', None
    try:
        f = mutagen.File(path)
        if f is not None:
            if isinstance(f, FLAC) and f.pictures:
                cover = f.pictures[0].data
            elif isinstance(f, MP4) and f.tags and 'covr' in f.tags:
                cover = bytes(f.tags['covr'][0])
            elif f.tags is not None:
                if hasattr(f.tags, 'getall'):
                    ap = f.tags.getall('APIC')
                    if ap:
                        cover = ap[0].data
                elif 'metadata_block_picture' in f.tags:
                    cover = Picture(base64.b64decode(f.tags['metadata_block_picture'][0])).data
        e = mutagen.File(path, easy=True)
        if e is not None and e.get('artist'):
            artist = str(e['artist'][0])
    except Exception:
        pass
    return artist, cover

def read_tags(path):
    """Теги для окна метаданных: ({title, artist, album, year, track}, байты обложки или None).
    Если тега «название» нет — подставляется ПОЛНОЕ имя файла (чтобы вручную вырезать исполнителя)."""
    t = {'title': '', 'artist': '', 'album': '', 'year': '', 'track': ''}
    try:
        e = mutagen.File(path, easy=True)
        if e is not None and e.tags is not None:
            def g(k):
                v = e.get(k)
                return str(v[0]).strip() if v else ''
            t['title'], t['artist'], t['album'] = g('title'), g('artist'), g('album')
            t['year'] = g('date')[:4]
            t['track'] = g('tracknumber').split('/')[0]
    except Exception:
        pass
    if not t['title']:
        t['title'] = os.path.splitext(os.path.basename(path))[0]
    return t, read_meta(path)[1]


def write_tags(path, tags, cover, cover_changed):
    """Пишет теги (и обложку, если cover_changed) в аудиофайл. Возвращает '' или текст ошибки."""
    try:
        e = mutagen.File(path, easy=True)
        if e is None:
            return tr('формат не поддерживается')
        if e.tags is None:
            e.add_tags()

        def put(k, val):
            val = (val or '').strip()
            if val:
                e[k] = [val]
            elif k in e:
                del e[k]
        put('title', tags.get('title'))
        put('artist', tags.get('artist'))
        put('album', tags.get('album'))
        put('date', tags.get('year'))
        put('tracknumber', tags.get('track'))
        from mutagen.mp3 import MP3
        if isinstance(e, MP3):
            e.save(v2_version=3)   # Windows лучше читает ID3v2.3
        else:
            e.save()
        if not cover_changed:
            return ''
        from mutagen.mp3 import MP3
        from mutagen.id3 import APIC
        f = mutagen.File(path)
        mime = 'image/png' if (cover and cover[:4] == b'\x89PNG') else 'image/jpeg'
        if isinstance(f, FLAC):
            f.clear_pictures()
            if cover:
                pic = Picture()
                pic.type, pic.mime, pic.data = 3, mime, cover
                f.add_picture(pic)
            f.save()
        elif isinstance(f, MP4):
            if f.tags is None:
                f.add_tags()
            if cover:
                fmt = MP4Cover.FORMAT_PNG if mime == 'image/png' else MP4Cover.FORMAT_JPEG
                f.tags['covr'] = [MP4Cover(cover, imageformat=fmt)]
            elif 'covr' in f.tags:
                del f.tags['covr']
            f.save()
        elif isinstance(f, MP3):
            if f.tags is None:
                f.add_tags()
            f.tags.delall('APIC')
            if cover:
                f.tags.add(APIC(encoding=1, mime=mime, type=3, desc='Cover', data=cover))
            f.save()
        elif f is not None and f.tags is not None:      # ogg / opus
            if cover:
                pic = Picture()
                pic.type, pic.mime, pic.data = 3, mime, cover
                f['metadata_block_picture'] = [base64.b64encode(pic.write()).decode('ascii')]
            elif 'metadata_block_picture' in f:
                del f['metadata_block_picture']
            f.save()
        else:
            return tr('формат не поддерживается')
        return ''
    except Exception as ex:
        return str(ex)

def read_duration(path):
    try:
        f = mutagen.File(path)
        if f is not None and getattr(f, 'info', None) is not None:
            return float(getattr(f.info, 'length', 0.0) or 0.0)
    except Exception:
        pass
    if is_video(path):
        return video_duration(path)
    return 0.0


def find_cover_file(path):
    d = os.path.dirname(path)
    try:
        names = {n.lower(): n for n in os.listdir(d)}
    except OSError:
        return None
    for c in ('cover.jpg', 'cover.jpeg', 'cover.png', 'cover.gif', 'folder.jpg', 'folder.png', 'folder.gif', 'front.jpg'):
        if c in names:
            return os.path.join(d, names[c])
    return None


LYR_DIR = 'txt'


def lyrics_file(path):
    """Файл текста: папка txt прямо рядом с самим треком."""
    d = os.path.dirname(path)
    stem = os.path.splitext(os.path.basename(path))[0]
    return os.path.join(d, LYR_DIR, stem + '.txt')


def find_lyrics(path):
    c = lyrics_file(path)
    if os.path.isfile(c):
        try:
            raw = open(c, 'rb').read()
        except OSError:
            return ''
        for enc in ('utf-8-sig', 'cp1251'):
            try:
                return raw.decode(enc)
            except UnicodeDecodeError:
                pass
        return raw.decode('utf-8', 'replace')
    return ''


TS = re.compile(r'^\s*\[(\d+):(\d+(?:[.,]\d+)?)\]\s*')


def parse_lyrics(text):
    lines = text.splitlines()
    times, clean, hit, last = [], [], 0, 0.0
    for l in lines:
        m = TS.match(l)
        if m:
            last = max(last, int(m[1]) * 60 + float(m[2].replace(',', '.')))
            hit += 1
            clean.append(TS.sub('', l))
        else:
            clean.append(l)
        times.append(last)
    if hit < 3:
        return lines, None
    return clean, times


def placeholder(size=600):
    pm = QPixmap(size, size)
    p = QPainter(pm)
    g = QLinearGradient(0, 0, size, size)
    g.setColorAt(0, QColor('#121018'))
    g.setColorAt(1, QColor('#2c223e'))
    p.fillRect(0, 0, size, size, g)
    p.setPen(QColor(225, 220, 238, 120))
    p.setFont(QFont(ui_immersive.FONT, size // 3))
    p.drawText(pm.rect(), Qt.AlignCenter, '♪')
    p.end()
    return pm


def rounded(pix, size):
    pix = pix.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    out = QPixmap(pix.size())
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.Antialiasing)
    path = QPainterPath()
    path.addRoundedRect(QRectF(out.rect()), 4, 4)
    p.setClipPath(path)
    p.drawPixmap(0, 0, pix)
    p.end()
    return out


# ---------------------------------------------------------------- виджеты
class ClickSlider(QSlider):
    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            if self.orientation() == Qt.Horizontal:
                v = QStyle.sliderValueFromPosition(self.minimum(), self.maximum(), int(e.position().x()), self.width())
            else:
                v = QStyle.sliderValueFromPosition(self.minimum(), self.maximum(), int(e.position().y()), self.height(), True)
            self.setValue(v)
        super().mousePressEvent(e)


class FloatDialog(QDialog):
    closed = Signal()

    def closeEvent(self, e):
        self.closed.emit()
        super().closeEvent(e)


class LyricsPanel(QWidget):
    def __init__(self):
        super().__init__()
        self.times, self.cur, self.fsize = None, -1, 15
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        bar = QHBoxLayout()
        self.b_minus, self.b_plus = QPushButton('A−'), QPushButton('A+')
        self.auto = QCheckBox('Автопрокрутка')
        self.auto.setChecked(False)
        self.b_pop = QPushButton('Отдельное окно')
        self.b_minus.clicked.connect(lambda: self.set_size(self.fsize - 1))
        self.b_plus.clicked.connect(lambda: self.set_size(self.fsize + 1))
        for w in (self.b_minus, self.b_plus, self.auto):
            bar.addWidget(w)
        bar.addStretch()
        bar.addWidget(self.b_pop)
        self.edit = QTextEdit()
        self.edit.setReadOnly(True)
        self.edit.setPlaceholderText('Текст не найден')
        lay.addLayout(bar)
        lay.addWidget(self.edit)
        self.set_size(15)

    def set_size(self, s):
        self.fsize = max(9, min(40, s))
        self.edit.setFont(QFont(QApplication.font().family(), self.fsize))

    def set_text(self, text):
        lines, self.times = parse_lyrics(text)
        self.cur = -1
        self.edit.setExtraSelections([])
        self.edit.setPlainText('\n'.join(lines))
        self.edit.verticalScrollBar().setValue(0)

    def sync(self, pos, dur):
        if not self.auto.isChecked():
            return
        if self.times:
            i = bisect.bisect_right(self.times, pos) - 1
            if i != self.cur:
                self.cur = i
                self.highlight(i)
        elif dur > 0:
            sb = self.edit.verticalScrollBar()
            sb.setValue(int(sb.maximum() * min(1.0, pos / dur)))

    def highlight(self, i):
        if i < 0:
            self.edit.setExtraSelections([])
            return
        blk = self.edit.document().findBlockByNumber(i)
        cur = QTextCursor(blk)
        f = QTextCharFormat()
        f.setBackground(QColor(115, 88, 168, 95))
        f.setProperty(QTextFormat.FullWidthSelection, True)
        sel = QTextEdit.ExtraSelection()
        sel.cursor = cur
        sel.format = f
        self.edit.setExtraSelections([sel])
        r = self.edit.cursorRect(cur)
        sb = self.edit.verticalScrollBar()
        sb.setValue(sb.value() + r.center().y() - self.edit.viewport().height() // 2)


# ---------------------------------------------------------------- главное окно
class Main(QMainWindow):
    smtc_cmd = Signal(str)   # кнопки из панели громкости Windows (приходят из другого потока)

    def __init__(self):
        super().__init__()
        self.setWindowTitle('PhMP3')
        self.resize(1300, 800)
        self.st = self.load_state()
        self.upd_check = bool(self.st.get('upd_check', True))
        self.upd_skip = str(self.st.get('upd_skip', ''))
        self._upd_busy = False
        self.eng = Engine(device_name=self.st.get('audio_device', ''),
                          analog_fx=bool(self.st.get('analog_fx', False)))
        self.loader = Loader()
        self.loader.done.connect(self.on_loaded)
        self.loader.thumb.connect(self.on_thumb)
        self.font_family, self.font_file, self.font_custom = 'Segoe UI', '', False
        self._init_font()
        self.favs, self.heard = set(self.st.get('favs', [])), set(self.st.get('heard', []))
        pl_raw = self.st.get('plays', {})
        self.plays = {p: int(c) for p, c in pl_raw.items() if isinstance(p, str) and int(c) > 0} if isinstance(pl_raw, dict) else {}
        ao = self.st.get('album_order', {})
        self.album_order = dict(ao) if isinstance(ao, dict) else {}
        ha = self.st.get('hidden_albums', [])
        self.hidden_albums = {os.path.normcase(os.path.normpath(p)) for p in ha if isinstance(p, str)} if isinstance(ha, list) else set()
        la = self.st.get('linked_albums', {})
        self.linked_albums = {}
        if isinstance(la, dict):
            for par, lst in la.items():
                if isinstance(par, str) and isinstance(lst, list):
                    pk = os.path.normcase(os.path.normpath(par))
                    self.linked_albums[pk] = [os.path.normpath(x) for x in lst if isinstance(x, str)]
        self.items, self.lcache = {}, {}
        self.playlist, self.order, self.opos = [], [], 0
        self.queue, self.history = [], []
        self.root, self.cur, self.token = '', None, 0
        self.pending = (0.0, False)
        self.shuffle, self.repeat = self.st.get('shuffle', False), self.st.get('repeat', 0)
        self.cover_pix, self.float_dlg, self.mini = None, None, False
        self.dragging, self.marked, self.keys = False, False, {}
        self.lib_rev = 0
        cc = self.st.get('comp', {})
        self.comp_cfg = dict(on=False, mode='simple', strength=50, thr=-24, ratio=4.0,
                             attack=10, release=150, makeup=8, norm=False)
        if isinstance(cc, dict):
            for k_, v_ in cc.items():
                if k_ in self.comp_cfg:
                    self.comp_cfg[k_] = v_
        self.apply_comp()
        self._fails = 0
        self._audio_try = 0.0
        self._restart = False
        self._media_ts = {}
        self.setAcceptDrops(True)
        self._win_pos = self.st.get('win_pos')
        self._restored_snap = None
        if sys.platform == 'win32':
            import ctypes
            for vk in (0xB0, 0xB1, 0xB2, 0xB3):
                ctypes.windll.user32.GetAsyncKeyState(vk)
        QApplication.instance().installEventFilter(self)
        self.ico_dir = self.style().standardIcon(QStyle.SP_DirIcon)
        self.ico_trk = self.style().standardIcon(QStyle.SP_MediaPlay)
        self.build_ui()
        self.eng.volume = (self.vol.value() / 100) ** 2
        self.smtc_cmd.connect(self._smtc_do)
        self.smtc = Smtc(self.smtc_cmd.emit)
        self.lyrics.set_size(self.st.get('fsize', 15))
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.start(33)
        r = self.st.get('root', '')
        if r and os.path.isdir(r):
            self.load_root(r)
            c = self.st.get('cur')
            if c and c in self.items:
                pl = [p for p in self.st.get('playlist', []) if p in self.items]
                self.set_playlist(pl if c in pl else self.siblings(self.items[c]), c)
                self.play_path(c, push=False, from_pos=self.st.get('pos', 0.0), autoplay=False)
        elif r:
            QTimer.singleShot(700, lambda: self.statusBar().showMessage(
                tr('Папка с музыкой не найдена: ') + r, 8000))
        if self.eng.audio_error:
            QTimer.singleShot(900, self.audio_warning)

    # ---------- компрессор, нормализация, Windows-плеер
    def apply_comp(self):
        c, k = self.comp_cfg, self.eng.comp
        if c.get('mode') == 'adv':
            thr, ratio, att, rel, mk = (float(c['thr']), float(c['ratio']), float(c['attack']),
                                        float(c['release']), float(c['makeup']))
        else:
            thr, ratio, att, rel, mk = simple_params(float(c['strength']) / 100.0)
        k.thr, k.ratio, k.attack, k.release, k.makeup = thr, ratio, att, rel, mk
        k.on = bool(c.get('on'))
        if not k.on:
            k.reset()
        self.eng.norm_on = bool(c.get('norm'))
        self.loader.measure = self.eng.norm_on
        if (self.eng.norm_on and self.eng.data is not None
                and getattr(self, '_gain_tok', None) != self.token
                and getattr(self, '_gain_busy', None) != self.token):
            tok, data, sr = self.token, self.eng.data, self.eng.sr
            self._gain_busy = tok

            def work():
                g = norm_gain(data, sr)
                if tok == self.token:
                    self.eng.norm_gain = g
                    self._gain_tok = tok
            threading.Thread(target=work, daemon=True).start()

    def _smtc_do(self, name):
        now = time.monotonic()
        if now - self._media_ts.get('play' if name in ('play', 'pause') else name, 0.0) < 0.6:
            return
        self._media_ts['play' if name in ('play', 'pause') else name] = now
        if name == 'play' and not self.eng.playing:
            self.toggle_play()
        elif name == 'pause' and self.eng.playing:
            self.toggle_play()
        elif name == 'next':
            self.next_track()
        elif name == 'prev':
            self.prev_track()
        elif name == 'stop':
            self.stop_track()

    def smtc_track(self, title, artist, album):
        s = getattr(self, 'smtc', None)
        if s is not None:
            s.set_track(title, artist, album, self.cover_pix)

    def smtc_state(self):
        s = getattr(self, 'smtc', None)
        if s is not None:
            s.set_state(self.eng.playing, self.cur is not None and self.eng.data is not None,
                        self.eng.position(), self.eng.duration())

    def _init_font(self):
        self.apply_default_font(notify=False)

    def apply_default_font(self, notify=True):
        df = default_font_path()
        if df:
            self.apply_font(None, df, notify=notify, custom=False)
        else:
            self.apply_font('Segoe UI', '', notify=False, custom=False)

    # ---------- состояние
    def load_state(self):
        try:
            with open(STATE_FILE, encoding='utf-8') as f:
                d = json.load(f)
            return d if isinstance(d, dict) else {}
        except Exception:
            return {}

    def save_state(self):
        d = dict(root=self.root, cur=self.cur, pos=self.eng.position(), volume=self.vol.value(),
                 eq_on=self.eq_on.isChecked(), gains=[s.value() for s in self.eq_sliders],
                 shuffle=self.shuffle, repeat=self.repeat, playlist=self.playlist, favs=sorted(self.favs),
                 heard=sorted(self.heard), plays=self.plays, fsize=self.lyrics.fsize,
                 audio_device=self.eng.device_name, analog_fx=self.eng.analog_fx,
                 vinyl=self.imm.vinyl, auto_vhs=self.imm.auto_vhs, vhs_restart=self.imm.vhs_restart, vinyl_restart=self.imm.vinyl_restart, tv_ratio=self.imm.tv_ratio, tv_auto=self.imm.tv_auto, lang=i18n.LANG,
                 grunge=self.imm.grunge,
                 font=self.font_family, font_file=self.font_file, font_custom=self.font_custom,
                 shelf_scale=self.imm.shelf_scale,
                 album_order=self.album_order,
                 hidden_albums=sorted(self.hidden_albums), scratch_raw=self.imm.scratch_raw,
                 linked_albums=self.linked_albums, comp=self.comp_cfg, tonearm=self.imm.tonearm, reactive=self.imm.reactive, rev_fader=self.imm.rev_fader, theme=theme.state(), upd_check=self.upd_check, upd_skip=self.upd_skip,
                 win_pos=self._capture_win_pos())
        try:
            os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
            tmp = STATE_FILE + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump(d, f, ensure_ascii=False)
            os.replace(tmp, STATE_FILE)
        except OSError:
            pass

    def closeEvent(self, e):
        if hasattr(self, 'imm'):
            self.imm.vhs.close()
        try:
            if self.eng.stream is not None:
                self.eng.stream.stop()
                self.eng.stream.close()
        except Exception:
            pass
        self.save_state()
        if getattr(self, 'smtc', None) is not None:
            self.smtc.close()
        QApplication.instance().removeEventFilter(self)
        if self.float_dlg:
            self.float_dlg.close()
        srv = getattr(self, 'single', None)
        if srv is not None:
            srv.close()
            QLocalServer.removeServer(SINGLE_NAME)
        e.accept()

    # ---------- интерфейс
    def btn(self, text, tip, cb, name='flat', checkable=False, icon=None):
        b = QPushButton(text)
        if icon:
            b.setIcon(make_icon(icon, '#08070b' if name == 'play' else '#e0dce8'))
            b.setIconSize(QSize(24, 24) if name == 'play' else QSize(20, 20))
        b.setObjectName(name)
        b.setToolTip(tip)
        b.setCheckable(checkable)
        b.setCursor(Qt.PointingHandCursor)
        b.clicked.connect(cb)
        return b

    def build_ui(self):
        # Классический интерфейс удалён. Эти виджеты (дерево, очередь, эквалайзер, громкость…) остаются
        # скрытыми «моделями», из которых новый интерфейс берёт данные; на экран они не выводятся.
        c = QWidget()
        c.setObjectName('root')
        self._legacy = c
        main = QVBoxLayout(c)
        self.split = QSplitter(Qt.Horizontal)
        main.addWidget(self.split, 1)

        # левая панель: библиотека
        self.left = QWidget()
        ll = QVBoxLayout(self.left)
        ll.setContentsMargins(0, 0, 0, 0)
        self.search = QLineEdit()
        self.search.setPlaceholderText('Поиск (Ctrl+F)…')
        self.search.setClearButtonEnabled(True)
        self.sdeb = QTimer(self)
        self.sdeb.setSingleShot(True)
        self.sdeb.timeout.connect(self.apply_filter)
        self.search.textChanged.connect(lambda: self.sdeb.start(250))
        opts = QHBoxLayout()
        self.chk_lyr = QCheckBox('в текстах')
        self.chk_lyr.toggled.connect(self.apply_filter)
        self.btn_favf = self.btn(' избранное', 'Показать только избранное', self.apply_filter, 'flat', True, icon='heart')
        opts.addWidget(self.chk_lyr)
        opts.addStretch()
        opts.addWidget(self.btn_favf)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self.tree_menu)
        self.tree.itemActivated.connect(self.on_activate)
        top = QHBoxLayout()
        top.addWidget(self.btn(' Папка', 'Выбрать корневую папку (Ctrl+O)', self.choose_root, 'flat', icon='folder'))
        top.addWidget(self.btn('', 'Обновить папку (F5)', self.reload_root, 'flat', icon='refresh'))
        self.lbl_root = QLabel('')
        self.lbl_root.setStyleSheet('color:#8a8499')
        top.addWidget(self.lbl_root, 1)
        ll.addLayout(top)
        ll.addWidget(self.search)
        ll.addLayout(opts)
        ll.addWidget(self.tree, 1)

        # центр: обложка
        mid = QWidget()
        ml = QVBoxLayout(mid)
        self.cover = QLabel()
        self.cover.setAlignment(Qt.AlignCenter)
        self.cover.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.cover.setMinimumSize(120, 120)
        self.lbl_title = QLabel(tr('Выбери папку и трек'))
        self.lbl_title.setAlignment(Qt.AlignCenter)
        self.lbl_title.setWordWrap(True)
        self.lbl_title.setStyleSheet('font-size:20px;font-weight:600')
        self.lbl_sub = QLabel('')
        self.lbl_sub.setAlignment(Qt.AlignCenter)
        self.lbl_sub.setWordWrap(True)
        self.lbl_sub.setStyleSheet('color:#8a8499')
        ml.addWidget(self.cover, 1)
        ml.addWidget(self.lbl_title)
        ml.addWidget(self.lbl_sub)
        self.cover_pix = placeholder()

        # правая панель: текст / очередь / эквалайзер
        self.right = QWidget()
        rl = QVBoxLayout(self.right)
        rl.setContentsMargins(0, 0, 0, 0)
        self.tabs = QTabWidget()
        self.lyrics = LyricsPanel()
        self.lyrics.b_pop.clicked.connect(self.toggle_popout)
        self.tabs.addTab(self.lyrics, 'Текст')
        self.tabs.addTab(self.build_queue_tab(), 'Очередь')
        self.tabs.addTab(self.build_eq_tab(), 'Эквалайзер')
        rl.addWidget(self.tabs)

        self.split.addWidget(self.left)
        self.split.addWidget(mid)
        self.split.addWidget(self.right)
        self.split.setSizes([340, 540, 400])

        # нижняя панель
        bar = QFrame()
        bar.setStyleSheet('QFrame{background:#100e15;border:1px solid #24202e;border-radius:4px}')
        bl = QHBoxLayout(bar)
        self.b_shuf = self.btn('', 'Перемешать (Ctrl+S)', self.toggle_shuffle, 'flat', True, icon='shuffle')
        self.b_shuf.setChecked(self.shuffle)
        self.b_prev = self.btn('', 'Предыдущий (Ctrl+←)', self.prev_track, icon='prev')
        self.b_play = self.btn('', 'Играть / пауза (Пробел)', self.toggle_play, 'play', icon='play')
        self.b_next = self.btn('', 'Следующий (Ctrl+→)', lambda: self.next_track(), icon='next')
        self.b_rep = self.btn('', 'Повтор (Ctrl+R): выкл / трек / альбом', self.toggle_repeat, 'flat', True, icon='repeat')
        self.upd_repeat()
        self.t_cur, self.t_tot = QLabel('0:00'), QLabel('0:00')
        self.seek = ClickSlider(Qt.Horizontal)
        self.seek.setRange(0, 1000)
        self.seek.sliderPressed.connect(lambda: setattr(self, 'dragging', True))
        self.seek.sliderReleased.connect(self.seek_release)
        self.b_fav = self.btn('', 'В избранное (Ctrl+L)', self.toggle_fav, icon='heart')
        self.vol = ClickSlider(Qt.Horizontal)
        self.vol.setRange(0, 100)
        self.vol.setValue(self.st.get('volume', 80))
        self.vol.setFixedWidth(110)
        self.vol.valueChanged.connect(lambda v: setattr(self.eng, 'volume', (v / 100) ** 2))
        self.b_mini = self.btn('', 'Мини-режим (Ctrl+M)', self.toggle_mini, icon='mini')
        self.b_help = self.btn('', 'Горячие клавиши', self.show_help, icon='keyboard')
        self.extra = [self.b_shuf, self.b_rep, self.b_fav, self.vol, self.b_help]
        self.vol_icon = QLabel()
        self.vol_icon.setPixmap(make_icon('volume', '#e0dce8').pixmap(18, 18))
        self.extra.append(self.vol_icon)
        for w in (self.b_shuf, self.b_prev, self.b_play, self.b_next, self.b_rep, self.t_cur):
            bl.addWidget(w)
        bl.addWidget(self.seek, 1)
        for w in (self.t_tot, self.b_fav, self.vol_icon, self.vol, self.b_mini, self.b_help):
            bl.addWidget(w)
        main.addWidget(bar)

        for key, fn in [('Space', self.toggle_play), ('Ctrl+Right', lambda: self.next_track()),
                        ('Ctrl+Left', self.prev_track), ('Shift+Right', lambda: self.seek_rel(5)),
                        ('Shift+Left', lambda: self.seek_rel(-5)),
                        ('Ctrl+Up', lambda: self.vol.setValue(self.vol.value() + 5)),
                        ('Ctrl+Down', lambda: self.vol.setValue(self.vol.value() - 5)),
                        ('Ctrl+S', self.b_shuf.click), ('Ctrl+R', self.b_rep.click),
                        ('Ctrl+L', self.toggle_fav), ('Ctrl+M', self.toggle_mini),
                        ('Ctrl+F', self.focus_search),
                        ('Ctrl+O', self.choose_root),
                        ('Ctrl+Z', lambda: self.imm.fs_undo()),
                        ('F5', self.reload_root)]:
            QShortcut(QKeySequence(key), self, activated=fn)
        QShortcut(QKeySequence('F11'), self, activated=self.toggle_focus)
        QShortcut(QKeySequence('Esc'), self, activated=self.on_escape)
        self.imm = ImmersiveView(self, sys.modules[__name__])
        self.setCentralWidget(self.imm)
        self.statusBar().hide()
        self.statusBar().messageChanged.connect(self.imm.show_notice)

    def apply_font(self, family, path, notify=True, custom=True):
        if path and os.path.isfile(path):
            fid = QFontDatabase.addApplicationFont(path)
            fams = QFontDatabase.applicationFontFamilies(fid) if fid >= 0 else []
            if fams:
                family = fams[0]
            else:
                path = ''
                if notify:
                    self.statusBar().showMessage(tr('Не удалось загрузить файл шрифта'), 5000)
        else:
            path = ''
        family = (family or 'Segoe UI').replace('"', '')
        self.font_family, self.font_file, self.font_custom = family, path, bool(custom)
        ui_immersive.FONT = family
        app = QApplication.instance()
        f = app.font()
        f.setFamily(family)
        app.setFont(f)
        app.setStyleSheet(QSS.replace('font-family: "Segoe UI";', f'font-family: "{family}";'))
        if hasattr(self, 'lyrics'):
            self.lyrics.set_size(self.lyrics.fsize)
        if hasattr(self, 'imm'):
            self.imm.on_font_changed()

    def is_imm(self):
        return True

    def focus_search(self):
        if self.is_imm():
            self.imm.search.open()
        else:
            self.search.setFocus()
            self.search.selectAll()

    def toggle_focus(self):
        if self.is_imm():
            self.imm.toggle_focus()
        elif self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    def on_escape(self):
        if self.is_imm():
            self.imm.escape()
        elif self.isFullScreen():
            self.showNormal()

    def build_queue_tab(self):
        w = QWidget()
        l = QVBoxLayout(w)
        l.setContentsMargins(0, 0, 0, 0)
        self.qlist = QListWidget()
        self.qlist.setDragDropMode(QListWidget.InternalMove)
        self.qlist.model().rowsMoved.connect(self.sync_queue)
        self.qlist.setContextMenuPolicy(Qt.CustomContextMenu)
        self.qlist.customContextMenuRequested.connect(self.queue_menu)
        self.qlist.itemDoubleClicked.connect(self.queue_play)
        row = QHBoxLayout()
        row.addWidget(QLabel('Играет следом (перетаскивай, ПКМ — убрать)'))
        row.addStretch()
        row.addWidget(self.btn('Очистить', 'Очистить очередь', self.clear_queue, 'flat'))
        l.addLayout(row)
        l.addWidget(self.qlist)
        return w

    def build_eq_tab(self):
        w = QWidget()
        l = QVBoxLayout(w)
        top = QHBoxLayout()
        self.eq_on = QCheckBox('Включить')
        self.eq_on.setChecked(self.st.get('eq_on', False))
        self.eq_on.toggled.connect(lambda v: setattr(self.eng, 'eq_on', v))
        self.eng.eq_on = self.eq_on.isChecked()
        self.eq_combo = QComboBox()
        self.eq_combo.addItems(list(EQ_PRESETS))
        self.eq_combo.activated.connect(lambda: self.set_eq(EQ_PRESETS[self.eq_combo.currentText()]))
        top.addWidget(self.eq_on)
        top.addStretch()
        top.addWidget(self.eq_combo)
        l.addLayout(top)
        row = QHBoxLayout()
        self.eq_sliders = []
        gains = self.st.get('gains', [0] * 10)
        for f, g in zip(EQ_FREQS, gains):
            col = QVBoxLayout()
            s = ClickSlider(Qt.Vertical)
            s.setRange(-12, 12)
            s.setValue(int(g))
            s.valueChanged.connect(self.eq_changed)
            self.eq_sliders.append(s)
            lab = QLabel(f'{f // 1000}k' if f >= 1000 else str(f))
            lab.setAlignment(Qt.AlignCenter)
            col.addWidget(s, 1, Qt.AlignHCenter)
            col.addWidget(lab)
            row.addLayout(col)
        l.addLayout(row, 1)
        l.addWidget(QLabel('±12 дБ'), 0, Qt.AlignHCenter)
        self.eng.set_gains([s.value() for s in self.eq_sliders])
        return w

    def eq_changed(self):
        self.eng.set_gains([s.value() for s in self.eq_sliders])

    def set_eq(self, g):
        for s, v in zip(self.eq_sliders, g):
            s.setValue(v)

    # ---------- библиотека
    def choose_root(self):
        d = QFileDialog.getExistingDirectory(self, tr('Папка с музыкой'), self.root or os.path.expanduser('~'))
        if d:
            self.load_root(os.path.normpath(d))

    def load_root(self, root):
        self.root = root
        self.tree.clear()
        self.items.clear()
        self.lcache.clear()
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            n = self.build(self.tree.invisibleRootItem(), root)
            n += self._attach_linked(self.tree.invisibleRootItem(), root)
        finally:
            QApplication.restoreOverrideCursor()
        self.lbl_root.setText(f'{os.path.basename(root)} · {n} треков')
        self.tree.expandToDepth(0)
        for p in list(self.items):
            self.refresh_item(p)
        self.apply_filter()
        self.lib_rev += 1

    def reload_root(self):
        if not self.root or not os.path.isdir(self.root):
            return
        cur = self.cur
        prev_cover = self.cover_pix if getattr(self, '_has_real_cover', False) else None
        self.load_root(self.root)
        if cur and cur in self.items:
            self.update_track_ui(cur)
            if not self._has_real_cover and prev_cover is not None and not prev_cover.isNull():
                self.cover_pix = prev_cover
                self._has_real_cover = True
                self.update_cover()
            if hasattr(self, 'imm'):
                self.imm.refresh_current_cover()
        self.statusBar().showMessage(tr('Папка обновлена'), 2500)

    def zoom_shelf(self, delta):
        if self.is_imm() and self.imm.is_shelf_active() and not self.imm.search.isVisible():
            self.imm.zoom_shelf(delta)

    def stop_track(self):
        if self.eng.data is None:
            return
        self.eng.playing = False
        self.eng.rate = 0.0
        self.eng.seek(0)
        self.upd_play()

    def build(self, parent, path):
        try:
            es = list(os.scandir(path))
        except OSError:
            return 0
        dirs = sorted([e for e in es if e.is_dir() and e.name.lower() != LYR_DIR], key=lambda e: nat(e.name))
        files = sorted([e for e in es if e.is_file() and os.path.splitext(e.name)[1].lower() in MEDIA],
                       key=lambda e: nat(e.name))
        n = 0
        for d in dirs:
            it = QTreeWidgetItem()
            it.setText(0, d.name)
            it.setData(0, KIND, 'dir')
            it.setData(0, PATH, d.path)
            it.setIcon(0, self.ico_dir)
            parent.addChild(it)
            c = self.build(it, d.path)
            if c == 0 and d.name.startswith(('.', '$')):
                parent.removeChild(it)
            n += c
        for f in files:
            it = QTreeWidgetItem()
            it.setData(0, KIND, 'track')
            it.setData(0, PATH, f.path)
            it.setIcon(0, self.ico_trk)
            parent.addChild(it)
            self.items[f.path] = it
            n += 1
        return n

    def _attach_linked(self, root_item, root_path):
        if not getattr(self, 'linked_albums', None):
            return 0
        dir_items = {os.path.normcase(os.path.normpath(root_path)): root_item}

        def collect_dirs(it):
            for i in range(it.childCount()):
                ch = it.child(i)
                if ch.data(0, KIND) == 'dir':
                    dir_items[os.path.normcase(os.path.normpath(ch.data(0, PATH)))] = ch
                    collect_dirs(ch)
        collect_dirs(root_item)

        added = 0
        for pk, paths in list(self.linked_albums.items()):
            par_it = dir_items.get(pk)
            if par_it is None:
                continue
            for lp in paths:
                lp = os.path.normpath(lp)
                if not os.path.isdir(lp) or os.path.dirname(lp) == lp:
                    continue
                lk = os.path.normcase(lp)
                if lk in dir_items:
                    continue
                it = QTreeWidgetItem()
                it.setText(0, os.path.basename(lp.rstrip('\\/')) or lp)
                it.setData(0, KIND, 'dir')
                it.setData(0, PATH, lp)
                it.setIcon(0, self.ico_dir)
                par_it.addChild(it)
                dir_items[lk] = it
                added += self.build(it, lp)
        return added

    def refresh_item(self, p):
        it = self.items.get(p)
        if it:
            it.setText(0, ('★ ' if p in self.favs else '') + self.name_of(p))
            it.setForeground(0, QBrush(QColor('#6c667a' if p in self.heard else '#ddd8e6')))

    @staticmethod
    def name_of(p):
        s = os.path.splitext(os.path.basename(p))[0]
        return re.sub(r'^\d{2}\s+(?:[-–—]\s*)?', '', s) or s

    def lyrics_text(self, p):
        if p not in self.lcache:
            self.lcache[p] = find_lyrics(p)
        return self.lcache[p]

    def save_lyrics(self, p, text):
        """Сохраняет текст в txt рядом с треком (папка создаётся сама). Пустой текст — файл удаляется."""
        f = lyrics_file(p)
        text = text.replace('\r\n', '\n').strip()
        try:
            if text:
                os.makedirs(os.path.dirname(f), exist_ok=True)
                with open(f, 'w', encoding='utf-8', newline='\n') as fh:
                    fh.write(text + '\n')
            elif os.path.isfile(f):
                os.remove(f)
        except OSError as ex:
            self.statusBar().showMessage(tr('Не удалось сохранить текст: ') + str(ex), 5000)
            return False
        self.lcache.pop(p, None)
        self.statusBar().showMessage(tr('Текст сохранён') if text else tr('Текст удалён'), 2500)
        return True

    def remap_paths(self, fn):
        """Подменяет пути (после переноса / переименования) в избранном, плейлисте, очереди и истории."""
        self.lcache.clear()
        self.favs = {fn(p) for p in self.favs}
        self.heard = {fn(p) for p in self.heard}
        if self.plays:
            np_plays = {}
            for p, c in self.plays.items():
                np_ = fn(p)
                np_plays[np_] = np_plays.get(np_, 0) + c
            self.plays = np_plays
        self.playlist = [fn(p) for p in self.playlist]
        self.queue = [fn(p) for p in self.queue]
        self.history = [fn(p) for p in self.history]
        if self.cur:
            self.cur = fn(self.cur)
        if getattr(self, 'hidden_albums', None):
            self.hidden_albums = {os.path.normcase(os.path.normpath(fn(p))) for p in self.hidden_albums}
        if self.album_order:
            new_ord = {}
            for par, names in self.album_order.items():
                np_ = fn(par)
                np_key = os.path.normcase(os.path.normpath(np_))
                out = []
                for nm in names:
                    nc = fn(os.path.join(par, nm))
                    if os.path.normcase(os.path.normpath(os.path.dirname(nc))) == np_key:
                        bn = os.path.basename(nc)
                        if bn not in out:
                            out.append(bn)
                if out:
                    new_ord[np_key] = out
            self.album_order = new_ord
        self.refresh_queue()

    def forget_paths(self, pred):
        """Убирает удалённые файлы из очереди и плейлиста; если играл удалённый трек — включает следующий."""
        gone = bool(self.cur) and pred(self.cur)
        nxt = None
        if gone and self.playlist:
            i = self.playlist.index(self.cur) if self.cur in self.playlist else -1
            after = [p for p in self.playlist[i + 1:] if not pred(p)] + \
                    [p for p in self.playlist[:max(i, 0)] if not pred(p)]
            nxt = after[0] if after else None
        playing = self.eng.playing
        self.queue = [p for p in self.queue if not pred(p)]
        self.history = [p for p in self.history if not pred(p)]
        self.playlist = [p for p in self.playlist if not pred(p)]
        self.refresh_queue()
        if not gone:
            self.rebuild_order(self.cur)
        elif nxt:
            self.rebuild_order(nxt)
            self.play_path(nxt, push=False, autoplay=playing)
        else:
            self.token += 1
            self.eng.playing = False
            self.eng.clear()
            self.cur = None
            self.rebuild_order(None)
            self.lbl_title.setText(tr('Выбери папку и трек'))
            self.lbl_sub.setText('')

    def apply_filter(self):
        q = self.search.text().strip().lower()
        fav, lyr = self.btn_favf.isChecked(), self.chk_lyr.isChecked()
        active = bool(q) or fav
        root = self.tree.invisibleRootItem()

        def walk(it):
            if it.data(0, KIND) == 'track':
                p = it.data(0, PATH)
                ok = True
                if q:
                    rel = os.path.relpath(p, self.root).lower()
                    ok = q in rel or (lyr and q in self.lyrics_text(p).lower())
                if fav and p not in self.favs:
                    ok = False
                it.setHidden(not ok)
                return ok
            any_ = False
            for i in range(it.childCount()):
                r = walk(it.child(i))
                any_ = any_ or r
            if it is not root:
                it.setHidden(not any_)
                if active and any_:
                    it.setExpanded(True)
            return any_
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            walk(root)
        finally:
            QApplication.restoreOverrideCursor()

    def siblings(self, item):
        par = item.parent() or self.tree.invisibleRootItem()
        return [par.child(i).data(0, PATH) for i in range(par.childCount())
                if par.child(i).data(0, KIND) == 'track']

    def collect(self, item):
        if item.data(0, KIND) == 'track':
            return [item.data(0, PATH)]
        out = []
        for i in range(item.childCount()):
            ch = item.child(i)
            if not ch.isHidden():
                out += self.collect(ch)
        return out

    def on_activate(self, item, col=0):
        if item.data(0, KIND) == 'track':
            p = item.data(0, PATH)
            self.set_playlist(self.siblings(item), p)
            self.play_path(p)

    def tree_menu(self, pos):
        it = self.tree.itemAt(pos)
        if not it:
            return
        m = QMenu(self)
        trk = it.data(0, KIND) == 'track'
        if trk:
            a1 = m.addAction('Играть')
            a2 = m.addAction('Играть следующим')
            a3 = m.addAction('В очередь')
            a4 = m.addAction('В избранное / убрать')
        else:
            a1 = m.addAction('Играть папку')
            a2 = m.addAction('Играть папку следующей')
            a3 = m.addAction('Папку в очередь')
            a4 = None
        r = m.exec(self.tree.viewport().mapToGlobal(pos))
        paths = self.collect(it)
        if r == a1:
            if trk:
                self.on_activate(it)
            elif paths:
                self.set_playlist(paths, paths[0])
                self.play_path(paths[0])
        elif r == a2:
            self.queue = paths + self.queue
            self.refresh_queue()
        elif r == a3:
            self.queue += paths
            self.refresh_queue()
        elif a4 and r == a4:
            self.toggle_fav(paths[0])

    # ---------- очередь и порядок
    def set_playlist(self, paths, start):
        self.playlist = list(paths)
        self.rebuild_order(start)

    def rebuild_order(self, cur):
        n = len(self.playlist)
        idx = self.playlist.index(cur) if cur in self.playlist else 0
        if self.shuffle:
            rest = [i for i in range(n) if i != idx]
            random.shuffle(rest)
            self.order, self.opos = ([idx] if n else []) + rest, 0
        else:
            self.order, self.opos = list(range(n)), idx

    def sync_pos(self, p):
        if p in self.playlist:
            self.opos = self.order.index(self.playlist.index(p))

    def refresh_queue(self):
        self.qlist.blockSignals(True)
        self.qlist.clear()
        for p in self.queue:
            it = QListWidgetItem(self.name_of(p))
            it.setData(PATH, p)
            self.qlist.addItem(it)
        self.qlist.blockSignals(False)

    def sync_queue(self, *a):
        self.queue = [self.qlist.item(i).data(PATH) for i in range(self.qlist.count())]

    def queue_menu(self, pos):
        it = self.qlist.itemAt(pos)
        if it:
            m = QMenu(self)
            a = m.addAction('Убрать из очереди')
            if m.exec(self.qlist.viewport().mapToGlobal(pos)) == a:
                self.qlist.takeItem(self.qlist.row(it))
                self.sync_queue()

    def queue_play(self, it):
        p = it.data(PATH)
        self.qlist.takeItem(self.qlist.row(it))
        self.sync_queue()
        self.play_path(p)

    def clear_queue(self):
        self.queue = []
        self.refresh_queue()

    # ---------- воспроизведение
    def video_mode_active(self):
        return bool(hasattr(self, 'imm') and self.imm.vhs.is_video_mode())

    def on_thumb(self, token, img):
        if token != self.token or img is None:
            return
        pm = QPixmap.fromImage(img)
        if not pm.isNull():
            self.cover_pix = pm
            self._has_real_cover = True
            if hasattr(self, 'imm'):
                self.imm.refresh_current_cover()

    def play_path(self, p, push=True, from_pos=0.0, autoplay=True):
        if push and self.cur and self.cur != p:
            self.history = (self.history + [self.cur])[-200:]
        self.cur = p
        self.sync_pos(p)
        self.token += 1
        self.eng.clear()
        self.pending = (from_pos, autoplay)
        self.marked = False
        self._has_real_cover = False
        self.update_track_ui(p)
        self.loader.load(self.token, p, self.eng.sr, want_thumb=is_video(p) and not self._has_real_cover)

    def on_loaded(self, token, arr, err):
        if token != self.token:
            return
        if err or arr is None:
            self._fails += 1
            self.statusBar().showMessage(f"{tr('Не удалось открыть: ')}{self.name_of(self.cur)} ({err})", 5000)
            if self.pending[1] and self._fails < max(3, len(self.playlist)):
                QTimer.singleShot(400, lambda: self.next_track(auto=True))
            return
        self._fails = 0
        g = self.loader.gains.pop(token, None)
        self.eng.norm_gain = g if g is not None else 1.0
        self._gain_tok = token if g is not None else None
        self.eng.set_data(arr)
        if self.pending[0] < 0:        # реверс из предыдущего трека: начинаем с конца
            self.eng.seek(max(0.0, self.eng.duration() - 0.05))
        if is_video(self.cur) and hasattr(self, 'imm') and self.imm.vhs.hold_audio():
            self.imm.vhs.on_audio_ready(autoplay=self.pending[1])
            self.upd_play()
            return
        if self.pending[0] > 0:
            self.eng.seek(self.pending[0])
        self.eng.playing = self.pending[1]
        if self.eng.playing:
            self.eng.rate = 1.0
        self.upd_play()

    @staticmethod
    def clean_meta(title, artist, album):
        norm = lambda s: re.sub(r'\s+', ' ', (s or '').strip()).casefold()
        base = lambda s: norm(re.sub(r'\s*[\(\[].*?[\)\]]', '', s or ''))
        title, artist, album = (title or '').strip(), (artist or '').strip(), (album or '').strip()

        if artist and title:
            pat = re.escape(artist)
            m = (re.match(rf'^{pat}\s*[-–—:|·/\\]\s*(.+)$', title, re.IGNORECASE)
                 or re.match(rf'^(.+?)\s*[-–—:|·/\\]\s*{pat}$', title, re.IGNORECASE))
            if m and m.group(1).strip():
                title = m.group(1).strip()
            else:
                parts = re.split(r'\s+[-–—|·]\s+', title)
                rest = [x for x in parts if norm(x) != norm(artist)]
                if rest and len(rest) < len(parts):
                    title = ' - '.join(rest).strip()

        t_norm, t_base = norm(title), base(title)
        t_parts = {norm(x) for x in re.split(r'\s+[-–—|·]\s+', title) if norm(x)}
        t_parts |= {base(x) for x in re.split(r'\s+[-–—|·]\s+', title) if base(x)}

        sub_parts, seen = [], set()
        for raw in (artist, album):
            if not raw:
                continue
            chunks = re.split(r'\s+[-–—|·]\s+', raw)
            kept = []
            for ch in chunks:
                cn, cb = norm(ch), base(ch)
                if not cn or cn in seen or (cb and cb in seen):
                    continue
                if cn == t_norm or cn in t_parts or (cb and (cb == t_base or cb in t_parts)):
                    continue
                kept.append(ch.strip())
                seen.add(cn)
                if cb:
                    seen.add(cb)
            if kept:
                sub_parts.append(' - '.join(kept) if len(kept) < len(chunks) else raw)
        return title, ' · '.join(sub_parts)

    def update_track_ui(self, p):
        artist, emb = read_meta(p)
        _dir = os.path.dirname(p)
        _nrm = lambda x: os.path.normcase(os.path.normpath(x or ''))
        album = '' if (self.root and _nrm(_dir) == _nrm(self.root)) else os.path.basename(_dir)
        title, sub = self.clean_meta(self.name_of(p), artist, album)
        self.lbl_title.setText(title)
        self.lbl_sub.setText(sub)
        pm = QPixmap()
        if emb:
            pm.loadFromData(emb)
        elif not is_video(p):
            cf = find_cover_file(p)
            if cf:
                pm = QPixmap(cf)
        self._has_real_cover = not pm.isNull()
        self.cover_pix = pm if self._has_real_cover else placeholder()
        self.update_cover()
        self.lyrics.set_text(self.lyrics_text(p))
        self.upd_fav()
        self.setWindowTitle(f'{title} — PhMP3')
        self.smtc_track(title, artist, album)
        it = self.items.get(p)
        if it:
            self.tree.setCurrentItem(it)
            self.tree.scrollToItem(it)

    def update_cover(self):
        s = max(100, min(self.cover.width(), self.cover.height()) - 10)
        self.cover.setPixmap(rounded(self.cover_pix, s))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.cover_pix and not self.is_imm():
            self.update_cover()

    def toggle_play(self):
        if self.eng.data is None:
            return
        if self.eng.speed < 0 and not self.eng.playing and self.eng.position() < 0.05:
            self.eng.seek(max(0.0, self.eng.duration() - 0.05))   # реверс с самого начала — прыгаем в конец
        elif self.eng.ended or self.eng.pos >= len(self.eng.data):
            self.eng.seek(0)
        self.eng.playing = not self.eng.playing
        self.upd_play()

    def upd_play(self):
        self.b_play.setIcon(make_icon('pause' if self.eng.playing else 'play', '#08070b'))
        self.smtc_state()

    def next_track(self, auto=False):
        if self.queue:
            p = self.queue.pop(0)
            self.refresh_queue()
            self.play_path(p)
            return
        if not self.playlist:
            return
        if auto and self.repeat == 1:
            self.play_path(self.cur, push=False)
            return
        if self.opos + 1 < len(self.order):
            self.opos += 1
        elif self.repeat == 2 or self.shuffle:      # при shuffle — бесконечно, новый случайный круг
            if self.shuffle and len(self.order) > 1:
                last = self.order[self.opos]
                random.shuffle(self.order)
                if self.order[0] == last:
                    self.order[0], self.order[-1] = self.order[-1], self.order[0]
            self.opos = 0
        else:
            if auto:
                self.eng.playing = False
                self.eng.seek(0)
                self.upd_play()
            return
        self.play_path(self.playlist[self.order[self.opos]])

    def prev_from_end(self):
        """Реверс дошёл до начала трека: включаем предыдущий с конца (фейдер остаётся в реверсе)."""
        if not self.history:
            self.eng.seek(0)
            self.upd_play()
            return
        p = self.history.pop()
        self.play_path(p, push=False, from_pos=-1.0)

    def prev_track(self):
        if self.eng.position() > 3 or not self.history:
            self.eng.seek(0)
            if hasattr(self, 'imm'):
                self.imm.vhs.on_seek_pulse(-5)
            return
        p = self.history.pop()
        self.play_path(p, push=False)

    def seek_rel(self, d):
        if self.eng.data is not None:
            self.eng.seek(self.eng.position() + d)
            if hasattr(self, 'imm'):
                self.imm.vhs.on_seek_pulse(d)

    def seek_release(self):
        d = self.eng.duration()
        if d > 0:
            self.eng.seek(self.seek.value() / 1000 * d)
        self.dragging = False

    def toggle_shuffle(self):
        self.shuffle = self.b_shuf.isChecked()
        if self.playlist:
            self.rebuild_order(self.cur)

    def toggle_repeat(self):
        self.repeat = (self.repeat + 1) % 3
        self.upd_repeat()

    def upd_repeat(self):
        self.b_rep.setIcon(make_icon('repeat1' if self.repeat == 1 else 'repeat', '#e0dce8'))
        self.b_rep.setChecked(self.repeat > 0)
        self.b_rep.setToolTip(['Повтор: выкл', 'Повтор: трек', 'Повтор: альбом / список'][self.repeat] + ' (Ctrl+R)')

    # ---------- избранное и прослушано
    def toggle_fav(self, p=None):
        p = p if isinstance(p, str) else self.cur
        if not p:
            return
        self.favs.symmetric_difference_update({p})
        self.refresh_item(p)
        self.upd_fav()
        if self.btn_favf.isChecked():
            self.apply_filter()

    def upd_fav(self):
        f = bool(self.cur) and self.cur in self.favs
        self.b_fav.setIcon(make_icon('heart_fill' if f else 'heart', '#a88ed9' if f else '#e0dce8'))

    def set_audio_device(self, name):
        old_sr = self.eng.sr
        pos = self.eng.position()
        was_playing = self.eng.playing
        ok = self.eng.set_device(name)
        if not ok:
            self.statusBar().showMessage(tr('Нет доступа к звуковому устройству'), 4000)
            return
        if self.eng.sr != old_sr and self.cur and os.path.exists(self.cur):
            self.play_path(self.cur, push=False, from_pos=pos, autoplay=was_playing)
        self.save_state()

    def mark_heard(self, p):
        if not p:
            return
        self.plays[p] = self.plays.get(p, 0) + 1
        if p not in self.heard:
            self.heard.add(p)
            self.refresh_item(p)

    # ---------- таймер
    def tick(self):
        if self.eng.playing and not self.eng.stream_alive():
            now = time.monotonic()
            if now - self._audio_try > 2.0:
                self._audio_try = now
                ok = self.eng.open_stream()
                self.statusBar().showMessage(
                    tr('Звуковое устройство восстановлено') if ok else tr('Нет доступа к звуковому устройству'), 3000)
        if self.eng.hit_start:
            self.eng.hit_start = False
            self.prev_from_end()
        if self.eng.ended:
            self.eng.ended = False
            if not self.marked:
                self.marked = True
                self.mark_heard(self.cur)
            self.next_track(auto=True)
            self.upd_play()
        d, pos = self.eng.duration(), self.eng.position()
        if d > 0:
            if not self.is_imm():
                if not self.dragging:
                    self.seek.setValue(int(pos / d * 1000))
                    self.t_cur.setText(fmt(pos))
                else:
                    self.t_cur.setText(fmt(self.seek.value() / 1000 * d))
                self.t_tot.setText(fmt(d))
            if not self.is_imm() or self.float_dlg:
                self.lyrics.sync(pos, d)
            if not self.marked and pos > d * 0.5:
                self.marked = True
                self.mark_heard(self.cur)
        self.poll_media_keys()

    def _media_action(self, name, fn):
        now = time.monotonic()
        if now - self._media_ts.get(name, 0.0) < 0.16:
            return
        self._media_ts[name] = now
        fn()

    def poll_media_keys(self):
        if sys.platform != 'win32':
            return
        import ctypes
        user32 = ctypes.windll.user32
        for vk, name, fn in (
            (0xB3, 'play', self.toggle_play),
            (0xB0, 'next', lambda: self.next_track()),
            (0xB1, 'prev', self.prev_track),
            (0xB2, 'stop', self.stop_track),
        ):
            st = user32.GetAsyncKeyState(vk)
            down = bool(st & 0x8000)
            tapped = bool(st & 0x0001)
            if (down or tapped) and not self.keys.get(vk):
                self._media_action(name, fn)
            self.keys[vk] = down

    def nativeEvent(self, eventType, message):
        if sys.platform == 'win32' and eventType in (b'windows_generic_MSG', b'windows_dispatcher_MSG'):
            try:
                from ctypes import wintypes
                msg = wintypes.MSG.from_address(int(message))
                if msg.message == 0x0319:  # WM_APPCOMMAND
                    cmd = (msg.lParam >> 16) & 0x0FFF
                    if cmd == 14:  # MEDIA_PLAY_PAUSE
                        self._media_action('play', self.toggle_play)
                        return True, 1
                    elif cmd == 46:  # MEDIA_PLAY
                        if not self.eng.playing:
                            self._media_action('play', self.toggle_play)
                        return True, 1
                    elif cmd == 47:  # MEDIA_PAUSE
                        if self.eng.playing:
                            self._media_action('play', self.toggle_play)
                        return True, 1
                    elif cmd == 13:  # MEDIA_STOP
                        self._media_action('stop', self.stop_track)
                        return True, 1
                    elif cmd == 11:  # MEDIA_NEXTTRACK
                        self._media_action('next', lambda: self.next_track())
                        return True, 1
                    elif cmd == 12:  # MEDIA_PREVIOUSTRACK
                        self._media_action('prev', self.prev_track)
                        return True, 1
                    elif cmd == 1 and self.is_imm():  # BROWSER_BACKWARD
                        self._media_action('back', self._mouse_back)
                        return True, 1
            except Exception:
                pass
        return super().nativeEvent(eventType, message)

    def _mouse_back(self):
        if self.imm.shortcuts.isVisible() and self.imm.shortcuts.t > 0.05:
            self.imm.shortcuts.close_()
        elif self.imm.search.isVisible() and self.imm.search.t > 0.05:
            self.imm.search.close_()
        else:
            self.imm.back()

    def eventFilter(self, obj, e):
        et = e.type()
        if et == QEvent.MouseButtonPress and e.button() == Qt.BackButton:
            if isinstance(obj, QWidget) and obj.window() is self and self.is_imm():
                self._media_action('back', self._mouse_back)
                return True
        elif et == QEvent.KeyPress:
            k = e.key()
            if k == Qt.Key_MediaTogglePlayPause:
                self._media_action('play', self.toggle_play)
                return True
            elif k == Qt.Key_MediaPlay:
                if not self.eng.playing:
                    self._media_action('play', self.toggle_play)
                return True
            elif k == Qt.Key_MediaPause:
                if self.eng.playing:
                    self._media_action('play', self.toggle_play)
                return True
            elif k == Qt.Key_MediaStop:
                self._media_action('stop', self.stop_track)
                return True
            elif k == Qt.Key_MediaNext:
                self._media_action('next', lambda: self.next_track())
                return True
            elif k == Qt.Key_MediaPrevious:
                self._media_action('prev', self.prev_track)
                return True
            elif k == Qt.Key_Back and self.isActiveWindow() and self.is_imm():
                self._media_action('back', self._mouse_back)
                return True
            elif (e.modifiers() & Qt.ControlModifier) and isinstance(obj, QWidget) and obj.window() is self:
                if k in (Qt.Key_Plus, Qt.Key_Equal):
                    self.zoom_shelf(0.1)
                    return True
                elif k == Qt.Key_Minus:
                    self.zoom_shelf(-0.1)
                    return True
                elif k == Qt.Key_0:
                    self.zoom_shelf(0)
                    return True
        return super().eventFilter(obj, e)

    # ---------- память положения окна (развёрнутое и Snap Layouts)
    def _win_rect_info(self):
        if sys.platform != 'win32':
            return None
        import ctypes
        from ctypes import wintypes

        class MONITORINFO(ctypes.Structure):
            _fields_ = [
                ('cbSize', wintypes.DWORD),
                ('rcMonitor', wintypes.RECT),
                ('rcWork', wintypes.RECT),
                ('dwFlags', wintypes.DWORD),
            ]

        class WINDOWPLACEMENT(ctypes.Structure):
            _fields_ = [
                ('length', wintypes.UINT),
                ('flags', wintypes.UINT),
                ('showCmd', wintypes.UINT),
                ('ptMinPosition', wintypes.POINT),
                ('ptMaxPosition', wintypes.POINT),
                ('rcNormalPosition', wintypes.RECT),
            ]

        user32 = ctypes.windll.user32
        hwnd = int(self.winId())
        rc = wintypes.RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(rc)):
            return None
        wp = WINDOWPLACEMENT()
        wp.length = ctypes.sizeof(WINDOWPLACEMENT)
        if not user32.GetWindowPlacement(hwnd, ctypes.byref(wp)):
            return None
        vis = wintypes.RECT(rc.left, rc.top, rc.right, rc.bottom)
        try:
            dwmapi = ctypes.windll.dwmapi
            tmp = wintypes.RECT()
            if dwmapi.DwmGetWindowAttribute(hwnd, 9, ctypes.byref(tmp), ctypes.sizeof(tmp)) == 0:
                vis = tmp
        except Exception:
            pass
        hmon = user32.MonitorFromWindow(hwnd, 2)  # MONITOR_DEFAULTTONEAREST
        mi = MONITORINFO()
        mi.cbSize = ctypes.sizeof(MONITORINFO)
        user32.GetMonitorInfoW(hmon, ctypes.byref(mi))
        hpri = user32.MonitorFromPoint(wintypes.POINT(0, 0), 1)  # MONITOR_DEFAULTTOPRIMARY
        mip = MONITORINFO()
        mip.cbSize = ctypes.sizeof(MONITORINFO)
        user32.GetMonitorInfoW(hpri, ctypes.byref(mip))
        ox = mip.rcWork.left - mip.rcMonitor.left
        oy = mip.rcWork.top - mip.rcMonitor.top
        cur = [rc.left, rc.top, rc.right, rc.bottom]
        vis_r = [vis.left, vis.top, vis.right, vis.bottom]
        norm = [
            wp.rcNormalPosition.left + ox,
            wp.rcNormalPosition.top + oy,
            wp.rcNormalPosition.right + ox,
            wp.rcNormalPosition.bottom + oy,
        ]
        work = [mi.rcWork.left, mi.rcWork.top, mi.rcWork.right, mi.rcWork.bottom]
        return cur, vis_r, norm, work, wp.showCmd

    def _capture_win_pos(self):
        if self.mini or self.isFullScreen():
            return self._win_pos
        info = self._win_rect_info()
        if info is not None:
            cur, vis_r, norm, work, show_cmd = info
            if self.isMaximized() or show_cmd == 3:  # SW_SHOWMAXIMIZED
                self._win_pos = {'mode': 'max', 'work': work}
                return self._win_pos
            edges = sum(abs(vis_r[i] - work[i]) <= 12 for i in range(4))
            snapped = any(abs(a - b) > 4 for a, b in zip(cur, norm)) and edges >= 2
            if not snapped and self._restored_snap:
                snapped = all(abs(a - b) <= 8 for a, b in zip(cur, self._restored_snap))
            if snapped:
                self._win_pos = {'mode': 'snap', 'rect': cur}
            return self._win_pos
        if self.isMaximized():
            g = self.screen().availableGeometry()
            self._win_pos = {'mode': 'max', 'work': [g.left(), g.top(), g.right(), g.bottom()]}
        return self._win_pos

    def show_restored(self):
        wp = self._win_pos
        if not isinstance(wp, dict) or sys.platform != 'win32':
            if isinstance(wp, dict) and wp.get('mode') == 'max':
                self.showMaximized()
            else:
                self.show()
            return
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        mode = wp.get('mode')
        if mode == 'max' and len(wp.get('work', [])) == 4:
            wl, wt, wr, wb = [int(v) for v in wp['work']]
            rc = wintypes.RECT(wl, wt, wr, wb)
            if user32.MonitorFromRect(ctypes.byref(rc), 0):
                self.show()
                hwnd = int(self.winId())
                w = min(1300, max(600, wr - wl - 120))
                h = min(800, max(400, wb - wt - 120))
                x = wl + max(0, (wr - wl - w) // 2)
                y = wt + max(0, (wb - wt - h) // 2)
                user32.SetWindowPos(hwnd, 0, x, y, w, h, 0x0004)
                QTimer.singleShot(0, self.showMaximized)
                return
            self.showMaximized()
            return
        if mode == 'snap' and len(wp.get('rect', [])) == 4:
            l, t, r, b = [int(v) for v in wp['rect']]
            rc = wintypes.RECT(l, t, r, b)
            if r - l >= 300 and b - t >= 200 and user32.MonitorFromRect(ctypes.byref(rc), 0):
                self._restored_snap = [l, t, r, b]
                self.show()
                hwnd = int(self.winId())
                def _apply():
                    user32.SetWindowPos(hwnd, 0, l, t, r - l, b - t, 0x0004)
                _apply()
                QTimer.singleShot(0, _apply)
                return
        self.show()

    # ---------- текст в отдельном окне
    def toggle_popout(self):
        if self.float_dlg:
            self.float_dlg.close()
            return
        self.tabs.removeTab(self.tabs.indexOf(self.lyrics))
        dlg = FloatDialog(self)
        dlg.setWindowTitle('Текст — PhMP3')
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.addWidget(self.lyrics)
        dlg.closed.connect(self.dock_lyrics)
        dlg.resize(440, 640)
        self.lyrics.b_pop.setText('Вернуть в окно')
        dlg.show()
        self.float_dlg = dlg

    def dock_lyrics(self):
        self.float_dlg = None
        self.lyrics.b_pop.setText('Отдельное окно')
        self.tabs.insertTab(0, self.lyrics, 'Текст')
        self.tabs.setCurrentIndex(0)

    # ---------- мини-режим
    def toggle_mini(self):
        self.mini = not self.mini
        if self.mini:
            self.geo = self.saveGeometry()
            self.left.hide()
            self.right.hide()
            for w in self.extra:
                w.hide()
            self.setWindowFlag(Qt.WindowStaysOnTopHint, True)
            self.show()
            self.resize(400, 560)
        else:
            self.left.show()
            self.right.show()
            for w in self.extra:
                w.show()
            self.setWindowFlag(Qt.WindowStaysOnTopHint, False)
            self.show()
            self.restoreGeometry(self.geo)
        self.update_cover()

    def show_help(self):
        if hasattr(self, 'imm'):
            self.imm.shortcuts.open()
        else:
            QMessageBox.information(self, tr('Горячие клавиши'), tr(i18n.HELP_RU))

    def audio_warning(self):
        QMessageBox.warning(self, 'PhMP3',
                            tr('Не удалось открыть звуковое устройство. Проверь, что оно подключено — '
                               'плеер будет пробовать снова.') + '\n\n' + self.eng.audio_error)

    # ---------- язык
    def change_theme(self, name=None, custom=None, black=None):
        """Цвет программы / full black применяются перезапуском (как язык)."""
        if not theme.set_state(name, custom, black):
            return
        self._restart = True
        self.close()

    def change_language(self, code):
        if code not in ('en', 'ru') or code == i18n.LANG:
            return
        i18n.LANG = code
        self._restart = True
        self.close()  # closeEvent сохранит состояние; после выхода программа запустится заново

    # ---------- показать файл в проводнике (двойной клик по названию трека)
    def reveal_current(self):
        p = self.cur
        if not p:
            return
        if not os.path.exists(p):
            self.statusBar().showMessage(tr('Файл не найден: ') + os.path.basename(p), 5000)
            return
        p = os.path.normpath(p)
        try:
            if sys.platform == 'win32':
                subprocess.Popen(f'explorer /select,"{p}"')
            elif sys.platform == 'darwin':
                subprocess.Popen(['open', '-R', p])
            else:
                QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(p)))
        except Exception:
            self.statusBar().showMessage(tr('Не удалось открыть папку'), 5000)

    # ---------- открыть файлы / папку (перетаскивание, «Открыть с помощью», второй запуск)
    def open_paths(self, paths):
        files, dirs = [], []
        for a in paths:
            a = os.path.normpath(a)
            if os.path.isdir(a):
                dirs.append(a)
            elif os.path.isfile(a) and os.path.splitext(a)[1].lower() in MEDIA:
                files.append(a)
        if dirs:
            self.load_root(dirs[0])
            return
        if not files:
            if paths:
                self.statusBar().showMessage(tr('Неподдерживаемый файл'), 5000)
            return
        first = files[0]
        key = os.path.normcase(first)
        known = next((k for k in self.items if os.path.normcase(k) == key), None)
        if known and len(files) == 1:
            self.set_playlist(self.siblings(self.items[known]), known)
            self.play_path(known)
        else:
            self.set_playlist(files, first)
            self.play_path(first)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() and not e.mimeData().hasFormat('application/x-phmp3-tracks'):
            e.acceptProposedAction()

    def dropEvent(self, e):
        if e.mimeData().hasFormat('application/x-phmp3-tracks'):
            return
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if paths:
            self.open_paths(paths)

    def bring_to_front(self):
        if self.isMinimized():
            self.showNormal()
        self.raise_()
        self.activateWindow()

    def start_server(self):
        QLocalServer.removeServer(SINGLE_NAME)
        self.single = QLocalServer(self)
        self.single.newConnection.connect(self._on_instance)
        self.single.listen(SINGLE_NAME)

    def _on_instance(self):
        sock = self.single.nextPendingConnection()
        if sock is None:
            return

        def read():
            try:
                paths = json.loads(bytes(sock.readAll()).decode('utf-8'))
            except Exception:
                paths = []
            sock.disconnectFromServer()
            self.bring_to_front()
            if paths:
                self.open_paths(paths)
        sock.readyRead.connect(read)
        if sock.bytesAvailable():
            read()


def forward_to_running(paths):
    """Если плеер уже запущен — отправляет ему файлы и возвращает True."""
    sock = QLocalSocket()
    sock.connectToServer(SINGLE_NAME)
    if not sock.waitForConnected(300):
        return False
    sock.write(json.dumps(paths).encode('utf-8'))
    sock.flush()
    sock.waitForBytesWritten(500)
    sock.disconnectFromServer()
    return True


if __name__ == '__main__':
    if sys.platform == 'win32':
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('PhMP3.App')
        try:
            ctypes.windll.winmm.timeBeginPeriod(1)
        except Exception:
            pass
    def _log_exc(t, v, tb):
        import traceback
        try:
            os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)
            with open(LOG_FILE, 'a', encoding='utf-8') as lf:
                lf.write(time.strftime('%Y-%m-%d %H:%M:%S\n') + ''.join(traceback.format_exception(t, v, tb)) + '\n')
        except OSError:
            pass
        sys.__excepthook__(t, v, tb)
    sys.excepthook = _log_exc
    try:  # дробный масштаб Windows (125 % / 150 %) без округления
        QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    except Exception:
        pass
    open_args = [os.path.abspath(a) for a in sys.argv[1:] if os.path.exists(a)]
    set_app_id()
    app = QApplication(sys.argv)
    if forward_to_running(open_args):
        sys.exit(0)
    app.setWindowIcon(QIcon(resource('assets/icon.png')))
    app.setStyleSheet(QSS)
    w = Main()
    w.start_server()
    w.show_restored()
    updater.on_startup(w)
    if open_args:
        QTimer.singleShot(300, lambda: w.open_paths(open_args))
    code = app.exec()
    if w._restart:
        try:
            time.sleep(0.35)
            cmd = [sys.executable] if getattr(sys, 'frozen', False) else [sys.executable, sys.argv[0]]
            env = dict(os.environ)
            if getattr(sys, 'frozen', False):
                env['PYINSTALLER_RESET_ENVIRONMENT'] = '1'   # новый процесс распакуется в свою папку, а не возьмёт чужую
                for k in [k for k in env if k.startswith('_MEI') or k.startswith('_PYI')]:
                    env.pop(k, None)
            subprocess.Popen(cmd, env=env)
        except Exception:
            pass
    sys.exit(code)

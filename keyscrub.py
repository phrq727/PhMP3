# keyscrub.py — перемотка удержанием стрелок ← / →: тот же скретч, что при вращении пластинки мышью
from PySide6.QtCore import QObject, QEvent, Qt
from PySide6.QtWidgets import (QApplication, QLineEdit, QTextEdit, QAbstractSpinBox, QComboBox,
                               QAbstractSlider, QAbstractItemView)

V0, V1, RAMP = 1.0, 10.0, 10.0   # секунд трека за секунду: старт -> максимум за RAMP секунд удержания (на 5-й — максимум)
REL = 1                    # после отпускания скорость плавно возвращается к обычной за REL секунд
CAP = 6.0                      # потолок скорости скретча на время удержания (обычный — 2.4)
SEEK_SPEED = 1.0               # КАССЕТА/ТВ: скорость перемотки при зажатой стрелке (секунд трека за секунду).
_BLOCK = (QLineEdit, QTextEdit, QAbstractSpinBox, QComboBox, QAbstractSlider, QAbstractItemView)


class KeyScrub(QObject):
    def __init__(self, view):
        super().__init__(view)
        self.v = view
        self.held = set()
        self.mode = None      # 'scratch' (пластинка) или 'seek' (видео / кассета)
        self.phase = 'hold'   # 'hold' — держим стрелку, 'release' — плавное возвращение скорости
        self.t = 0.0
        self.vel = 0.0        # текущая скорость (с трека за с), со знаком
        self.rt = 0.0
        self.v0 = 0.0
        self._pulse = 0.0
        QApplication.instance().installEventFilter(self)

    @property
    def dir(self):
        return (Qt.Key_Right in self.held) - (Qt.Key_Left in self.held)

    def _can_start(self):
        v = self.v
        if QApplication.activeWindow() is not v.window() or v.main.eng.data is None:
            return False
        return not isinstance(QApplication.focusWidget(), _BLOCK)

    def eventFilter(self, obj, ev):
        t = ev.type()
        if t == QEvent.WindowDeactivate and self.held:
            self.stop()
            return False
        if t not in (QEvent.KeyPress, QEvent.KeyRelease):
            return False
        k = ev.key()
        if k not in (Qt.Key_Left, Qt.Key_Right):
            return False
        if ev.modifiers() & (Qt.ShiftModifier | Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier):
            return False
        if t == QEvent.KeyPress:
            if ev.isAutoRepeat():
                return bool(self.held)
            if self.mode is None:
                if not self._can_start():
                    return False
                self._begin()
            elif self.phase == 'release':      # нажали снова во время возвращения скорости — подхватываем
                self.phase = 'hold'
                self.t = RAMP * max(0.0, min(1.0, (abs(self.vel) - V0) / (V1 - V0)))
            self.held.add(k)
            self.v._last_move = __import__('time').perf_counter()   # «будим» скрытый интерфейс
            return True
        if ev.isAutoRepeat():
            return bool(self.held)
        if k in self.held:
            self.held.discard(k)
            if not self.held:
                self._release()
            return True
        return False

    def _begin(self):
        v, e = self.v, self.v.main.eng
        self.t = 0.0
        self.vel = 0.0
        self.phase = 'hold'
        self._pulse = 0.0
        if v.vhs.blocks_vinyl():
            self.mode = 'seek'
        else:
            self.mode = 'scratch'
            e.start_scratch()
            e.scratch_cap = CAP

    def _release(self):
        """Отпустили стрелки: скорость плавно (REL секунд) возвращается к обычной — 1× при воспроизведении, 0 на паузе."""
        if self.mode == 'seek':          # кассета: отпустили — сразу обычное воспроизведение, без плавного возврата
            self.stop()
            return
        self.phase = 'release'
        self.rt = 0.0
        self.v0 = self.vel

    def stop(self):
        e = self.v.main.eng
        self.phase = 'hold'
        self.held.clear()
        if self.mode == 'scratch':
            e.end_scratch()
        e.scratch_cap = 2.4
        self.mode = None
        self.t = 0.0

    def tick(self, dt):
        if self.mode is None:
            return
        v, e = self.v, self.v.main.eng
        if e.data is None or (self.mode == 'scratch' and not e.scratching):
            self.stop()                      # трек сменился / остановился
            return
        if self.phase == 'hold':
            d = self.dir
            if d and self.mode == 'seek':
                self.vel = d * SEEK_SPEED        # кассета: постоянная скорость, без разгона
            elif d:
                self.t += dt
                self.vel = d * (V0 + (V1 - V0) * min(1.0, self.t / RAMP))
            else:
                self.vel = 0.0                 # обе стрелки — стоим
        else:
            self.rt += dt
            s = min(1.0, self.rt / REL)
            k = s * s * (3 - 2 * s)
            tgt = 1.0 if e.playing else 0.0
            self.vel = self.v0 + (tgt - self.v0) * k
            if s >= 1.0:
                self.stop()                  # скорость сравнялась с обычной — отдаём управление воспроизведению
                return
        if self.mode == 'scratch':
            e.move_scratch(self.vel * dt)
        else:
            e.seek(e.position() + self.vel * dt)
            self._pulse += dt
            if self._pulse > 0.25 and self.vel:
                self._pulse = 0.0
                v.vhs.on_seek_pulse(1 if self.vel > 0 else -1)

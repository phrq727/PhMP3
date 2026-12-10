# fx_ui.py — вкладка «Компрессор» (простой и расширенный режимы, индикатор сжатия, нормализация громкости)
from PySide6.QtCore import Qt, QTimer, QRectF
from PySide6.QtGui import QPainter, QColor
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QSlider, QPushButton,
                               QComboBox, QStackedWidget)
from i18n import tr
from dsp import simple_params

PRESETS = (('Мягкий', 25), ('Средний', 50), ('Сильный', 80))


class GrMeter(QWidget):
    """Индикатор сжатия: сколько дБ компрессор сейчас «прижимает»."""

    def __init__(self, main):
        super().__init__()
        self.main = main
        self.eng = main.eng
        self.val = 0.0
        self.setFixedHeight(22)
        self.t = QTimer(self)
        self.t.timeout.connect(self._tick)

    def showEvent(self, e):
        self.t.start(50)
        super().showEvent(e)

    def hideEvent(self, e):
        self.t.stop()
        super().hideEvent(e)

    def _tick(self):
        c = self.eng.comp
        g = c.gr if (c.on and self.eng.playing) else 0.0
        self.val = max(g, self.val * 0.88)
        if self.val < 0.02:
            self.val = 0.0
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 18))
        p.drawRoundedRect(QRectF(0, 7, w, 8), 2, 2)
        f = max(0.0, min(1.0, self.val / 24.0))
        imm = getattr(self.main, 'imm', None)
        p.setBrush(imm.accent_light() if imm is not None else QColor('#9a7be0'))
        p.drawRoundedRect(QRectF(0, 7, w * f, 8), 2, 2)
        p.end()


class CompPage(QWidget):
    def __init__(self, main, CheckBox):
        super().__init__()
        self.m = main
        self.c = main.comp_cfg
        self._lock = False
        l = QVBoxLayout(self)
        l.setContentsMargins(0, 0, 0, 0)
        l.setSpacing(10)

        top = QHBoxLayout()
        self.chk_on = CheckBox(tr('Включить'))
        self.chk_on.setChecked(bool(self.c['on']))
        self.chk_on.toggled.connect(lambda v: self._set('on', bool(v)))
        self.cmb = QComboBox()
        for name, _ in PRESETS:
            self.cmb.addItem(tr(name))
        self.cmb.setCurrentIndex(-1)
        self.cmb.setPlaceholderText(tr('Пресет'))
        self.cmb.activated.connect(self._preset)
        top.addWidget(self.chk_on)
        top.addStretch()
        top.addWidget(self.cmb)
        l.addLayout(top)

        mrow = QHBoxLayout()
        self.b_simple = QPushButton(tr('Простой'))
        self.b_adv = QPushButton(tr('Расширенный'))
        for i, b in enumerate((self.b_simple, self.b_adv)):
            b.setObjectName('fxMode')
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, i=i: self._mode(i))
            mrow.addWidget(b)
        mrow.addStretch()
        l.addLayout(mrow)

        self.stack = QStackedWidget()
        l.addWidget(self.stack)
        self.s_str = self._row('Сила', 0, 100, self.c['strength'], lambda v: f'{v}%', 'strength', simple=True)
        self.s_thr = self._row('Порог', -60, 0, self.c['thr'], lambda v: f"{v} {tr('дБ')}", 'thr')
        self.s_rat = self._row('Степень (ratio)', 10, 200, int(round(self.c['ratio'] * 10)),
                               lambda v: f'{v / 10:.1f}:1', 'ratio', scale=0.1)
        self.s_att = self._row('Атака', 1, 200, self.c['attack'], lambda v: f"{v} {tr('мс')}", 'attack')
        self.s_rel = self._row('Релиз', 10, 1000, self.c['release'], lambda v: f"{v} {tr('мс')}", 'release')
        self.s_mk = self._row('Усиление (makeup)', 0, 24, self.c['makeup'], lambda v: f"+{v} {tr('дБ')}", 'makeup')

        l.addWidget(QLabel(tr('Сжатие')))
        self.meter = GrMeter(main)
        l.addWidget(self.meter)
        self.lbl_norm_hint = QLabel(tr('Выравнивание громкости работает между треками и не зависит от компрессора'))
        self.lbl_norm_hint.setWordWrap(True)
        self.lbl_norm_hint.setStyleSheet('color:rgba(205,198,220,120);font-size:11px;background:transparent')
        self.chk_norm = CheckBox(tr('Нормализовать громкость между треками'))
        self.chk_norm.setChecked(bool(self.c['norm']))
        self.chk_norm.toggled.connect(lambda v: self._set('norm', bool(v)))
        l.addWidget(self.chk_norm)
        l.addWidget(self.lbl_norm_hint)
        l.addStretch()
        self._mode(1 if self.c['mode'] == 'adv' else 0, save=False)

    # --- строка «подпись + ползунок + значение»
    def _row(self, name, lo, hi, val, fmt, key, scale=1.0, simple=False):
        w = QWidget()
        r = QHBoxLayout(w)
        r.setContentsMargins(0, 0, 0, 0)
        lab = QLabel(tr(name))
        lab.setFixedWidth(130)
        s = QSlider(Qt.Horizontal)
        s.setRange(lo, hi)
        s.setValue(int(round(val)))
        out = QLabel(fmt(s.value()))
        out.setFixedWidth(64)
        out.setAlignment(Qt.AlignRight | Qt.AlignVCenter)

        def ch(v):
            out.setText(fmt(v))
            if not self._lock:
                self._set(key, v * scale if scale != 1.0 else v)
        s.valueChanged.connect(ch)
        r.addWidget(lab)
        r.addWidget(s, 1)
        r.addWidget(out)
        if simple:
            self.stack.addWidget(w)          # страница 0 — простой режим
            self._adv = QWidget()
            self._adv_l = QVBoxLayout(self._adv)
            self._adv_l.setContentsMargins(0, 0, 0, 0)
            self._adv_l.setSpacing(8)
            self.stack.addWidget(self._adv)  # страница 1 — расширенный
        else:
            self._adv_l.addWidget(w)
        s._fmt, s._key, s._scale = fmt, key, scale
        return s

    def _set(self, key, val):
        self.c[key] = val
        self.m.apply_comp()

    def _mode(self, i, save=True):
        self.b_simple.setChecked(i == 0)
        self.b_adv.setChecked(i == 1)
        self.stack.setCurrentIndex(i)
        self.c['mode'] = 'adv' if i else 'simple'
        if save:
            self.m.apply_comp()

    def _preset(self, i):
        s = PRESETS[i][1]
        self.s_str.setValue(s)                      # простой режим
        thr, ratio, att, rel, mk = simple_params(s / 100)
        self._lock = True                           # расширенный — подтягиваем те же значения
        self.s_thr.setValue(int(round(thr)))
        self.s_rat.setValue(int(round(ratio * 10)))
        self.s_att.setValue(int(round(att)))
        self.s_rel.setValue(int(round(rel)))
        self.s_mk.setValue(int(round(mk)))
        self._lock = False
        for sl in (self.s_thr, self.s_rat, self.s_att, self.s_rel, self.s_mk):
            self.c[sl._key] = sl.value() * sl._scale if sl._scale != 1.0 else sl.value()
        self.c['on'] = True
        self.chk_on.setChecked(True)
        self.m.apply_comp()

# updater.py — автообновление PhMP3 через GitHub Releases (работает только в собранном exe)
# Версию меняй ТОЛЬКО здесь, в APP_VERSION. Тег релиза на GitHub должен быть таким же (например v1.2.2).
import os
import re
import sys
import json
import time
import threading
import tempfile
import subprocess
import http.client
import urllib.request
import urllib.error
from collections import deque
from pathlib import Path

from PySide6.QtCore import Qt, QObject, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QApplication, QDialog, QMessageBox, QVBoxLayout, QHBoxLayout,
                               QLabel, QProgressBar, QPushButton)

from i18n import tr

APP_NAME = 'PhMP3'
APP_VERSION = 'v1.2.2'          # <-- единственное место, где меняется версия
APP_AUTHOR = 'by Phrq'          # подпись всегда одна и та же

GITHUB_REPO = 'phrq727/PhMP3'
GITHUB_LATEST_API = f'https://api.github.com/repos/{GITHUB_REPO}/releases/latest'
UPDATE_ASSET_NAME = 'PhMP3.exe'
OK_ENV = 'PHMP3_UPDATE_OK'
CHECK_DELAY_MS = 8000           # проверка при запуске — через 8 с, чтобы не тормозить старт

COL_TEXT, COL_SUB, COL_DIM, COL_ERR = '#e6e1f0', '#968fa6', '#5c5669', '#e0566a'


def version_label():
    return f'{APP_VERSION} {APP_AUTHOR}'


def _t(key, **kw):
    s = tr(key)
    return s.format(**kw) if kw else s


def _version_tuple(value):
    nums = re.findall(r'\d+', str(value))
    return tuple(int(x) for x in nums) if nums else (0,)


def _frozen():
    return bool(getattr(sys, 'frozen', False)) and os.name == 'nt'


# ---------------------------------------------------------------- проверка релиза
def _check_github_update():
    """Фоновый поток. Возвращает словарь релиза или None (если новее ничего нет / не exe)."""
    if not _frozen():
        return None
    req = urllib.request.Request(GITHUB_LATEST_API, headers={
        'Accept': 'application/vnd.github+json', 'User-Agent': f'{APP_NAME}-updater'})
    with urllib.request.urlopen(req, timeout=8) as response:
        release = json.loads(response.read().decode('utf-8'))
    tag = str(release.get('tag_name', '')).strip()
    if not tag or _version_tuple(tag) <= _version_tuple(APP_VERSION):
        return None
    asset = next((a for a in release.get('assets', [])
                  if a.get('name', '').lower() == UPDATE_ASSET_NAME.lower()), None)
    if not asset or not asset.get('browser_download_url'):
        return {'error': _t('В релизе {tag} не найден файл {name}.', tag=tag, name=UPDATE_ASSET_NAME)}
    return {'version': tag, 'url': asset['browser_download_url'], 'digest': asset.get('digest') or '',
            'size': int(asset.get('size') or 0), 'notes': str(release.get('body') or '')}


class _Cancelled(Exception):
    pass


def _can_write(folder):
    try:
        with tempfile.NamedTemporaryFile(dir=str(folder), prefix='.phm_', delete=True):
            pass
        return True
    except Exception:
        return False


def _download_update(info, destination, on_progress=None, cancel=None):
    """Скачивание с прогрессом, докачкой при обрыве, проверкой MZ и SHA-256.
    Данные идут в '<имя>.<версия>.part', по окончании файл переименовывается в destination."""
    import hashlib
    ver = re.sub(r'[^0-9A-Za-z._-]', '_', str(info.get('version', 'x')))
    part = destination.with_name(f'{destination.stem}.{ver}.part')
    for old in destination.parent.glob(f'{destination.stem}.*.part'):      # хвосты других версий
        if old != part:
            try:
                old.unlink()
            except Exception:
                pass
    headers = {'User-Agent': f'{APP_NAME}-updater'}
    total = int(info.get('size') or 0)
    done = part.stat().st_size if part.exists() else 0
    if total and done > total:
        part.unlink()
        done = 0
    stalled, last = 0, None
    while not (total and done >= total):
        if cancel is not None and cancel.is_set():
            raise _Cancelled()
        before = done
        h = dict(headers)
        if done:
            h['Range'] = f'bytes={done}-'
        try:
            with urllib.request.urlopen(urllib.request.Request(info['url'], headers=h), timeout=20) as r:
                if done and getattr(r, 'status', 200) != 206:              # сервер проигнорировал Range
                    done = 0
                length = int(r.headers.get('Content-Length') or 0)
                if not total and length:
                    total = done + length
                with part.open('ab' if done else 'wb') as out:
                    while True:
                        if cancel is not None and cancel.is_set():
                            raise _Cancelled()
                        chunk = r.read(256 * 1024)
                        if not chunk:
                            break
                        out.write(chunk)
                        done += len(chunk)
                        if on_progress:
                            on_progress(done, total)
            if not total:                                                  # размер неизвестен: конец потока = конец файла
                break
        except _Cancelled:
            raise
        except (urllib.error.URLError, OSError, http.client.HTTPException) as exc:
            last = exc
            if isinstance(exc, urllib.error.HTTPError) and exc.code in (401, 403, 404, 410):
                raise
        if done == before:
            stalled += 1
            if stalled > 4:
                raise RuntimeError(_t('Не удалось скачать файл: {err}',
                                      err=last or tr('соединение прервано')))
            for _ in range(stalled * 2):                                   # пауза перед повтором
                if cancel is not None and cancel.is_set():
                    raise _Cancelled()
                time.sleep(0.5)
        else:
            stalled = 0
        done = part.stat().st_size if part.exists() else 0                 # правда — файл на диске

    if on_progress and total:
        on_progress(total, total)
    with part.open('rb') as f:
        if f.read(2) != b'MZ':
            part.unlink(missing_ok=True)
            raise RuntimeError(tr('Скачанный файл не похож на Windows EXE.'))
    expected = str(info.get('digest', ''))
    if expected.startswith('sha256:'):
        hasher = hashlib.sha256()
        with part.open('rb') as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b''):
                if cancel is not None and cancel.is_set():
                    raise _Cancelled()
                hasher.update(chunk)
        if hasher.hexdigest().lower() != expected.split(':', 1)[1].lower():
            part.unlink(missing_ok=True)
            raise RuntimeError(tr('SHA-256 скачанного файла не совпадает с опубликованным на GitHub.'))
    os.replace(part, destination)


# ---------------------------------------------------------------- подмена exe (bat)
def _launch_replacement(exe_path, new_exe):
    """Скрытый bat: бэкап (.old) -> ждёт, пока старый exe освободится -> подменяет -> запускает новый
    с чистым окружением PyInstaller -> ждёт подтверждения «я работаю»; если не пришло — откат на бэкап."""
    pid = os.getpid()
    tmp = Path(tempfile.gettempdir())
    backup = exe_path.with_suffix(exe_path.suffix + '.old')
    okfile = tmp / f'PhMP3_update_ok_{pid}.flag'
    bat = tmp / f'PhMP3_update_{pid}.bat'

    def q(p):
        return str(p).replace('%', '%%')

    script = f"""@echo off
chcp 65001 >NUL
setlocal EnableExtensions
set "PYINSTALLER_RESET_ENVIRONMENT=1"
set "_MEIPASS2="
set "TARGET={q(exe_path)}"
set "NEWFILE={q(new_exe)}"
set "BACKUP={q(backup)}"
set "OKFILE={q(okfile)}"
set "EXENAME={q(exe_path.name)}"
set /a TRIES=0

copy /Y "%TARGET%" "%BACKUP%" >NUL 2>NUL
if errorlevel 1 goto failed

:swap
set /a TRIES+=1
move /Y "%NEWFILE%" "%TARGET%" >NUL 2>NUL
if not exist "%NEWFILE%" goto placed
if %TRIES% GEQ 90 goto failed
ping -n 2 127.0.0.1 >NUL
goto swap

:placed
ping -n 3 127.0.0.1 >NUL
del /F /Q "%OKFILE%" >NUL 2>NUL
set "{OK_ENV}=%OKFILE%"
start "" "%TARGET%"
set "{OK_ENV}="
set /a WAIT=0

:waitok
if exist "%OKFILE%" goto success
set /a WAIT+=1
if %WAIT% GEQ 6 (
    tasklist /FI "IMAGENAME eq %EXENAME%" /NH 2>NUL | find /I "%EXENAME%" >NUL
    if errorlevel 1 goto rollback
)
if %WAIT% GEQ 120 goto end
ping -n 2 127.0.0.1 >NUL
goto waitok

:success
del /F /Q "%OKFILE%" >NUL 2>NUL
del /F /Q "%BACKUP%" >NUL 2>NUL
goto end

:rollback
set /a RB=0
:rbloop
set /a RB+=1
copy /Y "%BACKUP%" "%TARGET%" >NUL 2>NUL
if not errorlevel 1 goto rbdone
if %RB% GEQ 15 goto end
ping -n 2 127.0.0.1 >NUL
goto rbloop
:rbdone
del /F /Q "%BACKUP%" >NUL 2>NUL
start "" "%TARGET%"
goto end

:failed
del /F /Q "%NEWFILE%" >NUL 2>NUL
start "" "%TARGET%"

:end
(goto) 2>NUL & del /F /Q "%~f0" >NUL 2>NUL
"""
    bat.write_text(script, encoding='utf-8')
    env = os.environ.copy()
    env.pop('_MEIPASS2', None)
    env['PYINSTALLER_RESET_ENVIRONMENT'] = '1'
    flags = 0x08000000 | 0x00000200                 # CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP
    subprocess.Popen(['cmd.exe', '/c', str(bat)], cwd=str(tmp), env=env, close_fds=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=flags)


# ---------------------------------------------------------------- окно скачивания
class _DlSignals(QObject):
    progress = Signal(object, object)
    finished = Signal(str)                          # "" = ок, "cancel", иначе текст ошибки


def _mb(n):
    return f'{n / 1048576:.1f}'


class UpdateProgressDialog(QDialog):
    def __init__(self, main, info, new_exe):
        super().__init__(main)
        self.ok = False
        self._info, self._new_exe = info, new_exe
        self._cancel = threading.Event()
        self._samples = deque(maxlen=40)
        self._last_emit = 0.0
        acc = main.imm.accent_light().name()
        self.setWindowTitle(APP_NAME)
        self.setModal(True)
        self.setFixedSize(460, 170)
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        self.setStyleSheet(f"""
            QDialog {{ background: #08070b; }}
            QLabel {{ color: {COL_TEXT}; background: transparent; }}
            QProgressBar {{ background: #15131c; border: 1px solid #2c2838; border-radius: 4px; }}
            QProgressBar::chunk {{ background: {acc}; border-radius: 3px; }}
            QPushButton {{ color: {COL_TEXT}; background: #15131c; border: 1px solid #3a3450;
                           border-radius: 4px; padding: 6px 18px; }}
            QPushButton:hover {{ border-color: {acc}; }}
            QPushButton:disabled {{ color: {COL_DIM}; }}
        """)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 20, 22, 16)
        lay.setSpacing(10)
        self.title = QLabel(_t('Скачивание обновления {v}…', v=info['version']))
        self.detail = QLabel(tr('Подключение…'))
        self.detail.setStyleSheet(f'color: {COL_SUB}; background: transparent;')
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(12)
        self.btn = QPushButton(tr('Отмена'))
        self.btn.clicked.connect(self.reject)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self.btn)
        lay.addWidget(self.title)
        lay.addWidget(self.bar)
        lay.addWidget(self.detail)
        lay.addStretch(1)
        lay.addLayout(row)
        self.sig = _DlSignals(self)
        self.sig.progress.connect(self._on_progress)
        self.sig.finished.connect(self._finished)
        threading.Thread(target=self._work, daemon=True).start()

    def _work(self):
        try:
            _download_update(self._info, self._new_exe, self._emit_progress, self._cancel)
            self.sig.finished.emit('')
        except _Cancelled:
            self.sig.finished.emit('cancel')
        except Exception as exc:
            self.sig.finished.emit(str(exc) or exc.__class__.__name__)

    def _emit_progress(self, done, total):
        now = time.monotonic()
        if now - self._last_emit >= 0.1 or (total and done >= total):
            self._last_emit = now
            self.sig.progress.emit(done, total)

    def _on_progress(self, done, total):
        now = time.monotonic()
        self._samples.append((now, done))
        t0, d0 = self._samples[0]
        speed = (done - d0) / (now - t0) if now - t0 > 0.5 else 0.0
        ver = self._info['version']
        mbs = tr('МБ')
        if total:
            self.bar.setRange(0, 1000)
            self.bar.setValue(int(done * 1000 / total))
            if done >= total:
                self.title.setText(tr('Проверка файла…'))
                self.detail.setText('')
                return
            eta = ''
            if speed > 1024:
                m, s = divmod(int((total - done) / speed), 60)
                eta = ' · ' + _t('осталось {t}', t=f'{m}:{s:02d}')
            spd = f' · {_mb(speed)} {mbs}/{tr("с")}' if speed > 0 else ''
            self.title.setText(_t('Скачивание обновления {v} — {p}%', v=ver, p=f'{done * 100 / total:.0f}'))
            self.detail.setText(f'{_mb(done)} / {_mb(total)} {mbs}{spd}{eta}')
        else:
            self.bar.setRange(0, 0)
            self.detail.setText(f'{_mb(done)} {mbs}' + (f' · {_mb(speed)} {mbs}/{tr("с")}' if speed > 0 else ''))

    def _finished(self, err):
        if err == '':
            self.ok = True
            self.accept()
            return
        if err == 'cancel':
            for p in self._new_exe.parent.glob(f'{self._new_exe.stem}.*.part'):
                try:
                    p.unlink()
                except Exception:
                    pass
        else:
            QMessageBox.warning(self, APP_NAME, _t(
                'Не удалось скачать обновление:\n{err}\n\nСкачанная часть сохранена — при повторной попытке загрузка продолжится.',
                err=err))
        QDialog.reject(self)

    def reject(self):
        if not self._cancel.is_set():
            self._cancel.set()
            self.btn.setEnabled(False)
            self.title.setText(tr('Отмена…'))


# ---------------------------------------------------------------- логика в окне плеера
class _CheckSignals(QObject):
    finished = Signal(object)


def _settings(main):
    return getattr(getattr(main, 'imm', None), 'settings', None)


def set_status(main, text, color=COL_SUB):
    st = getattr(_settings(main), 'lbl_upd', None)
    if st is not None:
        st.setText(text)
        st.setStyleSheet(f'color: {color}; background: transparent;')


def _set_button(main, busy):
    b = getattr(_settings(main), 'btn_upd', None)
    if b is not None:
        b.setEnabled(not busy)
        b.setText(tr('Проверяем обновления…') if busy else tr('Проверить обновления'))


def _begin_update(main, info):
    exe_path = Path(sys.executable).resolve()
    if not exe_path.is_file():
        QMessageBox.warning(main, APP_NAME, tr('Не удалось определить путь к EXE.'))
        return
    if not _can_write(exe_path.parent):
        QMessageBox.warning(main, APP_NAME, _t(
            'Нет прав на запись в папку:\n{d}\n\nПереместите PhMP3.exe в другую папку (например, на рабочий стол) или запустите программу от имени администратора.',
            d=exe_path.parent))
        return
    new_exe = exe_path.with_name(f'{exe_path.stem}.update.exe')
    dlg = UpdateProgressDialog(main, info, new_exe)
    dlg.exec()
    if not dlg.ok:
        return
    try:
        _launch_replacement(exe_path, new_exe)
    except Exception as exc:
        try:
            new_exe.unlink(missing_ok=True)
        except Exception:
            pass
        QMessageBox.warning(main, APP_NAME, _t('Не удалось установить обновление:\n{err}', err=exc))
        return
    main.close()                      # closeEvent сохранит состояние (трек, позиция, настройки)
    QApplication.quit()               # дальше всё делает bat: подмена exe и запуск новой версии


def _offer_update(main, info, manual=False):
    main._upd_busy = False
    _set_button(main, False)
    if info is None:
        if manual:
            set_status(main, _t('Установлена последняя версия ({v}).', v=APP_VERSION))
        return
    if info.get('status') == 'not_frozen':
        if manual:
            set_status(main, tr('Проверка обновлений работает только в собранной версии (exe).'), COL_DIM)
        return
    if info.get('error'):
        if manual:
            set_status(main, _t('Не удалось проверить обновления:\n{err}', err=info['error']), COL_ERR)
        return
    acc = main.imm.accent_light().name()
    set_status(main, _t('Доступна версия {new} (установлена {cur}).', new=info['version'], cur=APP_VERSION), acc)
    if not manual and main.upd_skip == info['version']:
        return
    box = QMessageBox(main)
    box.setWindowTitle(APP_NAME)
    box.setIcon(QMessageBox.Question)
    box.setText(_t('Доступна новая версия PhMP3: {new} (установлена {cur}).\n\nСкачать и установить обновление сейчас?',
                   new=info['version'], cur=APP_VERSION))
    notes = (info.get('notes') or '').strip()
    if notes:
        box.setDetailedText(notes[:2000])           # «Показать подробности» = что нового
    b_yes = box.addButton(tr('Обновить'), QMessageBox.AcceptRole)
    b_later = box.addButton(tr('Позже'), QMessageBox.RejectRole)
    b_skip = box.addButton(tr('Пропустить версию'), QMessageBox.DestructiveRole)
    box.setDefaultButton(b_yes)
    box.setEscapeButton(b_later)
    box.exec()
    clicked = box.clickedButton()
    if clicked is b_yes:
        _begin_update(main, info)
    elif clicked is b_skip:
        main.upd_skip = info['version']
        main.save_state()


def start_check(main, manual=False):
    """Проверка в фоне. manual=True — из настроек (показывает статус и любые ошибки)."""
    if getattr(main, '_upd_busy', False):
        return
    main._upd_busy = True
    if manual:
        _set_button(main, True)
        set_status(main, tr('Проверяем обновления…'))
    signals = _CheckSignals(main)
    main._upd_signals = signals
    signals.finished.connect(lambda result: _offer_update(main, result, manual=manual))

    def run():
        try:
            result = _check_github_update()
            if manual and not _frozen():
                result = {'status': 'not_frozen'}
        except Exception as exc:
            result = {'error': str(exc)} if manual else None
        signals.finished.emit(result)

    threading.Thread(target=run, daemon=True).start()


def on_startup(main):
    """Вызвать один раз после показа окна: подтверждает запуск после обновления и планирует проверку."""
    os.environ.pop('PYINSTALLER_RESET_ENVIRONMENT', None)
    flag = os.environ.pop(OK_ENV, '')
    if flag:                                        # нас запустил апдейтер — сообщаем, что новая сборка жива
        def confirm():
            try:
                Path(flag).write_text('ok')
            except Exception:
                pass
        QTimer.singleShot(2500, confirm)
    if main.upd_check:
        QTimer.singleShot(CHECK_DELAY_MS, lambda: start_check(main))

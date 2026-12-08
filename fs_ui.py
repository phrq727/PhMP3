# fs_ui.py — окна и действия для файловых операций библиотеки PhPlayer:
# новые альбомы, обложки, копирование / перенос / переименование / удаление (в Корзину), выделение треков, Ctrl+Z.
import os
from types import SimpleNamespace

from PySide6.QtCore import Qt, QTimer, QBuffer, QByteArray, QIODevice
from PySide6.QtGui import QImageReader, QImage, QPixmap
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QListWidget, QListWidgetItem, QPushButton,
                               QInputDialog, QMessageBox, QFileDialog, QCheckBox, QMenu,
                               QLineEdit, QLabel, QFormLayout, QApplication)

import fileops
from i18n import tr

MIME = 'application/x-phmp3-tracks'      # так треки передаются при перетаскивании на альбом
MIME_ALBUM = 'application/x-phmp3-album' # перетаскивание альбомов для смены порядка


def mime_paths(md):
    try:
        return [p for p in bytes(md.data(MIME)).decode('utf-8').split('\n') if p]
    except Exception:
        return []


class FolderPicker(QDialog):
    """Выбор папки-альбома из всей библиотеки, с кнопкой «Новый альбом…»."""

    def __init__(self, v, title, folders, exclude=None):
        super().__init__(v)
        self.root = v.main.root
        self.folders = [p for p in folders if not (exclude and fileops.same_path(p, exclude))]
        self.path = None
        self.created = False
        self.setWindowTitle(title)
        self.resize(460, 540)
        lay = QVBoxLayout(self)
        self.lst = QListWidget()
        self.lst.itemDoubleClicked.connect(lambda _i: self.accept_current())
        lay.addWidget(self.lst, 1)
        row = QHBoxLayout()
        b_new = QPushButton(tr('Новый альбом…'))
        b_new.clicked.connect(self.new_album)
        b_no = QPushButton(tr('Отмена'))
        b_no.clicked.connect(self.reject)
        b_ok = QPushButton(tr('Выбрать'))
        b_ok.setDefault(True)
        b_ok.clicked.connect(self.accept_current)
        row.addWidget(b_new)
        row.addStretch()
        row.addWidget(b_no)
        row.addWidget(b_ok)
        lay.addLayout(row)
        self.fill()

    def _label(self, p):
        if fileops.same_path(p, self.root):
            return os.path.basename(self.root.rstrip('\\/')) or self.root
        parts = os.path.relpath(p, self.root).split(os.sep)
        return '      ' * (len(parts) - 1) + parts[-1]

    def fill(self, select=None):
        self.lst.clear()

        def sk(p):
            rel = os.path.relpath(p, self.root)
            return [] if rel == '.' else [s.lower() for s in rel.split(os.sep)]
        for p in sorted(self.folders, key=sk):
            it = QListWidgetItem(self._label(p))
            it.setData(Qt.UserRole, p)
            self.lst.addItem(it)
            if select and fileops.same_path(p, select):
                self.lst.setCurrentItem(it)
        if self.lst.currentItem() is None and self.lst.count():
            self.lst.setCurrentRow(0)

    def accept_current(self):
        it = self.lst.currentItem()
        if it is not None:
            self.path = it.data(Qt.UserRole)
            self.accept()

def _img_to_bytes(img):
    """QImage -> байты для тега: максимум 1200 px, PNG если есть прозрачность, иначе JPEG."""
    if img.isNull():
        return None
    if max(img.width(), img.height()) > 1200:
        img = img.scaled(1200, 1200, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.WriteOnly)
    if img.hasAlphaChannel():
        img.save(buf, 'PNG')
    else:
        img.save(buf, 'JPEG', 92)
    buf.close()
    return bytes(ba)


class MetaDialog(QDialog):
    """Окно «Метаданные»: название, исполнитель, альбом, год, номер трека и обложка."""

    def __init__(self, v, path, tags, cover):
        super().__init__(v)
        self.setWindowTitle(tr('Метаданные'))
        self.setMinimumWidth(560)
        self.cover = cover
        self.cover_changed = False
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        self.pic = QLabel()
        self.pic.setFixedSize(160, 160)
        self.pic.setAlignment(Qt.AlignCenter)
        top.addWidget(self.pic)
        side = QVBoxLayout()
        for text, fn in ((tr('Выбрать обложку…'), self.pick),
                         (tr('Вставить из буфера'), self.paste),
                         (tr('Убрать обложку'), self.clear)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            side.addWidget(b)
        side.addStretch()
        top.addLayout(side)
        top.addStretch()
        lay.addLayout(top)
        form = QFormLayout()
        self.ed = {}
        for key, label in (('title', 'Название'), ('artist', 'Исполнитель'), ('album', 'Альбом'),
                           ('year', 'Год'), ('track', 'Трек №')):
            e = QLineEdit(tags.get(key, ''))
            e.setMinimumWidth(380)
            self.ed[key] = e
            form.addRow(tr(label), e)
        lay.addLayout(form)
        row = QHBoxLayout()
        row.addStretch()
        b_no = QPushButton(tr('Отмена'))
        b_no.clicked.connect(self.reject)
        b_ok = QPushButton(tr('Сохранить'))
        b_ok.setDefault(True)
        b_ok.clicked.connect(self.accept)
        row.addWidget(b_no)
        row.addWidget(b_ok)
        lay.addLayout(row)
        self.ed['title'].setFocus()
        self._show()

    def values(self):
        return {k: e.text() for k, e in self.ed.items()}

    def _show(self):
        pm = QPixmap()
        if self.cover:
            pm.loadFromData(self.cover)
        if pm.isNull():
            self.pic.setPixmap(QPixmap())
            self.pic.setText(tr('Нет обложки'))
        else:
            self.pic.setText('')
            self.pic.setPixmap(pm.scaled(160, 160, Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def _set(self, img):
        data = _img_to_bytes(img)
        if data:
            self.cover, self.cover_changed = data, True
            self._show()

    def pick(self, *_):
        fn, _f = QFileDialog.getOpenFileName(self, tr('Выбрать обложку…'), '',
                                             'Images (*.jpg *.jpeg *.png *.webp *.bmp *.gif)')
        if fn:
            self._set(QImage(fn))

    def paste(self, *_):
        cb = QApplication.clipboard()
        img = cb.image()
        if img.isNull() and cb.mimeData().hasUrls():
            u = cb.mimeData().urls()[0]
            if u.isLocalFile():
                img = QImage(u.toLocalFile())
        self._set(img)

    def clear(self, *_):
        self.cover, self.cover_changed = None, True
        self._show()


class FsMixin:
    """Подмешивается в ImmersiveView. Использует: self.main, self.shelf, self.dirs, self.cur_dir, self.lib, self.sel."""

    # ---------- выделение треков на полке
    def _rows(self):
        return [r.path for r in self.shelf.content.rows]

    def sel_refresh(self):
        for r in self.shelf.content.rows:
            r.update()

    def sel_clear(self):
        if self.sel:
            self.sel = set()
            self._sel_anchor = None
            self.sel_refresh()

    def sel_toggle(self, p):
        self.sel = set(self.sel) ^ {p}
        self._sel_anchor = p
        self.sel_refresh()

    def sel_range(self, p):
        rows = self._rows()
        a = self._sel_anchor if self._sel_anchor in rows else (next(iter(self.sel), p))
        if a not in rows or p not in rows:
            return
        i, j = sorted((rows.index(a), rows.index(p)))
        self.sel = set(rows[i:j + 1])
        self.sel_refresh()

    def sel_paths(self, p):
        """Что затрагивает действие над строкой p: всё выделение, если p в нём, иначе только p."""
        if p in self.sel:
            return [x for x in self._rows() if x in self.sel]
        return [p]

    def fs_key(self, e):
        """Клавиши полки: Delete, F2, Ctrl+A. True — нажатие обработано."""
        if self.view_mode not in ('library', 'favs', 'top'):
            return False
        k = e.key()
        ctrl = bool(e.modifiers() & Qt.ControlModifier)
        if k == Qt.Key_Delete and self.sel:
            self.fs_delete([p for p in self._rows() if p in self.sel])
            return True
        if k == Qt.Key_F2 and len(self.sel) == 1:
            self.fs_rename(next(iter(self.sel)))
            return True
        if ctrl and (k == Qt.Key_A or e.nativeVirtualKey() == 0x41):
            self.sel = set(self._rows())
            self.sel_refresh()
            return True
        return False

    def gif_of(self, path):
        """Если у альбома своя обложка — gif, вернёт путь к ней (чтобы обложка двигалась)."""
        cf = self.lib.find_cover_file(os.path.join(path, '_'))
        return cf if cf and cf.lower().endswith('.gif') else None

    # ---------- общее
    def _warn(self, text):
        QMessageBox.warning(self, 'PhPlayer', text)

    def _apply_remap(self, fn):
        self.main.remap_paths(fn)
        if self.cur_dir:
            self.cur_dir = fn(self.cur_dir)
        if getattr(self, '_cur', None):
            self._cur = fn(self._cur)
        if getattr(self, 'vhs', None) and getattr(self.vhs, '_cur_path', None):
            self.vhs._cur_path = fn(self.vhs._cur_path)
            self.vhs._cur_label = self.main.name_of(self.vhs._cur_path)

    def _fs_finish(self, msg):
        self.sel = set()
        self._sel_anchor = None
        self.main.reload_root()
        self.main.statusBar().showMessage(msg, 6000)

    def _confirm(self, title, text, yes_text, destructive=True):
        mb = QMessageBox(self)
        mb.setIcon(QMessageBox.Warning if destructive else QMessageBox.Question)
        mb.setWindowTitle(title)
        mb.setText(text)
        b_yes = mb.addButton(yes_text, QMessageBox.DestructiveRole if destructive else QMessageBox.AcceptRole)
        b_no = mb.addButton(tr('Отмена'), QMessageBox.RejectRole)
        mb.setDefaultButton(b_no)
        mb.exec()
        return mb.clickedButton() is b_yes

    def _ask_conflict(self, name):
        mb = QMessageBox(self)
        mb.setIcon(QMessageBox.Question)
        mb.setWindowTitle(tr('Файл уже есть'))
        mb.setText(tr('В этой папке уже есть файл: ') + name)
        b_rep = mb.addButton(tr('Заменить'), QMessageBox.AcceptRole)
        b_both = mb.addButton(tr('Оставить оба'), QMessageBox.ActionRole)
        mb.addButton(tr('Пропустить'), QMessageBox.RejectRole)
        cb = QCheckBox(tr('Для всех остальных'))
        mb.setCheckBox(cb)
        mb.exec()
        c = mb.clickedButton()
        choice = 'replace' if c is b_rep else ('both' if c is b_both else 'skip')
        return choice, cb.isChecked()

    def pick_folder(self, title, exclude=None):
        dlg = FolderPicker(self, title, list(self.dirs.keys()), exclude)
        ok = dlg.exec() == QDialog.Accepted
        if dlg.created:
            self.main.reload_root()
        return dlg.path if ok else None

    # ---------- меню
    def track_menu(self, row, pos, single=False):
        paths = [row.path] if single else self.sel_paths(row.path)
        n = len(paths)
        menu = QMenu(self)
        a_play = menu.addAction(tr('Играть'))
        a_next = menu.addAction(tr('Играть следующим'))
        a_que = menu.addAction(tr('Добавить в очередь'))
        a_fav = menu.addAction(tr('В избранное / убрать'))
        menu.addSeparator()
        a_copy = menu.addAction(tr('Копировать в альбом…'))
        a_move = menu.addAction(tr('Переместить в альбом…'))
        a_ren = menu.addAction(tr('Переименовать…'))
        a_ren.setEnabled(n == 1)
        a_meta = menu.addAction(tr('Метаданные…'))
        a_meta.setEnabled(n == 1 and not self.lib.is_video(paths[0]))
        menu.addSeparator()
        a_del = menu.addAction(tr('Удалить') + (f' ({n})' if n > 1 else ''))
        r = menu.exec(pos)
        if r is None:
            return
        if r == a_play:
            self.play_track(row.path, ctx_playlist=row.ctx_playlist)
        elif r == a_next:
            self.queue_add(paths, front=True)
        elif r == a_que:
            self.queue_add(paths)
        elif r == a_fav:
            for p in paths:
                self.main.toggle_fav(p)
        elif r == a_copy:
            self.fs_pick_transfer(paths, move=False)
        elif r == a_move:
            self.fs_pick_transfer(paths, move=True)
        elif r == a_ren:
            self.fs_rename(paths[0])
        elif r == a_meta:
            self.edit_meta(paths[0])
        elif r == a_del:
            self.fs_delete(paths)

    def reset_top_plays(self, *_):
        """Кнопка «Сбросить» на странице «Популярное»: обнуляет счётчики у ВСЕХ треков (с подтверждением)."""
        m = self.main
        if not self._confirm(tr('Сбросить статистику?'),
                             tr('Сбросить счётчики прослушиваний у всех треков? Это нельзя отменить.'),
                             tr('Сбросить')):
            return
        m.plays.clear()
        m.save_state()
        # страница «Популярное» перерисуется сама (следит за сигнатурой plays в _poll)
        m.statusBar().showMessage(tr('Статистика прослушиваний сброшена'), 4000)

    def track_menu_current(self, pos):
        """ПКМ по названию трека в шапке: то же меню, что у строки в списке, для играющего трека."""
        p = self.main.cur
        if p:
            self.track_menu(SimpleNamespace(path=p, ctx_playlist=None), pos, single=True)

    def edit_meta(self, path):
        m = self.main
        if not os.path.exists(path):
            self._warn(tr('Файл не найден: ') + os.path.basename(path))
            return
        tags, cover = self.lib.read_tags(path)
        dlg = MetaDialog(self, path, tags, cover)
        if dlg.exec() != QDialog.Accepted:
            return
        was_cur = (m.cur == path)
        pos, was_playing = 0.0, False
        if was_cur:                       # трек играет: останавливаем на время записи
            pos = m.eng.position()
            was_playing = m.eng.playing
            m.eng.playing = False
            m.eng.clear()
        err = self.lib.write_tags(path, dlg.values(), dlg.cover, dlg.cover_changed)
        if was_cur:                       # и продолжаем с той же позиции
            m.play_path(path, push=False, from_pos=pos, autoplay=was_playing)
            self._on_track(path)          # обновить название / обложку в шапке и на плеере
        if err:
            self._warn(tr('Не удалось сохранить: ') + err)
            return
        self.cover_cache.clear()
        vsb = self.shelf.verticalScrollBar()
        sv = vsb.value()
        self._fill_shelf()
        vsb.setValue(sv)
        m.statusBar().showMessage(tr('Метаданные сохранены'), 4000)


    def album_menu(self, dpath, pos):
        if dpath not in self.dirs:
            return
        is_root = fileops.same_path(dpath, self.main.root)
        is_linked = self.is_linked_album(dpath)
        menu = QMenu(self)
        a_open = menu.addAction(tr('Открыть')) if not fileops.same_path(dpath, self.cur_dir) else None
        a_play = menu.addAction(tr('Играть'))
        a_shuf = menu.addAction(tr('Вперемешку'))
        menu.addSeparator()
        a_cov = menu.addAction(tr('Выбрать обложку…'))
        a_unlink = a_ren = a_del = None
        if not is_root:
            if is_linked:
                a_unlink = menu.addAction(tr('Отвязать от программы'))
            else:
                a_ren = menu.addAction(tr('Переименовать…'))
                a_del = menu.addAction(tr('Удалить'))
        r = menu.exec(pos)
        if r is None:
            return
        if a_open is not None and r == a_open:
            self.open_folder(dpath)
        elif r == a_play:
            self.play_dir(dpath, False)
        elif r == a_shuf:
            self.play_dir(dpath, True)
        elif r == a_cov:
            self.set_cover(dpath)
        elif a_unlink is not None and r == a_unlink:
            self.unlink_album(dpath)
        elif a_ren is not None and r == a_ren:
            self.fs_rename(dpath)
        elif a_del is not None and r == a_del:
            self.fs_delete([dpath], album=True)

    # ---------- операции
    def fs_pick_transfer(self, paths, move):
        title = tr('Переместить в альбом') if move else tr('Копировать в альбом')
        dst = self.pick_folder(title, exclude=os.path.dirname(paths[0]) if move else None)
        if dst:
            self.fs_transfer(paths, dst, move)

    def fs_drop(self, paths, dst, copy):
        """Вызывается при перетаскивании треков на альбом (с Ctrl — копирование)."""
        QTimer.singleShot(0, lambda: self.fs_transfer(paths, dst, not copy))

    def fs_transfer(self, paths, dst_dir, move):
        paths = [p for p in paths if os.path.isfile(p)]
        if not paths or not os.path.isdir(dst_dir):
            return
        res = fileops.transfer(paths, dst_dir, move, self._ask_conflict)
        if move and res['pairs']:
            self._apply_remap(fileops.make_remap(res['pairs']))
        msg = (tr('Перемещено: ') if move else tr('Скопировано: ')) + str(res['done'])
        if res['skipped']:
            msg += ' · ' + tr('Пропущено: ') + str(res['skipped'])
        if res['error']:
            msg += ' · ' + res['error']
        self._fs_finish(msg)

    def fs_delete(self, paths, album=False):
        paths = [p for p in paths if os.path.lexists(p)]
        if not paths:
            return
        if album:
            text = tr('Удалить альбом «{}» со всем содержимым? Он попадёт в Корзину, вернуть — Ctrl+Z.'
                      ).format(os.path.basename(paths[0].rstrip('\\/')))
        elif len(paths) == 1:
            text = tr('Удалить трек «{}»? Он попадёт в Корзину, вернуть — Ctrl+Z.').format(self.main.name_of(paths[0]))
        else:
            text = tr('Удалить треки ({})? Они попадут в Корзину, вернуть — Ctrl+Z.').format(len(paths))
        if not self._confirm(tr('Удалить?'), text, tr('Удалить')):
            return
        res = fileops.delete(paths)
        if not res['gone']:
            self._warn(tr('Не удалось: ') + os.path.basename(paths[0]))
            return
        self.main.forget_paths(lambda p: fileops.under(p, paths))
        if album and self.cur_dir and fileops.under(self.cur_dir, paths):
            self.cur_dir = os.path.dirname(paths[0])
        msg = tr('Удалено в Корзину: ') + str(len(paths))
        if not res['restorable']:
            msg += ' · ' + tr('вернуть через Ctrl+Z нельзя, ищи в Корзине Windows')
        self._fs_finish(msg)

    def fs_rename(self, path):
        if self.start_inline_rename(path):
            return
        isdir = os.path.isdir(path)
        base = os.path.basename(path.rstrip('\\/'))
        cur = base if isdir else os.path.splitext(base)[0]
        name, ok = QInputDialog.getText(self, tr('Переименовать'), tr('Новое имя:'), text=cur)
        if ok:
            self.fs_rename_commit(path, name)

    def fs_rename_commit(self, path, name):
        isdir = os.path.isdir(path)
        base = os.path.basename(path.rstrip('\\/'))
        cur = base if isdir else os.path.splitext(base)[0]
        name = (name or '').strip()
        if not name or name == cur:
            return True
        pairs, err = fileops.rename(path, name)
        if err:
            self._warn(err)
            return False
        if pairs:
            self._apply_remap(fileops.make_remap(pairs))
            self._fs_finish(tr('Переименовано'))
        return True

    def validate_new_album(self, parent, name):
        err = fileops.check_name(name)
        if err:
            return err
        path = os.path.join(parent, name.strip())
        if os.path.lexists(path):
            return tr('Такое имя уже есть')
        return ''

    def create_album_named(self, parent, name):
        path, err = fileops.make_dir(parent, name)
        if err:
            self._warn(err)
            return False
        self._fs_finish(tr('Альбом создан') + ': ' + name.strip())
        return True

    def link_album_folder(self, parent):
        src = QFileDialog.getExistingDirectory(self, tr('Привязать папку с ПК…'), os.path.expanduser('~'))
        if not src or not os.path.isdir(src):
            return False
        src = os.path.normpath(src)
        parts = [p for p in os.path.splitdrive(src)[1].strip('\\/').lower().split(os.sep) if p]
        sys_roots = {'windows', 'program files', 'program files (x86)', 'programdata',
                     'users', '$recycle.bin', 'system volume information'}
        if (os.path.dirname(src) == src or not parts
                or (len(parts) == 1 and parts[0] in sys_roots)
                or fileops.same_path(src, os.path.expanduser('~'))):
            self._warn(tr('Нельзя привязать диск целиком или системную папку'))
            return False
        if fileops.same_path(src, parent) or fileops.under(parent, [src]):
            self._warn(tr('Недопустимое имя'))
            return False
        if os.path.normcase(src) in {os.path.normcase(os.path.normpath(p)) for p in self.dirs}:
            self._warn(tr('Эта папка уже есть в библиотеке'))
            return False
        if self._is_huge_dir(src):
            if not self._confirm(
                    tr('Слишком большая папка'),
                    tr('В этой папке слишком много файлов или подпапок — загрузка может сильно тормозить. Всё равно привязать?'),
                    tr('Привязать')):
                return False
        pk = os.path.normcase(os.path.normpath(parent))
        self.main.linked_albums.setdefault(pk, []).append(src)
        self.main.save_state()
        self._fs_finish(tr('Папка привязана') + ': ' + (os.path.basename(src.rstrip('\\/')) or src))
        return True

    def _is_huge_dir(self, root, max_dirs=200, max_files=3000):
        nd = nf = 0
        stack = [root]
        while stack:
            cur = stack.pop()
            try:
                with os.scandir(cur) as it:
                    for e in it:
                        try:
                            if e.is_dir(follow_symlinks=False):
                                nd += 1
                                if nd > max_dirs:
                                    return True
                                stack.append(e.path)
                            else:
                                nf += 1
                                if nf > max_files:
                                    return True
                        except OSError:
                            pass
            except OSError:
                pass
        return False

    def set_cover(self, dpath):
        start = dpath if os.path.isdir(dpath) else ''
        f, _ = QFileDialog.getOpenFileName(self, tr('Обложка альбома'), start,
                                           tr('Изображения (*.jpg *.jpeg *.png *.gif)'))
        if not f:
            return
        if not QImageReader(f).canRead():
            self._warn(tr('Не удалось прочитать картинку'))
            return
        if fileops.existing_covers(dpath) and not self._confirm(
                tr('Заменить обложку?'), tr('У альбома уже есть обложка. Заменить её?'), tr('Заменить'),
                destructive=False):
            return
        dst, err = fileops.set_cover(dpath, f)
        if err:
            self._warn(err)
            return
        msg = tr('Обложка установлена')
        if dst.lower().endswith('.gif'):
            msg += ' · ' + tr('GIF двигается при наведении на альбом')
        self._fs_finish(msg)

    def fs_undo(self):
        res = fileops.undo()
        if res is None:
            self.main.statusBar().showMessage(tr('Нечего отменять'), 3000)
            return
        if res['remap']:
            self._apply_remap(fileops.make_remap(res['remap']))
        if res['removed']:
            self.main.forget_paths(lambda p: fileops.under(p, res['removed']))
        self.sel = set()
        self.main.reload_root()
        self.main.statusBar().showMessage(res['text'] + (' · ' + res['warn'] if res['warn'] else ''), 6000)

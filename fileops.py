# fileops.py — файловые операции PhPlayer: копирование, перенос, переименование, Корзина Windows и отмена (Ctrl+Z)
# Модуль без Qt: ничего не рисует, только работает с файлами. Диалоги и обновление экрана — в fs_ui.py.
import os
import re
import sys
import time
import shutil
import struct
import tempfile
import subprocess

from i18n import tr

LYR_DIR = 'txt'                                   # папка с текстами рядом с треком (как в main.py)
COVER_STEMS = ('cover', 'folder', 'front')
COVER_EXTS = ('.jpg', '.jpeg', '.png', '.gif')
UNDO_DIR = os.path.join(tempfile.gettempdir(), 'PhMP3_undo')
UNDO_MAX = 40
UNDO = []                                         # стек отмены (последняя операция — в конце)
_LOCAL = {}                                       # не-Windows: исходный путь -> где лежит в «корзине» приложения


# ---------------------------------------------------------------- мелочи
def key(p):
    return os.path.normcase(os.path.abspath(p))


def same_path(a, b):
    return key(a) == key(b)


def under(p, roots):
    """True, если p — это один из roots или лежит внутри одного из них."""
    pn = os.path.normcase(os.path.normpath(p))
    for r in roots:
        rn = os.path.normcase(os.path.normpath(r))
        if pn == rn or pn.startswith(rn + os.sep):
            return True
    return False


def lyrics_path(p):
    d, n = os.path.split(p)
    return os.path.join(d, LYR_DIR, os.path.splitext(n)[0] + '.txt')


def check_name(name):
    n = (name or '').strip()
    if (not n or n in ('.', '..') or n.endswith('.') or any(c in n for c in '<>:"/\\|?*')
            or any(ord(c) < 32 for c in n)):
        return tr('Недопустимое имя')
    return ''


def unique_path(path):
    if not os.path.lexists(path):
        return path
    if os.path.isdir(path):
        base, ext = path, ''
    else:
        base, ext = os.path.splitext(path)
    n = 2
    while os.path.lexists(f'{base} ({n}){ext}'):
        n += 1
    return f'{base} ({n}){ext}'


def make_remap(pairs):
    """Функция «старый путь -> новый путь» по списку пар (работает и для папок: меняет префикс)."""
    norm = [(os.path.normcase(os.path.normpath(a)), os.path.normpath(a), os.path.normpath(b)) for a, b in pairs]

    def fn(p):
        pn = os.path.normpath(p)
        pc = os.path.normcase(pn)
        for an, a, b in norm:
            if pc == an:
                return b
            if pc.startswith(an + os.sep):
                return b + pn[len(a):]
        return p
    return fn


def push(op):
    UNDO.append(op)
    del UNDO[:-UNDO_MAX]


def _rmdir_txt(d):
    """Пустую папку txt, которую мы сами создали, убираем (непустая останется)."""
    if os.path.basename(d).lower() == LYR_DIR:
        try:
            os.rmdir(d)
        except OSError:
            pass


# ---------------------------------------------------------------- Корзина
_SID = None


def _sid():
    global _SID
    if _SID is None:
        _SID = ''
        try:
            out = subprocess.run(['whoami', '/user', '/fo', 'csv', '/nh'], capture_output=True, text=True,
                                 timeout=8, creationflags=0x08000000).stdout
            m = re.search(r'S-1-[\d-]+', out)
            _SID = m.group(0) if m else ''
        except Exception:
            pass
    return _SID


def _recycle_win(paths):
    import ctypes
    from ctypes import wintypes
    attrs = {'_fields_': [('hwnd', wintypes.HWND), ('wFunc', wintypes.UINT), ('pFrom', ctypes.c_void_p),
                          ('pTo', ctypes.c_void_p), ('fFlags', ctypes.c_ushort),
                          ('fAnyOperationsAborted', wintypes.BOOL), ('hNameMappings', ctypes.c_void_p),
                          ('lpszProgressTitle', wintypes.LPCWSTR)]}
    if ctypes.sizeof(ctypes.c_void_p) == 4:
        attrs['_pack_'] = 1
    S = type('SHFILEOPSTRUCTW', (ctypes.Structure,), attrs)
    buf = ctypes.create_unicode_buffer('\0'.join(paths) + '\0\0')
    op = S()
    op.hwnd = None
    op.wFunc = 3                                   # FO_DELETE
    op.pFrom = ctypes.cast(buf, ctypes.c_void_p).value
    op.pTo = None
    # ALLOWUNDO (в Корзину) | WANTNUKEWARNING (предупредить, если Корзины нет и удалится навсегда) | SILENT
    op.fFlags = 0x0040 | 0x4000 | 0x0004
    rc = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    return rc == 0 and not op.fAnyOperationsAborted


def _recycle_local(paths):
    d = os.path.join(UNDO_DIR, 'trash', str(time.time_ns()))
    try:
        os.makedirs(d, exist_ok=True)
        for i, p in enumerate(paths):
            dst = os.path.join(d, f'{i}_{os.path.basename(p)}')
            shutil.move(p, dst)
            _LOCAL[key(p)] = dst
        return True
    except OSError:
        return False


def recycle(paths):
    """Отправляет файлы/папки в Корзину. Возвращает True, если всё ушло."""
    paths = [os.path.abspath(p) for p in paths if os.path.lexists(p)]
    if not paths:
        return True
    try:
        return _recycle_win(paths) if sys.platform == 'win32' else _recycle_local(paths)
    except Exception:
        return False


def _bin_scan(drive):
    """Читает служебные файлы $I... Корзины текущего пользователя: исходный путь -> (время, $I, $R)."""
    out = {}
    sid = _sid()
    if not drive or not sid:
        return out
    bin_dir = drive + '\\$Recycle.Bin\\' + sid
    try:
        names = os.listdir(bin_dir)
    except OSError:
        return out
    for n in names:
        if not n.upper().startswith('$I'):
            continue
        ip = os.path.join(bin_dir, n)
        rp = os.path.join(bin_dir, '$R' + n[2:])
        try:
            with open(ip, 'rb') as f:
                data = f.read()
            ver = struct.unpack_from('<q', data, 0)[0]
            when = struct.unpack_from('<q', data, 16)[0]
            if ver == 2:
                ln = struct.unpack_from('<i', data, 24)[0]
                orig = data[28:28 + ln * 2].decode('utf-16-le')
            else:
                orig = data[24:24 + 520].decode('utf-16-le')
            orig = orig.split('\0')[0]
        except Exception:
            continue
        if not orig or not os.path.lexists(rp):
            continue
        k = key(orig)
        if k not in out or when > out[k][0]:
            out[k] = (when, ip, rp)
    return out


def restore_many(paths):
    """Достаёт файлы из Корзины на прежние места. Возвращает список тех, что вернуть не удалось."""
    failed, scans = [], {}
    for p in paths:
        ok = False
        try:
            if os.path.lexists(p):
                failed.append(p)
                continue
            if sys.platform == 'win32':
                drv = os.path.splitdrive(os.path.abspath(p))[0].upper()
                if drv not in scans:
                    scans[drv] = _bin_scan(drv)
                e = scans[drv].get(key(p))
                src = e[2] if e else None
            else:
                e = None
                src = _LOCAL.pop(key(p), None)
            if src and os.path.lexists(src):
                os.makedirs(os.path.dirname(p), exist_ok=True)
                shutil.move(src, p)
                if e:
                    try:
                        os.remove(e[1])
                    except OSError:
                        pass
                ok = True
        except OSError:
            ok = False
        if not ok:
            failed.append(p)
    return failed


def in_bin(paths):
    """Какие из недавно удалённых путей нашлись в Корзине (значит, их можно вернуть)."""
    if sys.platform != 'win32':
        return [p for p in paths if key(p) in _LOCAL]
    scans, out = {}, []
    for p in paths:
        drv = os.path.splitdrive(os.path.abspath(p))[0].upper()
        if drv not in scans:
            scans[drv] = _bin_scan(drv)
        if key(p) in scans[drv]:
            out.append(p)
    return out


# ---------------------------------------------------------------- перенос и копирование
def _companions(src, dst):
    ls = lyrics_path(src)
    return [(ls, lyrics_path(dst))] if os.path.isfile(ls) else []


def transfer(paths, dst_dir, move, ask=None):
    """Копирует или переносит треки (вместе с их текстами) в dst_dir.
    ask(имя) -> ('replace'|'both'|'skip', для_всех) или None (отмена) — вызывается при совпадении имён.
    Возвращает dict(pairs=[(было, стало)], done=N, skipped=N, error='')."""
    pairs, trashed = [], []
    done = skipped = 0
    always, err = None, ''
    for src in paths:
        if not os.path.isfile(src):
            skipped += 1
            continue
        dst = os.path.join(dst_dir, os.path.basename(src))
        same = same_path(src, dst)
        if same and move:
            skipped += 1
            continue
        if same or os.path.lexists(dst):
            if same:
                choice = 'both'
            elif always:
                choice = always
            else:
                r = ask(os.path.basename(src)) if ask else ('both', False)
                if r is None:
                    break
                choice = r[0]
                if r[1]:
                    always = choice
            if choice == 'skip':
                skipped += 1
                continue
            if choice == 'replace':
                olds = [dst] + ([lyrics_path(dst)] if os.path.isfile(lyrics_path(dst)) else [])
                if not recycle(olds):
                    err = tr('Не удалось: ') + os.path.basename(dst)
                    skipped += 1
                    continue
                trashed += olds
            else:
                dst = unique_path(dst)
        item = [(src, dst)] + _companions(src, dst)
        first = True
        try:
            for a, b in item:
                os.makedirs(os.path.dirname(b), exist_ok=True)
                if os.path.lexists(b) and not same_path(a, b):
                    recycle([b])
                    trashed.append(b)
                if move:
                    shutil.move(a, b)
                else:
                    shutil.copy2(a, b)
                pairs.append((a, b))
                if first:
                    done += 1
                    first = False
        except OSError as ex:
            err = str(ex)
            break
    if pairs:
        push({'kind': 'move' if move else 'copy', 'pairs': pairs, 'trashed': trashed})
    return {'pairs': pairs, 'done': done, 'skipped': skipped, 'error': err}


# ---------------------------------------------------------------- переименование, новая папка
def rename(src, new_name):
    """Переименовывает трек (расширение и файл текста — вместе с ним) или папку. Возвращает (пары, ошибка)."""
    err = check_name(new_name)
    if err:
        return None, err
    new_name = new_name.strip()
    d, old = os.path.split(src)
    if os.path.isdir(src):
        dst = os.path.join(d, new_name)
        item = [(src, dst)]
    else:
        ext = os.path.splitext(old)[1]
        if ext and new_name.lower().endswith(ext.lower()):
            new_name = new_name[:-len(ext)].rstrip()
            if check_name(new_name):
                return None, tr('Недопустимое имя')
        dst = os.path.join(d, new_name + ext)
        item = [(src, dst)] + _companions(src, dst)
    if src == dst:
        return [], ''
    if os.path.lexists(dst) and not same_path(src, dst):
        return None, tr('Такое имя уже есть')
    done = []
    try:
        for a, b in item:
            os.rename(a, b)
            done.append((a, b))
    except OSError as ex:
        for a, b in reversed(done):
            try:
                os.rename(b, a)
            except OSError:
                pass
        return None, str(ex)
    push({'kind': 'rename', 'pairs': done, 'trashed': []})
    return done, ''


def make_dir(parent, name):
    err = check_name(name)
    if err:
        return None, err
    path = os.path.join(parent, name.strip())
    if os.path.lexists(path):
        return None, tr('Такое имя уже есть')
    try:
        os.mkdir(path)
    except OSError as ex:
        return None, str(ex)
    push({'kind': 'mkdir', 'path': path})
    return path, ''


# ---------------------------------------------------------------- удаление в Корзину
def delete(paths):
    """Треки (вместе с текстами) и папки — в Корзину. Возвращает dict(gone=[...], restorable=bool)."""
    allp = []
    for p in paths:
        allp.append(p)
        if os.path.isfile(p) and os.path.isfile(lyrics_path(p)):
            allp.append(lyrics_path(p))
    recycle(allp)
    gone = [p for p in allp if not os.path.lexists(p)]
    can = in_bin(gone) if gone else []
    if can:
        push({'kind': 'delete', 'paths': can})
    return {'gone': gone, 'restorable': len(can) == len(gone)}


# ---------------------------------------------------------------- обложка альбома
def existing_covers(album):
    out = []
    try:
        names = os.listdir(album)
    except OSError:
        return out
    for n in names:
        stem, ext = os.path.splitext(n)
        if stem.lower() in COVER_STEMS and ext.lower() in COVER_EXTS and os.path.isfile(os.path.join(album, n)):
            out.append(os.path.join(album, n))
    return out


def set_cover(album, image):
    """Кладёт картинку в папку альбома как cover.jpg / cover.png / cover.gif. Прежние обложки сохраняются для отмены."""
    ext = os.path.splitext(image)[1].lower()
    ext = '.jpg' if ext == '.jpeg' else ext
    if ext not in ('.jpg', '.png', '.gif'):
        return None, tr('Не удалось прочитать картинку')
    bdir = os.path.join(UNDO_DIR, 'covers', str(time.time_ns()))
    moved = []
    dst = os.path.join(album, 'cover' + ext)
    try:
        os.makedirs(bdir, exist_ok=True)
        tmp = os.path.join(bdir, '_new' + ext)
        shutil.copy2(image, tmp)                    # сначала копия: вдруг выбрана уже лежащая в альбоме обложка
        for o in existing_covers(album):
            b = os.path.join(bdir, os.path.basename(o))
            shutil.move(o, b)
            moved.append((o, b))
        shutil.move(tmp, dst)
    except OSError as ex:
        for o, b in moved:
            try:
                shutil.move(b, o)
            except OSError:
                pass
        return None, str(ex)
    push({'kind': 'cover', 'new': dst, 'moved': moved})
    return dst, ''


# ---------------------------------------------------------------- отмена
def undo():
    """Отменяет последнюю операцию. Возвращает dict(text, warn, remap=[(было, стало)], removed=[пути]) или None."""
    if not UNDO:
        return None
    op = UNDO.pop()
    k = op['kind']
    res = {'text': '', 'warn': '', 'remap': [], 'removed': []}
    bad = 0
    if k in ('move', 'rename'):
        for a, b in reversed(op['pairs']):
            try:
                if os.path.lexists(b) and not os.path.lexists(a):
                    os.makedirs(os.path.dirname(a), exist_ok=True)
                    shutil.move(b, a)
                    res['remap'].append((b, a))
                else:
                    bad += 1
            except OSError:
                bad += 1
            _rmdir_txt(os.path.dirname(b))
        bad += len(restore_many(op.get('trashed', [])))
        res['text'] = tr('Отменено: переименование') if k == 'rename' else tr('Отменено: перемещение')
    elif k == 'copy':
        made = [b for a, b in op['pairs'] if os.path.lexists(b)]
        for b in made:                              # это наши же свежие копии — удаляем сразу, без Корзины
            try:
                os.remove(b)
            except OSError:
                bad += 1
        res['removed'] = made
        for a, b in op['pairs']:
            _rmdir_txt(os.path.dirname(b))
        bad += len(restore_many(op.get('trashed', [])))
        res['text'] = tr('Отменено: копирование')
    elif k == 'delete':
        bad += len(restore_many(op['paths']))
        res['text'] = tr('Отменено: удаление')
    elif k == 'mkdir':
        try:
            os.rmdir(op['path'])
            res['removed'] = [op['path']]
        except OSError:
            res['warn'] = tr('Папка не пустая, оставлена')
        res['text'] = tr('Отменено: создание альбома')
    elif k == 'cover':
        try:
            if os.path.lexists(op['new']):
                os.remove(op['new'])
            for o, b in op['moved']:
                if os.path.lexists(b) and not os.path.lexists(o):
                    shutil.move(b, o)
        except OSError:
            bad += 1
        res['text'] = tr('Отменено: смена обложки')
    if bad:
        res['warn'] = tr('Не всё удалось вернуть. Файлы могут лежать в Корзине Windows')
    return res

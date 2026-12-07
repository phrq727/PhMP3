# i18n.py — переводы PhPlayer (английский по умолчанию, русский — в настройках)
# Ключ перевода = русский исходный текст, поэтому в коде пишем tr('Русский текст').
import json
import os

STATE_FILE = os.path.join(os.environ.get('APPDATA', os.path.expanduser('~')), 'PhMP3', 'state.json')


def _read_lang():
    try:
        with open(STATE_FILE, encoding='utf-8') as f:
            v = json.load(f).get('lang', 'en')
    except Exception:
        v = 'en'
    return v if v in ('en', 'ru') else 'en'


LANG = _read_lang()

HELP_RU = (
    'Пробел — играть / пауза\nCtrl+← / Ctrl+→ — предыдущий / следующий\n'
    'Shift+← / Shift+→ — перемотка ±5 с\nCtrl+↑ / Ctrl+↓ — громкость\n'
    'Ctrl+S — перемешать\nCtrl+R — повтор (выкл / трек / альбом)\n'
    'Ctrl+L — в избранное\nCtrl+M — мини-режим\nCtrl+F — поиск\nCtrl+O — выбрать папку\n'
    'F5 — обновить папку\nCtrl++ / Ctrl+- / Ctrl+0 — масштаб папок\n'
    'Кнопка «Назад» на мышке — назад по папкам\n'
    'Двойной клик по названию трека вверху — показать файл в папке\n\n'
    'Медиаклавиши клавиатуры работают и когда окно не в фокусе.'
)

EN = {
    # --- навигация и подсказки
    'Плеер': 'Player',
    'Библиотека': 'Library',
    'Избранное': 'Favorites',
    'Популярное': 'Most played',
    'Настройки': 'Settings',
    'Текст песни': 'Lyrics',
    'Очередь': 'Queue',
    'Эквалайзер': 'Equalizer',
    'Поиск (Ctrl+F)': 'Search (Ctrl+F)',
    'Обновить папку (F5)': 'Refresh folder (F5)',
    'Выключить / включить звук': 'Mute / unmute',
    'Предыдущий (Ctrl+←)': 'Previous (Ctrl+←)',
    'Играть / пауза (Пробел)': 'Play / pause (Space)',
    'Следующий (Ctrl+→)': 'Next (Ctrl+→)',
    'Перемешать (Ctrl+S)': 'Shuffle (Ctrl+S)',
    'Повтор (Ctrl+R): выкл / трек / альбом': 'Repeat (Ctrl+R): off / track / album',
    'В избранное (Ctrl+L)': 'Favorite (Ctrl+L)',
    'Режим фокуса (F11)': 'Focus mode (F11)',
    'Мини-режим (Ctrl+M)': 'Mini mode (Ctrl+M)',
    'Закрыть (Esc)': 'Close (Esc)',
    'Открыть / скрыть «Плеер»': 'Open / hide the Player',
    'В корень библиотеки': 'Go to library root',
    # --- экраны
    'Выбери папку с музыкой': 'Choose a music folder',
    'Выбери папку и трек': 'Choose a folder and a track',
    'Выбрать папку': 'Choose folder',
    'Плейлист': 'Playlists',
    'Треки': 'Tracks',
    'Назад': 'Back',
    'Играть': 'Play',
    'Вперемешку': 'Shuffle',
    'Играть следующим': 'Play next',
    'В избранное / убрать': 'Favorite / unfavorite',
    # --- боковая панель
    'Текста для этого трека нет': 'No lyrics for this track',
    'Очистить очередь': 'Clear queue',
    'Включить': 'Enable',
    'Убрать из очереди': 'Remove from queue',
    'Поставить первым': 'Move to top',
    'Добавить в очередь': 'Add to queue',
    'ДАЛЬШЕ В ОЧЕРЕДИ': 'UP NEXT IN QUEUE',
    'ДАЛЕЕ В СПИСКЕ': 'NEXT IN LIST',
    'Очередь пуста': 'Queue is empty',
    'Плоский': 'Flat',
    'Бас +': 'Bass +',
    'Вокал': 'Vocal',
    'Высокие +': 'Treble +',
    'Рок': 'Rock',
    # --- поиск
    'Поиск по папкам и трекам…': 'Search folders and tracks…',
    'по текстам': 'in lyrics',
    '   —   папка': '   —   folder',
    # --- настройки
    'Выбрать папку (Ctrl+O)': 'Choose folder (Ctrl+O)',
    'Шрифт': 'Font',
    "По умолчанию (Mom's Typewriter)": "Default (Mom's Typewriter)",
    'Выбрать шрифт…': 'Choose font…',
    'Оформление': 'Appearance',
    'Визуальный шум, зерно и потёртости': 'Visual noise, grain and wear',
    'Пластинка (винил) на экране «Плеер»': 'Vinyl record on the Player screen',
    'Включать видео сразу кассетой': 'Play videos as cassette automatically',
    'Начинать видео сначала при переключении на кассету': 'Restart video from the beginning when switching to cassette',
    'Начинать трек сначала при переключении на пластинку': 'Restart track from the beginning when switching to vinyl',
    'Экран телевизора:': 'TV screen aspect:',
    'Создать пустую папку…': 'Create empty folder…',
    'Привязать папку с ПК…': 'Link folder from PC…',
    'Пустая папка': 'Empty folder',
    'Привязать папку': 'Link folder',
    'Название…': 'Name…',
    'Создать': 'Create',
    'Отвязать от программы': 'Unlink from app',
    'Папка привязана': 'Folder linked',
    'Папка отвязана': 'Folder unlinked',
    'Эта папка уже есть в библиотеке': 'This folder is already in the library',
    'Нельзя привязать диск целиком или системную папку': 'Cannot link an entire drive or a system folder',
    'Слишком большая папка': 'Folder is too large',
    'В этой папке слишком много файлов или подпапок — загрузка может сильно тормозить. Всё равно привязать?': 'This folder contains a lot of files or subfolders — loading may be very slow. Link it anyway?',
    'Привязать': 'Link',
    'Масштаб папок (Ctrl+ / Ctrl− / Ctrl+0):': 'Folder size (Ctrl+ / Ctrl− / Ctrl+0):',
    'Сброс': 'Reset',
    'Звук': 'Audio',
    'Аналоговый звук (винил, шум ленты и кассета)': 'Analog sound (vinyl, tape hiss & cassette)',
    'Устройство вывода:': 'Output device:',
    'По умолчанию (система)': 'System default',
    'Интерфейс и управление': 'Interface and controls',
    'Горячие клавиши': 'Keyboard shortcuts',
    'Папка: ': 'Folder: ',
    'Папка не выбрана': 'No folder selected',
    'Текущий шрифт: ': 'Current font: ',
    'Язык': 'Language',
    'Приложение перезапустится, чтобы применить язык': 'The app will restart to apply the language',
    # --- альбомы, обложки, копирование / перенос / удаление
    'Новый альбом': 'New album',
    'Новый альбом…': 'New album…',
    'Название альбома:': 'Album name:',
    'Альбом создан': 'Album created',
    'Выбрать': 'Select',
    'Открыть': 'Open',
    'Удалить': 'Delete',
    'Удалить?': 'Delete?',
    'Заменить': 'Replace',
    'Оставить оба': 'Keep both',
    'Пропустить': 'Skip',
    'Для всех остальных': 'Apply to all remaining',
    'Файл уже есть': 'File already exists',
    'В этой папке уже есть файл: ': 'This folder already has a file: ',
    'Копировать в альбом…': 'Copy to album…',
    'Переместить в альбом…': 'Move to album…',
    'Копировать в альбом': 'Copy to album',
    'Переместить в альбом': 'Move to album',
    'Переименовать…': 'Rename…',
    'Переименовать': 'Rename',
    'Новое имя:': 'New name:',
    'Переименовано': 'Renamed',
    'Перемещено: ': 'Moved: ',
    'Скопировано: ': 'Copied: ',
    'Пропущено: ': 'Skipped: ',
    'Удалить трек «{}»? Он попадёт в Корзину, вернуть — Ctrl+Z.': 'Delete the track “{}”? It goes to the Recycle Bin, Ctrl+Z brings it back.',
    'Удалить треки ({})? Они попадут в Корзину, вернуть — Ctrl+Z.': 'Delete {} tracks? They go to the Recycle Bin, Ctrl+Z brings them back.',
    'Удалить альбом «{}» со всем содержимым? Он попадёт в Корзину, вернуть — Ctrl+Z.': 'Delete the album “{}” with everything in it? It goes to the Recycle Bin, Ctrl+Z brings it back.',
    'Удалено в Корзину: ': 'Moved to Recycle Bin: ',
    'вернуть через Ctrl+Z нельзя, ищи в Корзине Windows': 'Ctrl+Z cannot restore this, look in the Windows Recycle Bin',
    'Выбрать обложку…': 'Set cover…',
    'Обложка альбома': 'Album cover',
    'Изображения (*.jpg *.jpeg *.png *.gif)': 'Images (*.jpg *.jpeg *.png *.gif)',
    'Заменить обложку?': 'Replace the cover?',
    'У альбома уже есть обложка. Заменить её?': 'This album already has a cover. Replace it?',
    'Обложка установлена': 'Cover set',
    'GIF двигается при наведении на альбом': 'the GIF plays while you hover the album',
    'Не удалось прочитать картинку': 'Could not read the image',
    'Недопустимое имя': 'Invalid name',
    'Такое имя уже есть': 'That name already exists',
    'Не удалось: ': 'Failed: ',
    'Нечего отменять': 'Nothing to undo',
    'Отменено: перемещение': 'Undone: move',
    'Отменено: переименование': 'Undone: rename',
    'Отменено: копирование': 'Undone: copy',
    'Отменено: удаление': 'Undone: delete',
    'Отменено: создание альбома': 'Undone: album creation',
    'Отменено: смена обложки': 'Undone: cover change',
    'Папка не пустая, оставлена': 'Folder is not empty, kept',
    'Не всё удалось вернуть. Файлы могут лежать в Корзине Windows': 'Not everything could be restored. The files may still be in the Windows Recycle Bin',
    # --- сообщения и диалоги (main.py)
    'Не удалось загрузить файл шрифта': 'Could not load the font file',
    'Выбрать из установленных…': 'Choose from installed…',
    'Загрузить файл шрифта (.ttf / .otf)…': 'Load a font file (.ttf / .otf)…',
    'Системный (Segoe UI)': 'System (Segoe UI)',
    'Шрифт интерфейса': 'Interface font',
    'Файл шрифта': 'Font file',
    'Шрифты (*.ttf *.otf)': 'Fonts (*.ttf *.otf)',
    'Папка с музыкой': 'Music folder',
    'Папка обновлена': 'Folder refreshed',
    'Не удалось открыть: ': 'Could not open: ',
    'файл не найден': 'file not found',
    'файл не поддерживается или повреждён': 'unsupported or damaged file',
    'Папка с музыкой не найдена: ': 'Music folder not found: ',
    'Файл не найден: ': 'File not found: ',
    'Не удалось открыть папку': 'Could not open the folder',
    'Неподдерживаемый файл': 'Unsupported file',
    'Звуковое устройство восстановлено': 'Audio device restored',
    'Нет доступа к звуковому устройству': 'Cannot access the audio device',
    'Не удалось открыть звуковое устройство. Проверь, что оно подключено — плеер будет пробовать снова.':
    'Could not open the audio device. Check that it is connected — the player will keep trying.',
    'Вы можете вставить текст': 'You can paste lyrics',
    'Править текст': 'Edit lyrics',
    'Редактирование текста': 'Editing lyrics',
    'Вставь текст песни сюда…': 'Paste the lyrics here…',
    'Вставить из буфера': 'Paste from clipboard',
    'Искать в интернете': 'Search the web',
    'Отмена': 'Cancel',
    'Сохранить (Ctrl+S)': 'Save (Ctrl+S)',
    'текст песни': 'lyrics',
    'Не сохранять изменения?': 'Discard changes?',
    'Есть несохранённые правки. Выйти без сохранения?': 'You have unsaved changes. Leave without saving?',
    'Выйти без сохранения': 'Discard',
    'Продолжить правку': 'Keep editing',
    'Текст сохранён': 'Lyrics saved',
    'Текст удалён': 'Lyrics deleted',
    'Не удалось сохранить текст: ': 'Could not save lyrics: ',
    'Воспроизведение': 'Playback',
    'Окно и режимы': 'Window & modes',
    'Библиотека и файлы': 'Library & files',
    'Мышь и плеер': 'Mouse & player',
    'Пробел': 'Space',
    'Играть / пауза': 'Play / pause',
    'Предыдущий / следующий': 'Previous / next',
    'Перемотка ±5 с': 'Seek ±5 s',
    'Громкость': 'Volume',
    'Перемешать': 'Shuffle',
    'Повтор (выкл / трек / альбом)': 'Repeat (off / track / album)',
    'В избранное': 'Favorite',
    'Поиск': 'Search',
    'Режим фокуса': 'Focus mode',
    'Мини-режим': 'Mini mode',
    'Закрыть панель / назад': 'Close panel / back',
    'Назад по папкам': 'Back through folders',
    'Обновить библиотеку': 'Refresh library',
    'Масштаб папок': 'Folder scale',
    'Выделить все треки': 'Select all tracks',
    'Переименовать трек': 'Rename track',
    'Удалить в Корзину': 'Move to Recycle Bin',
    'Отменить действие с файлами': 'Undo file action',
    'Кнопка «Назад»': 'Mouse Back',
    '2× клик по названию': '2× click title',
    'Показать файл в папке': 'Reveal file in folder',
    'Колесо мыши': 'Mouse wheel',
    'Громкость (плеер / верх)': 'Volume (player / top bar)',
    'Трек → альбом': 'Drag track → album',
    'Перенести (+ Ctrl — копия)': 'Move (+ Ctrl to copy)',
    'Альбом → альбом': 'Drag album → album',
    'Поменять альбомы местами': 'Reorder albums',
    'Тянуть пластинку': 'Drag vinyl',
    'Скретч (в режиме винила)': 'Scratch (vinyl mode)',
    '2× клик по фейдеру': '2× click fader',
    'Сбросить скорость в 0%': 'Reset pitch to 0%',
    'Медиаклавиши клавиатуры работают и когда окно не в фокусе.': 'Keyboard media keys work even when the window is not focused.',
    'Режим видео: обычные аудиофайлы игнорируются': 'Video mode: audio-only tracks are ignored',
    'Для видео нужен пакет PyAV (pip install av)': 'Video playback requires PyAV (pip install av)',
    # Популярное и звук
    'Популярное': 'Most played',
    'Звук': 'Audio',
    'Аналоговый звук (винил и шум ленты)': 'Analog sound (vinyl & tape hiss)',
    'Пластинка без сглаживания и ограничения скорости': 'Vinyl without smoothing or speed limit',
    'Аналоговый звук (винил, шум ленты и кассета)': 'Analog sound (vinyl, tape hiss & cassette)',
    'Устройство вывода:': 'Output device:',
    'По умолчанию (система)': 'System default',
    'Звуковое устройство восстановлено': 'Audio device restored',
    'Нет доступа к звуковому устройству': 'Audio output device unavailable',

    # VHS и пластинка
    'Включать видео сразу кассетой': 'Play videos as cassette automatically',
    'Начинать видео сначала при переключении на кассету': 'Restart video from the beginning when switching to cassette',
    'Начинать трек сначала при переключении на пластинку': 'Restart track from the beginning when switching to vinyl',
    'Экран телевизора:': 'TV screen:',

    # Плитка нового альбома и привязка папок
    'Новый альбом': 'New album',
    'Пустая папка': 'Empty folder',
    'Привязать папку': 'Link folder',
    'Создать пустую папку…': 'Create empty folder…',
    'Привязать папку с ПК…': 'Link folder from PC…',
    'Название…': 'Name…',
    'Создать': 'Create',
    'Привязать': 'Link',
    'Альбом создан': 'Album created',
    'Папка привязана': 'Folder linked',
    'Папка отвязана': 'Folder unlinked',
    'Отвязать папку': 'Unlink folder',
    'Эта папка уже есть в библиотеке': 'This folder is already in the library',
    'Такое имя уже есть': 'This name already exists',
    'Нельзя привязать диск целиком или системную папку': 'Cannot link an entire drive or a system folder',
    'Слишком большая папка': 'Folder is too large',
    'В этой папке слишком много файлов или подпапок — загрузка может сильно тормозить. Всё равно привязать?': 'This folder contains a lot of files or subfolders — loading may be very slow. Link it anyway?',
    
    HELP_RU: (
        'Space — play / pause\nCtrl+← / Ctrl+→ — previous / next\n'
        'Shift+← / Shift+→ — seek ±5 s\nCtrl+↑ / Ctrl+↓ — volume\n'
        'Ctrl+S — shuffle\nCtrl+R — repeat (off / track / album)\n'
        'Ctrl+L — favorite\nCtrl+M — mini mode\nCtrl+F — search\nCtrl+O — choose folder\n'
        'F5 — refresh folder\nCtrl++ / Ctrl+- / Ctrl+0 — folder size\n'
        'Mouse "Back" button — go back through folders\n'
        'Double-click the track title at the top — show the file in its folder\n\n'
        'Keyboard media keys work even when the window is not focused.'
    ),
}


def tr(s):
    """Русский исходник -> текущий язык (если перевода нет, вернёт как есть)."""
    if LANG == 'en':
        return EN.get(s, s)
    return s

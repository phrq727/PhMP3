# smtc.py — регистрация PhPlayer как медиаплеера Windows (громкость/экран блокировки, медиа-клавиши)
# Нужны пакеты: pip install winrt-runtime winrt-Windows.Media winrt-Windows.Media.Playback winrt-Windows.Foundation winrt-Windows.Foundation.Collections winrt-Windows.Storage.Streams
# Если пакетов нет или это не Windows — модуль молча ничего не делает.
import sys
import os
import tempfile
from datetime import timedelta

APP_ID = 'PhPlayer.PhMP3'


def set_app_id():
    """Вызвать до создания окон: имя приложения в панели громкости Windows."""
    if sys.platform != 'win32':
        return
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except Exception:
        pass


class Smtc:
    def __init__(self, on_button):
        """on_button(name) — name: play / pause / next / prev / stop; вызывается из потока Windows."""
        self.ok = False
        self._cb = on_button
        self._cover = os.path.join(tempfile.gettempdir(), 'phmp3_smtc_cover.png')
        if sys.platform != 'win32':
            return
        try:
            from winrt.windows.media.playback import MediaPlayer
            from winrt.windows.media import MediaPlaybackType, MediaPlaybackStatus, SystemMediaTransportControlsButton as B
            self._St, self._Type, self._B = MediaPlaybackStatus, MediaPlaybackType, B
            self.mp = MediaPlayer()
            self.mp.command_manager.is_enabled = False     # без этого MediaPlayer сам перехватывает кнопки
            self.sm = self.mp.system_media_transport_controls
            self.sm.is_enabled = True
            for a in ('is_play_enabled', 'is_pause_enabled', 'is_next_enabled', 'is_previous_enabled', 'is_stop_enabled'):
                setattr(self.sm, a, True)
            self.sm.add_button_pressed(self._pressed)
            self.ok = True
        except Exception:
            self.ok = False

    def _pressed(self, sender, args):
        try:
            B = self._B
            name = {B.PLAY: 'play', B.PAUSE: 'pause', B.NEXT: 'next',
                    B.PREVIOUS: 'prev', B.STOP: 'stop'}.get(args.button)
            if name:
                self._cb(name)
        except Exception:
            pass

    def set_track(self, title, artist, album, pixmap=None):
        if not self.ok:
            return
        try:
            du = self.sm.display_updater
            du.type = self._Type.MUSIC
            du.music_properties.title = title or ''
            du.music_properties.artist = artist or ''
            du.music_properties.album_title = album or ''
            if pixmap is not None and not pixmap.isNull() and pixmap.save(self._cover, 'PNG'):
                from winrt.windows.foundation import Uri
                from winrt.windows.storage.streams import RandomAccessStreamReference
                uri = Uri('file:///' + self._cover.replace('\\', '/'))
                du.thumbnail = RandomAccessStreamReference.create_from_uri(uri)
            du.update()
        except Exception:
            pass

    def set_state(self, playing, has_track, pos=0.0, dur=0.0):
        if not self.ok:
            return
        try:
            St = self._St
            self.sm.playback_status = (St.PLAYING if playing else St.PAUSED) if has_track else St.STOPPED
            if has_track and dur > 0:
                from winrt.windows.media import SystemMediaTransportControlsTimelineProperties as TP
                tp = TP()
                tp.start_time = timedelta(0)
                tp.min_seek_time = timedelta(0)
                tp.end_time = timedelta(seconds=dur)
                tp.max_seek_time = timedelta(seconds=dur)
                tp.position = timedelta(seconds=max(0.0, min(pos, dur)))
                self.sm.update_timeline_properties(tp)
        except Exception:
            pass

    def close(self):
        try:
            if self.ok:
                self.sm.is_enabled = False
                self.mp.close()
        except Exception:
            pass

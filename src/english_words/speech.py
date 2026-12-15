"""Pronunciation engine: authentic Oxford UK/US studio audio with local cache & offline TTS fallback."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from typing import Callable

from . import phonetics as phon_mod

ACCENT_VOICE_MAP = {
    "uk": "Daniel",
    "us": "Samantha",
    "vi": "Linh",
}
BASE_WPM = 175
DEFAULT_AUDIO_CACHE_DIR = Path.home() / ".english_words_audio_cache"


class SpeechEngine:
    """Thread-safe pronunciation player supporting Oxford UK/US MP3s and offline TTS."""

    def __init__(self, cache_dir: str | Path = DEFAULT_AUDIO_CACHE_DIR) -> None:
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[bytes] | None = None
        self._play_id: int = 0
        self.cache_dir = Path(cache_dir)
        self._url_cache: dict[str, dict[str, str]] = {}

        self._afplay_path = shutil.which("afplay") if sys.platform == "darwin" else None
        self._ffplay_path = shutil.which("ffplay")
        self._mpg123_path = shutil.which("mpg123")
        self._say_path = shutil.which("say") if sys.platform == "darwin" else None
        self._espeak_path = shutil.which("espeak-ng") or shutil.which("espeak")
        self._available_voices: set[str] | None = None

    def _has_mp3_player(self) -> bool:
        return bool(self._afplay_path or self._ffplay_path or self._mpg123_path)

    def _discover_macos_voices(self) -> set[str]:
        if self._available_voices is not None:
            return self._available_voices
        voices: set[str] = set()
        if not self._say_path:
            self._available_voices = voices
            return voices
        try:
            res = subprocess.run(
                [self._say_path, "-v", "?"],
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )
            for line in res.stdout.splitlines():
                match = re.match(r"^(.+?)\s+(?:en_|vi_|[a-z]{2}_[A-Z]{2})", line)
                if match:
                    raw_name = match.group(1).strip()
                    voices.add(raw_name)
                    base_name = raw_name.split("(", 1)[0].strip()
                    if base_name:
                        voices.add(base_name)
        except (OSError, subprocess.SubprocessError):
            pass
        self._available_voices = voices
        return voices

    def is_available(self) -> bool:
        if self._has_mp3_player() or self._say_path or self._espeak_path:
            return True
        try:
            import pyttsx3  # noqa: F401
            return True
        except ImportError:
            return False

    def get_cached_audio_path(self, text: str, accent: str) -> Path:
        """Return the local cache path for a word/phrase and accent (`uk` or `us`)."""
        slug = re.sub(r"[^a-z0-9_-]+", "-", text.strip().lower()).strip("-") or "word"
        return self.cache_dir / accent.lower() / f"{slug}.mp3"

    def build_afplay_command(self, audio_path: str | Path, speed: float = 1.0) -> list[str]:
        """Construct the macOS `afplay` command with playback speed."""
        afplay_bin = self._afplay_path or "/usr/bin/afplay"
        rate = max(0.5, min(2.0, float(speed)))
        return [afplay_bin, "-r", f"{rate:.2f}", "-q", "1", str(audio_path)]

    def build_say_command(
        self,
        text: str,
        accent: str = "us",
        speed: float = 1.0,
        available_voices: set[str] | None = None,
    ) -> list[str]:
        """Construct the macOS `say` command for the requested accent and speed."""
        say_bin = self._say_path or "/usr/bin/say"
        rate = max(90, min(360, int(round(BASE_WPM * speed))))
        cmd = [say_bin]
        preferred_voice = ACCENT_VOICE_MAP.get(accent.lower())
        voices = available_voices if available_voices is not None else self._discover_macos_voices()
        if preferred_voice and (not voices or preferred_voice in voices):
            cmd.extend(["-v", preferred_voice])
        cmd.extend(["-r", str(rate), text])
        return cmd

    def stop(self) -> None:
        """Stop any currently playing pronunciation and cancel pending playback."""
        with self._lock:
            self._play_id += 1
            proc = self._proc
            self._proc = None
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=0.5)
            except (OSError, subprocess.SubprocessError):
                try:
                    proc.kill()
                except OSError:
                    pass

    def _is_current(self, play_id: int) -> bool:
        with self._lock:
            return self._play_id == play_id

    def speak(
        self,
        text: str,
        accent: str = "us",
        speed: float = 1.0,
        prefer_oxford: bool = True,
        on_status: Callable[[str], None] | None = None,
        on_done: Callable[[bool, str], None] | None = None,
    ) -> bool:
        """Speak `text` asynchronously using Oxford studio MP3 (if enabled) or offline TTS.

        `on_status` receives one of: `"oxford_cache"`, `"loading_oxford"`, `"oxford"`, `"tts"`.
        """
        cleaned = re.sub(r"\s+", " ", text.strip())
        if not cleaned or not self.is_available():
            return False

        norm_accent = accent.lower()
        self.stop()
        with self._lock:
            my_id = self._play_id

        def _notify_status(status: str) -> None:
            if on_status is not None and self._is_current(my_id):
                on_status(status)

        def _worker() -> None:
            ok = True
            err_msg = ""
            try:
                played_oxford = False
                if prefer_oxford and norm_accent in ("uk", "us") and self._has_mp3_player():
                    played_oxford = self._try_play_oxford(
                        cleaned, norm_accent, speed, my_id, _notify_status
                    )

                if not played_oxford and self._is_current(my_id):
                    _notify_status("tts")
                    self._play_tts(cleaned, norm_accent, speed, my_id)
            except Exception as exc:  # pragma: no cover - defensive fallback
                ok = False
                err_msg = str(exc)
            finally:
                if on_done is not None:
                    on_done(ok, err_msg)

        thread = threading.Thread(target=_worker, daemon=True)
        thread.start()
        return True

    def _try_play_oxford(
        self,
        text: str,
        accent: str,
        speed: float,
        play_id: int,
        notify_status: Callable[[str], None],
    ) -> bool:
        cached = self.get_cached_audio_path(text, accent)
        if cached.exists() and cached.stat().st_size > 0:
            if not self._is_current(play_id):
                return True
            notify_status("oxford_cache")
            self._play_audio_file(cached, speed, play_id)
            return True

        notify_status("loading_oxford")
        key = text.casefold()
        urls = self._url_cache.get(key)
        if urls is None:
            urls = phon_mod.get_oxford_audio_urls(text)
            if urls:
                self._url_cache[key] = urls

        mp3_url = urls.get(accent)
        if not mp3_url or not self._is_current(play_id):
            return False

        if not phon_mod.download_audio_file(mp3_url, cached):
            return False

        if not self._is_current(play_id):
            return True

        notify_status("oxford")
        self._play_audio_file(cached, speed, play_id)
        return True

    def _play_audio_file(self, audio_path: Path, speed: float, play_id: int) -> None:
        if self._afplay_path:
            cmd = self.build_afplay_command(audio_path, speed=speed)
        elif self._ffplay_path:
            cmd = [self._ffplay_path, "-nodisp", "-autoexit", "-loglevel", "quiet", str(audio_path)]
        elif self._mpg123_path:
            cmd = [self._mpg123_path, "-q", str(audio_path)]
        else:
            return
        self._run_subprocess(cmd, play_id)

    def _play_tts(self, text: str, accent: str, speed: float, play_id: int) -> None:
        if self._say_path:
            cmd = self.build_say_command(text, accent=accent, speed=speed)
            self._run_subprocess(cmd, play_id)
        elif self._espeak_path:
            wpm = max(80, min(320, int(round(165 * speed))))
            voice = "en-gb" if accent == "uk" else "en-us"
            if accent == "vi":
                voice = "vi"
            self._run_subprocess([self._espeak_path, "-v", voice, "-s", str(wpm), text], play_id)
        else:
            self._speak_pyttsx3(text, speed=speed)

    def _run_subprocess(self, cmd: list[str], play_id: int) -> None:
        with self._lock:
            if self._play_id != play_id:
                return
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=os.environ.copy(),
            )
            self._proc = proc
        proc.wait()
        with self._lock:
            if self._proc is proc:
                self._proc = None

    @staticmethod
    def _speak_pyttsx3(text: str, speed: float = 1.0) -> None:
        import pyttsx3

        engine = pyttsx3.init()
        engine.setProperty("rate", int(round(BASE_WPM * speed)))
        engine.say(text)
        engine.runAndWait()

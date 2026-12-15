"""Cross-platform offline pronunciation engine (macOS `say`, Linux `espeak`, or `pyttsx3`)."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import threading
from typing import Callable

ACCENT_VOICE_MAP = {
    "uk": "Daniel",
    "us": "Samantha",
    "vi": "Linh",
}
BASE_WPM = 175


class SpeechEngine:
    """Thread-safe non-blocking pronunciation player."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[bytes] | None = None
        self._say_path = shutil.which("say") if sys.platform == "darwin" else None
        self._espeak_path = shutil.which("espeak-ng") or shutil.which("espeak")
        self._available_voices: set[str] | None = None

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
                    # Also index base name before parenthetical localized label, e.g. "Samantha (Tiếng Anh (Mỹ))"
                    base_name = raw_name.split("(", 1)[0].strip()
                    if base_name:
                        voices.add(base_name)
        except (OSError, subprocess.SubprocessError):
            pass
        self._available_voices = voices
        return voices

    def is_available(self) -> bool:
        if self._say_path or self._espeak_path:
            return True
        try:
            import pyttsx3  # noqa: F401
            return True
        except ImportError:
            return False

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
        """Stop any currently playing pronunciation immediately."""
        with self._lock:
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

    def speak(
        self,
        text: str,
        accent: str = "us",
        speed: float = 1.0,
        on_done: Callable[[bool, str], None] | None = None,
    ) -> bool:
        """Speak `text` asynchronously in a background thread.

        Returns False immediately if `text` is empty or no TTS backend is available.
        """
        cleaned = re.sub(r"\s+", " ", text.strip())
        if not cleaned or not self.is_available():
            return False

        self.stop()

        def _worker() -> None:
            ok = True
            err_msg = ""
            try:
                if self._say_path:
                    cmd = self.build_say_command(cleaned, accent=accent, speed=speed)
                    self._run_subprocess(cmd)
                elif self._espeak_path:
                    wpm = max(80, min(320, int(round(165 * speed))))
                    voice = "en-gb" if accent.lower() == "uk" else "en-us"
                    if accent.lower() == "vi":
                        voice = "vi"
                    self._run_subprocess([self._espeak_path, "-v", voice, "-s", str(wpm), cleaned])
                else:
                    self._speak_pyttsx3(cleaned, speed=speed)
            except Exception as exc:  # pragma: no cover - defensive fallback
                ok = False
                err_msg = str(exc)
            finally:
                if on_done is not None:
                    on_done(ok, err_msg)

        thread = threading.Thread(target=_worker, daemon=True)
        thread.start()
        return True

    def _run_subprocess(self, cmd: list[str]) -> None:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=os.environ.copy(),
        )
        with self._lock:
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

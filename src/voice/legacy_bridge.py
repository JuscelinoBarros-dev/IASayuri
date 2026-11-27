import threading
import asyncio
import importlib.util
import io
import os
import tempfile
import wave
from pathlib import Path
from types import ModuleType
from typing import Any

import numpy as np


def load_optional_module(module_name: str, file_path: Path) -> ModuleType | None:
    if not file_path.exists():
        return None
    spec = importlib.util.spec_from_file_location(module_name, str(file_path))
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class LegacyVoiceAdapter:
    """Adapta captura e fala dos scripts legados para Ubuntu com suporte a barge-in."""

    def __init__(self, base_dir: Path, sample_rate: int = 16000, capture_seconds: float = 4.5) -> None:
        self.base_dir = base_dir
        self.sample_rate = sample_rate
        self.capture_seconds = capture_seconds
        self.patch_mic_mod = load_optional_module("sayuri_patch_mic", base_dir / "_patch_mic.py")
        self.voz_mod = load_optional_module("sayuri_voz", base_dir / "voz_sayuri.py")
        self.voz_live_mod = load_optional_module("sayuri_voz_live", base_dir / "voz_ao_vivo_sayuri.py")

        env_dev = os.getenv("SAYURI_MIC_DEVICE", "").strip()
        if env_dev.isdigit():
            self.input_device: int | str | None = int(env_dev)
        elif env_dev:
            self.input_device = env_dev
        else:
            self.input_device = None

    

    def apply_mic_patch(self) -> Any:
        for attr in ("apply_patch", "patch_mic"):
            fn = getattr(getattr(self, "patch_mic_mod", None), attr, None)
            if callable(fn):
                return fn()
        return None

    def listen_once(self, phrase_time_limit: float = 15.0) -> str:
        try:
            import io
            import wave
            import numpy as np
            import sounddevice as sd
            import speech_recognition as sr
        except ImportError:
            return ""

        seconds = float(phrase_time_limit or self.capture_seconds or 4.5)
        frames = max(1, int(seconds * self.sample_rate))
        try:
            rec = sd.rec(
                frames,
                samplerate=self.sample_rate,
                channels=1,
                dtype="int16",
                device=self.input_device,
            )
            sd.wait()
        except Exception:
            return ""

        arr = np.asarray(rec, dtype=np.int16).reshape(-1)
        if arr.size == 0:
            return ""

        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(self.sample_rate)
            wf.writeframes(arr.tobytes())
        buf.seek(0)

        recognizer = sr.Recognizer()
        recognizer.pause_threshold = 2.0
        recognizer.non_speaking_duration = 1.2
        try:
            with sr.AudioFile(buf) as source:
                audio_data = recognizer.record(source)
            return str(recognizer.recognize_google(audio_data, language="pt-BR")).strip()
        except Exception:
            return ""

    def stop_audio(self) -> None:
        try:
            import sounddevice as sd
            sd.stop()
        except Exception:
            pass
        try:
            import pygame
            if pygame.mixer.get_init():
                pygame.mixer.music.stop()
                pygame.mixer.stop()
        except Exception:
            pass

    async def _synth_edge_mp3(self, text: str, mp3_path: str) -> None:
        import edge_tts

        voice = os.getenv("SAYURI_EDGE_VOICE", "pt-BR-FranciscaNeural")
        communicator = edge_tts.Communicate(
            text=text,
            voice=voice,
            pitch=os.getenv("SAYURI_EDGE_PITCH", "+34Hz"),
            rate=os.getenv("SAYURI_EDGE_RATE", "-23%"),
            volume=os.getenv("SAYURI_EDGE_VOLUME", "-35%"),
        )
        await communicator.save(mp3_path)

    def speak(self, text: str, stop_event: threading.Event | None = None) -> bool:
        clean = (text or "").strip()
        if not clean:
            return False
        try:
            import pygame
        except ImportError:
            return False

        tmp_fd, mp3_path = tempfile.mkstemp(suffix=".mp3")
        os.close(tmp_fd)
        try:
            asyncio.run(self._synth_edge_mp3(clean, mp3_path))
            if not pygame.mixer.get_init():
                pygame.mixer.init()
            pygame.mixer.music.set_volume(1.0)
            pygame.mixer.music.load(mp3_path)
            pygame.mixer.music.play()
            while pygame.mixer.music.get_busy():
                if stop_event is not None and stop_event.is_set():
                    pygame.mixer.music.stop()
                    break
                pygame.time.wait(50)
            return True
        except Exception as exc:
            print(f"[TTS aviso]: {exc}")
            return False
        finally:
            try:
                if pygame.mixer.get_init():
                    pygame.mixer.music.unload()
            except Exception:
                pass
            try:
                if os.path.exists(mp3_path):
                    os.remove(mp3_path)
            except Exception:
                pass
def _tune_pause_tolerance_bridge(target, pause_sec: float = 2.0) -> None:
    if target is None:
        return
    seen = set()
    stack = [target]
    while stack:
        cur = stack.pop()
        if cur is None or id(cur) in seen:
            continue
        seen.add(id(cur))
        for attr in ("pause_threshold", "non_speaking_duration"):
            if hasattr(cur, attr):
                try:
                    cur_val = getattr(cur, attr)
                    if isinstance(cur_val, (int, float)) and float(cur_val) < pause_sec:
                        setattr(cur, attr, pause_sec)
                except Exception:
                    pass
        for sub in ("recognizer", "r", "_recognizer", "listener"):
            nxt = getattr(cur, sub, None)
            if nxt is not None and id(nxt) not in seen:
                stack.append(nxt)


    def apply_mic_patch(self) -> Any:
        for attr in ("apply_patch", "patch_mic"):
            fn = getattr(self.patch_mic_mod, attr, None)
            if callable(fn):
                return fn()
        return None

    def stop_audio(self) -> None:
        try:
            import sounddevice as sd
            sd.stop()
        except Exception:
            pass
        try:
            import pygame
            if pygame.mixer.get_init():
                pygame.mixer.music.stop()
                pygame.mixer.stop()
        except Exception:
            pass

    def listen_once(self) -> str:
        try:
            import sounddevice as sd
            import speech_recognition as sr
        except ImportError:
            return ""

        total_frames = max(1, int(self.capture_seconds * self.sample_rate))
        try:
            rec = sd.rec(
                total_frames,
                samplerate=self.sample_rate,
                channels=1,
                dtype="int16",
                device=self.input_device,
            )
            sd.wait()
        except Exception:
            return ""

        pcm = rec.reshape(-1)
        if pcm.size == 0:
            return ""
        rms = float(np.sqrt(np.mean(pcm.astype(np.float32) ** 2)))
        if rms < 220.0:
            return ""

        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(self.sample_rate)
            wf.writeframes(pcm.tobytes())
        buf.seek(0)

        try:
            recognizer = sr.Recognizer()
            with sr.AudioFile(buf) as source:
                audio_data = recognizer.record(source)
            return str(recognizer.recognize_google(audio_data, language="pt-BR")).strip()
        except Exception:
            return ""

    async def _synth_edge_mp3(self, text: str, mp3_path: str) -> None:
        import edge_tts

        voice = os.getenv("SAYURI_EDGE_VOICE", "pt-BR-FranciscaNeural")
        communicator = edge_tts.Communicate(
            text=text,
            voice=voice,
            pitch=os.getenv("SAYURI_EDGE_PITCH", "+34Hz"),
            rate=os.getenv("SAYURI_EDGE_RATE", "-23%"),
            volume=os.getenv("SAYURI_EDGE_VOLUME", "-35%"),
        )
        await communicator.save(mp3_path)

    def speak(self, text: str, stop_event: threading.Event | None = None) -> bool:
        clean = (text or "").strip()
        if not clean:
            return False

        try:
            import pygame
        except ImportError:
            return False

        tmp_fd, mp3_path = tempfile.mkstemp(suffix=".mp3")
        os.close(tmp_fd)
        try:
            asyncio.run(self._synth_edge_mp3(clean, mp3_path))
            if not pygame.mixer.get_init():
                pygame.mixer.init()
            pygame.mixer.music.set_volume(1.0)
            pygame.mixer.music.load(mp3_path)
            pygame.mixer.music.play()
            while pygame.mixer.music.get_busy():
                if stop_event is not None and stop_event.is_set():
                    pygame.mixer.music.stop()
                    break
                pygame.time.wait(50)
            return True
        except Exception as exc:
            print(f"[TTS aviso]: {exc}")
            return False
        finally:
            try:
                if pygame.mixer.get_init():
                    pygame.mixer.music.unload()
            except Exception:
                pass
            try:
                if os.path.exists(mp3_path):
                    os.remove(mp3_path)
            except Exception:
                pass

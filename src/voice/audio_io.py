from __future__ import annotations

import io
import os
import shutil
import subprocess
import time
import wave
import numpy as np
import sounddevice as sd
import speech_recognition as sr


def _play_mp3_reliably(mp3_path: str, clean_text: str) -> bool:
    wav_path = "/tmp/sayuri_tts_out.wav"
    if shutil.which("ffmpeg"):
        conv = subprocess.run(
            ["ffmpeg", "-y", "-i", mp3_path, "-ar", "48000", "-ac", "2", wav_path],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
            timeout=20,
        )
        if conv.returncode == 0 and os.path.exists(wav_path) and os.path.getsize(wav_path) > 0:
            if shutil.which("paplay"):
                pr = subprocess.run(
                    ["paplay", wav_path],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                    text=True,
                    check=False,
                    timeout=60,
                )
                if pr.returncode == 0:
                    print(f"[SayuriV3 TTS ok via ffmpeg+paplay]: {clean_text}", flush=True)
                    return True
                print(f"[SayuriV3 TTS paplay wav aviso]: {(pr.stderr or '').strip()}", flush=True)

    for player in (
        ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", mp3_path],
        ["mpg123", "-q", mp3_path],
        ["cvlc", "--play-and-exit", "--quiet", mp3_path],
        ["paplay", mp3_path],
    ):
        if shutil.which(player[0]):
            pr = subprocess.run(
                player,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
                check=False,
                timeout=60,
            )
            if pr.returncode == 0:
                print(f"[SayuriV3 TTS ok via {player[0]}]: {clean_text}", flush=True)
                return True
            print(f"[SayuriV3 TTS {player[0]} aviso]: {(pr.stderr or '').strip()}", flush=True)

    return False


def speak_ptbr(text: str, emocao: str = "neutra") -> None:
    """Fala texto em português usando edge-tts (pt-BR-FranciscaNeural) + áudio WAV/player."""
    clean = (text or "").strip()
    if not clean:
        return

    edge_bin = shutil.which("edge-tts") or "/home/juscelino-barros/IASayuri/.venv/bin/edge-tts"
    if os.path.exists(edge_bin):
        mp3_path = "/tmp/sayuri_tts_out.mp3"
        try:
            r = subprocess.run(
                [
                    edge_bin,
                    "--voice",
                    os.getenv("SAYURI_EDGE_VOICE", "pt-BR-FranciscaNeural"),
                    f"--pitch={os.getenv('SAYURI_EDGE_PITCH', '+34Hz')}",
                    f"--rate={os.getenv('SAYURI_EDGE_RATE', '-23%')}",
                    f"--volume={os.getenv('SAYURI_EDGE_VOLUME', '-35%')}",
                    "--text",
                    clean,
                    "--write-media",
                    mp3_path,
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
                check=False,
                timeout=30,
            )
            if r.returncode == 0 and os.path.exists(mp3_path) and os.path.getsize(mp3_path) > 0:
                if _play_mp3_reliably(mp3_path, clean):
                    return
            else:
                print(
                    f"[SayuriV3 TTS edge-tts rc={r.returncode}]: {(r.stderr or '').strip()}",
                    flush=True,
                )
        except Exception as exc:
            print(f"[SayuriV3 TTS edge-tts aviso]: {exc}", flush=True)


def _resolve_input_device() -> int | str | None:
    env_dev = os.environ.get("SAYURI_INPUT_DEVICE", "").strip()
    if env_dev:
        return int(env_dev) if env_dev.isdigit() else env_dev
    return None


class SoundDeviceVoiceAdapter:
    """Captura áudio do microfone com VAD adaptativo ao ruído ambiente e transcreve em pt-BR."""

    def __init__(
        self,
        samplerate: int = 16000,
        min_energy_threshold: float = 350.0,
        silence_duration: float = 1.0,
        max_phrase_seconds: float = 10.0,
    ) -> None:
        self.samplerate = samplerate
        self.min_energy_threshold = min_energy_threshold
        self.silence_duration = silence_duration
        self.max_phrase_seconds = max_phrase_seconds
        self.recognizer = sr.Recognizer()
        self.device = _resolve_input_device()

    def listen_once(self, phrase_time_limit: float | None = None) -> str:
        max_sec = float(phrase_time_limit or self.max_phrase_seconds)
        block_dur = 0.1
        block_samples = int(self.samplerate * block_dur)

        frames: list[np.ndarray] = []
        pre_roll: list[np.ndarray] = []
        noise_samples: list[float] = []
        started = False
        silence_blocks = 0
        max_silence_blocks = max(1, int(self.silence_duration / block_dur))
        max_total_blocks = max(15, int(max_sec / block_dur))
        idle_limit_blocks = int(8.0 / block_dur)

        try:
            with sd.InputStream(
                device=self.device,
                samplerate=self.samplerate,
                channels=1,
                dtype="int16",
                blocksize=block_samples,
            ) as stream:
                total_blocks = 0
                threshold = self.min_energy_threshold

                while total_blocks < max_total_blocks:
                    data, _ = stream.read(block_samples)
                    total_blocks += 1
                    chunk = data.reshape(-1)
                    rms = float(np.sqrt(np.mean(chunk.astype(np.float32) ** 2))) if chunk.size else 0.0

                    if not started:
                        pre_roll.append(chunk.copy())
                        if len(pre_roll) > 4:
                            pre_roll.pop(0)

                        if len(noise_samples) < 5:
                            noise_samples.append(rms)
                            ambient = float(np.median(noise_samples))
                            threshold = max(self.min_energy_threshold, ambient * 1.35 + 120.0)
                            continue

                        if rms >= threshold:
                            started = True
                            frames.extend(pre_roll)
                            silence_blocks = 0
                        elif total_blocks >= idle_limit_blocks:
                            return ""
                        else:
                            ambient = (threshold - 120.0) / 1.35
                            ambient = 0.9 * ambient + 0.1 * rms
                            threshold = max(self.min_energy_threshold, ambient * 1.35 + 120.0)
                    else:
                        frames.append(chunk.copy())
                        if rms < threshold:
                            silence_blocks += 1
                            if silence_blocks >= max_silence_blocks:
                                break
                        else:
                            silence_blocks = 0
        except Exception as exc:
            print(f"[SayuriV3 Audio] Erro ao ler microfone: {exc}", flush=True)
            time.sleep(1.0)
            return ""

        if len(frames) < 3:
            return ""

        pcm = np.concatenate(frames).tobytes()
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(self.samplerate)
            wf.writeframes(pcm)

        try:
            with sr.AudioFile(io.BytesIO(buf.getvalue())) as source:
                audio_data = self.recognizer.record(source)
            text = self.recognizer.recognize_google(audio_data, language="pt-BR")
            return (text or "").strip()
        except sr.UnknownValueError:
            return ""
        except Exception as exc:
            print(f"[SayuriV3 STT] Falha na transcrição: {exc}", flush=True)
            return ""

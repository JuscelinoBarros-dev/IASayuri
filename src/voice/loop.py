from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import threading
import unicodedata
from typing import Callable

from src.voice.runner import SayuriRuntime
from src.voice.wake_word import extract_voice_command, is_voice_command_decisive


def _stop_active_tts_processes() -> None:
    for proc_name in ("paplay", "aplay", "ffplay", "edge-tts"):
        try:
            subprocess.run(
                ["pkill", "-f", proc_name],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
        except Exception:
            pass


def _normalize_cmd(text: str) -> str:
    s = unicodedata.normalize("NFKD", text or "")
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", s.lower().strip())


def open_sayuri_chat(url: str = "http://127.0.0.1:7860") -> bool:
    """Abre o painel/chat da Sayuri no navegador da sessão gráfica atual."""
    env = os.environ.copy()
    env.setdefault("DISPLAY", ":0")
    uid = os.getuid()
    env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{uid}")

    for opener in ("xdg-open", "gio", "google-chrome", "chromium", "chromium-browser", "firefox"):
        exe = shutil.which(opener)
        if not exe:
            continue
        cmd = [exe, "open", url] if opener == "gio" else [exe, url]
        try:
            subprocess.Popen(
                cmd,
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            return True
        except Exception:
            continue
    return False


def is_open_chat_command(text: str) -> bool:
    norm = _normalize_cmd(text)
    if not norm:
        return False
    patterns = (
        r"^(?:por favor[, ]+)?(?:abr[ai]|abrir|mostr[ae]|mostrar|exib[ai]|exibir)\s+(?:o\s+|seu\s+|a\s+)?(?:chat|chato|painel|interface|tela|janela)(?:\s+(?:da\s+sayuri|web))?$",
        r"^(?:abr[ai]|abrir)\s+(?:o\s+)?127\.0\.0\.1(?::7860)?$",
    )
    return any(re.match(p, norm) for p in patterns)


class ContinuousVoiceLoop:
    """Loop contínuo de conversa/barge-in com prioridade decisiva de voz."""

    def __init__(
        self,
        runtime: SayuriRuntime | None = None,
        listen_fn: Callable[[], str] | None = None,
        *,
        require_wake: bool = True,
        decisive_voice: bool = True,
    ) -> None:
        self.runtime = runtime or SayuriRuntime()
        self.listen_fn = listen_fn or self._default_input_listener
        self.require_wake = require_wake
        self.decisive_voice = decisive_voice
        self._stop_event = threading.Event()

    def _default_input_listener(self) -> str:
        line = sys.stdin.readline()
        if not line:
            self._stop_event.set()
            return ""
        return line.strip()

    def _safe_barge_in(self) -> None:
        _stop_active_tts_processes()
        session = getattr(self.runtime, "session", None)
        if session is not None and hasattr(session, "barge_in"):
            try:
                session.barge_in()
            except Exception:
                pass

    def _safe_set_state(self, state: str) -> None:
        session = getattr(self.runtime, "session", None)
        if session is not None and hasattr(session, "set_state"):
            session.set_state(state)

    def _dispatch_command(self, text: str) -> bool:
        lowered = text.strip().lower()
        if lowered in {"!stop", "!barge", "parar", "cala a boca", "interromper"}:
            self._safe_barge_in()
            self._safe_set_state("listening")
            return True
        if lowered in {"!quit", "!exit", "sair", "exit", "quit"}:
            self._safe_barge_in()
            self._stop_event.set()
            return True
        if is_open_chat_command(text):
            opened = open_sayuri_chat("http://127.0.0.1:7860")
            speak = getattr(self.runtime, "speak_fn", None)
            if callable(speak):
                speak("Abrindo o chat da Sayuri." if opened else "Não consegui abrir o chat agora.", "determinada")
            return True if opened else False
        return False

    def _invoke_runtime(self, command: str) -> str:
        try:
            if hasattr(self.runtime, "process_turn"):
                return str(self.runtime.process_turn(command) or "")
        except Exception as exc:
            print(f"[SayuriV3 Runtime Erro]: {exc}", flush=True)
            speak = getattr(self.runtime, "speak_fn", None)
            if callable(speak):
                speak("Desculpe, demorei demais para processar agora. Pode repetir?", "manhosa")
            return ""
        if hasattr(self.runtime, "handle_utterance"):
            out = self.runtime.handle_utterance(command)
            return str(getattr(out, "text_to_speak", out) or "")
        return ""

    def run_once(self) -> str:
        utterance = self.listen_fn()
        if not utterance:
            return ""

        decisive = self.decisive_voice and is_voice_command_decisive(utterance)
        command = extract_voice_command(utterance, require_wake=(self.require_wake and not decisive))
        if command is None:
            return ""

        if self._dispatch_command(command):
            return ""

        if command.lower().startswith("!gemini "):
            command = "gemini: " + command[8:].strip()
        elif command.lower().startswith("!local "):
            command = "local: " + command[7:].strip()

        self._safe_set_state("speaking")
        interrupt_event = threading.Event()
        switched_mode: list[str] = []

        def _watch_barge_in() -> None:
            while not interrupt_event.is_set() and not self._stop_event.is_set():
                try:
                    heard = self.listen_fn()
                except Exception:
                    break
                if not heard:
                    continue
                dec_h = self.decisive_voice and is_voice_command_decisive(heard)
                cmd_h = extract_voice_command(heard, require_wake=(self.require_wake and not dec_h))
                if not cmd_h:
                    continue
                low_h = _normalize_cmd(cmd_h)
                if low_h in {"!stop", "!barge", "parar", "cala a boca", "interromper"}:
                    self._safe_barge_in()
                    interrupt_event.set()
                    break
                if any(k in low_h for k in ("fique no modo local", "modo local", "usar modo local", "use o qwen", "qwen 3", "qwen3")):
                    new_m = "local"
                elif any(k in low_h for k in ("fique no modo aberto", "modo aberto", "usar modo aberto", "use o genai", "use o gemini")):
                    new_m = "aberto"
                else:
                    new_m = None
                if new_m in ("local", "aberto"):
                    engine = getattr(self.runtime, "engine", None)
                    if engine is not None and hasattr(engine, "set_mode"):
                        engine.set_mode(new_m)
                    elif hasattr(self.runtime, "set_mode"):
                        self.runtime.set_mode(new_m)
                    switched_mode.append(new_m)
                    self._safe_barge_in()
                    interrupt_event.set()
                    break

        watcher = threading.Thread(target=_watch_barge_in, daemon=True)
        watcher.start()
        try:
            result = self._invoke_runtime(command)
            if switched_mode:
                m_final = switched_mode[-1]
                confirm = (
                    "Certo, cortei e mudei para o modo local."
                    if m_final == "local"
                    else "Certo, cortei e mudei para o modo aberto."
                )
                print(f"[Barge-in Modo]: {m_final}", flush=True)
                speak = getattr(self.runtime, "speak_fn", None) or getattr(getattr(self.runtime, "runner", None), "speak_fn", None)
                if callable(speak):
                    try:
                        speak(confirm, "determinada")
                    except Exception:
                        pass
                return confirm
            return result
        finally:
            interrupt_event.set()
            if not self._stop_event.is_set():
                self._safe_set_state("listening")

    def run_forever(self) -> None:
        self._safe_set_state("listening")
        while not self._stop_event.is_set():
            try:
                self.run_once()
            except KeyboardInterrupt:
                self._safe_barge_in()
                self._stop_event.set()
                break
        self._safe_set_state("idle")


if __name__ == "__main__":
    ContinuousVoiceLoop().run_forever()

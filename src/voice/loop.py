from __future__ import annotations

import os
import time
import re
import shutil
import subprocess
import sys
import threading
import unicodedata
from typing import Callable

from src.voice.runner import SayuriRuntime
from src.voice.wake_word import extract_voice_command, is_voice_command_decisive


def _normalize_cmd(text: str) -> str:
    s = unicodedata.normalize("NFKD", text or "")
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", s.lower().strip())



def _focus_sayuri_window(env: dict[str, str], log_file) -> bool:
    xdotool_bin = shutil.which("xdotool")
    if not xdotool_bin:
        return False
    for query in ("Sayuri", "127.0.0.1:7860", "Chat"):
        try:
            res = subprocess.run(
                [xdotool_bin, "search", "--onlyvisible", "--name", query],
                env=env,
                capture_output=True,
                text=True,
                timeout=2,
            )
            win_ids = [w.strip() for w in (res.stdout or "").splitlines() if w.strip()]
            if win_ids:
                subprocess.run(
                    [xdotool_bin, "windowactivate", "--sync", win_ids[-1]],
                    env=env,
                    stdout=log_file,
                    stderr=log_file,
                    timeout=2,
                )
                return True
        except Exception as exc:
            log_file.write(f"[open_sayuri_chat] foco xdotool ({query}): {exc}\n")
            log_file.flush()
    return False


def open_sayuri_chat(url: str = "http://127.0.0.1:7860") -> bool:
    """Abre o painel/chat da Sayuri em janela dedicada na sessão gráfica."""
    base_env = os.environ.copy()
    base_env.setdefault("DISPLAY", ":0")
    uid = os.getuid()
    base_env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{uid}")

    log_file = open("/tmp/sayuri_open_chat.log", "a", encoding="utf-8")

    app_browsers = ("google-chrome", "chromium", "chromium-browser")
    for use_dri in ("1", None):
        env = base_env.copy()
        if use_dri is not None:
            env["DRI_PRIME"] = use_dri
        for browser in app_browsers:
            exe = shutil.which(browser)
            if not exe:
                continue
            cmd = [exe, f"--app={url}"]
            try:
                proc = subprocess.Popen(
                    cmd,
                    env=env,
                    stdout=log_file,
                    stderr=log_file,
                    start_new_session=True,
                )
                time.sleep(0.4)
                if proc.poll() is None or proc.returncode == 0:
                    _focus_sayuri_window(env, log_file)
                    return True
            except Exception as exc:
                log_file.write(f"[open_sayuri_chat] erro {exe} (DRI_PRIME={use_dri}): {exc}\n")
                log_file.flush()
                continue

    for opener in ("xdg-open", "gio", "firefox"):
        exe = shutil.which(opener)
        if not exe:
            continue
        cmd = [exe, "open", url] if opener == "gio" else [exe, url]
        try:
            subprocess.Popen(
                cmd,
                env=base_env,
                stdout=log_file,
                stderr=log_file,
                start_new_session=True,
            )
            return True
        except Exception as exc:
            log_file.write(f"[open_sayuri_chat] erro opener {opener}: {exc}\n")
            log_file.flush()
            continue
    return False


def is_open_chat_command(text: str) -> bool:
    norm = _normalize_cmd(text)
    if not norm:
        return False
    cleaned = re.sub(r"^(?:sayuri[,:\s-]+)+", "", norm).strip()
    cleaned = re.sub(r"\b(?:por favor|ai|agora)\b", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    patterns = (
        r"^(?:abr[ai]|abrir|mostr[ae]|mostrar|exib[ai]|exibir)\s+(?:o\s+|seu\s+|a\s+|minha\s+)?(?:chat|chato|xat|tchato|painel|interface|tela|janela)(?:\s+(?:da\s+sayuri|web|3d))?$",
        r"^(?:abr[ai]|abrir)\s+(?:o\s+)?127\.0\.0\.1(?::7860)?$",
    )
    return any(re.match(p, cleaned) for p in patterns)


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
        session = getattr(self.runtime, "session", None)
        if session is not None and hasattr(session, "barge_in"):
            session.barge_in()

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
        try:
            return self._invoke_runtime(command)
        finally:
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

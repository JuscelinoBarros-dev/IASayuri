import threading
import time
from typing import Callable


class VoiceSessionController:
    def __init__(
        self,
        on_state_change: Callable[[str], None] | None = None,
        on_user_utterance: Callable[[str], str] | None = None,
        on_speak_chunk: Callable[[str], None] | None = None,
    ) -> None:
        self.on_state_change = on_state_change
        self.on_user_utterance = on_user_utterance
        self.on_speak_chunk = on_speak_chunk
        self._stop_speaking = threading.Event()
        self._lock = threading.Lock()
        self.state = "idle"

    def set_state(self, new_state: str) -> None:
        with self._lock:
            self.state = new_state
        if self.on_state_change:
            self.on_state_change(new_state)

    def _stop_playback(self) -> None:
        try:
            import pygame
            if pygame.mixer.get_init():
                pygame.mixer.music.stop()
                pygame.mixer.stop()
        except Exception:
            pass

    def barge_in(self) -> None:
        self._stop_speaking.set()
        self._stop_playback()
        self.set_state("barge_in")

    def speak_concise(self, reply_text: str, chunk_delay: float = 0.05) -> None:
        self._stop_speaking.clear()
        self.set_state("speaking")
        words = reply_text.split()
        for i in range(0, len(words), 6):
            if self._stop_speaking.is_set():
                self.set_state("listening")
                return
            chunk = " ".join(words[i : i + 6])
            if self.on_speak_chunk:
                self.on_speak_chunk(chunk)
            time.sleep(chunk_delay)
        self.set_state("listening")

    def handle_voice_input(self, transcript: str) -> str:
        clean = transcript.strip()
        if not clean:
            return ""
        self.barge_in()
        self.set_state("thinking")
        chat_guard = (
            "Responda de forma curta e natural para conversa por voz durante programacao, "
            "sem blocos enormes a menos que pecam explicitamente: "
        )
        reply = (
            self.on_user_utterance(chat_guard + clean)
            if self.on_user_utterance
            else "Entendido, sigo contigo no codigo."
        )
        self.speak_concise(reply)
        return reply

import sys
import threading
from pathlib import Path
from typing import Callable

from src.voice.runner import SayuriRuntime


class ContinuousVoiceLoop:
    """Loop continuo de conversa/barge-in para acompanhar o trabalho no VS Code."""

    def __init__(
        self,
        runtime: SayuriRuntime | None = None,
        listen_fn: Callable[[], str] | None = None,
    ) -> None:
        self.runtime = runtime or SayuriRuntime()
        self.listen_fn = listen_fn or self._default_input_listener
        self._stop_event = threading.Event()

    def _default_input_listener(self) -> str:
        line = sys.stdin.readline()
        if not line:
            self._stop_event.set()
            return ""
        return line.strip()

    def _dispatch_command(self, text: str) -> bool:
        lowered = text.strip().lower()
        if lowered in {"!stop", "!barge", "parar", "cala a boca", "interromper"}:
            self.runtime.session.barge_in()
            self.runtime.session.set_state("listening")
            return True
        if lowered in {"!quit", "!exit", "sair"}:
            self.runtime.session.barge_in()
            self._stop_event.set()
            return True
        return False

    def run_once(self) -> str:
        utterance = self.listen_fn()
        if not utterance:
            return ""
        if self._dispatch_command(utterance):
            return ""
        if utterance.lower().startswith("!gemini "):
            utterance = "gemini: " + utterance[8:].strip()
        elif utterance.lower().startswith("!local "):
            utterance = "local: " + utterance[7:].strip()
        return self.runtime.process_turn(utterance)

    def run_forever(self) -> None:
        self.runtime.session.set_state("listening")
        while not self._stop_event.is_set():
            try:
                self.run_once()
            except KeyboardInterrupt:
                self.runtime.session.barge_in()
                self._stop_event.set()
                break
        self.runtime.session.set_state("idle")


if __name__ == "__main__":
    ContinuousVoiceLoop().run_forever()

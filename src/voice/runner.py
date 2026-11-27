import select
import sys
import threading
from pathlib import Path

from src.animation.gui_bridge import Gui2DBridge
from src.animation.state_bridge import AnimationStateBridge
from src.ros2.sayuri_bus import LocalTopicBus
from src.router.clients import GoogleApiClient, LocalQwenClient, RoutedExecutor
from src.router.hybrid_router import HybridModelRouter, RouterConfig
from src.router.memory_loader import load_identity_sections, load_recent_history_tail
from src.voice.legacy_bridge import LegacyVoiceAdapter
from src.voice.voice_session import VoiceSessionController


def _load_env_if_present(root: Path) -> None:
    import os
    for env_path in (Path.home() / ".env", root / ".env"):
        if env_path.exists():
            for raw in env_path.read_text(encoding="utf-8").splitlines():
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


class SayuriRuntime:
    def __init__(self, project_root: Path | None = None, legacy_dir: Path | None = None) -> None:
        self.project_root = project_root or Path(__file__).resolve().parents[2]
        _load_env_if_present(self.project_root)
        self.legacy_dir = legacy_dir or (Path.home() / "Desktop" / "sayuri new")

        config_path = self.project_root / "config" / "router_limits.json"
        self.config = RouterConfig.from_json(config_path) if config_path.exists() else RouterConfig()
        self.router = HybridModelRouter(self.config)
        self.executor = RoutedExecutor(
            local_client=LocalQwenClient(),
            google_client=GoogleApiClient(),
        )

        self.bus = LocalTopicBus()
        self.anim_bridge = AnimationStateBridge()
        self.gui_bridge = Gui2DBridge(self.legacy_dir)
        self.voice_adapter = LegacyVoiceAdapter(self.legacy_dir)
        self.voice_adapter.apply_mic_patch()

        self.session = VoiceSessionController(
            on_state_change=self._on_state_change,
            on_user_utterance=self._ask_hybrid_model,
            on_speak_chunk=self._on_speak_chunk,
        )

    def _on_state_change(self, new_state: str) -> None:
        avatar_state = self.anim_bridge.apply_voice_state(new_state, vscode_context="coding")
        self.gui_bridge.push_state(avatar_state)
        self.bus.publish("sayuri/state", {
            "voice_state": new_state,
            "emotion": avatar_state.emotion,
            "activity": avatar_state.activity,
            "vscode_context": avatar_state.vscode_context,
        })

    def _on_speak_chunk(self, chunk: str) -> None:
        self.bus.publish("sayuri/speech_chunk", chunk)

    def _parse_backend_prefix(self, text: str) -> tuple[str | None, str]:
        lowered = text.lstrip().lower()
        for prefix, backend in (
            ("gemini:", "google_api"),
            ("google:", "google_api"),
            ("local:", "local_qwen34"),
            ("qwen:", "local_qwen34"),
        ):
            if lowered.startswith(prefix):
                return backend, text.lstrip()[len(prefix):].strip()
        return None, text

    def _build_context(self) -> str:
        identity_path = self.project_root / "identidade_sayuri.txt"
        if not identity_path.exists():
            identity_path = self.legacy_dir / "identidade_sayuri.txt"

        history_path = self.project_root / "historico_sayuri.txt"
        if not history_path.exists():
            history_path = self.legacy_dir / "historico_sayuri.txt"

        identity = load_identity_sections(identity_path, max_chars=2500)
        history_tail = load_recent_history_tail(history_path, max_chars=2000)
        return f"[IDENTIDADE S1/S2]\n{identity}\n\n[HISTORICO RECENTE S3]\n{history_tail}".strip()

    def _ask_hybrid_model(self, prompt_with_guard: str) -> str:
        forced_backend, clean_prompt = self._parse_backend_prefix(prompt_with_guard)
        context = self._build_context()
        request_payload = self.router.build_request(
            prompt=clean_prompt,
            context=context,
            force_backend=forced_backend,
        )
        self.bus.publish("sayuri/route_selected", request_payload["backend"])
        return self.executor.execute(request_payload)


    def barge_in(self) -> None:
        self.voice_adapter.stop_audio()
        self.session.barge_in()

    def _speak_with_barge_in(self, reply: str) -> None:
        stop_ev = self.session._stop_speaking
        stop_ev.clear()
        self.session.set_state("speaking")
        done_ev = threading.Event()

        def _play() -> None:
            try:
                try:
                    self.voice_adapter.speak(reply, stop_event=stop_ev)
                except TypeError:
                    self.voice_adapter.speak(reply)
            finally:
                done_ev.set()

        t_play = threading.Thread(target=_play, daemon=True)
        t_play.start()

        stop_cmds = {"!stop", "!barge", "parar", "cala a boca", "interromper"}
        while not done_ev.is_set():
            if stop_ev.is_set():
                self.barge_in()
                break
            try:
                if sys.stdin is not None and not sys.stdin.closed:
                    ready, _, _ = select.select([sys.stdin], [], [], 0.05)
                    if ready:
                        line = sys.stdin.readline()
                        cmd = (line or "").strip().lower()
                        if cmd in stop_cmds:
                            print("\n[Interrompido por !stop]", flush=True)
                            self.barge_in()
                            break
                        if cmd in {"!quit", "!exit", "sair"}:
                            self.barge_in()
                            break
            except Exception:
                pass
            done_ev.wait(0.05)

        t_play.join(timeout=0.5)
        self.session.set_state("listening")

    def process_turn(self, transcript: str) -> str:
        reply = self.session.handle_voice_input(transcript)
        if reply:
            self._speak_with_barge_in(reply)
        return reply

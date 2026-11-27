from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.voice.audio_io import SoundDeviceVoiceAdapter, speak_ptbr
from src.voice.loop import ContinuousVoiceLoop
from src.voice.runner import SayuriRuntime
from src.voice.wake_word import extract_voice_command, is_voice_command_decisive


def _load_dotenv_if_present() -> None:
    env_file = ROOT / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        if k and k not in os.environ:
            os.environ[k] = v


def main() -> None:
    _load_dotenv_if_present()
    speak_ptbr("Estamos iniciando")
    runtime = SayuriRuntime(project_root=ROOT, speak_fn=speak_ptbr)
    voice_adapter = SoundDeviceVoiceAdapter()
    runtime.voice_adapter = voice_adapter
    print("[SayuriV3] Escuta ativa com microfone + voz conectados. Diga 'Sayuri' para falar.", flush=True)

    allow_stdin = os.environ.get("SAYURI_NO_STDIN", "0").strip().lower() not in {"1", "true", "yes"}

    def hybrid_listen() -> str:
        spoken = voice_adapter.listen_once(phrase_time_limit=10.0)
        if not spoken and allow_stdin:
            try:
                spoken = input("Você (ex.: 'Sayuri, ...'): ").strip()
            except EOFError:
                return "sair"
        if not spoken:
            return ""
        print(f"[Ouvido]: {spoken}", flush=True)
        decisive = is_voice_command_decisive(spoken)
        cmd = extract_voice_command(spoken, require_wake=(not decisive))
        if cmd is None:
            print(f"[Ignorado sem wake word]: {spoken}", flush=True)
            return ""
        print(f"[Wake word ok] Comando: {cmd}", flush=True)
        return spoken

    loop = ContinuousVoiceLoop(
        runtime=runtime,
        listen_fn=hybrid_listen,
        require_wake=True,
        decisive_voice=True,
    )
    loop.run_forever()


if __name__ == "__main__":
    main()

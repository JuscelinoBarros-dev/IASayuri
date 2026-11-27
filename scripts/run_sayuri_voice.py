import time
import os
import select
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def load_local_env(env_path: Path) -> None:
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and value and key not in os.environ:
            os.environ[key] = value


load_local_env(PROJECT_ROOT / ".env")

from src.voice.loop import ContinuousVoiceLoop
from src.voice.runner import SayuriRuntime


def _load_env_file() -> None:
    env_file = Path(".env")
    if not env_file.exists():
        return
    for raw in env_file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))

_load_env_file()


def main() -> None:
    runtime = SayuriRuntime(project_root=PROJECT_ROOT)
    print("SayuriV3 iniciada! Fale no microfone ou digite no terminal (Enter).")
    print("Comandos: !gemini <texto> | !local <texto> | !stop | !quit\n", flush=True)

    def hybrid_listen() -> str:
        # Se houver algo digitado no terminal pronto para leitura, prioriza sem bloquear
        ready, _, _ = select.select([sys.stdin], [], [], 0.0)
        if ready:
            line = sys.stdin.readline()
            if line:
                typed = line.strip()
                if typed:
                    print(f"[Você/Texto]: {typed}", flush=True)
                    return typed

        print("[Ouvindo mic...]", end="\r", flush=True)
        spoken = runtime.voice_adapter.listen_once()
        print(" " * 25, end="\r", flush=True)
        cleaned = (spoken or "").strip()
        if len(cleaned) >= 2:
            print(f"[Você/Voz]: {cleaned}", flush=True)
            return cleaned
        time.sleep(0.8)
        return ""

    orig_process = runtime.process_turn

    def logged_process(transcript: str) -> str:
        print("[Sayuri pensando...]", end="\r", flush=True)
        reply = orig_process(transcript)
        print(" " * 25, end="\r", flush=True)
        if reply:
            print(f"[Sayuri]: {reply}\n", flush=True)
        return reply

    runtime.process_turn = logged_process  # type: ignore[method-assign]

    loop = ContinuousVoiceLoop(runtime=runtime, listen_fn=hybrid_listen)
    try:
        loop.run_forever()
    except KeyboardInterrupt:
        print("\n[SayuriV3 encerrada pelo usuario.]", flush=True)
        os._exit(0)


if __name__ == "__main__":
    main()

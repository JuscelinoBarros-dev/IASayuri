import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.voice.loop import ContinuousVoiceLoop
from src.voice.runner import SayuriRuntime


def main() -> None:
    runtime = SayuriRuntime(project_root=PROJECT_ROOT)

    gui_mod = runtime.gui_bridge.gui_mod
    if gui_mod is not None:
        for factory_name in ("get_instance", "create_gui", "build_gui"):
            factory = getattr(gui_mod, factory_name, None)
            if callable(factory):
                runtime.gui_bridge.attach_instance(factory())
                break

    def hybrid_listen() -> str:
        spoken = runtime.voice_adapter.listen_once()
        if spoken:
            return spoken
        line = sys.stdin.readline()
        if not line:
            return ""
        return line.strip()

    loop = ContinuousVoiceLoop(runtime=runtime, listen_fn=hybrid_listen)
    loop.run_forever()


if __name__ == "__main__":
    main()

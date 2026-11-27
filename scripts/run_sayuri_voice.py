from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.voice.loop import ContinuousVoiceLoop
from src.voice.runner import SayuriRuntime

_DIRECT_CMDS = {
    "!stop",
    "!barge",
    "parar",
    "cala a boca",
    "interromper",
    "sair",
    "exit",
    "quit",
}


def _extract_sayuri_wake_command(raw_text: str) -> str | None:
    cleaned = (raw_text or "").strip()
    if not cleaned:
        return None
    lowered = cleaned.lower()
    if lowered.startswith("/") or lowered in _DIRECT_CMDS:
        return cleaned
    wake_variants = (
        r"(?:sayuri|saiuri|saiury|saury|sayori|saori|siori|sury|sai\s*u\s*ri"
        r"|saiu[\s,]+yuri|saiu[\s,]+uri|sair[\s,]+yuri|sair[\s,]+uri|saio[\s,]+yuri)"
    )
    match = re.match(
        rf"^(?:ei[\s,]+|ola[\s,]+|olá[\s,]+|oi[\s,]+)?{wake_variants}(?:[\s,.:;!?-]+|$)",
        cleaned,
        flags=re.IGNORECASE,
    )
    if not match:
        return None
    remainder = cleaned[match.end() :].strip(" ,.:;!?-")
    return remainder if remainder else "oi"

def _tune_pause_tolerance(obj, pause_sec: float = 2.0) -> None:
    if obj is None:
        return
    visited = set()
    queue = [obj]
    while queue:
        cur = queue.pop(0)
        if cur is None or id(cur) in visited:
            continue
        visited.add(id(cur))
        for attr in ("pause_threshold", "non_speaking_duration", "phrase_threshold"):
            if hasattr(cur, attr):
                try:
                    val = getattr(cur, attr)
                    if isinstance(val, (int, float)):
                        target = pause_sec if attr != "phrase_threshold" else min(float(val), 0.3)
                        setattr(cur, attr, max(float(val), target) if attr != "phrase_threshold" else target)
                except Exception:
                    pass
        for child_attr in ("recognizer", "r", "sr_recognizer", "_recognizer", "listener", "mic", "microphone"):
            child = getattr(cur, child_attr, None)
            if child is not None and id(child) not in visited:
                queue.append(child)


def _listen_with_limit(voice_adapter, limit: float = 15.0) -> str:
    if voice_adapter is None:
        return ""
    patch_fn = getattr(voice_adapter, "apply_mic_patch", None)
    if callable(patch_fn):
        try:
            patch_fn()
        except Exception:
            pass
    _tune_pause_tolerance(voice_adapter, pause_sec=2.0)
    fn = getattr(voice_adapter, "listen_once", None)
    if not callable(fn):
        return ""
    try:
        res = fn(phrase_time_limit=limit)
    except TypeError:
        res = fn()
    return (res or "").strip()


def main() -> None:
    runtime = SayuriRuntime(project_root=ROOT)
    voice_adapter = getattr(runtime, "voice_adapter", None)
    print("[SayuriV3] Modo wake word ativo: diga 'Sayuri' no início para falar com ela.")

    def hybrid_listen() -> str:
        spoken = _listen_with_limit(voice_adapter, limit=15.0)
        if not spoken:
            try:
                spoken = input("Você (ex.: 'Sayuri, ...'): ").strip()
            except EOFError:
                return "sair"
        if not spoken:
            return ""
        cmd = _extract_sayuri_wake_command(spoken)
        if cmd is None:
            print(f"[Ignorado sem wake word] '{spoken}'")
            return ""
        print(f"[Wake word ok] Comando: '{cmd}'")
        return cmd

    orig_process = runtime.process_turn

    def guarded_process_turn(text: str):
        cleaned = (text or "").strip()
        if not cleaned:
            return None
        return orig_process(cleaned)

    runtime.process_turn = guarded_process_turn

    loop = ContinuousVoiceLoop(runtime=runtime, listen_fn=hybrid_listen)
    loop.run_forever()


if __name__ == "__main__":
    main()

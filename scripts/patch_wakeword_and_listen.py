from pathlib import Path

bridge_path = Path("src/voice/legacy_bridge.py")
if bridge_path.exists():
    b_text = bridge_path.read_text(encoding="utf-8")
    b_text = b_text.replace("phrase_time_limit=12.0", "phrase_time_limit=15.0")
    b_text = b_text.replace("duracao_segundos=tempo_captura", "duracao_segundos=min(max(float(phrase_time_limit), 4.0), 15.0)")
    bridge_path.write_text(b_text, encoding="utf-8")

run_path = Path("scripts/run_sayuri_voice.py")
if run_path.exists():
    r_text = run_path.read_text(encoding="utf-8")
    helper = '''
import re

def _extract_sayuri_wake_command(raw_text: str) -> str | None:
    cleaned = (raw_text or "").strip()
    if not cleaned:
        return None
    lowered = cleaned.lower()
    if lowered.startswith("/") or lowered in {"!stop", "!barge", "parar", "cala a boca", "interromper", "sair", "exit", "quit"}:
        return cleaned
    match = re.match(r"^(?:ei[,\\s]+|ola[,\\s]+|olá[,\\s]+)?sayuri(?:[,.:;!?\\-\\s]+|$)", cleaned, flags=re.IGNORECASE)
    if not match:
        return None
    remainder = cleaned[match.end():].strip(" ,.:;!?-")
    return remainder if remainder else "oi"
'''
    if "_extract_sayuri_wake_command" not in r_text:
        target = "def hybrid_listen()"
        if target in r_text:
            r_text = r_text.replace(target, helper + "\n" + target, 1)
            r_text = r_text.replace(
                "return spoken.strip()",
                'cmd = _extract_sayuri_wake_command(spoken)\n        if cmd is None:\n            return ""\n        return cmd',
            )
            r_text = r_text.replace(
                "spoken = runtime.voice_adapter.listen_once()",
                "spoken = runtime.voice_adapter.listen_once(phrase_time_limit=15.0) if 'phrase_time_limit' in runtime.voice_adapter.listen_once.__code__.co_varnames else runtime.voice_adapter.listen_once()",
            )
        run_path.write_text(r_text, encoding="utf-8")

print("WAKEWORD_AND_LISTEN_PATCH_OK")

from __future__ import annotations

import re
import unicodedata

DIRECT_VOICE_COMMANDS: frozenset[str] = frozenset({
    "!stop",
    "!barge",
    "parar",
    "cala a boca",
    "interromper",
    "!quit",
    "!exit",
    "sair",
    "exit",
    "quit",
})

_WAKE_PREFIX_PATTERN = (
    r"(?:sayuri|saiuri|saiury|saury|sayori|saori|siori|sury"
    r"|sai\s*u\s*ri|saiu[\s,]+yuri|saiu[\s,]+uri|sair[\s,]+yuri|sair[\s,]+uri|saio[\s,]+yuri)"
)


def normalize_speech_text(text: str) -> str:
    s = unicodedata.normalize("NFKD", text or "")
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = s.lower().strip()
    s = re.sub(r"\s+", " ", s)
    return s


def strip_wake_word(text: str, *, require_wake: bool = True) -> tuple[bool, str]:
    """Verifica a presença da wake word 'Sayuri' de forma tolerante e limpa o prefixo."""
    raw = (text or "").strip()
    if not raw:
        return (not require_wake), ""

    lowered = raw.lower()
    if lowered.startswith("/") or lowered in DIRECT_VOICE_COMMANDS:
        return True, raw

    norm = normalize_speech_text(raw)
    pattern = rf"^(?:(?:oi|ola|ei|o|hey|alo)\s+)?{_WAKE_PREFIX_PATTERN}(?:[\s,.:;!?-]+|$)"
    m = re.match(pattern, norm)
    if m:
        cleaned = re.sub(
            rf"(?i)^\s*(?:(?:oi|olá|ola|ei|ô|o|hey|alô|alo)\s+)?{_WAKE_PREFIX_PATTERN}(?:[\s,.:;!?-]+|$)",
            "",
            raw,
            count=1,
        ).strip(" ,.:;!?-")
        return True, (cleaned or "oi")

    any_wake = re.search(rf"\b{_WAKE_PREFIX_PATTERN}\b", norm) is not None
    if any_wake:
        cleaned = re.sub(
            rf"(?i)^\s*(?:(?:oi|olá|ola|ei|ô|o|hey|alô|alo)\s+)?{_WAKE_PREFIX_PATTERN}\b[,:\s-]*",
            "",
            raw,
            count=1,
        ).strip(" ,.:;!?-")
        return True, (cleaned or "oi")

    return (not require_wake), raw


def extract_voice_command(raw_text: str, *, require_wake: bool = True) -> str | None:
    """Retorna o comando limpo pronto para execução ou None se a wake word for exigida e ausente."""
    cleaned = (raw_text or "").strip()
    if not cleaned:
        return None
    matched, payload = strip_wake_word(cleaned, require_wake=require_wake)
    if not matched:
        return None
    return payload or "oi"


def is_voice_command_decisive(text: str) -> bool:
    """Indica se a entrada de voz deve ter prioridade decisiva mesmo com o painel/chat aberto."""
    lowered = (text or "").strip().lower()
    if lowered in DIRECT_VOICE_COMMANDS:
        return True
    matched, _ = strip_wake_word(text, require_wake=True)
    return matched

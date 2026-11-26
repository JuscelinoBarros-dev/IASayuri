from pathlib import Path


def load_identity_sections(identity_path: Path, max_chars: int = 3000) -> str:
    if not identity_path.exists():
        return ""
    content = identity_path.read_text(encoding="utf-8").strip()
    return content[:max_chars]


def load_recent_history_tail(history_path: Path, max_chars: int = 2500) -> str:
    if not history_path.exists():
        return ""
    content = history_path.read_text(encoding="utf-8").strip()
    if len(content) <= max_chars:
        return content
    return content[-max_chars:]

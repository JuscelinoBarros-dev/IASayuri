from typing import Literal

VisualStyle = Literal["gothic", "base"]
TopicCategory = Literal["cotidiano", "mais_18"]

ADULT_SIGNALS = {
    "nsfw", "erótico", "erotico", "sensual", "provocante", "preliminares",
    "intimidade", "cama", "desejo", "tesão", "tesao", "nua", "pelada",
    "fetiche", "safada", "safado", "gostosa", "gostoso",
    "beijo quente", "noite quente"
}

AVATAR_MODELS: dict[VisualStyle, str] = {
    "gothic": "assets/avatar_3d/base/sayuri_base_gotic_170.glb",
    "base": "assets/avatar_3d/base/sayuri_base_170.glb",
}


def classify_topic(prompt: str, recent_history: list[dict] | None = None) -> TopicCategory:
    text = (prompt or "").lower().strip()
    if not text:
        return "cotidiano"

    if any(signal in text for signal in ADULT_SIGNALS):
        return "mais_18"

    if len(text.split()) <= 4 and recent_history:
        last_assistant = next(
            (m for m in reversed(recent_history) if m.get("role") == "assistant"),
            None,
        )
        if last_assistant and last_assistant.get("topic") == "mais_18":
            return "mais_18"

    return "cotidiano"


def resolve_visual_style(topic: TopicCategory) -> VisualStyle:
    return "base" if topic == "mais_18" else "gothic"


def resolve_avatar_model(visual_style: VisualStyle) -> str:
    return AVATAR_MODELS.get(visual_style, AVATAR_MODELS["gothic"])


def build_agent_payload(
    prompt: str,
    emocao: str,
    anim_id: str,
    recent_history: list[dict] | None = None,
    current_visual_state: dict | None = None,
    reply_text: str = "",
) -> dict:
    topic = classify_topic(prompt, recent_history=recent_history)
    visual_style = resolve_visual_style(topic)

    combined = f"{(prompt or '').lower()} {(reply_text or '').lower()}"
    state = current_visual_state or {}
    cur_variant = str(state.get("variant") or "gotic").strip().lower()
    cur_intimate_allowed = bool(state.get("intimate_allowed", False))

    return_to_gotic_cues = (
        "vestir", "colocar roupa", "se arrumar", "modo serio", "modo sério",
        "focar", "trabalhar", "estudar", "formal", "gotic", "gótica", "gotica",
        "aula", "escola", "reunião", "reuniao", "terceiros", "outras pessoas",
    )
    if any(k in combined for k in return_to_gotic_cues):
        visual_style = "gothic"
    elif topic == "mais_18":
        visual_style = "base"
    elif cur_variant == "adulto" and cur_intimate_allowed:
        visual_style = "base"

    avatar_model = resolve_avatar_model(visual_style)

    return {
        "topic": topic,
        "visual_style": visual_style,
        "avatar_model": avatar_model,
        "emocao": emocao,
        "anim_id": anim_id,
    }

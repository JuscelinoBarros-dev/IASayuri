from dataclasses import dataclass


@dataclass
class AvatarState:
    emotion: str = "neutral"
    activity: str = "idle"
    vscode_context: str = "coding"


class AnimationStateBridge:
    STATE_MAP = {
        "idle": ("calm", "idle"),
        "listening": ("attentive", "listening"),
        "thinking": ("focused", "thinking"),
        "speaking": ("engaged", "speaking"),
        "barge_in": ("surprised_playful", "interrupted"),
    }

    def __init__(self) -> None:
        self.current = AvatarState()

    def apply_voice_state(self, voice_state: str, vscode_context: str = "coding") -> AvatarState:
        emotion, activity = self.STATE_MAP.get(voice_state, ("neutral", voice_state))
        self.current = AvatarState(
            emotion=emotion,
            activity=activity,
            vscode_context=vscode_context,
        )
        return self.current

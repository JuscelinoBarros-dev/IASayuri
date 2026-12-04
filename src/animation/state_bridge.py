from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_STATE_FILE = PROJECT_ROOT / "memory" / "avatar_scene_state.json"

ALLOWED_POSTURES = {"standing", "sitting", "custom"}
ALLOWED_PROJECTION_MODES = {"panel", "floating_window", "window_corner"}


@dataclass
class AvatarState:
    emotion: str = "neutral"
    activity: str = "idle"
    vscode_context: str = "coding"
    scene_profile: str = "studio_calm"
    speaking_intensity: float = 0.0
    posture: str = "standing"
    pose_target: str | None = None
    scale_zoom: float = 1.0
    pointer_size: int = 10
    projection_mode: str = "panel"
    anchor_target: str | None = None
    updated_at: float = field(default_factory=time.time)


class AnimationStateBridge:
    STATE_MAP = {
        "idle": ("calm", "idle", "studio_calm", 0.0),
        "listening": ("attentive", "listening", "studio_focus", 0.15),
        "thinking": ("focused", "thinking", "studio_focus", 0.25),
        "speaking": ("engaged", "speaking", "studio_active", 0.8),
        "barge_in": ("surprised_playful", "interrupted", "studio_active", 0.5),
    }

    def __init__(self, state_file: Path | None = None) -> None:
        self.state_file = state_file or DEFAULT_STATE_FILE
        self.current = AvatarState()

    def apply_voice_state(
        self,
        voice_state: str,
        vscode_context: str = "coding",
        *,
        speaking_intensity: float | None = None,
        persist: bool = False,
    ) -> AvatarState:
        emotion, activity, profile, default_intensity = self.STATE_MAP.get(
            voice_state,
            ("neutral", voice_state, "studio_calm", 0.0),
        )
        intensity = (
            default_intensity
            if speaking_intensity is None
            else max(0.0, min(1.0, float(speaking_intensity)))
        )
        self.current = AvatarState(
            emotion=emotion,
            activity=activity,
            vscode_context=vscode_context,
            scene_profile=profile,
            speaking_intensity=intensity,
            posture=self.current.posture,
            pose_target=self.current.pose_target,
            scale_zoom=self.current.scale_zoom,
            pointer_size=self.current.pointer_size,
            projection_mode=self.current.projection_mode,
            anchor_target=self.current.anchor_target,
            updated_at=time.time(),
        )
        if persist:
            self.save_snapshot()
        return self.current

    def apply_spatial_and_posture(
        self,
        *,
        emotion: str | None = None,
        posture: str | None = None,
        pose_target: str | None = None,
        scale_zoom: float | None = None,
        pointer_size: int | None = None,
        projection_mode: str | None = None,
        anchor_target: str | None = None,
        persist: bool = False,
    ) -> AvatarState:
        next_posture = posture if posture in ALLOWED_POSTURES else self.current.posture
        next_proj = (
            projection_mode
            if projection_mode in ALLOWED_PROJECTION_MODES
            else self.current.projection_mode
        )
        next_zoom = (
            self.current.scale_zoom
            if scale_zoom is None
            else max(0.4, min(2.5, float(scale_zoom)))
        )
        next_pointer = (
            self.current.pointer_size
            if pointer_size is None
            else max(4, min(24, int(pointer_size)))
        )
        self.current = AvatarState(
            emotion=emotion if emotion else self.current.emotion,
            activity=self.current.activity,
            vscode_context=self.current.vscode_context,
            scene_profile=self.current.scene_profile,
            speaking_intensity=self.current.speaking_intensity,
            posture=next_posture,
            pose_target=pose_target if pose_target is not None else self.current.pose_target,
            scale_zoom=next_zoom,
            pointer_size=next_pointer,
            projection_mode=next_proj,
            anchor_target=anchor_target if anchor_target is not None else self.current.anchor_target,
            updated_at=time.time(),
        )
        if persist:
            self.save_snapshot()
        return self.current

    def save_snapshot(self, path: Path | None = None) -> Path:
        target = path or self.state_file
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(target.suffix + ".tmp")
        payload: dict[str, Any] = asdict(self.current)
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(target)
        return target

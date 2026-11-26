from pathlib import Path
from typing import Any

from src.animation.state_bridge import AvatarState
from src.voice.legacy_bridge import load_optional_module


class Gui2DBridge:
    """Encaminha estados emocionais e contexto do VS Code para a GUI 2D e pasta avatares."""

    def __init__(self, base_dir: Path) -> None:
        self.base_dir = base_dir
        self.avatars_dir = base_dir / "avatares"
        self.gui_mod = load_optional_module("sayuri_gui_full", base_dir / "sayuri_gui_full.py")
        if self.gui_mod is None:
            self.gui_mod = load_optional_module("sayuri_gui", base_dir / "sayuri_gui.py")
        self.gui_instance: Any = None

    def attach_instance(self, gui_instance: Any) -> None:
        self.gui_instance = gui_instance

    def push_state(self, state: AvatarState) -> None:
        target = self.gui_instance or self.gui_mod
        if target is None:
            return
        for method_name in ("set_avatar_state", "update_emotion", "set_emotion", "on_state_change"):
            fn = getattr(target, method_name, None)
            if callable(fn):
                fn(state.emotion, state.activity, state.vscode_context)
                return

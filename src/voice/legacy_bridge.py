import importlib.util
from pathlib import Path
from types import ModuleType
from typing import Any


def load_optional_module(module_name: str, file_path: Path) -> ModuleType | None:
    if not file_path.exists():
        return None
    spec = importlib.util.spec_from_file_location(module_name, str(file_path))
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class LegacyVoiceAdapter:
    """Conecta os scripts antigos de voz/microfone sem quebrar o runner se algum simbolo mudar."""

    def __init__(self, base_dir: Path) -> None:
        self.base_dir = base_dir
        self.patch_mic_mod = load_optional_module("sayuri_patch_mic", base_dir / "_patch_mic.py")
        self.voz_mod = load_optional_module("sayuri_voz", base_dir / "voz_sayuri.py")
        self.voz_live_mod = load_optional_module("sayuri_voz_live", base_dir / "voz_ao_vivo_sayuri.py")

    def apply_mic_patch(self) -> Any:
        for attr in ("apply_patch", "patch_mic", "main"):
            fn = getattr(self.patch_mic_mod, attr, None)
            if callable(fn):
                return fn()
        return None

    def listen_once(self) -> str:
        for mod in (self.voz_live_mod, self.voz_mod):
            if mod is None:
                continue
            for fn_name in ("ouvir", "listen_once", "capturar_voz", "escutar", "recognize_speech"):
                fn = getattr(mod, fn_name, None)
                if callable(fn):
                    result = fn()
                    if result:
                        return str(result).strip()
        return ""

    def speak(self, text: str) -> bool:
        for mod in (self.voz_live_mod, self.voz_mod):
            if mod is None:
                continue
            for fn_name in ("falar", "speak", "say", "tts"):
                fn = getattr(mod, fn_name, None)
                if callable(fn):
                    fn(text)
                    return True
        return False

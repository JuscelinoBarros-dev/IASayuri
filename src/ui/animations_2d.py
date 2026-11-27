from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class AnimationSpec2D:
    anim_id: str
    label: str
    emocao: str
    fps: int
    accent: str
    asset_rel: str


ANIMATIONS_2D: tuple[AnimationSpec2D, ...] = (
    AnimationSpec2D("idle_respirar", "Respiração Base", "neutra", 12, "#7aa2f7", "idle_respirar.gif"),
    AnimationSpec2D("piscar_suave", "Piscar Suave", "neutra", 12, "#89b4fa", "piscar_suave.gif"),
    AnimationSpec2D("ouvindo_atento", "Ouvindo Atento", "neutra", 15, "#74c7ec", "ouvindo_atento.gif"),
    AnimationSpec2D("pensando_busca", "Pensando / Busca", "determinada", 15, "#cba6f7", "pensando_busca.gif"),
    AnimationSpec2D("falar_onda", "Fala em Onda", "determinada", 18, "#94e2d5", "falar_onda.gif"),
    AnimationSpec2D("foco_determinado", "Foco Determinado", "determinada", 14, "#f9e2af", "foco_determinado.gif"),
    AnimationSpec2D("sorriso_charme", "Sorriso Charmoso", "charmosa", 15, "#f5c2e7", "sorriso_charme.gif"),
    AnimationSpec2D("brilho_encanto", "Brilho Encantado", "charmosa", 16, "#eba0ac", "brilho_encanto.gif"),
    AnimationSpec2D("olhar_manhoso", "Olhar Manhoso", "manhosa", 14, "#fab387", "olhar_manhoso.gif"),
    AnimationSpec2D("provocacao_leve", "Manha Leve", "manhosa", 15, "#f38ba8", "provocacao_leve.gif"),
    AnimationSpec2D("modo_local_pulse", "Pulso Local (Qwen3)", "determinada", 12, "#a6e3a1", "modo_local_pulse.gif"),
    AnimationSpec2D("modo_aberto_brilho", "Brilho Aberto (GenAI)", "charmosa", 14, "#89dceb", "modo_aberto_brilho.gif"),
)

EMOTION_TO_ANIMATION: dict[str, str] = {
    "neutra": "idle_respirar",
    "charmosa": "sorriso_charme",
    "manhosa": "olhar_manhoso",
    "determinada": "foco_determinado",
}


class Animation2DManager:
    """Gerencia as 12 animações 2D da Sayuri V3 com fallback leve sem assets externos."""

    def __init__(self, assets_dir: Path | None = None) -> None:
        self.assets_dir = assets_dir or Path("assets/animations_2d")
        self._by_id: dict[str, AnimationSpec2D] = {a.anim_id: a for a in ANIMATIONS_2D}
        self.current_id: str = ANIMATIONS_2D[0].anim_id

    def list_animations(self) -> list[AnimationSpec2D]:
        return list(ANIMATIONS_2D)

    def get(self, anim_id: str) -> AnimationSpec2D:
        return self._by_id.get(anim_id, self._by_id[ANIMATIONS_2D[0].anim_id])

    def set_animation(self, anim_id: str) -> AnimationSpec2D:
        spec = self.get(anim_id)
        self.current_id = spec.anim_id
        return spec

    def sync_from_turn(self, emocao: str, *, mode: str = "local", speaking: bool = False, searching: bool = False) -> AnimationSpec2D:
        if searching:
            return self.set_animation("pensando_busca")
        if speaking:
            return self.set_animation("falar_onda")
        emo = (emocao or "neutra").strip().lower()
        target_id = EMOTION_TO_ANIMATION.get(emo)
        if not target_id:
            target_id = "modo_local_pulse" if mode == "local" else "modo_aberto_brilho"
        return self.set_animation(target_id)


    def legacy_avatar_path(self, emocao: str) -> Path | None:
        emo = (emocao or "neutra").strip().lower()
        if emo not in {"neutra", "charmosa", "manhosa", "determinada"}:
            emo = "neutra"
        filename = f"{emo}.png"
        search_dirs = [
            self.assets_dir.parent / "avatars",
            Path.home() / "Área de trabalho" / "SAYURI NEW" / "avatares",
            Path.home() / "Desktop" / "SAYURI NEW" / "avatares",
        ]
        for d in search_dirs:
            cand = d / filename
            if cand.exists() and cand.is_file():
                return cand
        return None

    def asset_path_if_exists(self, anim_id: str) -> Path | None:
        spec = self.get(anim_id)
        cand = self.assets_dir / spec.asset_rel
        return cand if cand.exists() and cand.is_file() else None

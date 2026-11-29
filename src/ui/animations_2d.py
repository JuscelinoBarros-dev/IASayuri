from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class AnimationSpec2D:
    anim_id: str
    label: str
    emocao: str
    fps: int
    accent: str
    asset_rel: str
    pose_files: tuple[str, ...] = field(default_factory=tuple)
    step_ms: int = 550


POSE_FILENAMES: dict[str, str] = {
    "danca": "01_danca.png",
    "empolgada": "02_empolgada.png",
    "celebrando": "03_celebrando.png",
    "despedindo_se": "04_despedindo_se.png",
    "seduzindo": "05_seduzindo.png",
    "atenta": "06_atenta.png",
    "focada_olhar_fixo": "07_focada_olhar_fixo.png",
    "curiosa": "08_curiosa.png",
    "surpresa": "09_surpresa.png",
    "timida_sem_graca": "10_timida_sem_graca.png",
    "orgulhosa": "11_orgulhosa.png",
    "preocupada": "12_preocupada.png",
    "confusa": "13_confusa.png",
    "agradecida": "14_agradecida.png",
    "trabalhando_execucao": "15_trabalhando_execucao.png",
    "descanso_silencioso": "16_descanso_silencioso.png",
    "parada": "17_parada.png",
    "entediada": "18_entediada.png",
    "carente": "19_carente.png",
    "sonolenta": "20_sonolenta.png",
    "irritada": "21_irritada.png",
    "feliz": "22_feliz.png",
    "falando": "23_falando.png",
    "pensando": "24_pensando.png",
    "concentrada_ouvir": "25_concentrada_ouvir.png",
}

EMOTION_TO_POSE: dict[str, str] = {
    "neutra": "17_parada.png",
    "charmosa": "05_seduzindo.png",
    "manhosa": "19_carente.png",
    "determinada": "07_focada_olhar_fixo.png",
}

ANIMATIONS_2D: tuple[AnimationSpec2D, ...] = (
    AnimationSpec2D("idle_respirar", "Respiração Base", "neutra", 12, "#7aa2f7", "17_parada.png", ("17_parada.png", "06_atenta.png"), 1400),
    AnimationSpec2D("piscar_suave", "Piscar / Atenção", "neutra", 12, "#89b4fa", "06_atenta.png", ("06_atenta.png", "17_parada.png"), 900),
    AnimationSpec2D("ouvindo_atento", "Ouvindo Atento", "neutra", 15, "#74c7ec", "25_concentrada_ouvir.png", ("25_concentrada_ouvir.png", "06_atenta.png"), 750),
    AnimationSpec2D("pensando_busca", "Pensando / Busca", "determinada", 15, "#cba6f7", "24_pensando.png", ("24_pensando.png", "08_curiosa.png"), 650),
    AnimationSpec2D("falar_onda", "Fala Expressiva", "determinada", 18, "#94e2d5", "23_falando.png", ("23_falando.png", "22_feliz.png", "23_falando.png", "07_focada_olhar_fixo.png"), 380),
    AnimationSpec2D("foco_determinado", "Foco Determinado", "determinada", 14, "#f9e2af", "07_focada_olhar_fixo.png", ("07_focada_olhar_fixo.png", "15_trabalhando_execucao.png"), 1100),
    AnimationSpec2D("sorriso_charme", "Sorriso & Wink", "charmosa", 15, "#f5c2e7", "05_seduzindo.png", ("05_seduzindo.png", "22_feliz.png", "05_seduzindo.png"), 480),
    AnimationSpec2D("brilho_encanto", "Charme & Timidez", "charmosa", 16, "#eba0ac", "05_seduzindo.png", ("10_timida_sem_graca.png", "05_seduzindo.png", "22_feliz.png"), 520),
    AnimationSpec2D("olhar_manhoso", "Olhar Manhoso", "manhosa", 14, "#fab387", "19_carente.png", ("19_carente.png", "18_entediada.png"), 950),
    AnimationSpec2D("provocacao_leve", "Manha Leve", "manhosa", 15, "#f38ba8", "10_timida_sem_graca.png", ("10_timida_sem_graca.png", "19_carente.png"), 650),
    AnimationSpec2D("modo_local_pulse", "Pulso Local (Qwen3)", "determinada", 12, "#a6e3a1", "15_trabalhando_execucao.png", ("15_trabalhando_execucao.png", "07_focada_olhar_fixo.png"), 900),
    AnimationSpec2D("modo_aberto_brilho", "Brilho Aberto (GenAI)", "charmosa", 14, "#89dceb", "02_empolgada.png", ("02_empolgada.png", "22_feliz.png"), 700),
    *(
        AnimationSpec2D(
            anim_id=f"pose_{chave}",
            label=f"Pose: {chave.replace('_', ' ').title()}",
            emocao=(
                "charmosa" if chave in {"danca", "empolgada", "celebrando", "seduzindo", "feliz", "orgulhosa", "agradecida"}
                else "manhosa" if chave in {"carente", "sonolenta", "entediada", "timida_sem_graca", "descanso_silencioso", "irritada"}
                else "determinada" if chave in {"focada_olhar_fixo", "trabalhando_execucao", "falando", "pensando", "concentrada_ouvir"}
                else "neutra"
            ),
            fps=12,
            accent="#cba6f7",
            asset_rel=fname,
            pose_files=(fname,),
            step_ms=650,
        )
        for chave, fname in POSE_FILENAMES.items()
    ),
)

EMOTION_TO_ANIMATION: dict[str, str] = {
    "neutra": "idle_respirar",
    "charmosa": "sorriso_charme",
    "manhosa": "olhar_manhoso",
    "determinada": "foco_determinado",
}


class Animation2DManager:
    """Gerencia as 25 poses da Sayuri V3 com sequências leves e fallback para avatares legados."""

    def __init__(self, assets_dir: Path | None = None, poses_dir: Path | None = None) -> None:
        self.assets_dir = assets_dir or Path("assets/animations_2d")
        self.poses_dir = poses_dir or (self.assets_dir.parent / "sayuri_poses")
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

    def sync_from_turn(
        self,
        emocao: str,
        *,
        mode: str = "local",
        speaking: bool = False,
        searching: bool = False,
    ) -> AnimationSpec2D:
        emo = (emocao or "neutra").strip().lower()
        if emo not in EMOTION_TO_ANIMATION:
            emo = "neutra"
        if searching:
            return self.set_animation("pensando_busca")
        if speaking:
            return self.set_animation("falar_onda")
        target_id = EMOTION_TO_ANIMATION.get(emo)
        if not target_id:
            target_id = "modo_local_pulse" if mode == "local" else "modo_aberto_brilho"
        return self.set_animation(target_id)

    def pose_path(self, filename: str) -> Path | None:
        clean_name = Path(filename).name
        for base in (self.poses_dir, self.assets_dir):
            cand = base / clean_name
            if cand.exists() and cand.is_file():
                return cand
        return None

    def legacy_avatar_path(self, emocao: str) -> Path | None:
        emo = (emocao or "neutra").strip().lower()
        if emo not in EMOTION_TO_POSE:
            emo = "neutra"
        pose_cand = self.pose_path(EMOTION_TO_POSE[emo])
        if pose_cand is not None:
            return pose_cand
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
        return self.pose_path(spec.asset_rel)

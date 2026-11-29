from pathlib import Path
from PIL import Image, ImageOps

POSES_GRADE_1 = [
    "01_danca",
    "02_empolgada",
    "03_celebrando",
    "04_despedindo_se",
    "05_seduzindo",
    "06_atenta",
    "07_focada_olhar_fixo",
    "08_curiosa",
    "09_surpresa",
    "10_timida_sem_graca",
    "11_orgulhosa",
    "12_preocupada",
    "13_confusa",
    "14_agradecida",
    "15_trabalhando_execucao",
    "16_descanso_silencioso",
]

POSES_GRADE_2 = [
    "17_parada",
    "18_entediada",
    "19_carente",
    "20_sonolenta",
    "21_irritada",
    "22_feliz",
    "23_falando",
    "24_pensando",
    "25_concentrada_ouvir",
]


def recorta_grade(
    img_path: Path,
    rows: int,
    cols: int,
    nomes: list[str],
    out_dir: Path,
    border_trim_px: int = 4,
    max_side: int | None = 640,
) -> None:
    if not img_path.exists():
        raise FileNotFoundError(f"Imagem não encontrada: {img_path}")

    with Image.open(img_path) as raw:
        im = ImageOps.exif_transpose(raw).convert("RGB")

    w, h = im.size
    cell_w = w / cols
    cell_h = h / rows
    out_dir.mkdir(parents=True, exist_ok=True)

    idx = 0
    for r in range(rows):
        for c in range(cols):
            if idx >= len(nomes):
                break
            left = int(round(c * cell_w)) + border_trim_px
            top = int(round(r * cell_h)) + border_trim_px
            right = int(round((c + 1) * cell_w)) - border_trim_px
            bottom = int(round((r + 1) * cell_h)) - border_trim_px

            crop = im.crop((left, top, right, bottom))
            if max_side and max(crop.size) > max_side:
                crop.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)

            destino = out_dir / f"{nomes[idx]}.png"
            crop.save(destino, format="PNG", optimize=True)
            print(f"Salvo: {destino} ({crop.size[0]}x{crop.size[1]})")
            idx += 1


if __name__ == "__main__":
    base_dir = Path("/home/juscelino-barros/Downloads")
    out_dir = Path("assets/sayuri_poses")

    grade1 = base_dir / "Gemini_Generated_Image_cssraqcssraqcssr.jpeg"
    grade2 = base_dir / "Gemini_Generated_Image_obnbe6obnbe6obnb.jpeg"

    recorta_grade(grade1, rows=4, cols=4, nomes=POSES_GRADE_1, out_dir=out_dir, border_trim_px=4, max_side=640)
    recorta_grade(grade2, rows=3, cols=3, nomes=POSES_GRADE_2, out_dir=out_dir, border_trim_px=4, max_side=640)

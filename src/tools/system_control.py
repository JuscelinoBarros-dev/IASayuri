from __future__ import annotations

import os
import re
import shutil
import subprocess
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

ActionKind = Literal[
    "volume",
    "brightness",
    "media",
    "open_app",
    "close_app",
    "process_info",
    "system_status",
    "read_file",
    "trash",
    "confirm_required",
    "none",
]

ALLOWED_DIRS: tuple[Path, ...] = (
    Path.home() / "IASayuri",
    Path.home() / "Documentos",
    Path.home() / "Documents",
    Path.home() / "Downloads",
    Path.home() / "Desktop",
)

TEXT_EXTS = {
    ".txt", ".md", ".py", ".json", ".log", ".csv", ".sh", ".yaml", ".yml",
    ".toml", ".ini", ".cfg", ".conf", ".env", ".html", ".css", ".js", ".ts",
}


@dataclass
class SystemCommandResult:
    handled: bool
    kind: ActionKind
    message: str
    requires_confirmation: bool = False
    pending_action: str | None = None


def _norm(text: str) -> str:
    s = unicodedata.normalize("NFKD", (text or "").lower())
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", s).strip()


def _run_cmd(args: list[str], timeout: float = 6.0) -> tuple[bool, str]:
    try:
        proc = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        out = (proc.stdout or proc.stderr or "").strip()
        return proc.returncode == 0, out
    except Exception as exc:
        return False, str(exc)


def _extract_app_name(low: str) -> str:
    cleaned = re.sub(
        r"^(?:abra|abrir|abre|feche|fechar|fecha|encerre|encerrar|matar|mate)\s+(?:o|a|os|as)?\s*",
        "",
        low.strip(),
        flags=re.IGNORECASE,
    )
    return cleaned.strip(" ?!.")


def _is_within_allowed(path: Path) -> bool:
    resolved = path.resolve()
    for base in ALLOWED_DIRS:
        b_res = base.resolve()
        if resolved == b_res or b_res in resolved.parents:
            return True
    return False


def _find_file_path(raw_text: str) -> Path | None:
    match = re.search(r"([~/][A-Za-z0-9_./\-]+\.[A-Za-z0-9]{1,10})", raw_text)
    if match:
        candidate = Path(os.path.expanduser(match.group(1)))
        if candidate.exists() and candidate.is_file() and _is_within_allowed(candidate):
            return candidate
    word_match = re.search(
        r"\b([A-Za-z0-9_\-]+\.(?:txt|md|py|json|log|csv|sh|yaml|yml|toml|ini|cfg))\b",
        raw_text,
        flags=re.IGNORECASE,
    )
    if word_match:
        fname = word_match.group(1)
        for base in ALLOWED_DIRS:
            cand = base / fname
            if cand.exists() and cand.is_file() and _is_within_allowed(cand):
                return cand
        proj_root = Path.home() / "IASayuri"
        if proj_root.exists():
            for cand in proj_root.rglob(fname):
                if cand.is_file() and _is_within_allowed(cand):
                    return cand
    return None


def _get_backlight_dir() -> Path | None:
    root = Path("/sys/class/backlight")
    if not root.exists():
        return None
    entries = sorted(root.iterdir())
    return entries[0] if entries else None


def _handle_brightness(low: str) -> SystemCommandResult | None:
    m_pct = re.search(r"\bbrilho\b.*?\b(\d{1,3})\s*%?", low)
    step_up = any(k in low for k in ("aumenta o brilho", "aumentar o brilho", "mais brilho", "subir brilho", "sobe o brilho"))
    step_down = any(k in low for k in ("diminui o brilho", "diminuir o brilho", "abaixa o brilho", "baixar o brilho", "menos brilho"))
    query_b = any(k in low for k in ("qual o brilho", "nivel do brilho", "nível do brilho", "brilho atual"))

    if not (m_pct or step_up or step_down or query_b):
        return None

    if shutil.which("brightnessctl"):
        if query_b:
            ok, cur = _run_cmd(["brightnessctl", "get"])
            _, mx = _run_cmd(["brightnessctl", "max"])
            if ok and cur.isdigit() and mx.isdigit() and int(mx) > 0:
                pct = round(int(cur) * 100 / int(mx))
                return SystemCommandResult(True, "brightness", f"O brilho está em {pct}%.")
        if m_pct:
            pct = max(5, min(100, int(m_pct.group(1))))
            ok, _ = _run_cmd(["brightnessctl", "set", f"{pct}%"])
            if ok:
                return SystemCommandResult(True, "brightness", f"Brilho ajustado para {pct}%.")
        if step_up:
            ok, _ = _run_cmd(["brightnessctl", "set", "+10%"])
            if ok:
                return SystemCommandResult(True, "brightness", "Aumentei o brilho em 10%.")
        if step_down:
            ok, _ = _run_cmd(["brightnessctl", "set", "10%-"])
            if ok:
                return SystemCommandResult(True, "brightness", "Diminuí o brilho em 10%.")

    bl = _get_backlight_dir()
    if bl and (bl / "brightness").exists() and (bl / "max_brightness").exists():
        try:
            cur_v = int((bl / "brightness").read_text().strip())
            max_v = int((bl / "max_brightness").read_text().strip())
            if max_v <= 0:
                return SystemCommandResult(True, "brightness", "Não consegui ler o brilho máximo da tela.")
            cur_pct = round(cur_v * 100 / max_v)
            if query_b:
                return SystemCommandResult(True, "brightness", f"O brilho está em cerca de {cur_pct}%.")
            target_pct = None
            if m_pct:
                target_pct = max(5, min(100, int(m_pct.group(1))))
            elif step_up:
                target_pct = min(100, cur_pct + 10)
            elif step_down:
                target_pct = max(5, cur_pct - 10)
            if target_pct is not None:
                new_v = max(1, min(max_v, round(target_pct * max_v / 100)))
                (bl / "brightness").write_text(str(new_v))
                return SystemCommandResult(True, "brightness", f"Brilho ajustado para {target_pct}%.")
        except PermissionError:
            return SystemCommandResult(
                True,
                "brightness",
                "Sem permissão direta para alterar o brilho sem brightnessctl ou regra udev.",
            )
        except Exception as exc:
            return SystemCommandResult(True, "brightness", f"Falha ao ajustar brilho: {exc}")

    return SystemCommandResult(
        True,
        "brightness",
        "Controle de brilho não disponível neste dispositivo agora.",
    )


def _handle_system_status(low: str) -> SystemCommandResult | None:
    if not any(
        k in low
        for k in (
            "como esta o pc",
            "status do sistema",
            "uso de memoria",
            "memoria ram",
            "espaco em disco",
            "disco livre",
            "carga do sistema",
        )
    ):
        return None

    parts: list[str] = []

    mem_info: dict[str, int] = {}
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            cols = line.split()
            if len(cols) >= 2 and cols[1].isdigit():
                mem_info[cols[0].rstrip(":")] = int(cols[1])
        total_gb = mem_info.get("MemTotal", 0) / (1024 * 1024)
        avail_gb = mem_info.get("MemAvailable", 0) / (1024 * 1024)
        if total_gb > 0:
            used_pct = round((1 - avail_gb / total_gb) * 100)
            parts.append(f"RAM em {used_pct}% ({avail_gb:.1f} GB livres de {total_gb:.1f} GB)")
    except Exception:
        pass

    ok_df, out_df = _run_cmd(["df", "-h", str(Path.home())])
    if ok_df and len(out_df.splitlines()) >= 2:
        cols = out_df.splitlines()[-1].split()
        if len(cols) >= 5:
            parts.append(f"disco com {cols[3]} livres ({cols[4]} usado)")

    try:
        load1, _, _ = os.getloadavg()
        parts.append(f"carga média de {load1:.2f}")
    except Exception:
        pass

    if not parts:
        return SystemCommandResult(True, "system_status", "Não consegui ler os indicadores do sistema.")
    return SystemCommandResult(True, "system_status", "Resumo: " + ", ".join(parts) + ".")


def _handle_process_check(low: str) -> SystemCommandResult | None:
    if not any(k in low for k in ("processo", "esta aberto", "esta rodando", "processos pesados")):
        return None

    if "processos pesados" in low:
        ok, out = _run_cmd(["ps", "-eo", "comm,%mem,%cpu", "--sort=-%mem"])
        if ok and out:
            lines = [ln.strip() for ln in out.splitlines()[1:6] if ln.strip()]
            if lines:
                return SystemCommandResult(True, "process_info", "Top memória: " + " | ".join(lines) + ".")

    m_proc = re.search(r"\b(?:o|a)?\s*([a-z0-9_.-]+)\s+(?:esta|esta\s+mesmo)\s+(?:aberto|rodando)", low)
    if m_proc and shutil.which("pgrep"):
        target = m_proc.group(1)
        ok, out = _run_cmd(["pgrep", "-fc", target])
        count = int(out) if ok and out.isdigit() else 0
        if count > 0:
            return SystemCommandResult(True, "process_info", f"Sim, {target} está rodando ({count} processo(s)).")
        return SystemCommandResult(True, "process_info", f"Não encontrei {target} rodando agora.")

    return None


def _evaluate_file_locally(path: Path, low: str) -> str:
    size_bytes = path.stat().st_size
    raw_content = path.read_text(encoding="utf-8", errors="replace")
    lines = raw_content.splitlines()
    total_lines = len(lines)
    snippet = raw_content[:4000]

    errors = sum(1 for ln in lines if re.search(r"\b(?:error|erro|exception|traceback|critical|fail|falha)\b", ln, re.I))
    warns = sum(1 for ln in lines if re.search(r"\b(?:warn|aviso|warning)\b", ln, re.I))

    head_preview = re.sub(r"\s+", " ", " ".join(lines[:6]))[:240]
    tail_preview = re.sub(r"\s+", " ", " ".join(lines[-4:]))[:200] if total_lines > 6 else ""

    summary_parts = [
        f"Arquivo {path.name} ({total_lines} linhas, {size_bytes} bytes).",
        f"Início: {head_preview}." if head_preview else "",
    ]
    if tail_preview and any(w in low for w in ("fim", "final", "ultimas", "últimas", "log", "avalia", "avaliar", "resume", "resumir")):
        summary_parts.append(f"Trecho final: {tail_preview}.")
    if errors or warns:
        summary_parts.append(f"Ocorrências: {errors} erro(s) e {warns} aviso(s).")
    return " ".join(p for p in summary_parts if p).strip()


def handle_system_command(text: str) -> SystemCommandResult:
    raw = (text or "").strip()
    low_raw = raw.lower()
    low = _norm(raw)
    if not low:
        return SystemCommandResult(False, "none", "")

    # 1. Lixeira: esvaziar exige confirmação explícita
    if ("esvaziar" in low or "esvazia" in low) and "lixeira" in low:
        return SystemCommandResult(
            handled=True,
            kind="confirm_required",
            message="Esvaziar a lixeira apaga os itens permanentemente. Confirma que quer esvaziar a lixeira?",
            requires_confirmation=True,
            pending_action="empty_trash",
        )

    # Mover arquivo permitido para a lixeira via gio trash
    if ("lixeira" in low or "mover para lixeira" in low) and shutil.which("gio"):
        fpath = _find_file_path(raw)
        if fpath:
            ok, out = _run_cmd(["gio", "trash", str(fpath)])
            if ok:
                return SystemCommandResult(True, "trash", f"Movi {fpath.name} para a lixeira.")
            return SystemCommandResult(True, "trash", f"Não consegui mover {fpath.name} para a lixeira: {out}")

    # Confirmação obrigatória para exclusão ou desinstalação
    if any(k in low for k in ("excluir", "deletar", "apagar", "remover arquivo", "rm ", "desinstalar", "apt remove", "apt purge")):
        return SystemCommandResult(
            handled=True,
            kind="confirm_required",
            message="Essa ação pode apagar arquivos ou remover programas do sistema. Confirma que quer que eu execute isso?",
            requires_confirmation=True,
            pending_action=raw,
        )

    # 2. Volume do sistema (pactl)
    vol_pct = re.search(r"(?:volume|som)\s+(?:em|para|a)?\s*(\d{1,3})\s*%?", low)
    if vol_pct and shutil.which("pactl"):
        pct = max(0, min(150, int(vol_pct.group(1))))
        ok, _ = _run_cmd(["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{pct}%"])
        if ok:
            return SystemCommandResult(True, "volume", f"Volume ajustado para {pct}%.")

    if any(k in low for k in ("aumentar o volume", "aumenta o volume", "aumentar volume", "aumenta volume", "mais alto")) and shutil.which("pactl"):
        ok, _ = _run_cmd(["pactl", "set-sink-volume", "@DEFAULT_SINK@", "+10%"])
        if ok:
            return SystemCommandResult(True, "volume", "Aumentei o volume em 10%.")

    if any(k in low for k in ("baixar o volume", "baixa o volume", "diminuir o volume", "diminui o volume", "mais baixo")) and shutil.which("pactl"):
        ok, _ = _run_cmd(["pactl", "set-sink-volume", "@DEFAULT_SINK@", "-10%"])
        if ok:
            return SystemCommandResult(True, "volume", "Baixei o volume em 10%.")

    if any(k in low for k in ("mutar", "mudo", "silenciar")) and shutil.which("pactl"):
        ok, _ = _run_cmd(["pactl", "set-sink-mute", "@DEFAULT_SINK@", "1"])
        if ok:
            return SystemCommandResult(True, "volume", "Áudio silenciado.")

    if any(k in low for k in ("desmutar", "tirar o mudo", "ativar som")) and shutil.which("pactl"):
        ok, _ = _run_cmd(["pactl", "set-sink-mute", "@DEFAULT_SINK@", "0"])
        if ok:
            return SystemCommandResult(True, "volume", "Som ativado novamente.")

    # 3. Brilho
    b_res = _handle_brightness(low)
    if b_res:
        return b_res

    # 4. Status do sistema e processos
    st_res = _handle_system_status(low)
    if st_res:
        return st_res

    pr_res = _handle_process_check(low)
    if pr_res:
        return pr_res

    # 5. Controle de mídia (playerctl)
    if shutil.which("playerctl"):
        if any(k in low for k in ("pausar musica", "pausa musica", "pausar a musica", "pausa a musica", "pause")):
            ok, _ = _run_cmd(["playerctl", "pause"])
            if ok:
                return SystemCommandResult(True, "media", "Música pausada.")
        if any(k in low for k in ("tocar musica", "toca musica", "continuar musica", "retomar musica", "play")):
            ok, _ = _run_cmd(["playerctl", "play"])
            if ok:
                return SystemCommandResult(True, "media", "Retomando a reprodução.")
        if any(k in low for k in ("proxima musica", "pular musica", "next")):
            ok, _ = _run_cmd(["playerctl", "next"])
            if ok:
                return SystemCommandResult(True, "media", "Passei para a próxima faixa.")

    # 6. Abrir aplicativo
    if re.match(r"^(?:abra|abrir|abre)\s+", low_raw):
        target = _extract_app_name(low_raw)
        app_aliases = {
            "vs code": "code",
            "vscode": "code",
            "visual studio code": "code",
            "navegador": "google-chrome",
            "chrome": "google-chrome",
            "terminal": "gnome-terminal",
            "arquivos": "nautilus",
        }
        binary = app_aliases.get(target, target.split()[0] if target else "")
        if binary and shutil.which(binary):
            try:
                subprocess.Popen([binary], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return SystemCommandResult(True, "open_app", f"Abri {target or binary}.")
            except Exception as exc:
                return SystemCommandResult(True, "open_app", f"Não consegui abrir {target}: {exc}")

    # 7. Fechar aplicativo
    if re.match(r"^(?:feche|fechar|fecha|encerre|encerrar)\s+", low_raw):
        target = _extract_app_name(low_raw)
        proc_map = {
            "vs code": "code",
            "vscode": "code",
            "visual studio code": "code",
            "chrome": "chrome",
            "navegador": "chrome",
        }
        proc_name = proc_map.get(target, target.split()[0] if target else "")
        if proc_name and shutil.which("pkill"):
            ok, _ = _run_cmd(["pkill", "-f", proc_name])
            if ok:
                return SystemCommandResult(True, "close_app", f"Fechei {target or proc_name}.")
            return SystemCommandResult(True, "close_app", f"Não encontrei {target or proc_name} aberto no momento.")

    # 8. Ler / avaliar arquivo local em pastas permitidas
    if any(k in low for k in ("leia", "ler", "resuma", "resumir", "avalie", "avaliar", "mostre o conteudo", "mostra o arquivo")):
        fpath = _find_file_path(raw)
        if fpath:
            try:
                if fpath.suffix.lower() not in TEXT_EXTS:
                    return SystemCommandResult(True, "read_file", f"O arquivo {fpath.name} não é de texto simples suportado para leitura direta.")
                return SystemCommandResult(True, "read_file", _evaluate_file_locally(fpath, low))
            except Exception as exc:
                return SystemCommandResult(True, "read_file", f"Erro ao ler {fpath.name}: {exc}")

    return SystemCommandResult(False, "none", "")

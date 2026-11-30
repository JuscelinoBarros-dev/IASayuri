from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any


@dataclass
class VoiceActionResult:
    handled: bool
    kind: str
    message: str
    data: dict[str, Any] | None = None


_TIMERS: list[dict[str, Any]] = []
_TIMERS_LOCK = threading.Lock()
_NEXT_TIMER_ID = 1

_LAST_MEDIA_CONTEXT_STATUS: dict[str, Any] = {
    "domain": "none",
    "action": "",
    "ok": None,
    "detail": "",
    "timestamp": "",
}


def _record_status(domain: str, action: str, ok: bool, detail: str) -> None:
    _LAST_MEDIA_CONTEXT_STATUS.update(
        {
            "domain": domain,
            "action": action,
            "ok": ok,
            "detail": detail,
            "timestamp": datetime.now().isoformat(timespec="seconds"),
        }
    )


def get_last_media_context_status() -> dict[str, Any]:
    """Retorna o último diagnóstico interno de mídia, contexto de tela ou rotina."""
    return dict(_LAST_MEDIA_CONTEXT_STATUS)


def _user_env() -> dict[str, str]:
    env = os.environ.copy()
    env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    env.setdefault("DISPLAY", ":0")
    return env


def _run(cmd: list[str], timeout: float = 5.0) -> tuple[bool, str, str]:
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=_user_env(),
        )
        return proc.returncode == 0, (proc.stdout or "").strip(), (proc.stderr or "").strip()
    except Exception as exc:
        return False, "", f"{type(exc).__name__}:{exc}"


# ---------------------------------------------------------------------------
# 1. Controle de mídia granular (MPRIS / playerctl)
# ---------------------------------------------------------------------------

def media_control(command: str) -> VoiceActionResult:
    """Executa comandos de mídia (play/pause, próximo, anterior, seek, status)."""
    pctl = shutil.which("playerctl")
    if not pctl:
        _record_status("media", command, False, "playerctl não instalado")
        return VoiceActionResult(True, "media_control", "Não encontrei o playerctl instalado para controlar a mídia.")

    cmd_map: dict[str, list[str]] = {
        "toggle": [pctl, "play-pause"],
        "pause": [pctl, "pause"],
        "play": [pctl, "play"],
        "next": [pctl, "next"],
        "previous": [pctl, "previous"],
        "forward_10": [pctl, "position", "10+"],
        "rewind_10": [pctl, "position", "10-"],
    }

    if command == "now_playing":
        ok_st, status_out, _ = _run([pctl, "status"])
        ok_md, meta_out, err_md = _run([pctl, "metadata", "--format", "{{artist}} - {{title}}"])
        clean_meta = meta_out.strip(" -")
        if ok_st and clean_meta:
            detail = f"{status_out}: {clean_meta}"
            _record_status("media", "now_playing", True, detail)
            return VoiceActionResult(True, "media_info", f"Agora está {status_out.lower()}: {clean_meta}.", {"status": status_out, "track": clean_meta})
        _record_status("media", "now_playing", False, err_md or "sem mídia ativa")
        return VoiceActionResult(True, "media_info", "Não identifiquei nenhuma mídia tocando no momento.")

    args = cmd_map.get(command)
    if not args:
        return VoiceActionResult(False, "media_control", "")

    ok, out, err = _run(args)
    detail = out or err or command
    _record_status("media", command, ok, detail)
    if not ok:
        return VoiceActionResult(True, "media_control", f"Não consegui executar o comando de mídia ({command}).")

    friendly = {
        "toggle": "Pronto, alternei reprodução/pausa.",
        "pause": "Mídia pausada.",
        "play": "Retomei a reprodução.",
        "next": "Passei para a próxima faixa.",
        "previous": "Voltei para a faixa anterior.",
        "forward_10": "Avancei 10 segundos.",
        "rewind_10": "Voltei 10 segundos.",
    }
    return VoiceActionResult(True, "media_control", friendly.get(command, "Comando de mídia executado."))


# ---------------------------------------------------------------------------
# 2. Percepção de janela ativa, clipboard e OCR sob demanda
# ---------------------------------------------------------------------------

def get_active_window_info() -> dict[str, str]:
    """Lê título e classe/ID da janela ativa via xdotool ou wmctrl."""
    if shutil.which("xdotool"):
        ok_id, wid, _ = _run(["xdotool", "getactivewindow"])
        if ok_id and wid:
            _, title, _ = _run(["xdotool", "getwindowname", wid])
            info = {"window_id": wid, "title": title}
            _record_status("context", "active_window", True, title or wid)
            return info
    if shutil.which("wmctrl"):
        ok_l, out, _ = _run(["wmctrl", "-l"])
        if ok_l and out:
            last_line = out.splitlines()[-1]
            _record_status("context", "active_window", True, last_line)
            return {"window_id": "", "title": last_line}
    _record_status("context", "active_window", False, "xdotool/wmctrl indisponível")
    return {"window_id": "", "title": ""}


def list_open_windows(max_items: int = 15) -> list[dict[str, str]]:
    """Lista janelas visíveis da sessão via xdotool ou wmctrl."""
    windows: list[dict[str, str]] = []
    seen_titles: set[str] = set()

    if shutil.which("xdotool"):
        ok_s, out, _ = _run(["xdotool", "search", "--onlyvisible", "--name", ""])
        if ok_s and out:
            for raw_id in out.splitlines():
                wid = raw_id.strip()
                if not wid:
                    continue
                ok_t, title, _ = _run(["xdotool", "getwindowname", wid])
                clean_title = (title or "").strip()
                if not clean_title or clean_title in seen_titles:
                    continue
                seen_titles.add(clean_title)
                windows.append({"window_id": wid, "title": clean_title})
                if len(windows) >= max_items:
                    break

    if not windows and shutil.which("wmctrl"):
        ok_l, out, _ = _run(["wmctrl", "-l"])
        if ok_l and out:
            for line in out.splitlines():
                parts = line.split(None, 3)
                if len(parts) < 4:
                    continue
                wid, _, _, title = parts
                clean_title = title.strip()
                if not clean_title or clean_title in seen_titles:
                    continue
                seen_titles.add(clean_title)
                windows.append({"window_id": wid, "title": clean_title})
                if len(windows) >= max_items:
                    break

    if windows:
        _record_status("context", "open_windows", True, f"{len(windows)} janelas")
    else:
        _record_status("context", "open_windows", False, "nenhuma_janela_ou_ferramenta_indisponivel")
    return windows


def read_clipboard_text(max_chars: int = 800) -> str:
    """Lê texto atual da área de transferência (Wayland ou X11)."""
    candidates: list[list[str]] = []
    if shutil.which("wl-paste"):
        candidates.append(["wl-paste", "--no-newline"])
    if shutil.which("xclip"):
        candidates.append(["xclip", "-o", "-selection", "clipboard"])
    if shutil.which("xsel"):
        candidates.append(["xsel", "-ob"])

    for cmd in candidates:
        ok, out, _ = _run(cmd)
        if ok and out:
            trimmed = out[:max_chars]
            _record_status("context", "clipboard", True, f"{len(trimmed)} chars")
            return trimmed

    _record_status("context", "clipboard", False, "clipboard vazio ou ferramenta ausente")
    return ""


def capture_screen_ocr(max_chars: int = 900) -> str:
    """Captura tela temporária e extrai texto via tesseract (OCR sob demanda)."""
    tess = shutil.which("tesseract")
    if not tess:
        _record_status("context", "ocr", False, "tesseract não instalado")
        return ""

    shot_cmd: list[str] | None = None
    if shutil.which("grim"):
        shot_cmd = ["grim"]
    elif shutil.which("scrot"):
        shot_cmd = ["scrot", "-z"]
    elif shutil.which("import"):
        shot_cmd = ["import", "-window", "root"]

    if not shot_cmd:
        _record_status("context", "ocr", False, "nenhum capturador de tela (grim/scrot/import) encontrado")
        return ""

    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
        img_path = tmp.name

    try:
        full_shot = shot_cmd + [img_path]
        ok_s, _, err_s = _run(full_shot, timeout=8.0)
        if not ok_s or not Path(img_path).exists():
            _record_status("context", "ocr", False, err_s or "falha na captura de tela")
            return ""

        ok_o, text_out, err_o = _run([tess, img_path, "stdout", "--psm", "6"], timeout=12.0)
        clean = re.sub(r"\s+", " ", text_out).strip()[:max_chars]
        _record_status("context", "ocr", ok_o and bool(clean), err_o or f"{len(clean)} chars")
        return clean
    finally:
        try:
            Path(img_path).unlink(missing_ok=True)
        except Exception:
            pass


# ---------------------------------------------------------------------------
# 4. Operação de sistema, temporizadores, notas rápidas e status
# ---------------------------------------------------------------------------

def add_timer(seconds: int, label: str = "temporizador") -> dict[str, Any]:
    """Cria um temporizador em memória com prazo absoluto."""
    global _NEXT_TIMER_ID
    safe_sec = max(1, int(seconds))
    due = time.monotonic() + safe_sec
    with _TIMERS_LOCK:
        tid = _NEXT_TIMER_ID
        _NEXT_TIMER_ID += 1
        entry = {
            "id": tid,
            "label": label.strip() or "temporizador",
            "seconds": safe_sec,
            "due_monotonic": due,
            "created_at": datetime.now().isoformat(timespec="seconds"),
        }
        _TIMERS.append(entry)
    _record_status("routine", "add_timer", True, f"#{tid} em {safe_sec}s ({label})")
    return entry


def pop_due_timers() -> list[dict[str, Any]]:
    """Retorna e remove temporizadores já vencidos."""
    now = time.monotonic()
    due_items: list[dict[str, Any]] = []
    with _TIMERS_LOCK:
        remaining: list[dict[str, Any]] = []
        for item in _TIMERS:
            if item["due_monotonic"] <= now:
                due_items.append(item)
            else:
                remaining.append(item)
        _TIMERS[:] = remaining
    if due_items:
        _record_status("routine", "timer_due", True, f"{len(due_items)} vencido(s)")
    return due_items


def parse_duration_seconds(text: str) -> int | None:
    """Converte expressões como '15 minutos', '30 segundos' ou '1 hora' em segundos."""
    low = (text or "").lower()
    total = 0
    for m in re.finditer(r"(\d+)\s*(hora|horas|h|minuto|minutos|min|segundo|segundos|seg|s)\b", low):
        val = int(m.group(1))
        unit = m.group(2)
        if unit.startswith(("hora", "h")):
            total += val * 3600
        elif unit.startswith(("min",)):
            total += val * 60
        else:
            total += val
    return total if total > 0 else None


def save_quick_note(content: str, notes_dir: str = "memory/notes") -> Path:
    """Salva nota rápida em Markdown sem alterar o histórico principal."""
    clean = (content or "").strip()
    target_dir = Path(notes_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    file_path = target_dir / f"nota_{stamp}.md"
    file_path.write_text(f"- **Data:** {datetime.now().isoformat(timespec='seconds')}\n- **Nota:** {clean}\n", encoding="utf-8")
    _record_status("routine", "quick_note", True, str(file_path))
    return file_path


def get_system_vitals_summary() -> str:
    """Lê resumo rápido de carga, memória e disco no Linux."""
    parts: list[str] = []
    try:
        load1, load5, load15 = os.getloadavg()
        parts.append(f"carga {load1:.2f}/{load5:.2f}")
    except Exception:
        pass
    meminfo = Path("/proc/meminfo")
    if meminfo.exists():
        mem_total = mem_avail = 0
        for line in meminfo.read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.startswith("MemTotal:"):
                mem_total = int(line.split()[1]) // 1024
            elif line.startswith("MemAvailable:"):
                mem_avail = int(line.split()[1]) // 1024
        if mem_total > 0:
            used = mem_total - mem_avail
            parts.append(f"RAM {used}/{mem_total} MB")
    ok_d, df_out, _ = _run(["df", "-h", "/"])
    if ok_d and len(df_out.splitlines()) >= 2:
        cols = df_out.splitlines()[1].split()
        if len(cols) >= 5:
            parts.append(f"disco / {cols[4]} usado ({cols[3]} livres)")
    summary = ", ".join(parts) if parts else "métricas indisponíveis"
    _record_status("routine", "vitals", bool(parts), summary)
    return summary


def window_action(action: str) -> VoiceActionResult:
    """Ações leves de janela/área de trabalho (minimizar, fechar aba atual Ctrl+W)."""
    if action == "close_tab":
        if shutil.which("xdotool"):
            ok, _, err = _run(["xdotool", "key", "--clearmodifiers", "ctrl+w"])
            _record_status("window", "close_tab", ok, err or "ctrl+w enviado")
            return VoiceActionResult(True, "window_control", "Fechei a aba atual." if ok else "Não consegui enviar o atalho para fechar a aba.")
        _record_status("window", "close_tab", False, "xdotool ausente")
        return VoiceActionResult(True, "window_control", "Preciso do xdotool para fechar a aba atual.")

    if action == "minimize_window":
        if shutil.which("xdotool"):
            ok_w, wid, _ = _run(["xdotool", "getactivewindow"])
            if ok_w and wid:
                ok_m, _, err = _run(["xdotool", "windowminimize", wid])
                _record_status("window", "minimize_window", ok_m, err or wid)
                return VoiceActionResult(True, "window_control", "Minimizei a janela ativa." if ok_m else "Não consegui minimizar a janela ativa.")
        _record_status("window", "minimize_window", False, "xdotool ausente ou sem janela ativa")
        return VoiceActionResult(True, "window_control", "Não consegui minimizar a janela ativa.")

    return VoiceActionResult(False, "window_control", "")


def dump_state_json() -> str:
    return json.dumps(
        {
            "last_media_context": get_last_media_context_status(),
            "active_timers_count": len(_TIMERS),
        },
        ensure_ascii=False,
    )

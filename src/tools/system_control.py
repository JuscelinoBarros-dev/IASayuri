from __future__ import annotations

import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

ActionKind = Literal[
    "volume",
    "media",
    "open_app",
    "close_app",
    "read_file",
    "confirm_required",
    "none",
]


@dataclass
class SystemCommandResult:
    handled: bool
    kind: ActionKind
    message: str
    requires_confirmation: bool = False
    pending_action: str | None = None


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


def _find_file_path(raw_text: str) -> Path | None:
    match = re.search(r"([~/][A-Za-z0-9_./\-]+\.[A-Za-z0-9]{1,8})", raw_text)
    if match:
        candidate = Path(os.path.expanduser(match.group(1)))
        if candidate.exists() and candidate.is_file():
            return candidate
    word_match = re.search(r"([A-Za-z0-9_\-]+\.(?:txt|md|py|json|log|csv|sh|yaml|yml))", raw_text, flags=re.IGNORECASE)
    if word_match:
        for base in (Path.cwd(), Path.home() / "Documents", Path.home() / "Desktop", Path.home() / "Downloads"):
            cand = base / word_match.group(1)
            if cand.exists() and cand.is_file():
                return cand
    return None


def handle_system_command(text: str) -> SystemCommandResult:
    raw = (text or "").strip()
    low = raw.lower()
    if not low:
        return SystemCommandResult(False, "none", "")

    # 1. Confirmação obrigatória para exclusão ou desinstalação
    if any(k in low for k in ("excluir", "deletar", "apagar", "remover arquivo", "rm ", "desinstalar", "apt remove", "apt purge")):
        return SystemCommandResult(
            handled=True,
            kind="confirm_required",
            message="Essa ação pode apagar arquivos ou remover programas do sistema. Confirma que quer que eu execute isso?",
            requires_confirmation=True,
            pending_action=raw,
        )

    # 2. Volume do sistema (PulseAudio / PipeWire via pactl)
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

    # 3. Controle de mídia (playerctl)
    if shutil.which("playerctl"):
        if any(k in low for k in ("pausar música", "pausa música", "pausar a música", "pausa a música", "pause")):
            ok, _ = _run_cmd(["playerctl", "pause"])
            if ok:
                return SystemCommandResult(True, "media", "Música pausada.")
        if any(k in low for k in ("tocar música", "toca música", "continuar música", "retomar música", "play")):
            ok, _ = _run_cmd(["playerctl", "play"])
            if ok:
                return SystemCommandResult(True, "media", "Retomando a reprodução.")
        if any(k in low for k in ("próxima música", "proxima musica", "pular música", "next")):
            ok, _ = _run_cmd(["playerctl", "next"])
            if ok:
                return SystemCommandResult(True, "media", "Passei para a próxima faixa.")

    # 4. Abrir aplicativo (incluindo VS Code)
    if re.match(r"^(?:abra|abrir|abre)\s+", low):
        target = _extract_app_name(low)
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

    # 5. Fechar aplicativo
    if re.match(r"^(?:feche|fechar|fecha|encerre|encerrar)\s+", low):
        target = _extract_app_name(low)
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

    # 6. Ler / resumir arquivo local
    if any(k in low for k in ("leia", "ler", "resuma", "resumir", "mostre o conteúdo", "mostra o arquivo")):
        fpath = _find_file_path(raw)
        if fpath:
            try:
                content = fpath.read_text(encoding="utf-8", errors="replace").strip()
                preview = re.sub(r"\s+", " ", content)[:350]
                return SystemCommandResult(
                    True,
                    "read_file",
                    f"Arquivo {fpath.name}: {preview}{'…' if len(content) > 350 else ''}",
                )
            except Exception as exc:
                return SystemCommandResult(True, "read_file", f"Erro ao ler {fpath.name}: {exc}")

    return SystemCommandResult(False, "none", "")

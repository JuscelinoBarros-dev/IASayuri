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
    "focus_window",
    "open_folder",
    "cpu_temp",
    "network_info",
    "battery_info",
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


def _summarize_python_ast(raw_content: str) -> str:
    import ast

    try:
        tree = ast.parse(raw_content)
    except SyntaxError:
        return ""
    classes = [n.name for n in tree.body if isinstance(n, ast.ClassDef)]
    funcs = [
        n.name
        for n in tree.body
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and not n.name.startswith("_")
    ]
    private_funcs = [
        n.name
        for n in tree.body
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("_") and not n.name.startswith("__")
    ]
    pieces: list[str] = []
    if classes:
        pieces.append("classes: " + ", ".join(classes[:6]))
    if funcs:
        pieces.append("funções: " + ", ".join(funcs[:8]))
    elif private_funcs:
        pieces.append("auxiliares: " + ", ".join(private_funcs[:6]))
    return "; ".join(pieces)


def _extract_paragraphs(lines: list[str], max_items: int = 2, max_chars: int = 240) -> str:
    paragraphs: list[str] = []
    buf: list[str] = []
    for line in lines:
        s = line.strip().lstrip("#*- ").strip()
        if not s:
            if buf:
                paragraphs.append(re.sub(r"\s+", " ", " ".join(buf)))
                buf = []
                if len(paragraphs) >= max_items:
                    break
            continue
        buf.append(s)
    if buf and len(paragraphs) < max_items:
        paragraphs.append(re.sub(r"\s+", " ", " ".join(buf)))
    joined = " | ".join(paragraphs)
    return joined[:max_chars].strip()


def _evaluate_file_locally(path: Path, low: str) -> str:
    size_bytes = path.stat().st_size
    raw_content = path.read_text(encoding="utf-8", errors="replace")
    lines = raw_content.splitlines()
    total_lines = len(lines)

    ext = path.suffix.lower()
    summary_parts = [f"Arquivo {path.name} ({total_lines} linhas, {size_bytes} bytes)."]

    if ext == ".py":
        ast_summary = _summarize_python_ast(raw_content)
        if ast_summary:
            summary_parts.append(f"Estrutura: {ast_summary}.")
    elif ext in {".md", ".txt", ".rst", ".log"}:
        paras = _extract_paragraphs(lines, max_items=2, max_chars=240)
        if paras:
            summary_parts.append(f"Trecho: {paras}.")

    head_preview = re.sub(r"\s+", " ", " ".join(lines[:4]))[:180]
    if head_preview and ext not in {".py", ".md", ".txt", ".rst", ".log"}:
        summary_parts.append(f"Início: {head_preview}.")

    tail_preview = re.sub(r"\s+", " ", " ".join(lines[-4:]))[:180] if total_lines > 4 else ""
    if tail_preview and any(w in low for w in ("fim", "final", "ultimas", "log", "avalia", "avaliar", "resume", "resumir")):
        summary_parts.append(f"Trecho final: {tail_preview}.")

    if ext == ".log":
        errors = sum(1 for ln in lines if re.search(r"\b(?:error|erro|exception|traceback|critical|fail|falha)\b", ln, re.I))
        warns = sum(1 for ln in lines if re.search(r"\b(?:warn|aviso|warning)\b", ln, re.I))
        if errors or warns:
            summary_parts.append(f"Ocorrências: {errors} erro(s) e {warns} aviso(s).")

    return " ".join(p for p in summary_parts if p).strip()


def _read_temp_file(p: Path) -> float | None:
    try:
        raw_val = float(p.read_text().strip())
        val_c = raw_val / 1000.0 if raw_val > 200 else raw_val
        if 0.0 < val_c < 130.0:
            return val_c
    except Exception:
        return None
    return None


def _handle_cpu_temp(low: str) -> SystemCommandResult | None:
    if not any(
        k in low
        for k in (
            "temperatura da cpu",
            "temperatura do processador",
            "temperatura cpu",
            "temperatura processador",
            "ta esquentando",
            "esta esquentando",
        )
    ):
        return None

    temps_c: list[float] = []

    hwmon_root = Path("/sys/class/hwmon")
    if hwmon_root.exists():
        for hw in sorted(hwmon_root.glob("hwmon*")):
            name_val = (hw / "name").read_text().strip().lower() if (hw / "name").exists() else ""
            is_cpu_hw = any(w in name_val for w in ("coretemp", "k10temp", "zenpower", "cpu", "acpitz"))
            for t_file in sorted(hw.glob("temp*_input")):
                label_file = t_file.with_name(t_file.name.replace("_input", "_label"))
                label_val = label_file.read_text().strip().lower() if label_file.exists() else ""
                val = _read_temp_file(t_file)
                if val is not None and (is_cpu_hw or any(w in label_val for w in ("package", "core", "tctl", "cpu"))):
                    temps_c.append(val)

    if not temps_c:
        thermal_root = Path("/sys/class/thermal")
        if thermal_root.exists():
            for zone in sorted(thermal_root.glob("thermal_zone*")):
                val = _read_temp_file(zone / "temp")
                if val is not None:
                    temps_c.append(val)

    if temps_c:
        avg_c = sum(temps_c) / len(temps_c)
        max_c = max(temps_c)
        status = "normal" if max_c < 75 else ("moderada" if max_c < 88 else "alta")
        return SystemCommandResult(
            True,
            "cpu_temp",
            f"Temperatura da CPU: média de {avg_c:.1f} graus e pico de {max_c:.1f} graus ({status}).",
        )

    if shutil.which("sensors"):
        ok, out = _run_cmd(["sensors"])
        if ok and out:
            for line in out.splitlines():
                m = re.search(r"([+-]?\d+(?:\.\d+)?)\s*°?C", line)
                if m:
                    return SystemCommandResult(True, "cpu_temp", f"Temperatura registrada nos sensores: {m.group(1)} graus.")

    return SystemCommandResult(True, "cpu_temp", "Não encontrei sensor de temperatura da CPU disponível neste sistema.")


def _handle_network_info(low: str) -> SystemCommandResult | None:
    if not any(
        k in low
        for k in (
            "qual o meu ip",
            "qual meu ip",
            "ip da rede",
            "meu ip",
            "endereco ip",
            "como ta a rede",
            "como esta a rede",
            "status da rede",
            "conexao de rede",
        )
    ):
        return None

    ip_addr = ""
    iface = ""
    if shutil.which("ip"):
        ok, out = _run_cmd(["ip", "-4", "route", "get", "1.1.1.1"])
        if ok and out:
            m_dev = re.search(r"\bdev\s+(\S+)", out)
            m_src = re.search(r"\bsrc\s+(\d+(?:\.\d+){3})", out)
            if m_dev:
                iface = m_dev.group(1)
            if m_src:
                ip_addr = m_src.group(1)

    if not ip_addr and shutil.which("hostname"):
        ok, out = _run_cmd(["hostname", "-I"])
        if ok and out.strip():
            ip_addr = out.strip().split()[0]

    if ip_addr:
        if iface:
            return SystemCommandResult(True, "network_info", f"Seu IP local na interface {iface} é {ip_addr}.")
        return SystemCommandResult(True, "network_info", f"Seu IP local é {ip_addr}.")
    return SystemCommandResult(True, "network_info", "Não identifiquei um endereço IP ativo na rede local agora.")


def _handle_battery_info(low: str) -> SystemCommandResult | None:
    if not any(k in low for k in ("bateria", "nivel da bateria", "carga da bateria", "quanto tem de bateria")):
        return None

    supply_root = Path("/sys/class/power_supply")
    if supply_root.exists():
        bats = sorted(p for p in supply_root.glob("BAT*") if (p / "capacity").exists())
        if bats:
            bat = bats[0]
            try:
                pct = int((bat / "capacity").read_text().strip())
                status_raw = (bat / "status").read_text().strip().lower() if (bat / "status").exists() else ""
                status_pt = {
                    "charging": "carregando",
                    "discharging": "descarregando",
                    "full": "carregada",
                    "not charging": "sem carregar",
                }.get(status_raw, status_raw or "disponível")
                return SystemCommandResult(True, "battery_info", f"Bateria em {pct}% ({status_pt}).")
            except Exception as exc:
                return SystemCommandResult(True, "battery_info", f"Erro ao ler bateria: {exc}")

    return SystemCommandResult(True, "battery_info", "Este computador não possui bateria detectada.")


def _handle_open_folder(low: str) -> SystemCommandResult | None:
    if not re.search(r"\b(?:abra|abrir|abre)\s+(?:a\s+)?(?:pasta|diretorio)\b", low):
        return None

    folder_aliases: dict[str, Path] = {
        "downloads": Path.home() / "Downloads",
        "download": Path.home() / "Downloads",
        "documentos": Path.home() / "Documentos",
        "documents": Path.home() / "Documents",
        "area de trabalho": Path.home() / "Desktop",
        "desktop": Path.home() / "Desktop",
        "projeto": Path.home() / "IASayuri",
        "sayuri": Path.home() / "IASayuri",
        "ia sayuri": Path.home() / "IASayuri",
        "iasayuri": Path.home() / "IASayuri",
    }

    chosen: Path | None = None
    label = ""
    for key, target_path in folder_aliases.items():
        if re.search(rf"\b{re.escape(key)}\b", low):
            if target_path.exists() and target_path.is_dir() and _is_within_allowed(target_path):
                chosen = target_path
                label = key
                break

    if not chosen:
        return SystemCommandResult(
            True,
            "open_folder",
            "Não encontrei essa pasta na lista permitida. Posso abrir Downloads, Documentos, Área de Trabalho ou o projeto.",
        )

    if shutil.which("xdg-open"):
        try:
            subprocess.Popen(["xdg-open", str(chosen)], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return SystemCommandResult(True, "open_folder", f"Abri a pasta {label or chosen.name}.")
        except Exception as exc:
            return SystemCommandResult(True, "open_folder", f"Não consegui abrir a pasta {chosen.name}: {exc}")

    return SystemCommandResult(True, "open_folder", "Comando xdg-open não está disponível neste ambiente.")


def _handle_focus_window(low: str) -> SystemCommandResult | None:
    m = re.search(
        r"\b(?:foca|focar|foque|traz|trazer|muda|mudar|alterna|alternar)\s+(?:na\s+|no\s+|para\s+(?:o|a)?\s*)?([a-z0-9_.-]+(?:\s+[a-z0-9_.-]+)?)",
        low,
    )
    if not m:
        return None
    target = re.sub(r"\s+(?:pra\s+frente|para\s+frente)$", "", m.group(1).strip()).strip()
    if not target:
        return None

    win_aliases = {
        "navegador": "chrome",
        "google chrome": "chrome",
        "vs code": "code",
        "vscode": "code",
        "visual studio code": "code",
        "terminal": "terminal",
    }
    query = win_aliases.get(target, target)

    if shutil.which("wmctrl"):
        ok, _ = _run_cmd(["wmctrl", "-xa", query])
        if ok:
            return SystemCommandResult(True, "focus_window", f"Foquei em {target}.")
        ok2, _ = _run_cmd(["wmctrl", "-a", query])
        if ok2:
            return SystemCommandResult(True, "focus_window", f"Foquei em {target}.")

    if shutil.which("xdotool"):
        ok, out = _run_cmd(["xdotool", "search", "--onlyvisible", "--name", query])
        if ok and out.splitlines():
            wid = out.splitlines()[0].strip()
            ok_act, _ = _run_cmd(["xdotool", "windowactivate", wid])
            if ok_act:
                return SystemCommandResult(True, "focus_window", f"Foquei em {target}.")

    return SystemCommandResult(True, "focus_window", f"Não consegui focar a janela de {target} agora.")



_LAST_ACTION_STATUS: dict[str, object] = {
    "action": "nenhuma",
    "status": "sem_registro",
    "ok": None,
    "reason": "Nenhuma ação verificada foi executada ainda.",
    "detail": "",
}


def _record_verification(action: str, ok: bool, reason: str, detail: str = "") -> None:
    _LAST_ACTION_STATUS["action"] = action
    _LAST_ACTION_STATUS["status"] = "deu certo" if ok else "deu errado"
    _LAST_ACTION_STATUS["ok"] = ok
    _LAST_ACTION_STATUS["reason"] = reason
    _LAST_ACTION_STATUS["detail"] = detail


def get_last_action_status() -> dict[str, object]:
    return dict(_LAST_ACTION_STATUS)


_LAST_WEB_NAVIGATION: dict[str, object] = {
    "kind": "nenhuma",
    "stage": "sem_registro",
    "target": "",
    "url": "",
    "verified": None,
    "reason": "Nenhuma navegação verificada foi registrada ainda.",
    "diag": "",
}


def _record_web_navigation(
    kind: str,
    stage: str,
    target: str,
    url: str,
    verified: bool,
    reason: str,
    diag: str = "",
) -> None:
    _LAST_WEB_NAVIGATION["kind"] = kind
    _LAST_WEB_NAVIGATION["stage"] = stage
    _LAST_WEB_NAVIGATION["target"] = target
    _LAST_WEB_NAVIGATION["url"] = url
    _LAST_WEB_NAVIGATION["verified"] = verified
    _LAST_WEB_NAVIGATION["reason"] = reason
    _LAST_WEB_NAVIGATION["diag"] = diag


def get_last_web_navigation() -> dict[str, object]:
    """Retorna o último estado interno de navegação/YouTube/aba."""
    return dict(_LAST_WEB_NAVIGATION)


def _mute_browser_sink_inputs(mute: bool) -> tuple[bool, str]:
    """Silencia ou reativa streams de áudio do navegador via pactl."""
    pactl_bin = shutil.which("pactl")
    if not pactl_bin:
        return False, "pactl não disponível para inspecionar streams de áudio do navegador."

    env = os.environ.copy()
    env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    try:
        proc_list = subprocess.run(
            [pactl_bin, "list", "sink-inputs"],
            capture_output=True,
            text=True,
            timeout=5,
            env=env,
        )
        ok_list, out = (proc_list.returncode == 0), (proc_list.stdout or "")
    except Exception as exc:
        return False, f"Falha ao executar pactl list sink-inputs: {exc}"
    if not ok_list or not out:
        return False, "Falha ao listar sink-inputs no pactl."

    browser_tokens = ("chrome", "chromium", "firefox", "brave", "vivaldi", "opera", "edge")
    current_id: str | None = None
    matched_ids: list[str] = []
    matched_is_browser = False

    for line in out.splitlines():
        m_idx = re.match(r"^\s*Sink Input #(\d+)", line)
        if m_idx:
            current_id = m_idx.group(1)
            matched_is_browser = False
            continue
        if current_id and any(tok in line.lower() for tok in browser_tokens):
            matched_is_browser = True
        if current_id and matched_is_browser and current_id not in matched_ids:
            matched_ids.append(current_id)

    if not matched_ids:
        return False, "Nenhum stream de áudio de navegador encontrado nos sink-inputs ativos."

    flag = "1" if mute else "0"
    applied = 0
    for sid in matched_ids:
        try:
            proc_m = subprocess.run(
                [pactl_bin, "set-sink-input-mute", sid, flag],
                capture_output=True,
                text=True,
                timeout=5,
                env=env,
            )
            ok_m = proc_m.returncode == 0
        except Exception:
            ok_m = False
        if ok_m:
            applied += 1

    if applied > 0:
        estado = "silenciado" if mute else "reativado"
        return True, f"Áudio do navegador ({applied} stream(s)) {estado} via pactl."
    return False, "Não foi possível alterar o mute nos sink-inputs do navegador."


def _handle_browser_tab(low: str, raw: str) -> SystemCommandResult | None:
    """Trata ações em aba (ex.: silenciar/dessilenciar aba) com registro interno."""
    if "aba" not in low and "tab" not in low:
        return None

    unmute = any(
        k in low
        for k in (
            "desmutar aba",
            "tirar o mudo da aba",
            "ativar som da aba",
            "desilenciar aba",
            "desmuta a aba",
            "tira o mudo da aba",
        )
    )
    mute = any(
        k in low
        for k in (
            "silenciar aba",
            "mutar aba",
            "mudo na aba",
            "colocar aba no mudo",
            "silencia a aba",
            "muta a aba",
        )
    )
    if not (mute or unmute):
        return None

    target_mute = not unmute
    m_tab = re.search(r"\b(?:aba|tab)\s+(?:d[aeo]\s+|do\s+)?(.+)$", low)
    tab_hint = (m_tab.group(1).strip() if m_tab else "ativa") or "ativa"

    focus_diag = ""
    if tab_hint not in ("ativa", "atual", "essa", "esta", "mesma"):
        if shutil.which("wmctrl"):
            ok_w, _ = _run_cmd(["wmctrl", "-a", tab_hint])
            focus_diag = f"wmctrl({'ok' if ok_w else 'no-match'}:{tab_hint})"
        elif shutil.which("xdotool"):
            ok_s, ids = _run_cmd(["xdotool", "search", "--onlyvisible", "--name", tab_hint])
            wids = [x.strip() for x in (ids or "").splitlines() if x.strip()]
            if wids:
                ok_a, _ = _run_cmd(["xdotool", "windowactivate", wids[-1]])
                focus_diag = f"xdotool({'ok' if ok_a else 'fail'}:{tab_hint})"
            else:
                focus_diag = f"xdotool(no-match:{tab_hint})"

    ok_audio, audio_diag = _mute_browser_sink_inputs(target_mute)
    diag_full = " | ".join(p for p in (focus_diag, audio_diag) if p)
    action_name = "silenciar_aba" if target_mute else "dessilenciar_aba"

    _record_web_navigation(
        kind="browser_tab",
        stage="verified_stream_mute" if ok_audio else "unverified_tab_mute",
        target=tab_hint,
        url="",
        verified=ok_audio,
        reason=audio_diag,
        diag=diag_full,
    )
    _record_verification(action_name, ok_audio, diag_full, tab_hint)

    if ok_audio:
        msg = "Deu certo: aba silenciada." if target_mute else "Deu certo: som da aba reativado."
        return SystemCommandResult(True, "browser_tab", msg)
    return SystemCommandResult(True, "browser_tab", f"Não consegui confirmar o silenciamento da aba: {audio_diag}")


def _open_url_in_browser(url: str, new_window: bool = True) -> tuple[bool, str]:
    """Abre a URL (preferencialmente em nova janela) e verifica se não houve erro imediato."""
    import time

    env = os.environ.copy()
    env.setdefault("DISPLAY", ":0")
    uid = os.getuid()
    env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{uid}")

    openers = ("google-chrome", "chromium", "chromium-browser", "firefox", "xdg-open", "gio")
    found = [name for name in openers if shutil.which(name)]
    if not found:
        return False, "Nenhum comando de abertura de navegador (chrome, firefox, xdg-open, gio) foi encontrado no sistema."

    last_err = ""
    for opener in found:
        exe = shutil.which(opener)
        if not exe:
            continue
        if opener == "gio":
            cmd = [exe, "open", url]
        elif new_window and opener in ("google-chrome", "chromium", "chromium-browser", "firefox"):
            cmd = [exe, "--new-window", url]
        else:
            cmd = [exe, url]
        try:
            proc = subprocess.Popen(
                cmd,
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                start_new_session=True,
            )
            time.sleep(0.35)
            rc = proc.poll()
            if rc is not None and rc != 0:
                err_txt = ""
                if proc.stderr:
                    try:
                        err_txt = proc.stderr.read().decode("utf-8", errors="ignore").strip()
                    except Exception:
                        err_txt = ""
                last_err = f"{opener} encerrou com código {rc}" + (f": {err_txt[:160]}" if err_txt else ".")
                continue
            modo = "nova janela" if (new_window and opener in ("google-chrome", "chromium", "chromium-browser", "firefox")) else "padrão"
            return True, f"Disparado via {opener} ({modo}) para {url}."
        except Exception as exc:
            last_err = f"Falha ao executar {opener}: {exc}"
            continue

    return False, last_err or "Não foi possível iniciar nenhum navegador para abrir a URL."


def _resolve_first_youtube_video(query: str) -> tuple[str | None, str]:
    """Busca o primeiro vídeo no YouTube e retorna (url_ou_none, diagnostico)."""
    import re
    import urllib.parse
    import urllib.request
    from urllib.error import URLError

    encoded = urllib.parse.quote_plus(query)
    search_url = f"https://www.youtube.com/results?search_query={encoded}"
    req = urllib.request.Request(
        search_url,
        headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"},
    )
    try:
        with urllib.request.urlopen(req, timeout=6.0) as resp:
            status_code = getattr(resp, "status", 200)
            if status_code >= 400:
                return None, f"O YouTube respondeu com status HTTP {status_code} na busca."
            html = resp.read().decode("utf-8", errors="ignore")
        m = re.search(r'"videoId":"([a-zA-Z0-9_-]{11})"', html)
        if not m:
            return None, "A página de busca do YouTube carregou, mas não retornou nenhum ID de vídeo válido."
        vid = m.group(1)
        return f"https://www.youtube.com/watch?v={vid}", f"Vídeo confirmado (ID {vid})."
    except TimeoutError:
        return None, "A busca no YouTube demorou demais e atingiu o tempo limite (timeout)."
    except URLError as exc:
        return None, f"Falha de rede ou conexão ao consultar o YouTube: {exc.reason}."
    except Exception as exc:
        return None, f"Erro inesperado ao buscar o vídeo no YouTube: {exc}."


def _handle_youtube(low: str, raw: str) -> SystemCommandResult | None:
    import re

    if "youtube" not in low and not re.search(
        r"\b(?:toca|tocar|toque|coloca|colocar|coloque|reproduz|reproduzir|assiste|assistir)\s+(?:o\s+video|a\s+musica|video)\b",
        low,
    ):
        return None

    # 1. Abrir apenas a página inicial do YouTube
    if re.match(r"^(?:por favor[, ]+)?(?:abr[ai]|abrir|acess[ae]|acessar|entr[ae]|entrar)\s+(?:o\s+|no\s+)?youtube\s*$", low):
        ok, diag = _open_url_in_browser("https://www.youtube.com")
        _record_verification("abrir_youtube", ok, diag, "https://www.youtube.com")
        _record_web_navigation("youtube", "home_opened" if ok else "home_failed", "youtube", "https://www.youtube.com", ok, diag, diag)
        if ok:
            return SystemCommandResult(True, "youtube", f"Deu certo: abri o YouTube no navegador. ({diag})")
        return SystemCommandResult(True, "youtube", f"Deu errado ao abrir o YouTube: {diag}")

    # 2. Pesquisar explicitamente no YouTube
    m_search = re.search(
        r"(?:pesquis[ae]|pesquisar|busc[ae]|buscar|procur[ae]|procurar)\s+(?:por\s+)?(.+?)\s+(?:no|na)\s+youtube\b",
        low,
    ) or re.search(
        r"(?:pesquis[ae]|pesquisar|busc[ae]|buscar|procur[ae]|procurar)\s+(?:no|na)\s+youtube\s+(?:por\s+|sobre\s+)?(.+)$",
        low,
    )
    if m_search:
        query = m_search.group(1).strip()
        if query:
            import urllib.parse
            url = f"https://www.youtube.com/results?search_query={urllib.parse.quote_plus(query)}"
            ok, diag = _open_url_in_browser(url)
            _record_verification("buscar_youtube", ok, diag, query)
            _record_web_navigation("youtube", "search_opened" if ok else "search_failed", query, url, ok, diag, diag)
            if ok:
                return SystemCommandResult(True, "youtube", f"Deu certo: abri a busca por '{query}' no YouTube.")
            return SystemCommandResult(True, "youtube", f"Deu errado ao buscar '{query}' no YouTube: {diag}")

    # 3. Tocar / abrir um vídeo específico no YouTube
    m_play = re.search(
        r"(?:abr[ai]|abrir|toc[ae]|tocar|toque|coloc[ae]|colocar|coloque|reproduz[ai]?|reproduzir|assist[aei]|assistir|p[oõ]e|por)\s+(?:o\s+video\s+|a\s+musica\s+|um\s+video\s+(?:de|sobre)\s+)?(.+?)\s+(?:no|na)\s+youtube\b",
        low,
    ) or re.search(
        r"(?:no|na)\s+youtube[, ]+(?:abr[ai]|abrir|toc[ae]|tocar|toque|coloc[ae]|colocar|coloque|reproduz[ai]?|reproduzir)\s+(.+)$",
        low,
    )
    if m_play:
        query = m_play.group(1).strip()
        if query:
            import urllib.parse
            video_url, resolve_diag = _resolve_first_youtube_video(query)
            if video_url:
                ok, open_diag = _open_url_in_browser(video_url)
                diag_full = f"{resolve_diag} {open_diag}".strip()
                _record_verification("tocar_video_youtube", ok, diag_full, video_url)
                _record_web_navigation("youtube", "video_opened" if ok else "video_open_failed", query, video_url, ok, diag_full, diag_full)
                if ok:
                    return SystemCommandResult(True, "youtube", f"Deu certo: encontrei e abri '{query}' no YouTube.")
                return SystemCommandResult(True, "youtube", f"Deu errado ao abrir o vídeo '{query}': {open_diag}")

            fallback_url = f"https://www.youtube.com/results?search_query={urllib.parse.quote_plus(query)}"
            ok_fb, fb_diag = _open_url_in_browser(fallback_url)
            reason_fb = f"Não consegui confirmar o vídeo direto ({resolve_diag}). {fb_diag}"
            _record_verification("tocar_video_youtube_fallback", False, reason_fb, fallback_url)
            _record_web_navigation("youtube", "fallback_search_opened" if ok_fb else "fallback_failed", query, fallback_url, False, reason_fb, reason_fb)
            if ok_fb:
                return SystemCommandResult(
                    True,
                    "youtube",
                    f"Deu errado abrir o vídeo direto de '{query}', mas abri a página de busca no navegador. Motivo: {resolve_diag}",
                )
            return SystemCommandResult(True, "youtube", f"Deu errado: {reason_fb}")

    return None


def _finalize_command_result(action: str, res: SystemCommandResult) -> SystemCommandResult:
    """Registra automaticamente sucesso ou falha com motivo para qualquer comando tratado."""
    if not res.handled or res.requires_confirmation:
        return res
    msg = (res.message or "").strip()
    low_msg = msg.lower()
    is_failure = (
        low_msg.startswith("nao consegui")
        or low_msg.startswith("não consegui")
        or low_msg.startswith("nao encontrei")
        or low_msg.startswith("não encontrei")
        or low_msg.startswith("erro ao")
        or "não está disponível" in low_msg
        or "nao esta disponivel" in low_msg
        or "não é de texto simples" in low_msg
        or low_msg.startswith("deu errado")
    )
    if is_failure:
        _record_verification(action, False, msg or "Falha sem detalhe adicional.", msg)
        if not low_msg.startswith("deu errado"):
            return SystemCommandResult(
                handled=res.handled,
                kind=res.kind,
                message=f"Deu errado: {msg}",
                requires_confirmation=res.requires_confirmation,
                pending_action=res.pending_action,
            )
        return res

    _record_verification(action, True, msg or "Ação concluída.", msg)
    return res


def _handle_media_and_context(low: str, raw: str) -> SystemCommandResult | None:
    """Conecta comandos de mídia, temporizadores, notas, vitais e contexto de tela."""
    try:
        from tools.media_context_control import (
            add_timer,
            capture_screen_ocr,
            get_active_window_info,
            get_system_vitals_summary,
            media_control,
            parse_duration_seconds,
            read_clipboard_text,
            save_quick_note,
            window_action,
        )
    except Exception:
        return None

    if "aba" not in low and "tab" not in low:
        if any(k in low for k in ("pausar musica", "pausa a musica", "pausar midia", "pausar reprodução", "pausar reproducao")):
            r = media_control("pause")
            return SystemCommandResult(r.handled, r.kind, r.message)
        if any(k in low for k in ("retomar musica", "retoma a musica", "continuar tocando", "despausar")):
            r = media_control("play")
            return SystemCommandResult(r.handled, r.kind, r.message)
        if any(k in low for k in ("proxima musica", "próxima música", "proxima faixa", "próxima faixa", "pular faixa")):
            r = media_control("next")
            return SystemCommandResult(r.handled, r.kind, r.message)
        if any(k in low for k in ("musica anterior", "música anterior", "faixa anterior", "voltar faixa")):
            r = media_control("previous")
            return SystemCommandResult(r.handled, r.kind, r.message)
        if any(k in low for k in ("avancar 10 segundos", "avançar 10 segundos", "pular 10 segundos")):
            r = media_control("forward_10")
            return SystemCommandResult(r.handled, r.kind, r.message)
        if any(k in low for k in ("voltar 10 segundos", "retroceder 10 segundos")):
            r = media_control("rewind_10")
            return SystemCommandResult(r.handled, r.kind, r.message)
        if any(k in low for k in ("o que esta tocando", "o que está tocando", "qual musica esta tocando", "qual música está tocando")):
            r = media_control("now_playing")
            return SystemCommandResult(r.handled, r.kind, r.message)

    if any(k in low for k in ("temporizador", "cronometro", "cronômetro", "me avisa em", "me lembra em")):
        sec = parse_duration_seconds(low)
        if sec:
            label_match = re.search(r"(?:para|de)\s+(.+)$", raw.strip(), flags=re.IGNORECASE)
            label = label_match.group(1).strip() if label_match else "temporizador"
            entry = add_timer(sec, label)
            return SystemCommandResult(True, "timer", f"Temporizador #{entry['id']} criado para {sec}s ({entry['label']}).")

    m_note = re.search(r"^(?:anota(?:r)?|nota rapida|nota rápida|salva uma nota)[:\s]+(.+)$", raw.strip(), flags=re.IGNORECASE)
    if m_note:
        saved = save_quick_note(m_note.group(1).strip())
        return SystemCommandResult(True, "quick_note", f"Nota salva em {saved.name}.")

    if any(k in low for k in ("status do sistema", "uso de ram", "memoria ram", "memória ram", "espaco em disco", "espaço em disco")):
        summary = get_system_vitals_summary()
        return SystemCommandResult(True, "system_vitals", f"Status atual: {summary}.")

    if any(k in low for k in ("qual janela esta ativa", "qual janela está ativa", "janela ativa")):
        win = get_active_window_info()
        title = win.get("title") or "desconhecida"
        return SystemCommandResult(True, "window_info", f"Janela ativa: {title}.")

    if any(k in low for k in ("o que eu copiei", "ler clipboard", "area de transferencia", "área de transferência")):
        clip = read_clipboard_text()
        if clip:
            return SystemCommandResult(True, "clipboard_info", f"Área de transferência: {clip}")
        return SystemCommandResult(True, "clipboard_info", "Não encontrei texto na área de transferência.")

    if any(k in low for k in ("ler a tela", "ocr da tela", "o que tem na tela")):
        ocr_txt = capture_screen_ocr()
        if ocr_txt:
            return SystemCommandResult(True, "screen_ocr", f"Texto lido na tela: {ocr_txt}")
        return SystemCommandResult(True, "screen_ocr", "Não consegui ler texto da tela via OCR.")

    if any(k in low for k in ("fechar aba atual", "fecha a aba atual", "fechar essa aba", "fecha essa aba")):
        r = window_action("close_tab")
        return SystemCommandResult(r.handled, r.kind, r.message)

    if any(k in low for k in ("minimizar janela", "minimiza a janela")):
        r = window_action("minimize_window")
        return SystemCommandResult(r.handled, r.kind, r.message)

    if any(k in low for k in ("pular anuncio", "pular anúncio", "pular propaganda", "skip ad")):
        try:
            from tools.browser_cdp_bridge import skip_youtube_ad_if_present
            r_cdp = skip_youtube_ad_if_present(wait_seconds=6.0)
            return SystemCommandResult(True, "cdp_skip_ad", r_cdp.message)
        except Exception as exc:
            return SystemCommandResult(True, "cdp_skip_ad", f"Falha ao usar ponte CDP: {exc}")

    if any(k in low for k in ("ler pagina atual", "ler página atual", "resumir pagina atual", "resumir página atual")):
        try:
            from tools.browser_cdp_bridge import get_active_page_summary
            r_page = get_active_page_summary()
            return SystemCommandResult(True, "cdp_page_summary", r_page.message)
        except Exception as exc:
            return SystemCommandResult(True, "cdp_page_summary", f"Falha ao ler página via CDP: {exc}")

    return None


def _handle_browser_intent(low: str, raw: str) -> SystemCommandResult | None:
    """Distingue intenções de leitura de matéria e controle de vídeo na aba ativa via CDP."""
    if _find_file_path(raw) is not None:
        return None

    wants_article = any(
        k in low
        for k in (
            "ler materia",
            "le a materia",
            "leia a materia",
            "resumir materia",
            "resume a materia",
            "ler artigo",
            "le o artigo",
            "leia o artigo",
            "resumir artigo",
            "resume o artigo",
            "o que diz essa materia",
            "o que diz esse artigo",
            "ler pagina atual",
            "ler essa pagina",
            "resumir essa pagina",
            "resumir pagina atual",
        )
    )
    if wants_article:
        try:
            from src.tools.browser_cdp_bridge import get_active_page_summary, read_active_article_text

            use_full = any(k in low for k in ("materia", "artigo", "le a", "leia", "ler ", "o que diz"))
            res = read_active_article_text(max_chars=2200) if use_full else get_active_page_summary(max_chars=900)
            if res.ok and res.summary:
                return _finalize_command_result(
                    "browser_read",
                    SystemCommandResult(True, "browser_read", res.summary),
                )
            return _finalize_command_result(
                "browser_read",
                SystemCommandResult(True, "browser_read", f"Não consegui ler a página no navegador agora ({res.detail})."),
            )
        except Exception as exc:
            return _finalize_command_result(
                "browser_read",
                SystemCommandResult(True, "browser_read", f"Falha ao ler no navegador: {exc}"),
            )

    if any(k in low for k in ("pular anuncio", "pula anuncio", "skip ad")):
        try:
            from src.tools.browser_cdp_bridge import skip_youtube_ad_if_present

            res = skip_youtube_ad_if_present(wait_seconds=4.0)
            if res.ok:
                return _finalize_command_result("browser_video", SystemCommandResult(True, "browser_video", "Deu certo: pulei o anúncio."))
            return _finalize_command_result("browser_video", SystemCommandResult(True, "browser_video", f"Não consegui pular anúncio agora ({res.detail})."))
        except Exception as exc:
            return _finalize_command_result("browser_video", SystemCommandResult(True, "browser_video", f"Falha ao tentar pular anúncio: {exc}"))

    video_action: str | None = None
    if any(k in low for k in ("pausar video", "pausa video", "parar video", "para video")):
        video_action = "pause"
    elif any(k in low for k in ("continuar video", "tocar video", "toca video", "retomar video")):
        video_action = "play"
    elif any(k in low for k in ("mutar video", "silenciar video")):
        video_action = "mute"
    elif any(k in low for k in ("desmutar video", "ativar som do video")):
        video_action = "unmute"
    elif "tela cheia" in low:
        video_action = "fullscreen"
    elif any(k in low for k in ("avancar video", "adiantar video", "avanca video", "adianta video")):
        video_action = "seek_forward"
    elif any(k in low for k in ("voltar video", "volta video", "retroceder video")):
        video_action = "seek_backward"

    if video_action:
        try:
            from src.tools.browser_cdp_bridge import control_active_video

            res = control_active_video(video_action, delta_seconds=10.0)
            msgs = {
                "paused": "Deu certo: pausei o vídeo.",
                "playing": "Deu certo: retomei o vídeo.",
                "muted": "Deu certo: silencie o vídeo.",
                "unmuted": "Deu certo: ativei o som do vídeo.",
                "fullscreen_on": "Deu certo: coloquei o vídeo em tela cheia.",
                "fullscreen_off": "Deu certo: saí da tela cheia.",
                "seek_forward": "Deu certo: avancei o vídeo em 10 segundos.",
                "seek_backward": "Deu certo: voltei o vídeo em 10 segundos.",
            }
            if res.ok:
                return _finalize_command_result(
                    "browser_video",
                    SystemCommandResult(True, "browser_video", msgs.get(res.detail, "Deu certo: comando de vídeo executado.")),
                )
            return _finalize_command_result(
                "browser_video",
                SystemCommandResult(True, "browser_video", f"Não consegui controlar o vídeo agora ({res.detail})."),
            )
        except Exception as exc:
            return _finalize_command_result(
                "browser_video",
                SystemCommandResult(True, "browser_video", f"Falha ao controlar o vídeo: {exc}"),
            )

    return None


def _handle_close_cdp_tab_intent(low: str) -> SystemCommandResult | None:
    """Fecha a aba ativa no Chrome via CDP quando o comando se refere a aba."""
    if not re.search(r"\b(?:fechar|fecha|feche|encerrar|encerra)\b.*\baba\b", low):
        return None
    if re.search(r"\baba\s+(?:n[uú]mero\s*)?\d+\b", low):
        return None

    try:
        from src.tools.browser_cdp_bridge import close_active_cdp_tab

        res = close_active_cdp_tab()
        if res.ok:
            label = res.summary or "aba ativa"
            return _finalize_command_result(
                "close_cdp_tab",
                SystemCommandResult(True, "close_cdp_tab", f"Deu certo: fechei a aba {label}."),
            )
        return _finalize_command_result(
            "close_cdp_tab",
            SystemCommandResult(True, "close_cdp_tab", f"Não consegui fechar a aba ({res.detail})."),
        )
    except Exception as exc:
        return _finalize_command_result(
            "close_cdp_tab",
            SystemCommandResult(True, "close_cdp_tab", f"Falha ao fechar aba no navegador: {exc}"),
        )


def _handle_focus_cdp_tab_intent(low: str, raw: str) -> SystemCommandResult | None:
    """Foca uma aba aberta no Chrome via CDP pelo índice (1-based) ou título/URL."""
    if not re.search(r"\b(?:focar|foca|ativar|ativa|ir\s+para|mudar\s+para|trocar\s+para)\b.*\baba\b", low):
        return None

    num_match = re.search(r"\baba\s*(?:n[uú]mero\s*)?(\d+)\b", low) or re.search(
        r"\b(?:focar|foca|ativar|ativa|ir\s+para|mudar\s+para|trocar\s+para)\s+(?:a\s+)?(\d+)(?:ª|a)?\s+aba\b",
        low,
    )
    tab_index: int | None = int(num_match.group(1)) if num_match else None

    query = ""
    if tab_index is None:
        m_title = re.search(
            r"\baba\s+(?:do|da|de|no|na|com\s+titulo\s+|chamada\s+)?(.+)$",
            low,
        )
        if m_title:
            query = m_title.group(1).strip(" .!?")
            for stop in (" no chrome", " no navegador", " do chrome", " do navegador"):
                if query.endswith(stop):
                    query = query[: -len(stop)].strip()

    try:
        from src.tools.browser_cdp_bridge import focus_cdp_tab

        res = focus_cdp_tab(query=query, index=tab_index)
        if res.ok:
            label = res.summary or (f"aba {tab_index}" if tab_index is not None else query)
            return _finalize_command_result(
                "focus_cdp_tab",
                SystemCommandResult(True, "focus_cdp_tab", f"Deu certo: foquei a aba {label}."),
            )
        return _finalize_command_result(
            "focus_cdp_tab",
            SystemCommandResult(True, "focus_cdp_tab", f"Não consegui focar a aba ({res.detail})."),
        )
    except Exception as exc:
        return _finalize_command_result(
            "focus_cdp_tab",
            SystemCommandResult(True, "focus_cdp_tab", f"Falha ao focar aba no navegador: {exc}"),
        )


def _handle_window_overview_intent(low: str) -> SystemCommandResult | None:
    """Informa janelas abertas na sessão, janela ativa ou abas abertas via CDP."""
    wants_tabs = any(
        k in low
        for k in (
            "quais abas",
            "listar abas",
            "abas abertas",
            "abas do navegador",
            "abas do chrome",
        )
    )
    if wants_tabs:
        try:
            from src.tools.browser_cdp_bridge import list_cdp_tabs

            tabs = [
                t for t in list_cdp_tabs()
                if t.get("type") == "page" and (t.get("title") or t.get("url"))
            ]
            if not tabs:
                return _finalize_command_result(
                    "browser_tabs",
                    SystemCommandResult(True, "browser_tabs", "Não encontrei abas abertas via CDP no navegador agora."),
                )
            titles = [str(t.get("title") or t.get("url") or "sem título").strip() for t in tabs[:8]]
            msg = f"Abas abertas no navegador ({len(tabs)}): " + "; ".join(titles) + "."
            return _finalize_command_result("browser_tabs", SystemCommandResult(True, "browser_tabs", msg))
        except Exception as exc:
            return _finalize_command_result(
                "browser_tabs",
                SystemCommandResult(True, "browser_tabs", f"Não consegui consultar as abas agora: {exc}"),
            )

    wants_active_only = any(
        k in low
        for k in (
            "qual janela esta ativa",
            "que janela esta ativa",
            "janela ativa agora",
            "qual tela esta ativa",
        )
    )
    wants_open_windows = wants_active_only or any(
        k in low
        for k in (
            "quais janelas",
            "janelas abertas",
            "o que esta aberto na tela",
            "o que esta aberto no pc",
            "o que esta aberto no computador",
            "quais telas estao abertas",
            "listar janelas",
        )
    )
    if not wants_open_windows:
        return None

    try:
        from src.tools.media_context_control import get_active_window_info, list_open_windows

        active = get_active_window_info()
        active_title = str(active.get("title") or "").strip()

        if wants_active_only:
            if active_title:
                return _finalize_command_result(
                    "window_info",
                    SystemCommandResult(True, "window_info", f"A janela ativa agora é: {active_title}."),
                )
            return _finalize_command_result(
                "window_info",
                SystemCommandResult(True, "window_info", "Não consegui identificar a janela ativa no momento."),
            )

        wins = list_open_windows(max_items=12)
        if not wins and not active_title:
            return _finalize_command_result(
                "window_info",
                SystemCommandResult(True, "window_info", "Não encontrei janelas visíveis listadas no momento."),
            )

        titles = [w["title"] for w in wins if w.get("title")]
        parts: list[str] = []
        if active_title:
            parts.append(f"Janela ativa: {active_title}")
        if titles:
            parts.append(f"Janelas abertas ({len(titles)}): " + "; ".join(titles))
        return _finalize_command_result(
            "window_info",
            SystemCommandResult(True, "window_info", ". ".join(parts) + "."),
        )
    except Exception as exc:
        return _finalize_command_result(
            "window_info",
            SystemCommandResult(True, "window_info", f"Não consegui consultar as janelas agora: {exc}"),
        )


def handle_system_command(text: str) -> SystemCommandResult:
    raw = (text or "").strip()
    low_raw = raw.lower()
    low = _norm(raw)
    if not low:
        return SystemCommandResult(False, "none", "")

    if re.search(
        r"\b(?:por\s*que|porque|qual\s+o\s+motivo|o\s+que)\b.*\b(?:deu\s+errado|falhou|erro|nao\s+abriu|nao\s+funcionou)\b",
        low,
    ):
        st = get_last_action_status()
        if st["ok"] is None:
            return SystemCommandResult(True, "none", "Ainda não registrei nenhuma ação verificada nesta sessão.")
        if st["ok"]:
            return SystemCommandResult(True, "none", f"A última ação ({st['action']}) deu certo. {st['reason']}")
        return SystemCommandResult(True, "none", f"Deu errado na ação ({st['action']}): {st['reason']}")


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
                return _finalize_command_result("trash", SystemCommandResult(True, "trash", f"Deu certo: movi {fpath.name} para a lixeira."))
            return _finalize_command_result("trash", SystemCommandResult(True, "trash", f"Não consegui mover {fpath.name} para a lixeira: {out}"))

    # Confirmação obrigatória para exclusão ou desinstalação
    if any(k in low for k in ("excluir", "deletar", "apagar", "remover arquivo", "rm ", "desinstalar", "apt remove", "apt purge")):
        return SystemCommandResult(
            handled=True,
            kind="confirm_required",
            message="Essa ação pode apagar arquivos ou remover programas do sistema. Confirma que quer que eu execute isso?",
            requires_confirmation=True,
            pending_action=raw,
        )

    # 1.9. Ações internas de aba do navegador (ex.: silenciar/dessilenciar aba)
    tab_res = _handle_browser_tab(low, raw)
    if tab_res:
        return tab_res

    # 1.95. Mídia granular, temporizadores, notas, vitais e contexto de tela
    mc_res = _handle_media_and_context(low, raw)
    if mc_res:
        return mc_res

    # 2. Volume do sistema (pactl)
    vol_pct = re.search(r"(?:volume|som)\s+(?:em|para|a)?\s*(\d{1,3})\s*%?", low)
    if vol_pct and shutil.which("pactl"):
        pct = max(0, min(150, int(vol_pct.group(1))))
        ok, _ = _run_cmd(["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{pct}%"])
        if ok:
            return _finalize_command_result("volume", SystemCommandResult(True, "volume", f"Deu certo: volume ajustado para {pct}%."))

    if any(k in low for k in ("aumentar o volume", "aumenta o volume", "aumentar volume", "aumenta volume", "mais alto")) and shutil.which("pactl"):
        ok, _ = _run_cmd(["pactl", "set-sink-volume", "@DEFAULT_SINK@", "+10%"])
        if ok:
            return _finalize_command_result("volume", SystemCommandResult(True, "volume", "Deu certo: aumentei o volume em 10%."))

    if any(k in low for k in ("baixar o volume", "baixa o volume", "diminuir o volume", "diminui o volume", "mais baixo")) and shutil.which("pactl"):
        ok, _ = _run_cmd(["pactl", "set-sink-volume", "@DEFAULT_SINK@", "-10%"])
        if ok:
            return _finalize_command_result("volume", SystemCommandResult(True, "volume", "Deu certo: baixei o volume em 10%."))

    if any(k in low for k in ("mutar", "mudo", "silenciar")) and shutil.which("pactl"):
        ok, _ = _run_cmd(["pactl", "set-sink-mute", "@DEFAULT_SINK@", "1"])
        if ok:
            return _finalize_command_result("volume", SystemCommandResult(True, "volume", "Deu certo: áudio silenciado."))

    if any(k in low for k in ("desmutar", "tirar o mudo", "ativar som")) and shutil.which("pactl"):
        ok, _ = _run_cmd(["pactl", "set-sink-mute", "@DEFAULT_SINK@", "0"])
        if ok:
            return _finalize_command_result("volume", SystemCommandResult(True, "volume", "Deu certo: som ativado novamente."))

    # 3. Brilho
    b_res = _handle_brightness(low)
    if b_res:
        return _finalize_command_result("brightness", b_res)

    # 4. Temperatura CPU, IP/rede, bateria e status do sistema/processos
    temp_res = _handle_cpu_temp(low)
    if temp_res:
        return _finalize_command_result("cpu_temp", temp_res)

    net_res = _handle_network_info(low)
    if net_res:
        return _finalize_command_result("network_info", net_res)

    bat_res = _handle_battery_info(low)
    if bat_res:
        return _finalize_command_result("battery_info", bat_res)

    st_res = _handle_system_status(low)
    if st_res:
        return _finalize_command_result("system_status", st_res)

    pr_res = _handle_process_check(low)
    if pr_res:
        return _finalize_command_result("process_info", pr_res)

    # 4.2. Intenções diretas na aba ativa do navegador (leitura de matéria/página e controle de vídeo)
    b_intent = _handle_browser_intent(low, raw)
    if b_intent:
        return b_intent

    # 4.24. Fechar aba ativa do Chrome via CDP
    c_tab = _handle_close_cdp_tab_intent(low)
    if c_tab:
        return c_tab

    # 4.25. Focar aba do Chrome via CDP por índice ou título
    f_tab = _handle_focus_cdp_tab_intent(low, raw)
    if f_tab:
        return f_tab

    # 4.3. Visão geral de janelas abertas na sessão, janela ativa ou abas CDP
    w_intent = _handle_window_overview_intent(low)
    if w_intent:
        return w_intent

    # 4.5. Navegação / YouTube (abrir site, pesquisar ou reproduzir vídeo)
    yt_res = _handle_youtube(low, raw)
    if yt_res:
        return yt_res

    # 5. Controle de mídia (playerctl)
    if shutil.which("playerctl"):
        if any(k in low for k in ("pausar musica", "pausa musica", "pausar a musica", "pausa a musica", "pause")):
            ok, _ = _run_cmd(["playerctl", "pause"])
            if ok:
                return _finalize_command_result("media", SystemCommandResult(True, "media", "Deu certo: música pausada."))
        if any(k in low for k in ("tocar musica", "toca musica", "continuar musica", "retomar musica", "play")):
            ok, _ = _run_cmd(["playerctl", "play"])
            if ok:
                return _finalize_command_result("media", SystemCommandResult(True, "media", "Deu certo: retomando a reprodução."))
        if any(k in low for k in ("proxima musica", "pular musica", "next")):
            ok, _ = _run_cmd(["playerctl", "next"])
            if ok:
                return _finalize_command_result("media", SystemCommandResult(True, "media", "Deu certo: passei para a próxima faixa."))

    # 6. Focar janela ou abrir pasta permitida / aplicativo
    foc_res = _handle_focus_window(low)
    if foc_res:
        return _finalize_command_result("focus_window", foc_res)

    fld_res = _handle_open_folder(low)
    if fld_res:
        return _finalize_command_result("open_folder", fld_res)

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
                return _finalize_command_result("open_app", SystemCommandResult(True, "open_app", f"Deu certo: abri {target or binary}."))
            except Exception as exc:
                return _finalize_command_result("open_app", SystemCommandResult(True, "open_app", f"Não consegui abrir {target}: {exc}"))

    # 7. Fechar aplicativo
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
                return _finalize_command_result("close_app", SystemCommandResult(True, "close_app", f"Deu certo: fechei {target or proc_name}."))
            return _finalize_command_result("close_app", SystemCommandResult(True, "close_app", f"Não encontrei {target or proc_name} aberto no momento."))

    # 8. Ler / avaliar arquivo local em pastas permitidas
    if any(k in low for k in ("leia", "ler", "resuma", "resumir", "avalie", "avaliar", "mostre o conteudo", "mostra o arquivo")):
        fpath = _find_file_path(raw)
        if fpath:
            try:
                if fpath.suffix.lower() not in TEXT_EXTS:
                    return _finalize_command_result("read_file", SystemCommandResult(True, "read_file", f"O arquivo {fpath.name} não é de texto simples suportado para leitura direta."))
                return _finalize_command_result("read_file", SystemCommandResult(True, "read_file", f"Deu certo: {_evaluate_file_locally(fpath, low)}"))
            except Exception as exc:
                return _finalize_command_result("read_file", SystemCommandResult(True, "read_file", f"Erro ao ler {fpath.name}: {exc}"))

    # Abrir interface/chat da Sayuri em http://127.0.0.1:7860/
    if re.search(
        r"^(?:por favor[, ]+)?(?:abr[ai]|abrir|mostr[ae]|mostrar|exib[ai]|exibir)\s+(?:o\s+|seu\s+|a\s+)?(?:chat|painel|interface|tela|janela)(?:\s+(?:da\s+sayuri|web))?$",
        low,
    ) or re.search(
        r"^(?:abr[ai]|abrir)\s+(?:o\s+)?127\.0\.0\.1(?::7860)?/?$",
        low,
    ):
        chat_url = "http://127.0.0.1:7860/"
        ok, diag = _open_url_in_browser(chat_url, new_window=True)
        _record_web_navigation(
            kind="sayuri_chat",
            stage="opened" if ok else "open_failed",
            target="sayuri_chat",
            url=chat_url,
            verified=ok,
            reason=diag,
            diag=diag,
        )
        if ok:
            return _finalize_command_result(
                "open_chat",
                SystemCommandResult(True, "open_chat", f"Deu certo: abri {chat_url} no navegador. ({diag})"),
            )
        return _finalize_command_result(
            "open_chat",
            SystemCommandResult(False, "open_chat", f"Não consegui abrir {chat_url}: {diag}"),
        )

    return SystemCommandResult(False, "none", "")

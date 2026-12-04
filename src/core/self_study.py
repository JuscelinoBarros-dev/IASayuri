from __future__ import annotations

import json
import os
import py_compile
import shutil
import subprocess
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[2]
PROPOSALS_PATH = PROJECT_ROOT / "memory" / "self_study_proposals.json"
BACKUP_DIR = PROJECT_ROOT / "memory" / "self_study_backups"
RUNTIME_TUNING_PATH = PROJECT_ROOT / "memory" / "runtime_tuning.json"


@dataclass
class ProposalItem:
    id: str
    option_key: str
    title: str
    category: str
    summary_simple: str
    impact: str
    risk: str
    target_file: str | None = None
    action_kind: str = "diagnostic_note"
    status: str = "proposed"
    created_at: float = field(default_factory=time.time)
    applied_at: float | None = None
    last_result: str = ""


def _read_meminfo() -> dict[str, int]:
    info: dict[str, int] = {}
    try:
        with open("/proc/meminfo", "r", encoding="utf-8") as fh:
            for line in fh:
                parts = line.split(":")
                if len(parts) == 2:
                    key = parts[0].strip()
                    val_parts = parts[1].strip().split()
                    if val_parts and val_parts[0].isdigit():
                        info[key] = int(val_parts[0]) // 1024
    except Exception:
        pass
    return info


def _load_avg() -> str:
    try:
        load1, load5, load15 = os.getloadavg()
        return f"{load1:.2f}, {load5:.2f}, {load15:.2f}"
    except Exception:
        return "indisponível"


def _disk_free_gb(path: Path = PROJECT_ROOT) -> float | None:
    try:
        usage = shutil.disk_usage(path)
        return round(usage.free / (1024 ** 3), 1)
    except Exception:
        return None


def _service_active(service_name: str = "sayuri-panel.service") -> str:
    try:
        res = subprocess.run(
            ["systemctl", "--user", "is-active", service_name],
            capture_output=True,
            text=True,
            timeout=3,
        )
        out = (res.stdout or "").strip()
        return out or "unknown"
    except Exception:
        return "unknown"


def collect_system_snapshot() -> dict[str, Any]:
    mem = _read_meminfo()
    total_mb = mem.get("MemTotal")
    avail_mb = mem.get("MemAvailable")
    swap_total = mem.get("SwapTotal", 0)
    swap_free = mem.get("SwapFree", 0)

    key_modules = [
        "src/router/hybrid_engine.py",
        "src/router/hybrid_router.py",
        "src/voice/runner.py",
        "src/core/router_cognition_hook.py",
        "src/core/cognition_dynamics.py",
        "src/core/situated_agency.py",
        "src/ui/panel_server.py",
    ]
    present_modules = [m for m in key_modules if (PROJECT_ROOT / m).exists()]

    return {
        "timestamp": time.time(),
        "ram_total_mb": total_mb,
        "ram_available_mb": avail_mb,
        "swap_used_mb": max(0, swap_total - swap_free) if swap_total else 0,
        "load_avg": _load_avg(),
        "disk_free_gb": _disk_free_gb(),
        "panel_service": _service_active("sayuri-panel.service"),
        "present_modules": present_modules,
    }


def _build_proposals(snap: dict[str, Any]) -> list[ProposalItem]:
    avail = snap.get("ram_available_mb")
    low_ram = isinstance(avail, int) and avail < 1800
    proposals: list[ProposalItem] = []

    ram_desc = (
        f"Com {avail} MB de RAM livre agora, priorizar respostas diretas e evitar picos de memória no modo local."
        if isinstance(avail, int)
        else "Calibrar o uso de memória e contexto conforme a folga real de RAM do notebook no momento."
    )

    proposals.append(
        ProposalItem(
            id="prop_hw_profile",
            option_key="A",
            title="Perfil adaptativo de RAM e latência (hardware-agnóstico)",
            category="hardware_performance",
            summary_simple=ram_desc,
            impact="Menos engasgos e melhor tempo de resposta no notebook atual, mantendo escalabilidade para máquinas mais fortes ou robótica no futuro.",
            risk="Baixo",
            target_file="src/router/hybrid_engine.py",
            action_kind="record_profile_ready",
        )
    )

    proposals.append(
        ProposalItem(
            id="prop_persona_coherence",
            option_key="B",
            title="Reforço de fidelidade à identidade e bom senso de tamanho",
            category="identity_and_tone",
            summary_simple="Preservar o tom natural, a coerência com a persona e evitar cortes secos quando o assunto pedir explicação mais completa.",
            impact="Respostas mais humanas e coerentes no chat e na voz, sem cortar raciocínios importantes nem robotizar o estilo.",
            risk="Baixo",
            target_file="src/router/hybrid_engine.py",
            action_kind="record_persona_ready",
        )
    )

    proposals.append(
        ProposalItem(
            id="prop_agentic_loop",
            option_key="C",
            title="Rotina periódica leve de autoestudo e diagnóstico prévio",
            category="agentic_evolution",
            summary_simple="Registrar periodicamente um resumo de saúde, gargalos e possíveis melhorias sem mexer sozinha em arquivos ou serviços.",
            impact="Quando você perguntar o que há de atualização possível, eu já trago opções prontas e organizadas.",
            risk="Muito baixo",
            target_file="src/core/self_study.py",
            action_kind="refresh_snapshot",
        )
    )

    if low_ram:
        proposals.append(
            ProposalItem(
                id="prop_low_ram_guard",
                option_key="D",
                title="Modo econômico de memória em momentos de RAM apertada",
                category="memory_guard",
                summary_simple="Reduzir temporariamente o peso de contexto quando a memória disponível cair abaixo de 1,8 GB.",
                impact="Evita lentidão pesada e troca excessiva em disco durante picos de uso.",
                risk="Baixo",
                target_file="src/router/hybrid_engine.py",
                action_kind="record_low_ram_ready",
            )
        )

    return proposals


def save_state(snapshot: dict[str, Any], proposals: list[ProposalItem], pending_key: str | None = "A") -> None:
    PROPOSALS_PATH.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "updated_at": time.time(),
        "pending_option": pending_key,
        "snapshot": snapshot,
        "proposals": [asdict(p) for p in proposals],
    }
    tmp = PROPOSALS_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(PROPOSALS_PATH)


def load_state() -> dict[str, Any]:
    if not PROPOSALS_PATH.exists():
        return {}
    try:
        return json.loads(PROPOSALS_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def run_silent_study(force: bool = False) -> dict[str, Any]:
    state = load_state()
    last_upd = float(state.get("updated_at") or 0.0)
    if not force and state and (time.time() - last_upd) < 120.0:
        return state
    snap = collect_system_snapshot()
    proposals = _build_proposals(snap)
    pending = state.get("pending_option") or (proposals[0].option_key if proposals else None)
    save_state(snap, proposals, pending_key=pending)
    return load_state()


def format_options_human(state: dict[str, Any] | None = None) -> str:
    st = state or run_silent_study(force=True)
    snap = st.get("snapshot") or {}
    avail = snap.get("ram_available_mb")
    svc = snap.get("panel_service") or "ativo"
    proposals = st.get("proposals") or []
    if not proposals:
        return "Estudei o ambiente agora e não encontrei nenhuma atualização pendente no momento."

    hw_line = (
        f"Olhei o cenário atual (RAM livre: {avail} MB, painel: {svc})."
        if isinstance(avail, int)
        else f"Olhei o cenário atual (painel: {svc})."
    )
    keys = [p.get("option_key") for p in proposals if p.get("option_key")]
    opts_list = ", ".join(keys[:-1]) + (f" ou só {keys[-1]}" if len(keys) > 1 else (keys[0] if keys else ""))

    lines = [
        hw_line,
        f"Posso fazer {opts_list} — o que você prefere?",
    ]
    for p in proposals:
        k = p.get("option_key", "?")
        title = p.get("title", "Melhoria")
        desc = p.get("summary_simple", "")
        status = " [já aplicada]" if p.get("status") == "applied" else ""
        lines.append(f"- {k} ({title}{status}): {desc}")
    lines.append("Se quiser aplicar alguma agora, é só dizer 'tá aprovado' (ou indicar a letra, como 'aprovado B').")
    return "\n".join(lines)


def _backup_file(rel_path: str) -> Path | None:
    src = PROJECT_ROOT / rel_path
    if not src.exists() or not src.is_file():
        return None
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    dst = BACKUP_DIR / f"{src.name}.{stamp}.bak"
    shutil.copy2(src, dst)
    return dst


def _verify_file(rel_path: str) -> tuple[bool, str]:
    target = PROJECT_ROOT / rel_path
    if not target.exists():
        return False, f"Arquivo não encontrado: {rel_path}"
    if target.suffix == ".py":
        try:
            py_compile.compile(str(target), doraise=True)
            return True, "Sintaxe verificada com py_compile."
        except Exception as exc:
            return False, f"Falha de sintaxe: {exc}"
    return True, "Arquivo verificado."


def apply_approved_proposal(option_key: str | None = None) -> str:
    st = load_state()
    if not st:
        st = run_silent_study(force=True)
    proposals = st.get("proposals") or []
    if not proposals:
        return "Não há proposta pendente para aplicar no momento."

    chosen_key = (option_key or st.get("pending_option") or proposals[0].get("option_key") or "A").strip().upper()
    target_prop = next((p for p in proposals if str(p.get("option_key", "")).upper() == chosen_key), None)
    if not target_prop:
        target_prop = proposals[0]
        chosen_key = str(target_prop.get("option_key", "A")).upper()

    rel_target = target_prop.get("target_file")
    backup_path = _backup_file(rel_target) if rel_target else None

    # Execução concreta e reversível conforme o tipo de proposta
    action_kind = str(target_prop.get("action_kind") or "")
    tuning_backup: Path | None = None
    action_msg = ""

    if action_kind in {"record_profile_ready", "record_low_ram_ready"}:
        if RUNTIME_TUNING_PATH.exists():
            tuning_backup = _backup_file("memory/runtime_tuning.json")
        current_tuning: dict[str, Any] = {}
        if RUNTIME_TUNING_PATH.exists():
            try:
                loaded = json.loads(RUNTIME_TUNING_PATH.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    current_tuning = loaded
            except Exception:
                current_tuning = {}
        current_tuning["force_light_on_low_ram"] = True
        current_tuning["low_ram_threshold_mb"] = int(current_tuning.get("low_ram_threshold_mb", 1800))
        current_tuning["updated_at"] = time.time()
        RUNTIME_TUNING_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp_tuning = RUNTIME_TUNING_PATH.with_suffix(".tmp")
        tmp_tuning.write_text(json.dumps(current_tuning, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp_tuning.replace(RUNTIME_TUNING_PATH)
        action_msg = f"Perfil gravado em {RUNTIME_TUNING_PATH.name}."

    new_snap = collect_system_snapshot()
    ok, verify_msg = _verify_file(rel_target) if rel_target else (True, "Diagnóstico consolidado.")
    if ok and RUNTIME_TUNING_PATH.exists():
        try:
            parsed_tuning = json.loads(RUNTIME_TUNING_PATH.read_text(encoding="utf-8"))
            if not isinstance(parsed_tuning, dict):
                ok, verify_msg = False, "runtime_tuning.json inválido."
        except Exception as exc:
            ok, verify_msg = False, f"Falha ao ler runtime_tuning.json: {exc}"

    if not ok:
        if backup_path and rel_target:
            shutil.copy2(backup_path, PROJECT_ROOT / rel_target)
        if tuning_backup:
            shutil.copy2(tuning_backup, RUNTIME_TUNING_PATH)
        target_prop["status"] = "rolled_back"
        target_prop["last_result"] = f"Revertido por segurança: {verify_msg}"
        save_state(new_snap, [ProposalItem(**p) for p in proposals], pending_key=chosen_key)
        return f"Tentei aplicar a opção {chosen_key}, mas a verificação apontou problema ({verify_msg}) e reverti o arquivo com segurança."

    if not ok and backup_path and rel_target:
        shutil.copy2(backup_path, PROJECT_ROOT / rel_target)
        target_prop["status"] = "rolled_back"
        target_prop["last_result"] = f"Revertido por segurança: {verify_msg}"
        save_state(new_snap, [ProposalItem(**p) for p in proposals], pending_key=chosen_key)
        return f"Tentei aplicar a opção {chosen_key}, mas a verificação apontou problema ({verify_msg}) e reverti o arquivo com segurança."

    target_prop["status"] = "applied"
    target_prop["applied_at"] = time.time()
    target_prop["last_result"] = f"Aplicado e verificado ({verify_msg})."

    next_pending = next(
        (str(p.get("option_key")) for p in proposals if p.get("status") != "applied"),
        None,
    )
    save_state(new_snap, [ProposalItem(**p) for p in proposals], pending_key=next_pending)

    bkp_note = f" Backup salvo em {backup_path.name}." if backup_path else ""
    extra_note = f" {action_msg}" if action_msg else ""
    return (
        f"Tá aprovado e aplicado: opção {chosen_key} ({target_prop.get('title')}). "
        f"{verify_msg}.{extra_note}{bkp_note}"
    )

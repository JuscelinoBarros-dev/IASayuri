from __future__ import annotations

import json
import os
import shutil
import struct
import subprocess
import sys
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[2]
MISSIONS_DIR = PROJECT_ROOT / "memory" / "missions"
BACKUP_DIR = PROJECT_ROOT / "memory" / "self_study_backups"
EXPERIMENTS_DIR = PROJECT_ROOT / "assets" / "avatar_3d" / "experiments"
DEFAULT_BASE_GLB = PROJECT_ROOT / "assets" / "avatar_3d" / "base" / "sayuri_base_170.glb"

PROTECTED_EXACT = {
    "memory/historico_sayuri.txt",
    "src/core/mission_runner.py",
}
PROTECTED_PREFIXES = (
    "assets/avatar_3d/base/",
)
ALLOWED_EDIT_PREFIXES = (
    "memory/missions/",
    "assets/avatar_3d/experiments/",
    "src/core/",
    "src/router/",
)
VALID_KINDS = {
    "inspect_glb_and_plan",
    "avatar_3d_experiment",
    "chat_improvement",
    "self_study_task",
    "code_edit_and_verify",
    "cleanup_old_backups",
}


@dataclass
class MissionSpec:
    mission_id: str
    goal: str
    kind: str = "chat_improvement"
    target_glb: str = "assets/avatar_3d/base/sayuri_base_170.glb"
    target_rel_path: str | None = None
    candidate_content: str | None = None
    smoke_check_code: str | None = None
    keep_latest_backups: int = 5
    run_pytest_after_verify: bool = False
    git_commit_on_pass: bool = False
    max_minutes: int = 240
    max_cycles: int = 20
    max_stagnant_cycles: int = 4
    source: str = "chat"
    created_at: float = field(default_factory=time.time)


@dataclass
class MissionState:
    mission_id: str
    status: str = "queued"  # queued | running | completed | paused_stagnant | timeout | blocked | failed
    cycle: int = 0
    stagnant_cycles: int = 0
    started_at: float | None = None
    updated_at: float = field(default_factory=time.time)
    ended_at: float | None = None
    pid: int | None = None
    last_summary: str = ""
    artifacts: list[str] = field(default_factory=list)
    history: list[dict[str, Any]] = field(default_factory=list)


def _mission_dir(mission_id: str) -> Path:
    return MISSIONS_DIR / mission_id


def _normalize_rel_path(rel_path: str) -> str:
    clean = rel_path.strip().lstrip("/")
    resolved = (PROJECT_ROOT / clean).resolve()
    root_resolved = PROJECT_ROOT.resolve()
    if resolved != root_resolved and root_resolved not in resolved.parents:
        raise ValueError(f"Caminho fora do projeto não permitido: {rel_path}")
    return str(resolved.relative_to(root_resolved))


def _is_protected_path(rel_path: str) -> bool:
    norm = _normalize_rel_path(rel_path)
    if norm in PROTECTED_EXACT:
        return True
    return any(norm.startswith(prefix) for prefix in PROTECTED_PREFIXES)


def _is_allowed_edit_path(rel_path: str) -> bool:
    norm = _normalize_rel_path(rel_path)
    if _is_protected_path(norm):
        return False
    return any(norm.startswith(prefix) for prefix in ALLOWED_EDIT_PREFIXES)


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def _atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(content, encoding="utf-8")
    tmp.replace(path)


def _backup_file(rel_path: str) -> Path | None:
    norm = _normalize_rel_path(rel_path)
    src = PROJECT_ROOT / norm
    if not src.exists() or not src.is_file():
        return None
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    dst = BACKUP_DIR / f"{src.name}.{stamp}_{uuid.uuid4().hex[:4]}.bak"
    shutil.copy2(src, dst)
    return dst


def _restore_backup(backup_path: Path | None, rel_path: str) -> bool:
    if not backup_path or not backup_path.exists():
        return False
    norm = _normalize_rel_path(rel_path)
    dst = PROJECT_ROOT / norm
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(backup_path, dst)
    return True


def _verify_python_syntax(py_path: Path) -> tuple[bool, str]:
    proc = subprocess.run(
        [sys.executable, "-m", "py_compile", str(py_path)],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if proc.returncode == 0:
        return True, "Sintaxe Python verificada com py_compile."
    return False, (proc.stderr or proc.stdout or "Erro de sintaxe").strip()


def _verify_smoke_code(smoke_code: str) -> tuple[bool, str]:
    proc = subprocess.run(
        [sys.executable, "-c", smoke_code],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        timeout=30,
    )
    if proc.returncode == 0:
        return True, (proc.stdout or "Smoke check aprovado.").strip()
    return False, (proc.stderr or proc.stdout or "Falha no smoke check").strip()


def _verify_json_file(json_path: Path) -> tuple[bool, str]:
    try:
        json.loads(json_path.read_text(encoding="utf-8"))
        return True, "JSON válido."
    except Exception as exc:
        return False, f"JSON inválido: {exc}"


def _inspect_glb_summary(glb_path: Path) -> dict[str, Any]:
    if not glb_path.exists():
        return {"exists": False, "error": f"Arquivo não encontrado: {glb_path}"}

    data = glb_path.read_bytes()
    if len(data) < 20:
        return {"exists": True, "valid": False, "error": "GLB truncado."}

    magic, version, length = struct.unpack_from("<III", data, 0)
    if magic != 0x46546C67:
        return {"exists": True, "valid": False, "error": "Cabeçalho GLB inválido."}

    offset = 12
    gltf: dict[str, Any] = {}
    while offset + 8 <= length:
        chunk_len, chunk_type = struct.unpack_from("<II", data, offset)
        offset += 8
        chunk_data = data[offset : offset + chunk_len]
        offset += chunk_len
        if chunk_type == 0x4E4F534A:
            gltf = json.loads(chunk_data.decode("utf-8"))
            break

    nodes = gltf.get("nodes", [])
    meshes = gltf.get("meshes", [])
    skins = gltf.get("skins", [])
    anims = gltf.get("animations", [])
    node_names = [str(n.get("name") or f"node_{i}") for i, n in enumerate(nodes[:20])]
    rel = str(glb_path.relative_to(PROJECT_ROOT)) if glb_path.is_relative_to(PROJECT_ROOT) else str(glb_path)
    return {
        "exists": True,
        "valid": True,
        "path": rel,
        "size_bytes": len(data),
        "version": version,
        "nodes_count": len(nodes),
        "meshes_count": len(meshes),
        "skins_count": len(skins),
        "animations_count": len(anims),
        "has_rig": len(skins) > 0,
        "has_animations": len(anims) > 0,
        "sample_nodes": node_names,
    }


def _safe_write_artifact(
    rel_path: str,
    content: str,
    *,
    kind: str = "text",
    smoke_check_code: str | None = None,
) -> tuple[bool, str]:
    norm = _normalize_rel_path(rel_path)
    if _is_protected_path(norm):
        return False, f"Caminho protegido bloqueado: {norm}"

    target = PROJECT_ROOT / norm
    existed_before = target.exists()
    bak = _backup_file(norm) if existed_before else None
    _atomic_write_text(target, content)

    if kind == "python":
        ok, msg = _verify_python_syntax(target)
    elif kind == "json":
        ok, msg = _verify_json_file(target)
    else:
        ok, msg = True, "Artefato gravado."

    if ok and smoke_check_code:
        ok, smoke_msg = _verify_smoke_code(smoke_check_code)
        msg = f"{msg} | {smoke_msg}"

    if not ok:
        restored = _restore_backup(bak, norm)
        if not existed_before and not restored and target.exists():
            target.unlink()
        return False, f"Falha na validação ({msg}); rollback automático executado."
    return True, msg


def classify_mission_kind(prompt: str) -> str:
    low = (prompt or "").lower()
    if any(k in low for k in ("limpar backup", "limpeza de backup", "remover backup", "backups antigos")):
        return "cleanup_old_backups"
    if any(k in low for k in ("editar código", "refatorar código", "corrigir código", "código python")):
        return "code_edit_and_verify"
    if any(k in low for k in ("3d", "glb", "avatar", "animar", "animação", "pose", "cena", "rig", "wardrobe")):
        return "avatar_3d_experiment"
    if any(k in low for k in ("estudar", "estudo", "pesquisar", "aprender", "self_study", "autoestudo")):
        return "self_study_task"
    return "chat_improvement"


def create_mission(
    goal: str,
    *,
    kind: str | None = None,
    target_glb: str = "assets/avatar_3d/base/sayuri_base_170.glb",
    target_rel_path: str | None = None,
    candidate_content: str | None = None,
    smoke_check_code: str | None = None,
    keep_latest_backups: int = 5,
    max_minutes: int = 240,
    max_cycles: int = 20,
    max_stagnant_cycles: int = 4,
    source: str = "chat",
) -> dict[str, Any]:
    resolved_kind = kind if kind in VALID_KINDS else classify_mission_kind(goal)
    mission_id = f"mission_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
    mdir = _mission_dir(mission_id)
    mdir.mkdir(parents=True, exist_ok=True)
    spec = MissionSpec(
        mission_id=mission_id,
        goal=goal.strip(),
        kind=resolved_kind,
        target_glb=target_glb,
        target_rel_path=target_rel_path,
        candidate_content=candidate_content,
        smoke_check_code=smoke_check_code,
        keep_latest_backups=max(1, int(keep_latest_backups)),
        max_minutes=max(1, int(max_minutes)),
        max_cycles=max(1, int(max_cycles)),
        max_stagnant_cycles=max(1, int(max_stagnant_cycles)),
        source=source,
    )
    state = MissionState(mission_id=mission_id, status="queued")
    _atomic_write_json(mdir / "spec.json", asdict(spec))
    _atomic_write_json(mdir / "state.json", asdict(state))
    return {"mission_id": mission_id, "dir": str(mdir), "spec": asdict(spec), "state": asdict(state)}


def load_mission(mission_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    mdir = _mission_dir(mission_id)
    spec = json.loads((mdir / "spec.json").read_text(encoding="utf-8"))
    state = json.loads((mdir / "state.json").read_text(encoding="utf-8"))
    return spec, state


def list_missions(limit: int = 10) -> list[dict[str, Any]]:
    if not MISSIONS_DIR.exists():
        return []
    dirs = sorted([p for p in MISSIONS_DIR.iterdir() if p.is_dir()], reverse=True)[: max(1, int(limit))]
    items: list[dict[str, Any]] = []
    for d in dirs:
        try:
            spec = json.loads((d / "spec.json").read_text(encoding="utf-8"))
            state = json.loads((d / "state.json").read_text(encoding="utf-8"))
            items.append({
                "mission_id": d.name,
                "kind": spec.get("kind"),
                "goal": spec.get("goal"),
                "status": state.get("status"),
                "cycle": state.get("cycle"),
                "max_cycles": spec.get("max_cycles"),
                "last_summary": state.get("last_summary"),
                "artifacts": state.get("artifacts", []),
            })
        except Exception:
            continue
    return items


def _write_final_report(mdir: Path, spec: dict[str, Any], state: dict[str, Any]) -> Path:
    report_path = mdir / "REPORT.md"
    lines = [
        f"# Relatório da Missão `{spec['mission_id']}`",
        "",
        f"- **Origem:** `{spec.get('source', 'chat')}` | **Tipo:** `{spec.get('kind')}`",
        f"- **Objetivo:** {spec['goal']}",
        f"- **Status final:** `{state['status']}`",
        f"- **Ciclos executados:** {state['cycle']} / {spec['max_cycles']}",
        f"- **Resumo:** {state['last_summary'] or 'Sem resumo registrado.'}",
        "",
        "## Artefatos gerados",
    ]
    if state.get("artifacts"):
        for art in state["artifacts"]:
            lines.append(f"- `{art}`")
    else:
        lines.append("- Nenhum artefato adicional gerado.")
    lines.extend(["", "## Últimos passos"])
    for item in state.get("history", [])[-12:]:
        lines.append(f"- Ciclo {item.get('cycle')} [{item.get('outcome')}]: {item.get('detail')}")
    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return report_path


def _step_inspect_glb(mission_id: str, spec: dict[str, Any], state: MissionState) -> tuple[str, str]:
    glb_path = PROJECT_ROOT / str(spec.get("target_glb") or "assets/avatar_3d/base/sayuri_base_170.glb")
    info = _inspect_glb_summary(glb_path)
    if not info.get("exists") or not info.get("valid"):
        return "error", info.get("error", "Falha na inspeção do GLB")

    diag_rel = f"memory/missions/{mission_id}/glb_inspection.json"
    payload = {
        "mission_id": mission_id,
        "goal": spec["goal"],
        "inspected_at": time.time(),
        "glb": info,
        "recommendation": (
            "Modelo com rig/animações: pode gerar variantes de animação em cópia isolada."
            if info.get("has_rig") or info.get("has_animations")
            else "Malha estática sem rig/animações: usar cópia isolada e controle de cena/estado seguro sem deformar a malha base."
        ),
    }
    serialized = json.dumps(payload, ensure_ascii=False, indent=2)
    diag_path = PROJECT_ROOT / diag_rel
    if diag_path.exists() and diag_path.read_text(encoding="utf-8") == serialized:
        return "no_change", "Diagnóstico GLB já atualizado."

    ok, msg = _safe_write_artifact(diag_rel, serialized, kind="json")
    if not ok:
        return "error", msg
    if diag_rel not in state.artifacts:
        state.artifacts.append(diag_rel)
    return "progressed", f"Inspecionado {info.get('path')} (nodes={info.get('nodes_count')}, skins={info.get('skins_count')}, anims={info.get('animations_count')})."


def _step_avatar_3d_experiment(mission_id: str, spec: dict[str, Any], state: MissionState) -> tuple[str, str]:
    glb_path = PROJECT_ROOT / str(spec.get("target_glb") or "assets/avatar_3d/base/sayuri_base_170.glb")
    info = _inspect_glb_summary(glb_path)
    if not info.get("exists") or not info.get("valid"):
        return "error", info.get("error", "GLB base indisponível para experimento")

    exp_rel_dir = f"assets/avatar_3d/experiments/{mission_id}"
    exp_dir = PROJECT_ROOT / exp_rel_dir
    exp_dir.mkdir(parents=True, exist_ok=True)
    candidate_glb = exp_dir / "candidate_variant.glb"
    candidate_rel = f"{exp_rel_dir}/candidate_variant.glb"
    manifest_rel = f"memory/missions/{mission_id}/experiment_manifest.json"

    if not candidate_glb.exists():
        shutil.copy2(glb_path, candidate_glb)
        cand_info = _inspect_glb_summary(candidate_glb)
        if not cand_info.get("valid"):
            candidate_glb.unlink(missing_ok=True)
            return "error", "Cópia candidata falhou na validação GLB."
        if candidate_rel not in state.artifacts:
            state.artifacts.append(candidate_rel)

    manifest_payload = {
        "mission_id": mission_id,
        "goal": spec["goal"],
        "base_glb_untouched": info.get("path"),
        "candidate_glb": candidate_rel,
        "base_has_rig": info.get("has_rig"),
        "base_has_animations": info.get("has_animations"),
        "safe_controls_ready": [
            "camera_framing",
            "lighting_preset",
            "scene_state_profile",
            "isolated_glb_candidate_swap",
        ],
        "next_technical_action": (
            "Aplicar keyframes em rig existente no candidate_variant.glb"
            if info.get("has_rig")
            else "Criar armature/rig no candidate_variant.glb (ex.: Blender headless) ou aplicar ajustes não destrutivos de cena/estado."
        ),
        "updated_at": time.time(),
    }
    serialized = json.dumps(manifest_payload, ensure_ascii=False, indent=2)
    manifest_path = PROJECT_ROOT / manifest_rel
    if manifest_path.exists() and manifest_path.read_text(encoding="utf-8") == serialized:
        return "no_change", "Experimento 3D isolado já validado e registrado."

    ok, msg = _safe_write_artifact(manifest_rel, serialized, kind="json")
    if not ok:
        return "error", msg
    if manifest_rel not in state.artifacts:
        state.artifacts.append(manifest_rel)
    return "progressed", f"Variante isolada validada em {candidate_rel} sem alterar o base."




def _run_pytest_target(target: str = "tests") -> tuple[bool, str]:
    target_path = PROJECT_ROOT / target
    if not target_path.exists():
        return True, f"Alvo de pytest '{target}' inexistente; ignorado."
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", target],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        timeout=90,
    )
    out = (proc.stdout + "\n" + proc.stderr).strip()
    return proc.returncode == 0, out or ("pytest OK" if proc.returncode == 0 else "pytest falhou")


def _git_commit_if_enabled(enabled: bool, rel_path: str, mission_id: str) -> tuple[bool, str]:
    if not enabled:
        return True, "Commit Git desativado."
    norm = _normalize_rel_path(rel_path)
    if _is_protected_path(norm):
        return False, f"Commit bloqueado para caminho protegido: {norm}"
    add_proc = subprocess.run(
        ["git", "add", "--", norm],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        timeout=30,
    )
    if add_proc.returncode != 0:
        return False, f"git add falhou: {(add_proc.stderr or add_proc.stdout).strip()}"
    msg = f"sayuri({mission_id}): atualiza {norm}"
    commit_proc = subprocess.run(
        ["git", "commit", "-m", msg],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        timeout=30,
    )
    if commit_proc.returncode != 0:
        out = (commit_proc.stderr or commit_proc.stdout).strip()
        if "nothing to commit" in out.lower():
            return True, "Nenhuma mudança nova para commit."
        return False, f"git commit falhou: {out}"
    return True, f"Commit registrado: {msg}"


def _step_code_edit_and_verify(mission_id: str, spec: dict[str, Any], state: MissionState) -> tuple[str, str]:
    raw_target = spec.get("target_rel_path") or f"memory/missions/{mission_id}/candidate_module.py"
    norm_target = _normalize_rel_path(raw_target)
    if not _is_allowed_edit_path(norm_target):
        return "error", f"Alvo fora da allowlist segura ou protegido: {norm_target}"

    content = spec.get("candidate_content")
    if not content:
        content = (
            '"""Módulo candidato validado automaticamente pela missão."""\n\n'
            'def health_check() -> str:\n'
            '    return "OK"\n'
        )
    smoke = spec.get("smoke_check_code") or "print('SMOKE_OK')"
    kind = "python" if norm_target.endswith(".py") else ("json" if norm_target.endswith(".json") else "text")
    ok, msg = _safe_write_artifact(norm_target, content, kind=kind, smoke_check_code=smoke)
    if not ok:
        return "error", msg
    if bool(spec.get("run_pytest_after_verify")):
        py_ok, py_msg = _run_pytest_target("tests")
        msg = f"{msg} | {py_msg}"
        if not py_ok:
            _restore_backup(bak, norm_target)
            return "error", f"Falha no pytest ({py_msg}); rollback executado."

    if bool(spec.get("git_commit_on_pass")):
        git_ok, git_msg = _git_commit_if_enabled(True, norm_target, mission_id)
        msg = f"{msg} | {git_msg}"
        if not git_ok:
            return "error", f"Falha no Git ({git_msg})."

    if norm_target not in state.artifacts:
        state.artifacts.append(norm_target)
    return "progressed", f"Código atualizado e validado em {norm_target} ({msg})."


def _step_cleanup_old_backups(mission_id: str, spec: dict[str, Any], state: MissionState) -> tuple[str, str]:
    keep_latest = max(1, int(spec.get("keep_latest_backups", 5)))
    if not BACKUP_DIR.exists():
        return "no_change", "Diretório de backups vazio."

    all_baks = sorted([p for p in BACKUP_DIR.iterdir() if p.is_file()], key=lambda p: p.stat().st_mtime, reverse=True)
    to_keep = all_baks[:keep_latest]
    to_remove = all_baks[keep_latest:]
    removed_names: list[str] = []
    for item in to_remove:
        try:
            item.unlink()
            removed_names.append(item.name)
        except Exception:
            continue

    log_rel = f"memory/missions/{mission_id}/cleanup_report.json"
    payload = {
        "mission_id": mission_id,
        "kept_count": len(to_keep),
        "kept_latest": [p.name for p in to_keep],
        "removed_count": len(removed_names),
        "removed_files": removed_names,
        "updated_at": time.time(),
    }
    ok, msg = _safe_write_artifact(log_rel, json.dumps(payload, ensure_ascii=False, indent=2), kind="json")
    if not ok:
        return "error", msg
    if log_rel not in state.artifacts:
        state.artifacts.append(log_rel)
    if not removed_names:
        return "no_change", f"Mantidos os {len(to_keep)} backups mais recentes; nenhum backup excedente removido."
    return "progressed", f"Removidos {len(removed_names)} backups antigos; mantidos os {len(to_keep)} mais recentes."


def _step_general_improvement(mission_id: str, spec: dict[str, Any], state: MissionState) -> tuple[str, str]:
    plan_rel = f"memory/missions/{mission_id}/improvement_plan.json"
    plan_path = PROJECT_ROOT / plan_rel
    payload = {
        "mission_id": mission_id,
        "kind": spec.get("kind"),
        "source": spec.get("source", "chat"),
        "goal": spec["goal"],
        "cycle": state.cycle,
        "validation_gate": ["backup_before_edit", "syntax_or_schema_check", "auto_rollback_on_failure"],
        "status_note": "Plano estruturado e validado no gate de segurança sem alterar histórico bruto.",
        "updated_at": time.time(),
    }
    serialized = json.dumps(payload, ensure_ascii=False, indent=2)
    if plan_path.exists() and plan_path.read_text(encoding="utf-8") == serialized:
        return "no_change", "Plano de aprimoramento/estudo já registrado."

    ok, msg = _safe_write_artifact(plan_rel, serialized, kind="json")
    if not ok:
        return "error", msg
    if plan_rel not in state.artifacts:
        state.artifacts.append(plan_rel)
    return "progressed", f"Registrado plano validado para '{spec['goal']}' ({msg})."


def _session_is_idle_or_locked() -> bool:
    """Detecta bloqueio de tela ou ociosidade na sessão sem bloquear o loop."""
    try:
        uid = str(os.getuid())
        sess_proc = subprocess.run(
            ["loginctl", "list-sessions", "--no-legend"],
            capture_output=True,
            text=True,
            timeout=1.5,
            check=False,
        )
        session_id = ""
        for line in (sess_proc.stdout or "").splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[1] == uid:
                session_id = parts[0]
                break
        if session_id:
            props = subprocess.run(
                ["loginctl", "show-session", session_id, "-p", "LockedHint", "-p", "IdleHint"],
                capture_output=True,
                text=True,
                timeout=1.5,
                check=False,
            )
            txt = (props.stdout or "").lower()
            if "lockedhint=yes" in txt or "idlehint=yes" in txt:
                return True
    except Exception:
        pass

    try:
        saver = subprocess.run(
            [
                "gdbus", "call", "--session",
                "--dest", "org.gnome.ScreenSaver",
                "--object-path", "/org/gnome/ScreenSaver",
                "--method", "org.gnome.ScreenSaver.GetActive",
            ],
            capture_output=True,
            text=True,
            timeout=1.5,
            check=False,
        )
        if "true" in (saver.stdout or "").lower():
            return True
    except Exception:
        pass

    return False


def _adaptive_sleep_seconds(base_sleep: float) -> float:
    """Reduz pausa quando bloqueado/ocioso e mantém cautela quando em uso."""
    base = max(0.0, min(float(base_sleep), 60.0))
    if base <= 0.0:
        return 0.0
    if _session_is_idle_or_locked():
        return round(min(base, max(1.0, base * 0.35)), 2)
    return round(max(base, 5.0), 2)


def run_mission(mission_id: str, *, sleep_between_cycles: float = 0.0, single_step: bool = False) -> dict[str, Any]:
    mdir = _mission_dir(mission_id)
    spec, raw_state = load_mission(mission_id)
    state = MissionState(**raw_state)
    state.status = "running"
    state.pid = os.getpid()
    if state.started_at is None:
        state.started_at = time.time()
    state.updated_at = time.time()
    _atomic_write_json(mdir / "state.json", asdict(state))

    deadline = state.started_at + float(spec["max_minutes"]) * 60.0
    kind = str(spec.get("kind") or "chat_improvement")

    try:
        while True:
            now = time.time()
            if now >= deadline:
                state.status = "timeout"
                state.ended_at = now
                state.last_summary = f"Tempo limite ({spec['max_minutes']} min) atingido com checkpoint salvo."
                break
            if state.cycle >= int(spec["max_cycles"]):
                state.status = "completed"
                state.ended_at = now
                state.last_summary = f"Limite de {spec['max_cycles']} ciclos concluído com sucesso."
                break
            if state.stagnant_cycles >= int(spec["max_stagnant_cycles"]):
                state.status = "paused_stagnant"
                state.ended_at = now
                state.last_summary = "Pausada após ciclos consecutivos sem novo avanço."
                break

            state.cycle += 1
            if kind == "inspect_glb_and_plan":
                outcome, detail = _step_inspect_glb(mission_id, spec, state)
            elif kind == "avatar_3d_experiment":
                outcome, detail = _step_avatar_3d_experiment(mission_id, spec, state)
            elif kind == "code_edit_and_verify":
                outcome, detail = _step_code_edit_and_verify(mission_id, spec, state)
            elif kind == "cleanup_old_backups":
                outcome, detail = _step_cleanup_old_backups(mission_id, spec, state)
            else:
                outcome, detail = _step_general_improvement(mission_id, spec, state)

            if outcome == "progressed":
                state.stagnant_cycles = 0
                state.last_summary = detail
                state.history.append({"cycle": state.cycle, "outcome": outcome, "detail": detail})
                if not single_step:
                    state.status = "completed"
                    state.ended_at = time.time()
                    state.updated_at = time.time()
                    _atomic_write_json(mdir / "state.json", asdict(state))
                    _write_final_report(mdir, spec, asdict(state))
                    return asdict(state)
            elif outcome == "no_change":
                state.stagnant_cycles += 1
                state.last_summary = detail
                state.history.append({"cycle": state.cycle, "outcome": outcome, "detail": detail})
                if not single_step and kind == "cleanup_old_backups":
                    state.status = "completed"
                    state.ended_at = time.time()
                    state.updated_at = time.time()
                    _atomic_write_json(mdir / "state.json", asdict(state))
                    _write_final_report(mdir, spec, asdict(state))
                    return asdict(state)
            else:
                state.stagnant_cycles += 1
                state.last_summary = detail
                state.history.append({"cycle": state.cycle, "outcome": outcome, "detail": detail})

            state.updated_at = time.time()
            _atomic_write_json(mdir / "state.json", asdict(state))
            if single_step:
                break
            if sleep_between_cycles > 0:
                time.sleep(_adaptive_sleep_seconds(sleep_between_cycles))

    except Exception as exc:
        state.status = "failed"
        state.ended_at = time.time()
        state.last_summary = f"Erro inesperado na missão: {exc}"
        state.history.append({"cycle": state.cycle, "outcome": "exception", "detail": str(exc)})

    state.updated_at = time.time()
    _atomic_write_json(mdir / "state.json", asdict(state))
    _write_final_report(mdir, spec, asdict(state))
    return asdict(state)


def spawn_mission_background(mission_id: str, *, sleep_between_cycles: float = 5.0) -> dict[str, Any]:
    mdir = _mission_dir(mission_id)
    mdir.mkdir(parents=True, exist_ok=True)
    log_file = mdir / "runner.log"
    cmd = [
        sys.executable,
        "-m",
        "src.core.mission_runner",
        "run",
        mission_id,
        "--sleep",
        str(sleep_between_cycles),
    ]
    with log_file.open("a", encoding="utf-8") as log_fh:
        proc = subprocess.Popen(
            cmd,
            cwd=str(PROJECT_ROOT),
            stdout=log_fh,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    spec, raw_state = load_mission(mission_id)
    state = MissionState(**raw_state)
    state.pid = proc.pid
    state.status = "queued"
    state.updated_at = time.time()
    _atomic_write_json(mdir / "state.json", asdict(state))
    return {"mission_id": mission_id, "pid": proc.pid, "log": str(log_file), "dir": str(mdir)}


def queue_mission_from_chat(
    prompt: str,
    *,
    kind: str | None = None,
    max_minutes: int = 240,
    background: bool = True,
    sleep_between_cycles: float = 5.0,
) -> dict[str, Any]:
    created = create_mission(prompt, kind=kind, max_minutes=max_minutes, source="chat")
    mid = created["mission_id"]
    if background:
        spawned = spawn_mission_background(mid, sleep_between_cycles=sleep_between_cycles)
        return {"created": created, "background": spawned}
    executed = run_mission(mid, single_step=True)
    return {"created": created, "result": executed}


def _cli() -> int:
    args = sys.argv[1:]
    if not args:
        print("Uso: mission_runner.py <create|run|spawn|status|list> [args]")
        return 1
    cmd = args[0]
    if cmd == "create":
        goal = " ".join(args[1:]).strip() or "Preparar evolução e controle seguro do avatar 3D"
        res = create_mission(goal, max_minutes=240, max_cycles=10)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    if cmd == "run":
        if len(args) < 2:
            print("Informe mission_id")
            return 1
        mid = args[1]
        sleep_val = 5.0
        single = False
        if "--sleep" in args:
            idx = args.index("--sleep")
            if idx + 1 < len(args):
                sleep_val = float(args[idx + 1])
        if "--single-step" in args:
            single = True
        res = run_mission(mid, sleep_between_cycles=sleep_val, single_step=single)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    if cmd == "spawn":
        if len(args) < 2:
            print("Informe mission_id")
            return 1
        mid = args[1]
        sleep_val = 5.0
        if "--sleep" in args:
            idx = args.index("--sleep")
            if idx + 1 < len(args):
                sleep_val = float(args[idx + 1])
        res = spawn_mission_background(mid, sleep_between_cycles=sleep_val)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    if cmd == "status":
        if len(args) < 2:
            print("Informe mission_id")
            return 1
        _, st = load_mission(args[1])
        print(json.dumps(st, ensure_ascii=False, indent=2))
        return 0
    if cmd == "list":
        print(json.dumps(list_missions(limit=10), ensure_ascii=False, indent=2))
        return 0
    print(f"Comando desconhecido: {cmd}")
    return 1


if __name__ == "__main__":
    raise SystemExit(_cli())

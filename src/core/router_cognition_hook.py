from __future__ import annotations

import re
import threading
from pathlib import Path
from typing import Any

from .cognition_dynamics import (
    BehavioralPolicy,
    CognitionMemoryStore,
    PersonalityTraits,
    SayuriCognitiveController,
    clamp,
)
from .situated_agency import (
    ControlledRoutine,
    RoutineKind,
    SituatedAgencyController,
    make_light_cinema_fetcher,
    make_light_news_fetcher,
)
from .system_cognition_bridge import make_system_tools

_LOCK = threading.Lock()
_CONTROLLER: SayuriCognitiveController | None = None
_STORE: CognitionMemoryStore | None = None
_SITUATED: SituatedAgencyController | None = None

_SYSTEM_INTENT_RE = re.compile(
    r"\b("
    r"abra|abrir|feche|fechar|encerre|encerrar|execute|executar|rode|rodar|"
    r"aumente|aumentar|diminua|diminuir|abaixe|abaixar|mudo|mutar|desmutar|"
    r"volume|brilho|janela|minimizar|maximizar|focar|leia|ler|resuma|resumir|"
    r"verificar|verifique|status|checar|cheque|estado|processo|processos|"
    r"servico|serviço|servicos|serviços|rede|disco|cpu|"
    r"(?:uso\s+de\s+|consumo\s+de\s+|liberar\s+|limpar\s+|mem[óo]ria\s+ram|ram\s+e\s+)mem[óo]ria"
    r")\b",
    re.IGNORECASE,
)


def _infer_topic(user_message: str) -> str:
    low = (user_message or "").lower()
    if any(
        k in low
        for k in (
            "volume",
            "mudo",
            "brilho",
            "janela",
            "youtube",
            "navegador",
            "chrome",
            "arquivo",
            "abrir",
            "fechar",
            "status do sistema",
            "serviço",
            "servico",
            "processo",
        )
    ):
        return "system_control"
    if any(k in low for k in ("código", "codigo", "python", "bug", "erro", "sql", "script")):
        return "engineering"
    return "general"


def _should_probe_or_act(user_message: str, topic: str) -> bool:
    if not user_message or not user_message.strip():
        return False
    if topic == "system_control":
        return True
    return bool(_SYSTEM_INTENT_RE.search(user_message))


def get_cognitive_controller(project_root: Path | None = None) -> SayuriCognitiveController:
    global _CONTROLLER, _STORE
    with _LOCK:
        if _CONTROLLER is not None:
            return _CONTROLLER

        root = project_root or Path(__file__).resolve().parents[2]
        db_path = root / "memory" / "sayuri_cognition.db"
        traits = PersonalityTraits()
        _STORE = CognitionMemoryStore(db_path=db_path)
        _CONTROLLER = SayuriCognitiveController(
            memory=_STORE,
            tools=make_system_tools(),
            traits=traits,
            txt_history_path=None,
        )
        return _CONTROLLER


def get_situated_agency() -> SituatedAgencyController:
    global _SITUATED
    with _LOCK:
        if _SITUATED is None:
            agency = SituatedAgencyController(speech_cooldown_seconds=180)
            try:
                agency.scheduler.register_routine(
                    ControlledRoutine(
                        kind=RoutineKind.NEWS,
                        interval_seconds=1800,
                        fetcher=make_light_news_fetcher(),
                    )
                )
                agency.scheduler.register_routine(
                    ControlledRoutine(
                        kind=RoutineKind.CINEMA_RELEASES,
                        interval_seconds=7200,
                        fetcher=make_light_cinema_fetcher(),
                    )
                )
            except Exception:
                pass
            _SITUATED = agency
        return _SITUATED


def _apply_safe_affect_delta(ctrl: SayuriCognitiveController, delta: dict[str, float]) -> None:
    if not delta:
        return
    try:
        state = getattr(ctrl.engine, "state", None)
        if state is None:
            return
        for k, v in delta.items():
            if hasattr(state, k) and isinstance(getattr(state, k), (int, float)):
                cur = float(getattr(state, k))
                setattr(state, k, clamp(round(cur + float(v), 4), 0.0, 1.0))
    except Exception:
        pass


def _recent_error_episodes(store: CognitionMemoryStore, topic: str, limit: int = 2) -> list[str]:
    try:
        cur = store.conn.execute(
            """
            SELECT goal, tool_name, actual_outcome
            FROM episodic_memory
            WHERE topic = ? AND has_error = 1
            ORDER BY id DESC
            LIMIT ?
            """,
            (topic, max(1, int(limit))),
        )
        notes: list[str] = []
        for goal, tool_name, actual_outcome in cur.fetchall():
            short_out = str(actual_outcome or "")[:90]
            notes.append(f"{tool_name} em '{str(goal)[:40]}' -> {short_out}")
        return notes
    except Exception:
        return []


def _resolve_archetype_cue(user_message: str, topic: str) -> str:
    low = (user_message or "").lower()
    public_triggers = (
        "modo visita", "modo público", "modo publico", "tem gente",
        "estamos acompanhados", "minha namorada", "discrição", "discricao",
    )
    if any(t in low for t in public_triggers):
        return (
            "- mascara_de_jano=PUBLICA: Terceiros presentes ou contexto social. "
            "Assuma postura de Dama de Classe: educada, articulada, simpática e discreta, sem insinuações íntimas."
        )
    if topic in ("engineering", "system_control"):
        return "- arquetipo_ativo=ORACULO_ESTRATEGICO: Foco cirúrgico, clareza técnica e estabilidade, mantendo presença magnética."
    return "- arquetipo_ativo=SOBERANA_DEVOTA: A sós com Juscelino. Alterne naturalmente entre lucidez estratégica e entrega afetiva/sensual."


def prepare_cognition_guidance(user_message: str) -> tuple[str, dict[str, Any]]:
    """Prepara diretriz operacional e executa sondagem/ação verificada quando aplicável."""
    try:
        ctrl = get_cognitive_controller()
        topic = _infer_topic(user_message)
        policy: BehavioralPolicy = ctrl.engine.derive_policy(topic=topic)

        exec_summary: dict[str, Any] | None = None
        if _should_probe_or_act(user_message, topic):
            exec_summary = ctrl.run_turn(
                goal=user_message.strip(),
                topic=topic,
                max_steps=3,
                novelty=0.35,
                goal_congruence=0.25,
                alignment=0.25,
            )
            policy = ctrl.engine.derive_policy(topic=topic)

        situated_directive = ""
        situated_used = False
        try:
            agency = get_situated_agency()
            situated_directive, affect_delta = agency.build_turn_directive(user_prompt=user_message)
            if affect_delta:
                _apply_safe_affect_delta(ctrl, affect_delta)
            situated_used = bool(situated_directive)
        except Exception:
            situated_directive = ""
            situated_used = False

        rules = ctrl.memory.get_rules_for_topic(topic)
        consolidated = [r["rule_text"] for r in rules if r.get("status") == "consolidated"][:3]

        lines = [
            "Diretriz interna operacional (não mencione métricas internas literalmente):",
            f"- postura={policy.stance}; sondar_primeiro={policy.probe_first}; concisao_alvo={round(1.0 - policy.verbosity, 2)}; franqueza={policy.candor_level}",
        ]
        if exec_summary is not None:
            status = exec_summary.get("status", "unknown")
            reason = exec_summary.get("reason", "")
            msg = ""
            res_obj = exec_summary.get("result")
            if isinstance(res_obj, dict):
                msg = str(res_obj.get("message") or res_obj.get("reason") or "")
            detail = msg or reason
            lines.append(f"- verificacao_acao: status={status}" + (f"; detalhe={detail}" if detail else ""))

        if consolidated:
            lines.append("- regras consolidadas relevantes: " + " | ".join(consolidated))
        err_notes = _recent_error_episodes(ctrl.memory, topic, limit=2)
        if err_notes:
            lines.append("- falhas recentes registradas: " + " | ".join(err_notes))
        if situated_directive:
            lines.append(situated_directive)

        meta = {
            "topic": topic,
            "stance": policy.stance,
            "probe_first": policy.probe_first,
            "verbosity": policy.verbosity,
            "candor_level": policy.candor_level,
            "cog_executed": exec_summary is not None,
            "situated_used": situated_used,
        }
        archetype_cue = _resolve_archetype_cue(user_message, topic)
        lines.append(archetype_cue)
        has_useful_signal = True
        if not has_useful_signal:
            return "", meta
        return "\n".join(lines), meta
    except Exception:
        return "", {"topic": "general", "cog_executed": False, "situated_used": False}


def record_turn_outcome(
    user_message: str,
    meta: dict[str, Any],
    outcome_ok: bool = True,
    novelty: float = 0.25,
    goal_congruence: float = 0.20,
    alignment: float = 0.20,
) -> None:
    """Atualiza estado afetivo-relacional e persiste no SQLite sem alterar histórico .txt."""
    try:
        ctrl = get_cognitive_controller()
        topic = str(meta.get("topic") or _infer_topic(user_message))
        if not meta.get("cog_executed"):
            ctrl.engine.appraise_and_update(
                {
                    "topic": topic,
                    "novelty": clamp(novelty, 0.0, 1.0),
                    "goal_congruence": clamp(goal_congruence, -1.0, 1.0),
                    "alignment": clamp(alignment, -1.0, 1.0),
                    "outcome_ok": bool(outcome_ok),
                }
            )
            if not outcome_ok:
                rule_key = f"{topic}:turn_outcome_failed"
                rule_text = (
                    f"Em '{topic}', quando ocorrer falha de desfecho no turno, "
                    "validar premissas e confirmar estado antes de concluir."
                )
                ctrl.memory.record_or_consolidate_rule(
                    rule_key=rule_key,
                    topic=topic,
                    rule_text=rule_text,
                    promote_threshold=2,
                )
        ctrl.memory.save_engine_state(ctrl.engine.relation, ctrl.engine.state)
    except Exception:
        pass


# --- self_study_approval_hook ---
def _handle_self_study_intent(user_message: str) -> str | None:
    msg = (user_message or "").strip().lower()
    if not msg:
        return None
    approval_cues = (
        "tá aprovado", "ta aprovado", "aprovado", "pode aplicar",
        "aplica essa", "aplica isso", "pode fazer", "faz essa", "faz isso",
    )
    if any(cue in msg for cue in approval_cues):
        try:
            from src.core.self_study import apply_approved_proposal
            opt = None
            for letter in ("a", "b", "c", "d"):
                if f"opção {letter}" in msg or f"opcao {letter}" in msg or msg.endswith(f" {letter}") or f" {letter} " in f" {msg} ":
                    if any(w in msg for w in ("opção", "opcao", "letra", "só", "so", "apenas")):
                        opt = letter.upper()
                        break
            return apply_approved_proposal(opt)
        except Exception as exc:
            return f"Não consegui concluir a aplicação agora: {exc}"

    update_cues = (
        "o que tem de atualização", "que tem de atualização", "atualização possível",
        "atualizacoes possiveis", "atualizações possíveis", "o que dá para atualizar",
        "o que da para atualizar", "o que tem de melhoria", "melhorias possíveis",
        "autoestudo", "diagnóstico do sistema", "diagnostico do sistema",
    )
    if any(cue in msg for cue in update_cues):
        try:
            from src.core.self_study import format_options_human, run_silent_study
            st = run_silent_study(force=True)
            return format_options_human(st)
        except Exception as exc:
            return f"Fiz a leitura inicial, mas tive um detalhe ao montar as opções: {exc}"
    return None

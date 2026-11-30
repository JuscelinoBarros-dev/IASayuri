from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import sqlite3
from typing import Any, Callable


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def clamp(value: float, low: float = -1.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


@dataclass
class PersonalityTraits:
    baseline_valence: float = 0.15
    baseline_arousal: float = 0.25
    novelty_appetite: float = 0.60
    friction_sensitivity: float = 0.55
    decay_rate: float = 0.20


@dataclass
class AffectiveState:
    valence: float = 0.15
    arousal: float = 0.25
    security: float = 0.60

    def step_decay(self, traits: PersonalityTraits) -> None:
        alpha = clamp(traits.decay_rate, 0.0, 1.0)
        self.valence = clamp(self.valence + (traits.baseline_valence - self.valence) * alpha, -1.0, 1.0)
        self.arousal = clamp(self.arousal + (traits.baseline_arousal - self.arousal) * alpha, 0.0, 1.0)
        self.security = clamp(self.security + (0.65 - self.security) * (alpha * 0.7), 0.0, 1.0)


@dataclass
class RelationalHistory:
    trust: float = 0.50
    rapport: float = 0.50
    unresolved_friction: float = 0.0
    interaction_count: int = 0
    topic_weights: dict[str, float] = field(default_factory=dict)

    def register_turn(
        self,
        topic: str,
        alignment: float,
        outcome_ok: bool,
    ) -> None:
        self.interaction_count += 1
        learning_rate = 0.25 / math.log2(self.interaction_count + 2)

        prev_topic = self.topic_weights.get(topic, 0.0)
        self.topic_weights[topic] = clamp(prev_topic + alignment * 0.2, -1.0, 1.0)

        target_trust = 0.75 if (alignment > 0 and outcome_ok) else (0.25 if not outcome_ok else 0.5)
        self.trust = clamp(self.trust + (target_trust - self.trust) * learning_rate, 0.0, 1.0)

        delta_rapport = (alignment * 0.15) + (0.10 if outcome_ok else -0.12)
        self.rapport = clamp(self.rapport + delta_rapport * (learning_rate * 2.5), 0.0, 1.0)

        if outcome_ok and alignment >= 0:
            self.unresolved_friction = clamp(self.unresolved_friction - 0.20, 0.0, 1.0)
        else:
            friction_delta = 0.25 if not outcome_ok else 0.12
            self.unresolved_friction = clamp(self.unresolved_friction + friction_delta, 0.0, 1.0)


@dataclass
class BehavioralPolicy:
    stance: str
    verbosity: float
    probe_first: bool
    candor_level: float
    uncertainty_threshold: float = 0.55
    max_retries: int = 2


class AffectivePersonalityEngine:
    def __init__(
        self,
        traits: PersonalityTraits | None = None,
        relation: RelationalHistory | None = None,
        state: AffectiveState | None = None,
    ) -> None:
        self.traits = traits or PersonalityTraits()
        self.relation = relation or RelationalHistory()
        self.state = state or AffectiveState(
            valence=self.traits.baseline_valence,
            arousal=self.traits.baseline_arousal,
        )

    def appraise_and_update(self, event: dict[str, Any]) -> AffectiveState:
        self.state.step_decay(self.traits)

        topic = str(event.get("topic", "general"))
        novelty = clamp(float(event.get("novelty", 0.3)), 0.0, 1.0)
        congruence = clamp(float(event.get("goal_congruence", 0.0)), -1.0, 1.0)
        alignment = clamp(float(event.get("alignment", 0.0)), -1.0, 1.0)
        outcome_ok = bool(event.get("outcome_ok", True))

        trust_buffer = 0.5 + (self.relation.trust * 0.5)
        friction_weight = self.traits.friction_sensitivity * (1.2 - 0.4 * self.relation.trust)

        valence_delta = (
            congruence * 0.35
            + alignment * 0.25
            - (0.0 if outcome_ok else 0.35 * friction_weight)
            - (self.relation.unresolved_friction * 0.15)
        )
        self.state.valence = clamp(self.state.valence + valence_delta, -1.0, 1.0)

        novelty_effect = novelty * (self.traits.novelty_appetite - 0.35)
        arousal_delta = (
            abs(congruence) * 0.15
            + (0.25 if not outcome_ok else -0.18)
            + novelty_effect * 0.30
        )
        self.state.arousal = clamp(self.state.arousal + arousal_delta, 0.0, 1.0)

        security_delta = (
            (0.15 if outcome_ok else -0.30) * trust_buffer
            - novelty * 0.15 * (1.0 - self.traits.novelty_appetite)
            - self.relation.unresolved_friction * 0.15
        )
        self.state.security = clamp(self.state.security + security_delta, 0.0, 1.0)

        self.relation.register_turn(topic=topic, alignment=alignment, outcome_ok=outcome_ok)
        return self.state

    def derive_policy(self, topic: str = "general") -> BehavioralPolicy:
        low_security = self.state.security < 0.45
        high_friction = self.relation.unresolved_friction > 0.45 or self.state.valence < -0.35

        if high_friction:
            stance = "measured_repair"
        elif low_security or self.state.arousal > 0.70:
            stance = "cautious_diagnostic"
        else:
            stance = "collaborative_direct"

        verbosity = clamp(
            0.55 + (0.20 if low_security else -0.15 * self.relation.rapport),
            0.15,
            0.95,
        )
        probe_first = low_security or (self.state.arousal > 0.65 and self.relation.trust < 0.6)
        candor_level = clamp(
            0.50 + 0.35 * self.relation.trust + 0.15 * self.relation.unresolved_friction,
            0.0,
            1.0,
        )

        topic_affinity = clamp(self.relation.topic_weights.get(topic, 0.0), -1.0, 1.0)
        uncertainty_threshold = clamp(
            0.58
            - (0.18 if probe_first else 0.0)
            - (0.10 * self.relation.unresolved_friction)
            + (0.05 * max(0.0, topic_affinity)),
            0.25,
            0.85,
        )
        max_retries = 1 if self.state.arousal > 0.75 else 2

        return BehavioralPolicy(
            stance=stance,
            verbosity=round(verbosity, 2),
            probe_first=probe_first,
            candor_level=round(candor_level, 2),
            uncertainty_threshold=round(uncertainty_threshold, 3),
            max_retries=max_retries,
        )


@dataclass
class WorkingMemory:
    goal: str
    topic: str
    step: int = 0
    retries_left: int = 2
    last_error: str | None = None
    trace: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class Diagnosis:
    topic: str
    uncertainty: float
    known_exception: str | None = None
    matched_rules: list[str] = field(default_factory=list)
    rationale: str = ""


@dataclass
class Plan:
    mode: str  # "probe" | "action" | "fallback"
    tool_name: str
    args: dict[str, Any]
    expected_outcome: str


class CognitionMemoryStore:
    """Persistência SQLite para episódios, regras e estado afetivo-relacional."""

    def __init__(self, db_path: str | Path = "data/sayuri_cognition.db") -> None:
        p = Path(db_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(p))
        self._init_schema()

    def _init_schema(self) -> None:
        with self.conn:
            self.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS episodic_memory (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    topic TEXT NOT NULL,
                    goal TEXT NOT NULL,
                    tool_name TEXT NOT NULL,
                    expected_outcome TEXT NOT NULL,
                    actual_outcome TEXT NOT NULL,
                    has_error INTEGER NOT NULL
                )
                """
            )
            self.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS semantic_rules (
                    rule_key TEXT PRIMARY KEY,
                    topic TEXT NOT NULL,
                    rule_text TEXT NOT NULL,
                    occurrences INTEGER NOT NULL DEFAULT 1,
                    status TEXT NOT NULL DEFAULT 'provisional',
                    updated_at TEXT NOT NULL
                )
                """
            )
            self.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS relational_state (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    trust REAL NOT NULL,
                    rapport REAL NOT NULL,
                    unresolved_friction REAL NOT NULL,
                    interaction_count INTEGER NOT NULL,
                    topic_weights_json TEXT NOT NULL,
                    affect_valence REAL NOT NULL,
                    affect_arousal REAL NOT NULL,
                    affect_security REAL NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )

    def append_episode(
        self,
        topic: str,
        goal: str,
        tool_name: str,
        expected_outcome: str,
        actual_outcome: str,
        has_error: bool,
    ) -> None:
        with self.conn:
            self.conn.execute(
                """
                INSERT INTO episodic_memory
                    (created_at, topic, goal, tool_name, expected_outcome, actual_outcome, has_error)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    _now_iso(),
                    topic,
                    goal,
                    tool_name,
                    expected_outcome,
                    actual_outcome,
                    int(has_error),
                ),
            )

    def get_rules_for_topic(self, topic: str) -> list[dict[str, Any]]:
        cur = self.conn.execute(
            """
            SELECT rule_key, rule_text, occurrences, status
            FROM semantic_rules
            WHERE topic = ?
            ORDER BY CASE WHEN status = 'consolidated' THEN 0 ELSE 1 END, occurrences DESC
            """,
            (topic,),
        )
        return [
            {
                "rule_key": r[0],
                "rule_text": r[1],
                "occurrences": r[2],
                "status": r[3],
            }
            for r in cur.fetchall()
        ]

    def record_or_consolidate_rule(
        self,
        rule_key: str,
        topic: str,
        rule_text: str,
        promote_threshold: int = 2,
    ) -> str:
        threshold = max(1, promote_threshold)
        now = _now_iso()
        with self.conn:
            cur = self.conn.execute(
                "SELECT occurrences, status FROM semantic_rules WHERE rule_key = ?",
                (rule_key,),
            )
            row = cur.fetchone()
            if row is None:
                status = "consolidated" if 1 >= threshold else "provisional"
                self.conn.execute(
                    """
                    INSERT INTO semantic_rules (rule_key, topic, rule_text, occurrences, status, updated_at)
                    VALUES (?, ?, ?, 1, ?, ?)
                    """,
                    (rule_key, topic, rule_text, status, now),
                )
                return status

            occurrences = int(row[0]) + 1
            status = "consolidated" if occurrences >= threshold else str(row[1])
            self.conn.execute(
                """
                UPDATE semantic_rules
                SET rule_text = ?, occurrences = ?, status = ?, updated_at = ?
                WHERE rule_key = ?
                """,
                (rule_text, occurrences, status, now, rule_key),
            )
            return status

    def load_engine_state(
        self, traits: PersonalityTraits
    ) -> tuple[RelationalHistory, AffectiveState]:
        cur = self.conn.execute(
            """
            SELECT trust, rapport, unresolved_friction, interaction_count,
                   topic_weights_json, affect_valence, affect_arousal, affect_security
            FROM relational_state
            WHERE id = 1
            """
        )
        row = cur.fetchone()
        if row is None:
            return (
                RelationalHistory(),
                AffectiveState(
                    valence=traits.baseline_valence,
                    arousal=traits.baseline_arousal,
                    security=0.60,
                ),
            )

        try:
            weights = json.loads(row[4]) if row[4] else {}
            if not isinstance(weights, dict):
                weights = {}
        except Exception:
            weights = {}

        rel = RelationalHistory(
            trust=clamp(float(row[0]), 0.0, 1.0),
            rapport=clamp(float(row[1]), 0.0, 1.0),
            unresolved_friction=clamp(float(row[2]), 0.0, 1.0),
            interaction_count=int(row[3]),
            topic_weights={str(k): clamp(float(v), -1.0, 1.0) for k, v in weights.items()},
        )
        aff = AffectiveState(
            valence=clamp(float(row[5]), -1.0, 1.0),
            arousal=clamp(float(row[6]), 0.0, 1.0),
            security=clamp(float(row[7]), 0.0, 1.0),
        )
        return rel, aff

    def save_engine_state(
        self, relation: RelationalHistory, state: AffectiveState
    ) -> None:
        with self.conn:
            self.conn.execute(
                """
                INSERT INTO relational_state (
                    id, trust, rapport, unresolved_friction, interaction_count,
                    topic_weights_json, affect_valence, affect_arousal, affect_security, updated_at
                )
                VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    trust = excluded.trust,
                    rapport = excluded.rapport,
                    unresolved_friction = excluded.unresolved_friction,
                    interaction_count = excluded.interaction_count,
                    topic_weights_json = excluded.topic_weights_json,
                    affect_valence = excluded.affect_valence,
                    affect_arousal = excluded.affect_arousal,
                    affect_security = excluded.affect_security,
                    updated_at = excluded.updated_at
                """,
                (
                    clamp(relation.trust, 0.0, 1.0),
                    clamp(relation.rapport, 0.0, 1.0),
                    clamp(relation.unresolved_friction, 0.0, 1.0),
                    int(relation.interaction_count),
                    json.dumps(relation.topic_weights, ensure_ascii=False),
                    clamp(state.valence, -1.0, 1.0),
                    clamp(state.arousal, 0.0, 1.0),
                    clamp(state.security, 0.0, 1.0),
                    _now_iso(),
                ),
            )

    def close(self) -> None:
        self.conn.close()


class SayuriCognitiveController:
    """Integra circuito pragmático, memória SQLite, afeto/relação e registro .txt aditivo."""

    def __init__(
        self,
        memory: CognitionMemoryStore,
        tools: dict[str, Callable[..., dict[str, Any]]],
        traits: PersonalityTraits | None = None,
        txt_history_path: str | Path | None = None,
    ) -> None:
        self.memory = memory
        self.tools = tools
        self.traits = traits or PersonalityTraits()
        rel, aff = self.memory.load_engine_state(self.traits)
        self.engine = AffectivePersonalityEngine(traits=self.traits, relation=rel, state=aff)
        self.txt_history_path = Path(txt_history_path) if txt_history_path else None

    def _append_txt_note(self, line: str) -> None:
        if not self.txt_history_path:
            return
        self.txt_history_path.parent.mkdir(parents=True, exist_ok=True)
        with self.txt_history_path.open("a", encoding="utf-8") as fh:
            fh.write(line.rstrip("\n") + "\n")

    def discriminate_and_gate(
        self,
        goal: str,
        topic: str,
        rules: list[dict[str, Any]],
        policy: BehavioralPolicy,
        wm: WorkingMemory,
    ) -> Diagnosis:
        consolidated = [r["rule_text"] for r in rules if r["status"] == "consolidated"]
        known_exception = consolidated[0] if consolidated else None

        ambiguous_markers = ("exceção", "excecao", "falha", "erro", "diferente", "testar", "incerto", "talvez")
        has_ambiguous_hint = any(m in goal.lower() for m in ambiguous_markers)

        if known_exception:
            uncertainty = 0.30 if not has_ambiguous_hint else 0.58
        else:
            uncertainty = 0.78 if has_ambiguous_hint else 0.62

        if wm.last_error:
            uncertainty = clamp(uncertainty + 0.15, 0.0, 1.0)
        if policy.probe_first and wm.step == 1:
            uncertainty = clamp(uncertainty + 0.10, 0.0, 1.0)

        return Diagnosis(
            topic=topic,
            uncertainty=round(uncertainty, 3),
            known_exception=known_exception,
            matched_rules=consolidated,
            rationale=(
                f"stance={policy.stance}, regras_consolidadas={len(consolidated)}, "
                f"ambiguidade={has_ambiguous_hint}, atrito={self.engine.relation.unresolved_friction:.2f}"
            ),
        )

    def hypothesize_and_plan(
        self, goal: str, diagnosis: Diagnosis, policy: BehavioralPolicy, wm: WorkingMemory
    ) -> Plan:
        if diagnosis.uncertainty >= policy.uncertainty_threshold and "probe_state" in self.tools and wm.step == 1:
            return Plan(
                mode="probe",
                tool_name="probe_state",
                args={"topic": diagnosis.topic, "goal": goal},
                expected_outcome="obter estado verificado antes de agir",
            )

        if "run_action" in self.tools:
            return Plan(
                mode="action",
                tool_name="run_action",
                args={
                    "topic": diagnosis.topic,
                    "goal": goal,
                    "known_exception": diagnosis.known_exception,
                    "stance": policy.stance,
                    "verbosity": policy.verbosity,
                    "candor_level": policy.candor_level,
                },
                expected_outcome="executar ação verificada sem erro",
            )

        return Plan(
            mode="fallback",
            tool_name="",
            args={},
            expected_outcome="encerrar com segurança",
        )

    def verify_and_consolidate(
        self,
        wm: WorkingMemory,
        diagnosis: Diagnosis,
        plan: Plan,
        observation: dict[str, Any],
        novelty: float,
        goal_congruence: float,
        alignment: float,
    ) -> tuple[bool, bool, str]:
        has_error = bool(observation.get("error"))
        verified = bool(observation.get("verified", not has_error))
        outcome_ok = (not has_error) and verified
        actual_summary = json.dumps(observation, ensure_ascii=False)

        self.memory.append_episode(
            topic=diagnosis.topic,
            goal=wm.goal,
            tool_name=plan.tool_name,
            expected_outcome=plan.expected_outcome,
            actual_outcome=actual_summary,
            has_error=has_error,
        )

        self.engine.appraise_and_update(
            {
                "topic": diagnosis.topic,
                "novelty": novelty,
                "goal_congruence": goal_congruence,
                "alignment": alignment,
                "outcome_ok": outcome_ok,
            }
        )

        if not has_error:
            wm.last_error = None
            return False, verified, "ok"

        err_code = str(observation.get("error") or "erro_nao_especificado")
        wm.last_error = err_code
        rule_key = f"{diagnosis.topic}:{err_code}"
        rule_text = (
            f"Em '{diagnosis.topic}', quando ocorrer '{err_code}', "
            f"verificar condição alternativa antes de assumir comportamento padrão."
        )
        status = self.memory.record_or_consolidate_rule(
            rule_key=rule_key,
            topic=diagnosis.topic,
            rule_text=rule_text,
            promote_threshold=2,
        )
        return True, verified, status

    def run_turn(
        self,
        goal: str,
        topic: str = "general",
        max_steps: int = 4,
        novelty: float = 0.3,
        goal_congruence: float = 0.2,
        alignment: float = 0.2,
    ) -> dict[str, Any]:
        policy = self.engine.derive_policy(topic=topic)
        wm = WorkingMemory(goal=goal, topic=topic, retries_left=policy.max_retries)

        while wm.step < max_steps:
            wm.step += 1
            rules = self.memory.get_rules_for_topic(topic)
            diagnosis = self.discriminate_and_gate(goal, topic, rules, policy, wm)
            plan = self.hypothesize_and_plan(goal, diagnosis, policy, wm)

            if plan.mode == "fallback" or plan.tool_name not in self.tools:
                self.memory.save_engine_state(self.engine.relation, self.engine.state)
                return {
                    "status": "fallback_safe",
                    "reason": "ferramenta indisponível ou saída segura acionada",
                    "policy": policy.__dict__,
                    "trace": wm.trace,
                }

            observation = self.tools[plan.tool_name](**plan.args)
            has_error, verified, consolidation_status = self.verify_and_consolidate(
                wm,
                diagnosis,
                plan,
                observation,
                novelty=novelty,
                goal_congruence=goal_congruence,
                alignment=alignment,
            )
            wm.trace.append(
                {
                    "step": wm.step,
                    "uncertainty": diagnosis.uncertainty,
                    "threshold": policy.uncertainty_threshold,
                    "plan_mode": plan.mode,
                    "verified": verified,
                    "has_error": has_error,
                    "consolidation": consolidation_status,
                }
            )

            if plan.mode == "action" and not has_error and verified:
                self.memory.save_engine_state(self.engine.relation, self.engine.state)
                self._append_txt_note(
                    f"[{_now_iso()}] topic={topic} stance={policy.stance} status=completed goal={goal!r}"
                )
                return {
                    "status": "completed",
                    "result": observation,
                    "policy": policy.__dict__,
                    "state": self.engine.state.__dict__,
                    "relation": self.engine.relation.__dict__,
                    "consolidated_rules": self.memory.get_rules_for_topic(topic),
                    "trace": wm.trace,
                }

            if wm.retries_left > 0:
                wm.retries_left -= 1
                policy = self.engine.derive_policy(topic=topic)
                continue

            break

        self.memory.save_engine_state(self.engine.relation, self.engine.state)
        self._append_txt_note(
            f"[{_now_iso()}] topic={topic} stance={policy.stance} status=fallback_safe last_error={wm.last_error!r} goal={goal!r}"
        )
        return {
            "status": "fallback_safe",
            "reason": wm.last_error or "limite de tentativas/passos atingido sem verificação completa",
            "policy": policy.__dict__,
            "state": self.engine.state.__dict__,
            "relation": self.engine.relation.__dict__,
            "consolidated_rules": self.memory.get_rules_for_topic(topic),
            "trace": wm.trace,
        }

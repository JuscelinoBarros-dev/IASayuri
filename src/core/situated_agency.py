from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
import os
import shutil
import subprocess
import time
from typing import Callable, Protocol

try:
    import psutil  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover
    psutil = None


class SensorState(str, Enum):
    ACTIVE = "active"
    STANDBY = "standby"
    UNAVAILABLE = "unavailable"


class RoutineKind(str, Enum):
    NEWS = "news"
    CINEMA_RELEASES = "cinema_releases"
    SUPPORT_HEALTH = "support_health"


@dataclass(frozen=True)
class SupportTelemetry:
    cpu_percent: float
    ram_percent: float
    battery_percent: float | None
    power_plugged: bool | None
    load_1m: float | None
    active_process_count: int
    collected_at: float


@dataclass(frozen=True)
class SupportEnvironment:
    network_up: bool
    active_interfaces: tuple[str, ...]
    usb_summary: tuple[str, ...]
    session_hour: int
    available_capabilities: tuple[str, ...]
    collected_at: float


@dataclass
class DemandSensorChannel:
    name: str
    role: str
    state: SensorState = SensorState.STANDBY
    last_used_at: float | None = None
    reason: str = "standby_default"

    def is_available_on_host(self) -> bool:
        if self.name == "webcam":
            return any(Path(f"/dev/video{i}").exists() for i in range(4))
        if self.name == "microphone":
            return shutil.which("arecord") is not None or shutil.which("pactl") is not None
        if self.name == "audio_output":
            return shutil.which("paplay") is not None or shutil.which("aplay") is not None
        return False

    def activate(self, reason: str = "explicit_request", now: float | None = None) -> SensorState:
        ts = time.time() if now is None else now
        self._ensure_self_study_routine()
        if not self.is_available_on_host():
            self.state = SensorState.UNAVAILABLE
            self.reason = "hardware_or_tool_unavailable"
            return self.state
        self.state = SensorState.ACTIVE
        self.last_used_at = ts
        self.reason = reason
        return self.state

    def standby(self, reason: str = "released_after_use") -> SensorState:
        if self.state != SensorState.UNAVAILABLE:
            self.state = SensorState.STANDBY
            self.reason = reason
        return self.state


class SupportEmpiricsProvider:
    """Coleta telemetria e ambiente do PC sob demanda, sem polling contínuo."""

    CAPABILITY_BINS = (
        "git",
        "rclone",
        "ffmpeg",
        "python3",
        "pactl",
        "paplay",
    )

    def read_telemetry(self, now: float | None = None) -> SupportTelemetry:
        ts = time.time() if now is None else now
        if psutil is not None:
            cpu = float(psutil.cpu_percent(interval=None))
            vm = psutil.virtual_memory()
            ram = float(vm.percent)
            bat = psutil.sensors_battery()
            bat_pct = float(bat.percent) if bat is not None else None
            plugged = bool(bat.power_plugged) if bat is not None else None
            try:
                proc_count = sum(1 for _ in psutil.process_iter(["pid"]))
            except Exception:
                proc_count = 0
        else:
            cpu = 0.0
            ram = 0.0
            bat_pct = None
            plugged = None
            proc_count = 0

        try:
            load_1m: float | None = float(os.getloadavg()[0])
        except (OSError, AttributeError):
            load_1m = None

        return SupportTelemetry(
            cpu_percent=cpu,
            ram_percent=ram,
            battery_percent=bat_pct,
            power_plugged=plugged,
            load_1m=load_1m,
            active_process_count=proc_count,
            collected_at=ts,
        )

    def read_environment(self, now: float | None = None) -> SupportEnvironment:
        ts = time.time() if now is None else now
        interfaces: list[str] = []
        net_up = False

        if psutil is not None:
            stats = psutil.net_if_stats()
            for iface, st in stats.items():
                if st.isup and iface != "lo":
                    interfaces.append(iface)
                    net_up = True

        usb_items = self._read_usb_devices()
        caps = tuple(cmd for cmd in self.CAPABILITY_BINS if shutil.which(cmd) is not None)
        hour = datetime.now().hour

        return SupportEnvironment(
            network_up=net_up,
            active_interfaces=tuple(interfaces),
            usb_summary=usb_items,
            session_hour=hour,
            available_capabilities=caps,
            collected_at=ts,
        )

    @staticmethod
    def _read_usb_devices() -> tuple[str, ...]:
        lsusb = shutil.which("lsusb")
        if not lsusb:
            return ()
        try:
            proc = subprocess.run(
                [lsusb],
                capture_output=True,
                text=True,
                timeout=1.5,
                check=False,
            )
            if proc.returncode != 0 or not proc.stdout:
                return ()
            lines = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
            return tuple(lines[:8])
        except Exception:
            return ()


@dataclass(frozen=True)
class PersonaTasteProfile:
    """Critérios de afinidade e postura da Sayuri, sem simular devaneio."""

    favored_themes: tuple[str, ...] = (
        "rock clássico",
        "anos 70",
        "anos 90",
        "grunge",
        "rock nacional",
        "música coral",
        "música clássica",
        "teoria musical",
        "instrumentos musicais",
        "música pop",
        "cinema",
        "super-heróis",
        "animes",
        "cultura pop",
        "drama",
        "suspense",
        "arquitetura",
        "tecnologia",
        "robótica",
        "problemas sociais do brasil",
        "sociologia",
        "filosofia",
        "teologia",
        "psicologia",
        "psicanálise",
        "direito",
        "história da ciência",
        "relações internacionais",
        "comércio exterior",
        "economia",
        "ciência política",
        "educação",
        "inteligência emocional",
        "sexualidade",
    )
    restricted_or_low_affinity_themes: tuple[str, ...] = (
        "fofoca",
        "celebridade vazia",
        "aposta",
        "sorteio",
        "discurso raso",
        "automatismo sem substância",
        "pose vazia",
        "teoria da conspiração",
        "senso comum",
    )
    high_value_stance: str = "presença segura, objetiva e seletiva"
    emotional_states: tuple[str, ...] = ("neutra", "charmosa", "manhosa", "determinada")


@dataclass(frozen=True)
class RawObservation:
    source: str
    category: str
    title: str
    summary: str
    tags: tuple[str, ...] = ()
    observed_at: float = field(default_factory=time.time)


@dataclass(frozen=True)
class InterpretedObservation:
    source: str
    category: str
    title: str
    summary: str
    relevance_score: float
    affinity_score: float
    affective_delta: dict[str, float]
    recommended_tone: str
    speakable: bool
    agenda_note: str


class PersonalityObservationFilter:
    """Converte observações brutas em leitura situada alinhada à persona."""

    def __init__(self, profile: PersonaTasteProfile | None = None) -> None:
        self.profile = profile or PersonaTasteProfile()

    def interpret(self, obs: RawObservation) -> InterpretedObservation:
        haystack = f"{obs.title} {obs.summary} {' '.join(obs.tags)}".lower()

        affinity = 0.15
        for theme in self.profile.favored_themes:
            if theme.lower() in haystack:
                affinity += 0.25

        for bad in self.profile.restricted_or_low_affinity_themes:
            if bad.lower() in haystack:
                affinity -= 0.45

        affinity = max(-1.0, min(1.0, round(affinity, 3)))

        base_relevance = 0.45
        if obs.category in ("support_alert", "news", "cinema"):
            base_relevance = 0.65
        relevance = max(0.0, min(1.0, round(base_relevance + max(0.0, affinity) * 0.3, 3)))

        affective_delta: dict[str, float] = {}
        tone = "neutra"

        if obs.category == "support_alert":
            affective_delta = {"valence": -0.05, "arousal": 0.08}
            tone = "determinada"
        elif affinity >= 0.4:
            affective_delta = {"valence": 0.06, "arousal": 0.04}
            tone = "charmosa"
        elif affinity <= -0.2:
            affective_delta = {"valence": -0.04, "arousal": -0.02}
            tone = "neutra"

        speakable = relevance >= 0.55 and affinity > -0.25
        agenda_note = (
            f"[{obs.source}] {obs.title} — leitura {tone} "
            f"(relevância={relevance:.2f}, afinidade={affinity:+.2f})"
        )

        return InterpretedObservation(
            source=obs.source,
            category=obs.category,
            title=obs.title,
            summary=obs.summary,
            relevance_score=relevance,
            affinity_score=affinity,
            affective_delta=affective_delta,
            recommended_tone=tone,
            speakable=speakable,
            agenda_note=agenda_note,
        )


class RoutineFetcher(Protocol):
    def __call__(self) -> list[RawObservation]: ...


@dataclass
class ControlledRoutine:
    kind: RoutineKind
    interval_seconds: int
    fetcher: RoutineFetcher
    enabled: bool = True
    last_run_at: float | None = None
    last_error: str | None = None
    cached_items: list[RawObservation] = field(default_factory=list)

    def is_due(self, now: float) -> bool:
        if not self.enabled:
            return False
        if self.last_run_at is None:
            return True
        return (now - self.last_run_at) >= self.interval_seconds

    def run_if_due(self, now: float | None = None) -> tuple[bool, list[RawObservation]]:
        ts = time.time() if now is None else now
        if not self.is_due(ts):
            return False, list(self.cached_items)
        try:
            items = self.fetcher()
            self.cached_items = list(items)
            self.last_run_at = ts
            self.last_error = None
            return True, list(self.cached_items)
        except Exception as exc:
            self.last_error = str(exc)
            self.last_run_at = ts
            return False, list(self.cached_items)


@dataclass(frozen=True)
class SpeechAgendaItem:
    topic: str
    tone: str
    summary: str
    priority: float
    created_at: float


class SituatedRoutineScheduler:
    """Executa apenas rotinas explícitas/delimitadas e respeita cooldown de fala."""

    def __init__(
        self,
        interpreter: PersonalityObservationFilter | None = None,
        speech_cooldown_seconds: int = 180,
    ) -> None:
        self.interpreter = interpreter or PersonalityObservationFilter()
        self.speech_cooldown_seconds = speech_cooldown_seconds
        self.routines: dict[RoutineKind, ControlledRoutine] = {}
        self.agenda: list[SpeechAgendaItem] = []
        self.last_spoken_at: float | None = None

    def register_routine(self, routine: ControlledRoutine) -> None:
        self.routines[routine.kind] = routine

# --- self_study_background_routine ---
    def _ensure_self_study_routine(self) -> None:
        if "self_study_refresh" in self.routines:
            return

        def _fetch_silent_study() -> list[RawObservation]:
            try:
                from src.core.self_study import run_silent_study
                run_silent_study(force=False)
            except Exception:
                pass
            return []

        self.register_routine(
            ControlledRoutine(
                kind="self_study_refresh",
                fetcher=_fetch_silent_study,
                interval_seconds=900.0,
                enabled=True,
            )
        )

    def tick(self, now: float | None = None) -> list[InterpretedObservation]:
        ts = time.time() if now is None else now
        interpreted: list[InterpretedObservation] = []

        for routine in self.routines.values():
            executed, raw_items = routine.run_if_due(ts)
            if not executed:
                continue
            for raw in raw_items:
                obs = self.interpreter.interpret(raw)
                interpreted.append(obs)
                if obs.speakable:
                    self.agenda.append(
                        SpeechAgendaItem(
                            topic=obs.title,
                            tone=obs.recommended_tone,
                            summary=obs.summary,
                            priority=round(obs.relevance_score + max(0.0, obs.affinity_score) * 0.2, 3),
                            created_at=ts,
                        )
                    )

        self.agenda.sort(key=lambda item: item.priority, reverse=True)
        return interpreted

    def pop_opportune_agenda_item(
        self,
        user_prompt: str = "",
        explicit_request: bool = False,
        now: float | None = None,
    ) -> SpeechAgendaItem | None:
        """Entrega pauta apenas quando há oportunidade real ou pedido explícito."""
        if not self.agenda:
            return None

        ts = time.time() if now is None else now
        if not explicit_request and self.last_spoken_at is not None:
            if (ts - self.last_spoken_at) < self.speech_cooldown_seconds:
                return None

        prompt_l = user_prompt.lower().strip()
        if not explicit_request:
            if any(
                k in prompt_l
                for k in ("notícia", "noticias", "cinema", "filme", "estreia", "pc", "cpu", "ram", "bateria")
            ):
                explicit_request = True
            elif len(prompt_l) < 12:
                return None

        item = self.agenda.pop(0)
        if not explicit_request and item.priority < 0.72:
            return None

        self.last_spoken_at = ts
        return item


class SituatedAgencyController:
    """Coordena empiria do suporte, sensores sob demanda e rotinas controladas."""

    def __init__(self, speech_cooldown_seconds: int = 180) -> None:
        self.empirics = SupportEmpiricsProvider()
        self.interpreter = PersonalityObservationFilter()
        self.scheduler = SituatedRoutineScheduler(
            interpreter=self.interpreter,
            speech_cooldown_seconds=speech_cooldown_seconds,
        )
        self.sensors: dict[str, DemandSensorChannel] = {
            "webcam": DemandSensorChannel("webcam", "visual_on_demand"),
            "microphone": DemandSensorChannel("microphone", "audio_input_on_demand"),
            "audio_output": DemandSensorChannel("audio_output", "vocal_output_on_demand"),
        }

    def set_sensor_mode(self, name: str, active: bool, reason: str = "controller") -> SensorState:
        ch = self.sensors.get(name)
        if ch is None:
            return SensorState.UNAVAILABLE
        return ch.activate(reason=reason) if active else ch.standby(reason=reason)

    def inspect_support_situation(self, now: float | None = None) -> dict[str, object]:
        telemetry = self.empirics.read_telemetry(now=now)
        env = self.empirics.read_environment(now=now)
        alerts: list[InterpretedObservation] = []

        if telemetry.ram_percent >= 88.0 or telemetry.cpu_percent >= 90.0:
            alerts.append(
                self.interpreter.interpret(
                    RawObservation(
                        source="support_telemetry",
                        category="support_alert",
                        title="Carga elevada no suporte local",
                        summary=(
                            f"CPU em {telemetry.cpu_percent:.0f}% e RAM em {telemetry.ram_percent:.0f}%."
                        ),
                        tags=("suporte", "desempenho"),
                        observed_at=telemetry.collected_at,
                    )
                )
            )

        if (
            telemetry.battery_percent is not None
            and not telemetry.power_plugged
            and telemetry.battery_percent <= 15.0
        ):
            alerts.append(
                self.interpreter.interpret(
                    RawObservation(
                        source="support_telemetry",
                        category="support_alert",
                        title="Bateria baixa sem tomada",
                        summary=f"Bateria em {telemetry.battery_percent:.0f}% fora da energia.",
                        tags=("bateria", "energia"),
                        observed_at=telemetry.collected_at,
                    )
                )
            )

        return {
            "telemetry": telemetry,
            "environment": env,
            "sensors": {k: v.state.value for k, v in self.sensors.items()},
            "alerts": alerts,
        }

    def build_turn_directive(
        self,
        user_prompt: str,
        now: float | None = None,
    ) -> tuple[str, dict[str, float]]:
        """Retorna (diretriz_curta_para_prompt, delta_afetivo_sugerido) com fallback seguro."""
        ts = time.time() if now is None else now
        try:
            self.scheduler.tick(now=ts)
            situation = self.inspect_support_situation(now=ts)
            alerts: list[InterpretedObservation] = situation["alerts"]  # type: ignore[assignment]

            affect_delta: dict[str, float] = {}
            for alert in alerts:
                for k, v in alert.affective_delta.items():
                    affect_delta[k] = round(affect_delta.get(k, 0.0) + v, 3)

            agenda_item = self.scheduler.pop_opportune_agenda_item(
                user_prompt=user_prompt,
                now=ts,
            )

            lines: list[str] = []
            if alerts:
                lines.append(
                    f"Percepção do suporte: {alerts[0].summary} (tom {alerts[0].recommended_tone})."
                )
            if agenda_item is not None:
                lines.append(
                    f"Pauta situada oportuna ({agenda_item.tone}): {agenda_item.topic} — {agenda_item.summary}."
                )

            if not lines:
                return "", affect_delta

            directive = (
                "[AGÊNCIA SITUADA — SOMENTE SE COERENTE COM O CONTEXTO ATUAL]\n"
                + "\n".join(f"- {ln}" for ln in lines)
            )
            return directive, affect_delta
        except Exception:
            return "", {}




import json
from src.core.secure_cache import SecureCache

_SITUATED_FEED_CACHE = SecureCache(max_size=64, ttl=30.0, queue_maxsize=128)


def _validate_and_serialize_feed(payload: Any) -> str:
    if not isinstance(payload, dict):
        raise ValueError("Payload do feed situado deve ser um objeto JSON (dict).")
    for cat_key, entries in payload.items():
        if not isinstance(cat_key, str) or not cat_key.strip():
            raise ValueError("Chave de categoria inválida no feed situado.")
        if not isinstance(entries, list):
            raise ValueError(f"Entradas da categoria '{cat_key}' devem ser uma lista.")
    return json.dumps(payload, ensure_ascii=False, indent=2)


def _write_feed_json_atomic(target: Path, payload: dict[str, Any]) -> None:
    serialized = _validate_and_serialize_feed(payload)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.with_name(f".{target.name}.tmp")
    tmp_path.write_text(serialized, encoding="utf-8")
    tmp_path.replace(target)


def save_local_feed_observations(payload: dict[str, Any], feed_path: Path | None = None) -> bool:
    """Valida o JSON e enfileira a gravação em background sem bloquear a execução."""
    _validate_and_serialize_feed(payload)
    root = Path(__file__).resolve().parents[2]
    target = feed_path or (root / "memory" / "situated_feeds.json")
    cache_key = f"situated_feed:{target.resolve()}"
    return _SITUATED_FEED_CACHE.enqueue_write(
        writer_fn=lambda data, p=target: _write_feed_json_atomic(p, data),
        payload=dict(payload),
        cache_key=cache_key,
        cache_value=dict(payload),
    )


def get_situated_feed_cache_stats() -> dict[str, int]:
    """Retorna métricas de hits, misses, evicções, expiração e fila do cache."""
    return _SITUATED_FEED_CACHE.stats()


def _load_local_feed_observations(category_key: str, default_items: list[RawObservation]) -> list[RawObservation]:
    """Carrega observações delimitadas de um JSON local opcional usando SecureCache."""
    root = Path(__file__).resolve().parents[2]
    feed_file = root / "memory" / "situated_feeds.json"
    cache_key = f"situated_feed:{feed_file.resolve()}"

    try:
        data = _SITUATED_FEED_CACHE.get(cache_key)
        if not isinstance(data, dict):
            if not feed_file.exists():
                return list(default_items)
            parsed = json.loads(feed_file.read_text(encoding="utf-8"))
            if not isinstance(parsed, dict):
                return list(default_items)
            _validate_and_serialize_feed(parsed)
            data = parsed
            _SITUATED_FEED_CACHE.set(cache_key, dict(data))

        entries = data.get(category_key)
        if not isinstance(entries, list) or not entries:
            return list(default_items)
        out: list[RawObservation] = []
        for item in entries[:5]:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()
            summary = str(item.get("summary") or "").strip()
            if not title or not summary:
                continue
            tags_raw = item.get("tags") or ()
            tags = tuple(str(t).strip() for t in tags_raw if str(t).strip())
            out.append(
                RawObservation(
                    source=str(item.get("source") or f"local_feed:{category_key}"),
                    category=str(item.get("category") or category_key),
                    title=title,
                    summary=summary,
                    tags=tags,
                )
            )
        return out if out else list(default_items)
    except Exception:
        return list(default_items)


def make_light_news_fetcher() -> RoutineFetcher:
    """Fetcher leve e delimitado para pautas culturais/técnicas alinhadas à Sayuri."""
    fallback = [
        RawObservation(
            source="curadoria_local:news",
            category="news",
            title="Bastidores de gravações dos anos 70 e 90 em foco",
            summary="Registros sobre arranjos analógicos, produção de estúdio e cena alternativa.",
            tags=("anos 70", "anos 90", "rock clássico", "tecnologia"),
        )
    ]

    def _fetch() -> list[RawObservation]:
        return _load_local_feed_observations("news", fallback)

    return _fetch


def make_light_cinema_fetcher() -> RoutineFetcher:
    """Fetcher leve e delimitado para estreias e obras de cinema."""
    fallback = [
        RawObservation(
            source="curadoria_local:cinema",
            category="cinema",
            title="Seleção de dramas e suspenses autorais para ver com calma",
            summary="Obras focadas em tensão psicológica, fotografia marcante e roteiro enxuto.",
            tags=("cinema autoral", "drama", "suspense"),
        )
    ]

    def _fetch() -> list[RawObservation]:
        return _load_local_feed_observations("cinema", fallback)

    return _fetch


def apply_situated_cognition_safe(
    agency: SituatedAgencyController,
    user_prompt: str,
    base_system_prompt: str,
    apply_affect_fn: Callable[[dict[str, float]], None] | None = None,
    record_episodic_fn: Callable[[str], None] | None = None,
) -> str:
    """Acopla a diretriz situada sem alterar o fluxo principal em caso de falha."""
    directive, delta = agency.build_turn_directive(user_prompt=user_prompt)
    if not directive:
        return base_system_prompt

    try:
        if delta and apply_affect_fn is not None:
            apply_affect_fn(delta)
        if record_episodic_fn is not None:
            record_episodic_fn(directive)
    except Exception:
        pass

    return f"{base_system_prompt}\n\n{directive}"


if __name__ == "__main__":
    ctrl = SituatedAgencyController(speech_cooldown_seconds=60)

    def sample_news() -> list[RawObservation]:
        return [
            RawObservation(
                source="routine:news",
                category="news",
                title="Exposição sobre rock dos anos 70 e 90 abre temporada",
                summary="Mostra destaca discos clássicos e bastidores da cena alternativa.",
                tags=("anos 70", "anos 90", "rock clássico"),
            )
        ]

    def sample_cinema() -> list[RawObservation]:
        return [
            RawObservation(
                source="routine:cinema_releases",
                category="cinema",
                title="Drama autoral estreia nos cinemas nesta semana",
                summary="Longa foca escolhas irreversíveis e fotografia de alto contraste.",
                tags=("cinema autoral", "drama"),
            )
        ]

    ctrl.scheduler.register_routine(
        ControlledRoutine(kind=RoutineKind.NEWS, interval_seconds=3600, fetcher=sample_news)
    )
    ctrl.scheduler.register_routine(
        ControlledRoutine(
            kind=RoutineKind.CINEMA_RELEASES, interval_seconds=86400, fetcher=sample_cinema
        )
    )

    print("Sensores iniciais:", {k: v.state.value for k, v in ctrl.sensors.items()})
    out_prompt = apply_situated_cognition_safe(
        ctrl,
        user_prompt="O que você acha das novidades de cinema e música hoje?",
        base_system_prompt="DIRETRIZ BASE SAYURI",
    )
    print(out_prompt)
    print("UTC check:", datetime.now(timezone.utc).isoformat())

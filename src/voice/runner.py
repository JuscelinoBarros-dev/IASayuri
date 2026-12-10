from __future__ import annotations

import json
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from src.router.hybrid_engine import (
    HybridSayuriEngine,
    ModeType,
    TurnResult,
    parse_mode_switch_command,
)
from src.router.memory_loader import append_history_turn
from src.tools.system_control import handle_system_command
from src.tools.voice_alarm import VoiceAlarmManager
from src.tools.web_search import compact_web_summary, extract_web_search_query

_CONFIRM_WORDS = {"confirmar", "confirma", "pode esvaziar", "sim", "com certeza", "manda ver"}
_CANCEL_WORDS = {"cancelar", "cancela", "nao", "não", "deixa pra la", "deixa pra lá"}


@dataclass
class VoiceTurnOutput:
    text_to_speak: str
    emocao: str
    mode_used: ModeType
    model_used: str
    mode_switched: bool = False
    web_used: bool = False
    system_action: str | None = None
    requires_confirmation: bool = False
    fallback_used: bool = False
    visual_3d: str = "manter"



def _notify_floating_avatar(emotion: str, activity: str = "speaking") -> None:
    try:
        from src.ui.floating_avatar import publish_floating_state
        publish_floating_state(emotion=emotion, activity=activity)
    except Exception:
        pass



def _is_explicit_chat_command(text: str, from_chat_ui: bool) -> tuple[bool, str]:
    """No chat da interface, evita disparo acidental por palavras soltas em conversa livre."""
    raw = (text or "").strip()
    if not from_chat_ui or not raw:
        return True, raw
    if raw.startswith(("/", "!")):
        return True, raw[1:].strip()
    words = raw.split()
    # Permite comando direto apenas se for curto e começar com verbo imperativo explícito
    if len(words) <= 6 and raw.lower().startswith((
        "abra ", "abrir ", "feche ", "fechar ", "mude para ", "mudar para ",
        "ative ", "ativar ", "desative ", "desativar ", "pesquise ", "pesquisar ",
        "busque ", "buscar ",
    )):
        return True, raw
    return False, raw


def _handle_floating_window_command(text: str) -> tuple[bool, bool]:
    """Retorna (matched, enabled) para comandos de ativar/desativar a janela flutuante."""
    low = " ".join((text or "").strip().lower().split())
    if not low:
        return False, True
    if "janela flutuante" in low or "avatar flutuante" in low:
        if any(k in low for k in ("desativar", "desativa", "esconder", "esconde", "ocultar", "oculta", "fechar", "sumir", "some")):
            return True, False
        if any(k in low for k in ("ativar", "ativa", "mostrar", "mostra", "exibir", "exibe", "abrir", "aparecer", "aparece")):
            return True, True
    return False, True


def _set_floating_avatar_enabled(enabled: bool) -> None:
    try:
        from src.ui.floating_avatar import set_floating_avatar_enabled
        set_floating_avatar_enabled(enabled)
    except Exception:
        pass

class SayuriVoiceRunner:
    def __init__(
        self,
        engine: HybridSayuriEngine | None = None,
        memory_path: Path | None = None,
        speak_fn: Callable[[str, str], None] | None = None,
    ) -> None:
        self.engine = engine or HybridSayuriEngine(
            initial_mode="aberto",
            memory_path=memory_path,
        )
        self._speak_fn = speak_fn
        self.alarm_manager = VoiceAlarmManager(speak_fn=speak_fn)
        self._pending_action: str | None = None
        self._last_action_fact: str | None = None
        self._last_action_ts: float = 0.0
        self._env_cache_fact: str | None = None
        self._env_cache_ts: float = 0.0

    @property
    def speak_fn(self) -> Callable[[str, str], None] | None:
        return self._speak_fn

    @speak_fn.setter
    def speak_fn(self, fn: Callable[[str, str], None] | None) -> None:
        self._speak_fn = fn
        if hasattr(self, "alarm_manager"):
            self.alarm_manager.set_speak_fn(fn)

    def _model_label(self) -> str:
        return self.engine.local_model if self.engine.mode == "local" else "genai"

    def _record_action_fact(self, summary: str) -> None:
        try:
            clean_sum = " ".join((summary or "").split()).strip()
            if clean_sum:
                self._last_action_fact = clean_sum[:240]
                self._last_action_ts = time.monotonic()
        except Exception:
            pass

    def _build_turn_context_hint(self, utterance: str, web_snippet: str | None) -> str | None:
        parts: list[str] = []
        if web_snippet:
            parts.append(web_snippet)
        try:
            if self._last_action_fact and (time.monotonic() - self._last_action_ts) <= 120.0:
                low = (utterance or "").lower()
                action_cues = (
                    "janela", "aba", "navegador", "chrome", "youtube", "música", "musica",
                    "tocar", "pausar", "parar", "volume", "som", "abrir", "fechar", "trocar",
                    "modo", "local", "aberto", "alarme", "lixeira", "sistema", "comando",
                    "fez", "abriu", "trocou", "ativou", "desativou", "funcionou", "deu certo",
                    "isso", "aí", "ai", "mesmo", "continua",
                )
                if any(k in low for k in action_cues):
                    parts.append(f"[Fato recente do sistema: {self._last_action_fact}]")
        except Exception:
            pass
        env_fact = self._observe_environment_fact(utterance)
        if env_fact:
            parts.append(f"[Ambiente observado agora: {env_fact}]")
        v3d = read_visual_3d_state(getattr(self, "project_root", None))
        age_sec = max(0.0, time.time() - float(v3d.get("updated_at") or 0.0)) if v3d.get("updated_at") else None
        age_txt = f" | ha={age_sec:.0f}s" if age_sec is not None and age_sec < 86400 else ""
        parts.append(
            f"[Estado 3D atual: variante={v3d['variant']} | postura={v3d['posture']} | "
            f"intimidade_permitida={v3d['intimate_allowed']}{age_txt}. "
            f"Regra: 'gotic' e o padrao estavel; so sugira 'adulto' em clima intimo/+18 com intimidade_permitida=True. "
            f"Se intimidade_permitida=False ou houver janela de estabilidade ativa, o visual nao troca e voce nao deve "
            f"afirmar que mudou de roupa/modelo sozinha.]"
        )
        return "\n".join(parts) if parts else None

    def _observe_environment_fact(self, utterance: str) -> str | None:
        try:
            low = (utterance or "").lower()
            env_cues = (
                "janela", "janelas", "tela", "aberto", "aberta", "abertas",
                "navegador", "chrome", "terminal", "vscode", "vs code", "painel",
                "programa", "aplicativo", "app", "vendo", "olhando", "mexendo",
                "o que tem", "que ta", "que tá", "qual janela", "tem algo aberto",
            )
            if not any(k in low for k in env_cues):
                return None

            now = time.monotonic()
            if self._env_cache_fact is not None and (now - self._env_cache_ts) <= 3.0:
                return self._env_cache_fact

            from src.tools.system_control import list_open_windows
            wins = list_open_windows(max_items=8) or []
            titles: list[str] = []
            for w in wins:
                if isinstance(w, dict):
                    t = " ".join(str(w.get("title") or "").split()).strip()
                else:
                    t = " ".join(str(w or "").split()).strip()
                if t and t not in titles:
                    titles.append(t)

            if not titles:
                self._env_cache_fact = None
                self._env_cache_ts = now
                return None

            active = titles[0]
            others = titles[1:5]
            if others:
                fact = f"Janela ativa: {active}. Outras janelas: {'; '.join(others)}."
            else:
                fact = f"Janela ativa: {active}."
            self._env_cache_fact = fact[:260]
            self._env_cache_ts = now
            return self._env_cache_fact
        except Exception:
            return None

    def _emit_local_reply(
        self,
        msg: str,
        emocao: str = "determinada",
        system_action: str | None = None,
        requires_confirmation: bool = False,
    ) -> VoiceTurnOutput:
        _notify_floating_avatar(emocao, "speaking")
        if self._speak_fn:
            self._speak_fn(msg, emocao)
        return VoiceTurnOutput(
            text_to_speak=msg,
            emocao=emocao,
            mode_used=self.engine.mode,
            model_used=self._model_label(),
            system_action=system_action,
            requires_confirmation=requires_confirmation,
        )

    def _resolve_pending_action(self, clean: str) -> VoiceTurnOutput | None:
        if not self._pending_action:
            return None
        low = clean.strip().lower()
        if low in _CANCEL_WORDS:
            self._pending_action = None
            return self._emit_local_reply("Operação cancelada.", "determinada", "trash_cancel")
        if low in _CONFIRM_WORDS or low.startswith(("confirmar", "confirma", "sim")):
            action = self._pending_action
            self._pending_action = None
            if action == "empty_trash":
                if shutil.which("gio"):
                    proc = subprocess.run(
                        ["gio", "trash", "--empty"],
                        capture_output=True,
                        text=True,
                        timeout=15.0,
                        check=False,
                    )
                    if proc.returncode == 0:
                        return self._emit_local_reply("Lixeira esvaziada.", "determinada", "trash_empty")
                    err = (proc.stderr or proc.stdout or "").strip()
                    return self._emit_local_reply(f"Não consegui esvaziar a lixeira: {err}", "determinada", "trash_error")
                return self._emit_local_reply("Utilitário gio não encontrado para esvaziar a lixeira.", "determinada", "trash_error")
            return self._emit_local_reply("Ação pendente concluída.", "determinada", "confirm_done")
        return None

    def handle_utterance(self, utterance: str, *, from_chat_ui: bool = False, thinking: bool | None = None) -> VoiceTurnOutput:
        t_start = time.perf_counter()
        clean = (utterance or "").strip()
        if not clean:
            return VoiceTurnOutput(
                text_to_speak="Estou ouvindo.",
                emocao="neutra",
                mode_used=self.engine.mode,
                model_used=self._model_label(),
            )

        pending_out = self._resolve_pending_action(clean)
        if pending_out is not None:
            return pending_out
        if self._pending_action:
            # Evita que uma conversa comum fique presa aguardando confirmação antiga
            self._pending_action = None

        allow_cmd, cmd_text = _is_explicit_chat_command(clean, from_chat_ui=from_chat_ui)

        if allow_cmd:
            matched_win, win_enabled = _handle_floating_window_command(cmd_text)
            if matched_win:
                _set_floating_avatar_enabled(win_enabled)
                self._record_action_fact("Janela flutuante ativada." if win_enabled else "Janela flutuante desativada.")
                msg = (
                    "Certo, ativei a janela flutuante."
                    if win_enabled
                    else "Certo, desativei a janela flutuante."
                )
                return self._emit_local_reply(msg, "determinada", "floating_avatar_toggle")

            requested_mode = parse_mode_switch_command(cmd_text)
            if requested_mode and requested_mode != self.engine.mode:
                self.engine.set_mode(requested_mode)
                self._record_action_fact(f"Modo alterado para {requested_mode}.")
                msg = (
                    "Certo, mudei para o modo local com a minha base aqui na máquina."
                    if requested_mode == "local"
                    else "Certo, mudei para o modo aberto."
                )
                if self._speak_fn:
                    self._speak_fn(msg, "determinada")
                return VoiceTurnOutput(
                    text_to_speak=msg,
                    emocao="determinada",
                    mode_used=self.engine.mode,
                    model_used=self._model_label(),
                    mode_switched=True,
                )

            alarm_reply = self.alarm_manager.handle_transcript(cmd_text)
            if alarm_reply:
                return self._emit_local_reply(alarm_reply, "determinada", "voice_alarm")

            sys_res = handle_system_command(cmd_text)
            if sys_res.handled:
                if sys_res.requires_confirmation and sys_res.pending_action:
                    self._pending_action = sys_res.pending_action
                emo = "manhosa" if sys_res.requires_confirmation else "determinada"
                status_txt = "aguardando confirmação" if sys_res.requires_confirmation else "concluída"
                self._record_action_fact(f"Ação do sistema ({sys_res.kind or 'geral'}) {status_txt}: {sys_res.message}")
                return self._emit_local_reply(
                    sys_res.message,
                    emo,
                    system_action=sys_res.kind,
                    requires_confirmation=sys_res.requires_confirmation,
                )

        web_query = extract_web_search_query(cmd_text) if allow_cmd else None
        web_snippet = compact_web_summary(web_query, max_chars=200) if web_query else None

        effective_snippet = self._build_turn_context_hint(clean, web_snippet)
        turn: TurnResult = self.engine.generate(clean, web_snippet=effective_snippet, thinking=thinking)
        raw_mem = (
            getattr(self, "memory_path", None)
            or getattr(getattr(self, "engine", None), "memory_path", None)
            or "memory/historico_sayuri.txt"
        )
        hist_file = Path(raw_mem)
        if hist_file.name != "historico_sayuri.txt":
            hist_file = hist_file.parent / "historico_sayuri.txt"
        if not hist_file.is_absolute() and hasattr(self, "project_root") and self.project_root:
            candidate = Path(self.project_root) / hist_file
            if candidate.parent.exists():
                hist_file = candidate

        t_hist0 = time.perf_counter()
        try:
            append_history_turn(
                hist_file,
                clean,
                turn.resposta,
                emocao=turn.emocao,
                monologo_interno="",
            )
        except Exception as hist_exc:
            print(f"[SayuriRunner] Falha ao salvar histórico em {hist_file}: {hist_exc}", flush=True)
        t_hist = time.perf_counter() - t_hist0

        _notify_floating_avatar(turn.emocao, "speaking")
        if self._speak_fn:
            self._speak_fn(turn.resposta, turn.emocao)

        print(
            f"[SayuriRunner] turn_total={time.perf_counter()-t_start:.2f}s hist={t_hist:.3f}s mode={turn.mode_used}",
            flush=True,
        )

        return VoiceTurnOutput(
            text_to_speak=turn.resposta,
            emocao=turn.emocao,
            mode_used=turn.mode_used,
            model_used=turn.model_used,
            mode_switched=False,
            web_used=bool(web_snippet),
            fallback_used=turn.fallback_used,
            visual_3d=getattr(turn, "visual_3d", "manter"),
        )


def _visual_3d_state_file(project_root: Path | None = None) -> Path:
    base = Path(project_root) if project_root else Path(__file__).resolve().parents[2]
    return base / "memory" / "visual_3d_state.json"


def read_visual_3d_state(project_root: Path | None = None) -> dict:
    path = _visual_3d_state_file(project_root)
    default_state = {
        "variant": "gotic",
        "posture": "standing",
        "intimate_allowed": False,
        "updated_at": 0.0,
    }
    try:
        if not path.exists():
            return default_state
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return default_state
        raw_var = str(data.get("variant") or "gotic").strip().lower()
        variant = "adulto" if raw_var in ("adulto", "base", "intimo", "mais_18") else "gotic"
        posture = str(data.get("posture") or "standing").strip() or "standing"
        intimate_allowed = bool(data.get("intimate_allowed", False))
        return {
            "variant": variant,
            "posture": posture,
            "intimate_allowed": intimate_allowed,
            "updated_at": float(data.get("updated_at") or 0.0),
        }
    except Exception:
        return default_state


def write_visual_3d_state(
    variant: str,
    posture: str = "standing",
    intimate_allowed: bool = False,
    project_root: Path | None = None,
) -> dict:
    path = _visual_3d_state_file(project_root)
    raw_var = str(variant or "gotic").strip().lower()
    norm_var = "adulto" if raw_var in ("adulto", "base", "intimo", "mais_18") else "gotic"
    payload = {
        "variant": norm_var,
        "posture": str(posture or "standing").strip() or "standing",
        "intimate_allowed": bool(intimate_allowed),
        "updated_at": time.time(),
    }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass
    return payload


class SayuriRuntime(SayuriVoiceRunner):
    """Alias de compatibilidade esperado por src/voice/loop.py e scripts/run_sayuri_voice.py."""

    def __init__(self, project_root: Path | None = None, *args, **kwargs) -> None:
        self.project_root = project_root
        if "memory_path" not in kwargs and project_root is not None:
            kwargs["memory_path"] = Path(project_root) / "memory" / "sayuri_memory.json"
        super().__init__(*args, **kwargs)

    @property
    def mode(self):
        return self.engine.mode

    def set_mode(self, mode):
        return self.engine.set_mode(mode)

    def handle_text(self, text: str) -> VoiceTurnOutput:
        return self.handle_utterance(text)


def _sayuri_runtime_process_turn(self, text: str, *args, **kwargs):
    out = self.handle_utterance(text)
    if not hasattr(out, "resposta"):
        setattr(out, "resposta", out.text_to_speak)
    if not hasattr(out, "text"):
        setattr(out, "text", out.text_to_speak)
    return out


SayuriRuntime.process_turn = _sayuri_runtime_process_turn


class _SayuriSessionShim:
    def __init__(self) -> None:
        self.state = "idle"

    def set_state(self, state: str, *args, **kwargs) -> None:
        self.state = state


def _ensure_runtime_session(self) -> _SayuriSessionShim:
    sess = self.__dict__.get("session")
    if sess is None:
        sess = _SayuriSessionShim()
        self.__dict__["session"] = sess
    return sess


SayuriRuntime.session = property(_ensure_runtime_session)

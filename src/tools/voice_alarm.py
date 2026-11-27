from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
import re
import threading
import unicodedata
from typing import Callable


def _norm(text: str) -> str:
    s = unicodedata.normalize("NFKD", (text or "").lower())
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", s).strip()


@dataclass
class ScheduledAlert:
    alert_id: int
    trigger_at: datetime
    message: str
    timer: threading.Timer


class VoiceAlarmManager:
    def __init__(self, speak_fn: Callable[[str, str], None] | Callable[[str], None] | None = None):
        self._speak_fn = speak_fn
        self._speak_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._alerts: dict[int, ScheduledAlert] = {}
        self._counter = 0

    def set_speak_fn(self, speak_fn: Callable[[str, str], None] | Callable[[str], None] | None) -> None:
        with self._speak_lock:
            self._speak_fn = speak_fn

    def _safe_speak(self, text: str, emotion: str = "determinada") -> None:
        with self._speak_lock:
            fn = self._speak_fn
            if not fn:
                return
            try:
                fn(text, emotion)
            except TypeError:
                fn(text)

    @staticmethod
    def _clean_reason(raw_reason: str | None) -> str:
        if not raw_reason:
            return "seu lembrete"
        msg = raw_reason.strip().rstrip(".!?")
        msg = re.sub(r"^(?:que\s+)?eu\s+tenho\s+que\s+", "", msg, flags=re.IGNORECASE)
        msg = re.sub(r"^que\s+preciso\s+", "", msg, flags=re.IGNORECASE)
        return msg.strip() or "seu lembrete"

    def cancel_next(self) -> str:
        with self._state_lock:
            if not self._alerts:
                return "Não há nenhum aviso agendado no momento."
            first_id = next(iter(self._alerts))
            alert = self._alerts.pop(first_id)
            alert.timer.cancel()
            return f"Cancelei o aviso das {alert.trigger_at.strftime('%H:%M')}: {alert.message}."

    def list_alerts(self) -> str:
        with self._state_lock:
            if not self._alerts:
                return "Não há nenhum aviso agendado no momento."
            items = [
                f"{a.trigger_at.strftime('%H:%M')} ({a.message})"
                for a in self._alerts.values()
            ]
            return "Avisos agendados: " + "; ".join(items) + "."

    def handle_transcript(self, transcript: str) -> str | None:
        raw = (transcript or "").strip()
        if not raw:
            return None
        low = _norm(raw)

        if any(k in low for k in ("cancelar aviso", "cancela aviso", "cancelar despertador", "cancela despertador", "cancelar alarme", "cancela alarme")):
            return self.cancel_next()

        if any(k in low for k in ("quais avisos", "avisos agendados", "listar avisos", "tem algum alarme", "tem algum despertador")):
            return self.list_alerts()

        pattern = re.compile(
            r"\b(?:me\s+)?(?:avise|lembre|despertador|alarme)\s+"
            r"(?:em|daqui\s+a)\s+(\d+)\s*"
            r"(horas?|hora|h|minutos?|minuto|min|segundos?|segundo|seg)\b"
            r"(?:\s+(?:que|de|para)\s+(.+))?",
            flags=re.IGNORECASE,
        )
        match = pattern.search(raw)
        if not match:
            return None

        amount = int(match.group(1))
        unit = _norm(match.group(2))
        reason = self._clean_reason(match.group(3))

        if amount <= 0:
            return "Informe um tempo maior que zero."

        if unit.startswith("h"):
            seconds = amount * 3600
            unit_label = "hora" if amount == 1 else "horas"
        elif unit.startswith("seg"):
            seconds = amount
            unit_label = "segundo" if amount == 1 else "segundos"
        else:
            seconds = amount * 60
            unit_label = "minuto" if amount == 1 else "minutos"

        trigger_at = datetime.now() + timedelta(seconds=seconds)

        with self._state_lock:
            self._counter += 1
            alert_id = self._counter

        def _fire() -> None:
            with self._state_lock:
                self._alerts.pop(alert_id, None)
            self._safe_speak(f"Aviso: {reason}.", "determinada")

        timer = threading.Timer(seconds, _fire)
        timer.daemon = True
        timer.start()

        with self._state_lock:
            self._alerts[alert_id] = ScheduledAlert(
                alert_id=alert_id,
                trigger_at=trigger_at,
                message=reason,
                timer=timer,
            )

        return (
            f"Combinado, vou te avisar em {amount} {unit_label}, "
            f"às {trigger_at.strftime('%H:%M')}: {reason}."
        )

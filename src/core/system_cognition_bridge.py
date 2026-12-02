from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

_SRC_DIR = Path(__file__).resolve().parents[1]
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from tools.system_control import get_last_action_status, handle_system_command


def make_system_tools() -> dict[str, Any]:
    """Cria ferramentas de sondagem e execução apoiadas na verificação real de system_control.py."""

    def probe_state(topic: str, goal: str) -> dict[str, Any]:
        last = get_last_action_status() or {}
        has_last_error = last.get("ok") is False
        return {
            "ok": True,
            "verified": True,
            "topic": topic,
            "goal": goal,
            "last_action_status": last,
            "prior_failure_detected": has_last_error,
        }

    def run_action(
        topic: str,
        goal: str,
        known_exception: str | None = None,
        stance: str = "collaborative_direct",
        verbosity: float = 0.5,
        candor_level: float = 0.5,
    ) -> dict[str, Any]:
        res = handle_system_command(goal)
        last = get_last_action_status() or {}

        handled = bool(getattr(res, "handled", False))
        action = getattr(res, "action", "unknown")
        message = getattr(res, "message", "")

        if not handled:
            return {
                "handled": False,
                "verified": False,
                "error": "command_not_handled",
                "reason": "Comando não reconhecido como ação direta de sistema.",
                "action": action,
            }

        last_ok = last.get("ok")
        if last_ok is False:
            reason = str(last.get("reason") or message or "Falha verificada na execução do comando.")
            return {
                "handled": True,
                "verified": False,
                "error": str(last.get("action") or action or "action_failed"),
                "reason": reason,
                "message": message,
                "stance": stance,
                "verbosity": verbosity,
                "candor_level": candor_level,
                "known_exception": known_exception,
            }

        return {
            "handled": True,
            "verified": True if last_ok is True else False,
            "action": str(last.get("action") or action),
            "message": message,
            "reason": str(last.get("reason") or "ok"),
            "stance": stance,
            "verbosity": verbosity,
            "candor_level": candor_level,
        }

    return {
        "probe_state": probe_state,
        "run_action": run_action,
    }

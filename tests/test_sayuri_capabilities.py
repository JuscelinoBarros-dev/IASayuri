import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from core.system_cognition_bridge import make_system_tools
from tools.browser_cdp_bridge import get_last_cdp_status, list_cdp_tabs
from tools.media_context_control import (
    add_timer,
    get_last_media_context_status,
    get_system_vitals_summary,
    parse_duration_seconds,
    pop_due_timers,
)
from tools.system_control import handle_system_command


class TestSayuriCapabilities(unittest.TestCase):
    def test_probe_state_exposes_all_telemetry_keys(self):
        tools = make_system_tools()
        self.assertIn("probe_state", tools)
        state = tools["probe_state"]("regressao", "validar chaves de estado")
        expected_keys = {
            "ok",
            "verified",
            "topic",
            "goal",
            "last_action_status",
            "last_web_navigation",
            "last_web_search",
            "last_media_context",
            "last_cdp",
            "prior_failure_detected",
        }
        self.assertTrue(expected_keys.issubset(set(state.keys())))

    def test_timers_and_vitals(self):
        sec = parse_duration_seconds("me avisa em 1 segundo")
        self.assertEqual(sec, 1)
        entry = add_timer(1, "teste_rapido")
        self.assertGreaterEqual(entry["id"], 1)
        # Limpa se já venceu ou deixa na fila sem falhar
        _ = pop_due_timers()

        vitals = get_system_vitals_summary()
        self.assertIsInstance(vitals, str)
        self.assertGreater(len(vitals), 5)
        mc_status = get_last_media_context_status()
        self.assertEqual(mc_status.get("domain"), "routine")

    def test_cdp_routing_and_telemetry_without_browser(self):
        res = handle_system_command("pular anuncio")
        self.assertTrue(res.handled)
        self.assertEqual(res.kind, "cdp_skip_ad")

        _ = list_cdp_tabs(timeout=0.5)
        cdp_status = get_last_cdp_status()
        self.assertIn("action", cdp_status)
        self.assertIn("ok", cdp_status)


if __name__ == "__main__":
    unittest.main()

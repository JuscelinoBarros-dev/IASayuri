from __future__ import annotations
import glob, importlib
from dataclasses import dataclass

@dataclass
class HardwareCommandResult:
    ok: bool
    port: str | None
    sent: str
    response: str = ""

class ArduinoBridge:
    def __init__(self, port: str | None = None, baudrate: int = 115200, timeout: float = 1.5) -> None:
        self.port = port
        self.baudrate = baudrate
        self.timeout = timeout

    @staticmethod
    def detect_ports() -> list[str]:
        out: list[str] = []
        for pat in ("/dev/ttyACM*", "/dev/ttyUSB*"):
            out.extend(sorted(glob.glob(pat)))
        return out

    def resolve_port(self) -> str | None:
        if self.port:
            return self.port
        ports = self.detect_ports()
        return ports[0] if ports else None

    def send_command(self, command: str) -> HardwareCommandResult:
        cmd = (command or "").strip()
        p = self.resolve_port()
        if not p:
            return HardwareCommandResult(False, None, cmd, "Sem porta serial Arduino detectada.")
        try:
            ser_mod = importlib.import_module("serial")
        except ImportError:
            return HardwareCommandResult(False, p, cmd, "pyserial não instalado.")
        try:
            with ser_mod.Serial(p, self.baudrate, timeout=self.timeout) as ser:
                ser.write((cmd + "\n").encode("utf-8"))
                ser.flush()
                rep = ser.readline().decode("utf-8", errors="replace").strip()
            return HardwareCommandResult(True, p, cmd, rep or "ACK")
        except Exception as exc:
            return HardwareCommandResult(False, p, cmd, str(exc))

    def sync_emotion(self, emocao: str) -> HardwareCommandResult:
        return self.send_command(f"EMO:{(emocao or "neutra").strip().lower()}")

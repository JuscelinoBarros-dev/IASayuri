import urllib.error
import json
import os
import urllib.request
from typing import Protocol


class ModelClient(Protocol):
    def generate(self, request_payload: dict[str, object]) -> str:
        ...


class LocalQwenClient:
    def __init__(
        self,
        endpoint: str | None = None,
        model: str | None = None,
        timeout: float = 25.0,
    ) -> None:
        self.endpoint = endpoint or os.getenv("SAYURI_QWEN_URL", "http://127.0.0.1:11434/api/generate")
        self.model = model or os.getenv("SAYURI_QWEN_MODEL", "qwen3.4")
        self.timeout = timeout

    def generate(self, request_payload: dict[str, object]) -> str:
        prompt_text = (
            f"{request_payload.get('context', '')}\n\n"
            f"User: {request_payload.get('prompt', '')}"
        ).strip()
        body = json.dumps({
            "model": self.model,
            "prompt": prompt_text,
            "stream": False,
            "options": {
                "num_predict": int(request_payload.get("max_output_tokens", 512)),
            },
        }).encode("utf-8")
        req = urllib.request.Request(
            self.endpoint,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return str(data.get("response", "")).strip()


class GoogleApiClient:
    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        timeout: float = 25.0,
    ) -> None:
        self.api_key = api_key or os.getenv("GEMINI_API_KEY", "")
        self.model = model or os.getenv("SAYURI_GEMINI_MODEL", "gemini-2.5-flash")
        self.timeout = timeout

    def generate(self, request_payload: dict[str, object]) -> str:
        effective_key = (os.getenv("GEMINI_API_KEY") or self.api_key or "").strip()
        effective_model = (os.getenv("SAYURI_GEMINI_MODEL") or self.model or "gemini-3.5-flash-lite").strip()
        if not effective_key:
            raise RuntimeError("GEMINI_API_KEY not set in environment.")
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{effective_model}:generateContent?key={effective_key}"
        )
        combined_text = (
            f"{request_payload.get('context', '')}\n\n"
            f"User: {request_payload.get('prompt', '')}"
        ).strip()
        body = json.dumps({
            "contents": [{"parts": [{"text": combined_text}]}],
            "generationConfig": {
                "maxOutputTokens": int(request_payload.get("max_output_tokens", 768)),
            },
        }).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        candidates = data.get("candidates", [])
        if not candidates:
            return ""
        parts = candidates[0].get("content", {}).get("parts", [])
        return "".join(str(p.get("text", "")) for p in parts).strip()


class RoutedExecutor:
    def __init__(
        self,
        local_client: ModelClient,
        google_client: ModelClient,
    ) -> None:
        self.local_client = local_client
        self.google_client = google_client

    def execute(self, request_payload: dict[str, object]) -> str:
        backend = request_payload.get("backend", "local_qwen34")
        if backend == "google_api":
            return self.google_client.generate(request_payload)
        try:
            return self.local_client.generate(request_payload)
        except (urllib.error.URLError, OSError, RuntimeError, ValueError) as exc:
            if not os.getenv("GEMINI_API_KEY"):
                env_files = [
                    os.path.join(os.getcwd(), ".env"),
                    os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".env")),
                ]
                for candidate in env_files:
                    if os.path.isfile(candidate):
                        with open(candidate, "r", encoding="utf-8") as _fh:
                            for raw in _fh.read().splitlines():
                                s = raw.strip()
                                if not s or s.startswith("#") or "=" not in s:
                                    continue
                                k, v = s.split("=", 1)
                                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
                        break
            gemini_key = (
                os.getenv("GEMINI_API_KEY")
                or getattr(self.google_client, "api_key", "")
                or ""
            ).strip()
            if gemini_key:
                try:
                    return self.google_client.generate(request_payload)
                except Exception as g_exc:
                    return f"[Local indisponivel ({exc}) e falha no Gemini ({g_exc}).]"
            return f"[Modelo local indisponivel ({exc}). Suba o Qwen 3.4 local ou use !gemini <msg>.]"

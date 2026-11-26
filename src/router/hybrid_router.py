from dataclasses import dataclass
import json
from pathlib import Path


@dataclass
class RouterConfig:
    default_backend: str = "local_qwen34"
    max_input_chars: int = 4000
    max_context_chars: int = 6000
    max_output_tokens_local: int = 512
    max_output_tokens_google: int = 768

    @classmethod
    def from_json(cls, path: Path) -> "RouterConfig":
        data = json.loads(path.read_text(encoding="utf-8"))
        return cls(**data)


class TokenBudgetIntermediary:
    def __init__(self, max_input_chars: int, max_context_chars: int) -> None:
        self.max_input_chars = max_input_chars
        self.max_context_chars = max_context_chars

    def trim_text(self, text: str, limit: int) -> str:
        if len(text) <= limit:
            return text
        return text[:limit].rstrip() + "\n[...truncado pelo intermediador...]"

    def prepare_payload(self, prompt: str, context: str = "") -> dict[str, str]:
        safe_prompt = self.trim_text(prompt.strip(), self.max_input_chars)
        safe_context = self.trim_text(context.strip(), self.max_context_chars)
        return {
            "prompt": safe_prompt,
            "context": safe_context,
        }


class HybridModelRouter:
    def __init__(self, config: RouterConfig) -> None:
        self.config = config
        self.intermediary = TokenBudgetIntermediary(
            max_input_chars=config.max_input_chars,
            max_context_chars=config.max_context_chars,
        )

    def select_backend(self, force_backend: str | None = None) -> str:
        if force_backend in {"local_qwen34", "google_api"}:
            return force_backend
        return self.config.default_backend

    def build_request(
        self,
        prompt: str,
        context: str = "",
        force_backend: str | None = None,
    ) -> dict[str, object]:
        backend = self.select_backend(force_backend)
        payload = self.intermediary.prepare_payload(prompt=prompt, context=context)
        max_tokens = (
            self.config.max_output_tokens_google
            if backend == "google_api"
            else self.config.max_output_tokens_local
        )
        return {
            "backend": backend,
            "max_output_tokens": max_tokens,
            **payload,
        }

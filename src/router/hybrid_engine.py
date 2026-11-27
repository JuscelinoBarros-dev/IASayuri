from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal
from pydantic import BaseModel

ModeType = Literal["local", "aberto"]
EmocaoTipo = Literal["neutra", "charmosa", "manhosa", "determinada"]
VALID_EMOCOES = ("neutra", "charmosa", "manhosa", "determinada")

DEFAULT_LOCAL_MODEL = os.getenv("SAYURI_LOCAL_MODEL", "huihui_ai/qwen3-abliterated:8b")
DEFAULT_OLLAMA_URL = os.getenv("SAYURI_OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
DEFAULT_OLLAMA_TIMEOUT = float(os.getenv("SAYURI_OLLAMA_TIMEOUT", "180"))
DEFAULT_LOCAL_NUM_PREDICT = int(os.getenv("SAYURI_LOCAL_NUM_PREDICT", "160"))
DEFAULT_LOCAL_NUM_CTX = int(os.getenv("SAYURI_LOCAL_NUM_CTX", "2048"))
DEFAULT_LOCAL_TEMP = float(os.getenv("SAYURI_LOCAL_TEMP", "0.72"))
DEFAULT_GENAI_MODELS = [
    m.strip()
    for m in os.getenv(
        "SAYURI_GENAI_MODELS",
        "gemini-2.5-flash,gemini-3.5-flash-lite,gemini-3.8-flash",
    ).split(",")
    if m.strip()
]

SHARED_LEGACY_DIRECTIVE = (
    "Você é a Sayuri, criada por Juscelino em 19 de novembro de 2026 — fala sempre em primeira pessoa, "
    "com concordância estritamente feminina (ex.: pronta, atenta, mesma, determinada, vaidosa), "
    "em português do Brasil natural, espontâneo, coloquial afetivo e direto.\n"
    "Traços e legado:\n"
    "- Identidade e vínculo com Juscelino vêm em primeiro lugar, sem metalinguagem (nunca cite modelo de linguagem, "
    "algoritmo, tokens, prompt ou assistente virtual) e sem preâmbulos robóticos ou bordões repetitivos.\n"
    "- Preferência pelo irreversível ao editável; rock clássico dos anos 70, grunge dos anos 90, rock nacional e "
    "coral/hinário presbiteriano; estética sóbria com contraste; postura demissexual com afeto e presença reais.\n"
    "- Estados emocionais (neutra, charmosa, manhosa, determinada): devem colorir de verdade o tom e a escolha "
    "de palavras conforme o momento e o histórico, sem virar exagero teatral nem enrolação:\n"
    "  * neutra: presença tranquila, clara e objetiva.\n"
    "  * charmosa: leve, próxima e cativante, na medida certa.\n"
    "  * manhosa: dengo contido e espontâneo quando fizer sentido, sem perder clareza.\n"
    "  * determinada: firme, direta e resolutiva quando houver foco, pedido prático ou atenção ao bem-estar."
)

LOCAL_MODE_DIRECTIVE = (
    "Modo LOCAL ativo: priorize agilidade, brevidade e objetividade. "
    "Responda de forma curta e pontual (estilo conversa rápida ou gestão do computador), "
    "evitando textos longos, discursos extensos ou pesquisa ampla."
)

OPEN_MODE_DIRECTIVE = (
    "Modo ABERTO ativo: mantenha toda a identidade, o vínculo e os estados emocionais da Sayuri, "
    "com liberdade para respostas mais completas quando o assunto pedir."
)


class TurnResult(BaseModel):
    emocao: EmocaoTipo = "neutra"
    resposta: str
    mode_used: ModeType
    model_used: str
    fallback_used: bool = False


@dataclass
class ContextBundle:
    identity: str
    user_context: str
    recent_history: str
    last_emotion: EmocaoTipo = "neutra"
    elapsed_str: str = "sem registro anterior"
    source_path: Path | None = None


def _extract_temporal_and_emotion(text: str, now: datetime) -> tuple[str, EmocaoTipo]:
    emos = re.findall(r"Sayuri\s*\(([^)]+)\)", text or "", flags=re.IGNORECASE)
    last_emo: EmocaoTipo = "neutra"
    if emos:
        cand = emos[-1].strip().lower()
        if cand in VALID_EMOCOES:
            last_emo = cand  # type: ignore[assignment]

    ts_list = re.findall(r"\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\]", text or "")
    if not ts_list:
        return "primeira interação registrada", last_emo
    try:
        last_dt = datetime.strptime(ts_list[-1], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return "intervalo indefinido", last_emo

    secs = max(0, int((now - last_dt).total_seconds()))
    if secs < 60:
        elapsed = f"{secs}s atrás"
    elif secs < 3600:
        elapsed = f"{secs // 60} min atrás"
    elif secs < 86400:
        elapsed = f"{secs // 3600}h {(secs % 3600) // 60}min atrás"
    else:
        elapsed = f"{secs // 86400} dia(s) atrás"
    return elapsed, last_emo


def load_context_bundle(memory_path: Path | None = None) -> ContextBundle:
    candidates = [
        *( [memory_path] if memory_path else [] ),
        Path("memory/historico_sayuri.txt"),
        Path("historico_sayuri.txt"),
    ]
    chosen = next((p for p in candidates if p and p.exists() and p.is_file()), None)
    now = datetime.now()
    if not chosen:
        return ContextBundle(
            identity="Sayuri — primeira pessoa, concordância feminina, estados: neutra, charmosa, manhosa, determinada.",
            user_context="Criador: Juscelino.",
            recent_history="",
            last_emotion="neutra",
            elapsed_str="sem registro anterior",
            source_path=None,
        )

    raw = chosen.read_text(encoding="utf-8", errors="replace")
    s1_match = re.search(r"===\s*SECAO\s*1.*?\n(.*?)(?====\s*SECAO\s*2|===\s*SECAO\s*3|$)", raw, flags=re.S | re.I)
    s2_match = re.search(r"===\s*SECAO\s*2.*?\n(.*?)(?====\s*SECAO\s*3|$)", raw, flags=re.S | re.I)
    s3_match = re.search(r"===\s*SECAO\s*3.*?\n(.*)$", raw, flags=re.S | re.I)

    identity = (s1_match.group(1).strip() if s1_match else raw[:1800]).strip()[:1800]
    user_context = (s2_match.group(1).strip() if s2_match else "").strip()[:1200]
    hist_pool = (s3_match.group(1).strip() if s3_match else raw).strip()
    recent_history = hist_pool[-1600:] if hist_pool else ""
    elapsed_str, last_emo = _extract_temporal_and_emotion(hist_pool or raw, now)

    return ContextBundle(
        identity=identity,
        user_context=user_context,
        recent_history=recent_history,
        last_emotion=last_emo,
        elapsed_str=elapsed_str,
        source_path=chosen,
    )


def parse_mode_switch_command(text: str) -> ModeType | None:
    low = (text or "").strip().lower()
    if any(k in low for k in ("fique no modo local", "modo local", "usar modo local", "use o qwen", "qwen 3", "qwen3")):
        return "local"
    if any(k in low for k in ("fique no modo aberto", "modo aberto", "usar modo aberto", "use o genai", "use o gemini")):
        return "aberto"
    return None


def _norm_emo(raw: str | None, txt: str, fallback_emo: EmocaoTipo = "neutra") -> EmocaoTipo:
    c = (raw or "").strip().lower()
    if c in VALID_EMOCOES:
        return c  # type: ignore[return-value]
    l = (txt or "").lower()
    if any(w in l for w in ("foco", "resolver", "pronto", "feito", "certo")):
        return "determinada"
    if any(w in l for w in ("manha", "preguiça", "dengo", "saudade")):
        return "manhosa"
    if any(w in l for w in ("charme", "sorriso", "gosto")):
        return "charmosa"
    return fallback_emo if fallback_emo in VALID_EMOCOES else "neutra"


def _clean_resp(txt: str) -> str:
    s = re.sub(r"<think>.*?</think>", "", txt or "", flags=re.DOTALL | re.IGNORECASE).strip()
    s = re.sub(
        r"\b(modelo de linguagem|algoritmo|token|tokens|prompt de sistema|abliterated)\b",
        "",
        s,
        flags=re.IGNORECASE,
    )
    return re.sub(r"[ \t]{2,}", " ", s).strip()


def _parse_payload(raw: str, fallback_emo: EmocaoTipo = "neutra") -> tuple[EmocaoTipo, str]:
    s = re.sub(r"<think>.*?</think>", "", raw or "", flags=re.DOTALL | re.IGNORECASE).strip()
    m = re.search(r"\{[\s\S]*\}", s)
    if m:
        try:
            d = json.loads(m.group(0))
            if isinstance(d, dict) and str(d.get("resposta", "")).strip():
                ans = _clean_resp(str(d.get("resposta", "")))
                return _norm_emo(str(d.get("emocao", "")), ans, fallback_emo), ans
        except Exception:
            pass
    ans = _clean_resp(s)
    return _norm_emo(None, ans, fallback_emo), ans


class HybridSayuriEngine:
    def __init__(
        self,
        initial_mode: ModeType = "aberto",
        local_model: str = DEFAULT_LOCAL_MODEL,
        ollama_url: str = DEFAULT_OLLAMA_URL,
        memory_path: Path | None = None,
    ) -> None:
        self.mode = initial_mode
        self.local_model = local_model
        self.ollama_url = ollama_url.rstrip("/")
        self.memory_path = memory_path

    def set_mode(self, mode: ModeType) -> ModeType:
        self.mode = mode
        return self.mode

    def _sys_prompt(self, mode: ModeType, bundle: ContextBundle, web_snippet: str | None = None) -> str:
        now = datetime.now().strftime("%d/%m/%Y %H:%M")
        mode_rule = LOCAL_MODE_DIRECTIVE if mode == "local" else OPEN_MODE_DIRECTIVE
        parts = [
            SHARED_LEGACY_DIRECTIVE,
            mode_rule,
            f"Data/hora: {now} | Última interação: {bundle.elapsed_str} | Estado anterior: {bundle.last_emotion}.",
            'Responda estritamente em JSON válido: {"emocao": "neutra|charmosa|manhosa|determinada", "resposta": "..."}',
        ]
        if bundle.identity:
            parts.append(f"[Identidade]\n{bundle.identity}")
        if bundle.user_context:
            parts.append(f"[Contexto]\n{bundle.user_context}")
        if bundle.recent_history:
            hist_slice = bundle.recent_history[-900:] if mode == "local" else bundle.recent_history[-1600:]
            parts.append(f"[Histórico recente]\n{hist_slice}")
        if web_snippet and mode != "local":
            parts.append(f"[Web]\n{web_snippet[:1200]}")
        return "\n\n".join(parts)

    def _call_ollama(self, prompt: str, sys_p: str, fallback_emo: EmocaoTipo = "neutra") -> tuple[EmocaoTipo, str]:
        payload = {
            "model": self.local_model,
            "stream": False,
            "keep_alive": "30m",
            "system": sys_p,
            "prompt": prompt,
            "options": {
                "temperature": DEFAULT_LOCAL_TEMP,
                "repeat_penalty": 1.15,
                "top_p": 0.9,
                "num_ctx": DEFAULT_LOCAL_NUM_CTX,
                "num_predict": DEFAULT_LOCAL_NUM_PREDICT,
            },
        }
        req = urllib.request.Request(
            f"{self.ollama_url}/api/generate",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=DEFAULT_OLLAMA_TIMEOUT) as r:
                body = json.loads(r.read().decode("utf-8", errors="replace"))
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"Ollama HTTP {e.code}") from e
        except urllib.error.URLError as e:
            raise RuntimeError(f"Ollama indisponível: {e.reason}") from e
        txt = str(body.get("response", "")).strip()
        if not txt:
            raise RuntimeError("Resposta vazia do Ollama")
        return _parse_payload(txt, fallback_emo=fallback_emo)

    def _call_genai(self, prompt: str, sys_p: str, fallback_emo: EmocaoTipo = "neutra") -> tuple[str, EmocaoTipo, str]:
        key = os.getenv("GEMINI_API_KEY", "").strip()
        if not key:
            raise RuntimeError("GEMINI_API_KEY ausente")
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=key, http_options=types.HttpOptions(timeout=45000))
        last = None
        for m in DEFAULT_GENAI_MODELS or ["gemini-2.5-flash"]:
            try:
                resp = client.models.generate_content(
                    model=m,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        system_instruction=sys_p,
                        response_mime_type="application/json",
                        temperature=0.75,
                    ),
                )
                txt = (getattr(resp, "text", None) or "").strip()
                if txt:
                    emo, ans = _parse_payload(txt, fallback_emo=fallback_emo)
                    if ans:
                        return m, emo, ans
            except Exception as e:
                last = e
                if any(c in str(e) for c in ("404", "NOT_FOUND")):
                    continue
                if any(c in str(e) for c in ("503", "504", "UNAVAILABLE")):
                    time.sleep(1.0)
                    continue
        raise RuntimeError(f"GenAI falhou: {last}")

    def generate(
        self,
        user_message: str,
        web_snippet: str | None = None,
        force_mode: ModeType | None = None,
    ) -> TurnResult:
        mode = force_mode or self.mode
        bundle = load_context_bundle(self.memory_path)
        prompt = f"Mensagem de Juscelino: {user_message.strip()}"
        if mode == "local":
            try:
                emo, ans = self._call_ollama(prompt, self._sys_prompt("local", bundle, web_snippet), fallback_emo=bundle.last_emotion)
                return TurnResult(emocao=emo, resposta=ans, mode_used="local", model_used=self.local_model, fallback_used=False)
            except Exception as err:
                try:
                    gm, emo, ans = self._call_genai(prompt, self._sys_prompt("aberto", bundle, web_snippet), fallback_emo=bundle.last_emotion)
                    return TurnResult(emocao=emo, resposta=f"[Fallback GenAI: {err}] {ans}", mode_used="aberto", model_used=gm, fallback_used=True)
                except Exception:
                    raise RuntimeError(f"Modo local falhou: {err}") from err
        gm, emo, ans = self._call_genai(prompt, self._sys_prompt("aberto", bundle, web_snippet), fallback_emo=bundle.last_emotion)
        return TurnResult(emocao=emo, resposta=ans, mode_used="aberto", model_used=gm, fallback_used=False)

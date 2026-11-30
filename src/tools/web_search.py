from __future__ import annotations

import json
import os
import re
import urllib.parse
import urllib.request
from dataclasses import dataclass

MAX_SNIPPET_CHARS = 200


@dataclass
class SearchHit:
    title: str
    snippet: str
    url: str = ""


def extract_web_search_query(text: str) -> str | None:
    raw = (text or "").strip()
    if not raw:
        return None
    patterns = [
        r"(?:pesquise|pesquisar|busca|buscar|procure|procurar|googla|pesquisa)\s+(?:na\s+internet|no\s+google|na\s+web|por)\s+(?:sobre\s+)?(.+)",
        r"(?:o\s+que\s+a\s+internet\s+diz\s+sobre)\s+(.+)",
    ]
    for pat in patterns:
        m = re.search(pat, raw, flags=re.IGNORECASE)
        if m:
            q = (m.group(1) or "").strip(" ?!.")
            if q:
                return q
    return None


def _http_get_json(url: str, headers: dict[str, str] | None = None, timeout: float = 8.0) -> dict | list:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "SayuriV3-EconomicSearch/1.0",
            **(headers or {}),
        },
        method="GET",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _search_tavily_top3(query: str, api_key: str) -> list[SearchHit]:
    body = json.dumps({
        "api_key": api_key,
        "query": query,
        "max_results": 3,
        "search_depth": "basic",
        "include_answer": False,
    }).encode("utf-8")
    req = urllib.request.Request(
        "https://api.tavily.com/search",
        data=body,
        headers={"Content-Type": "application/json", "User-Agent": "SayuriV3-EconomicSearch/1.0"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=10.0) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))
    hits: list[SearchHit] = []
    for item in (data.get("results") or [])[:3]:
        hits.append(
            SearchHit(
                title=str(item.get("title") or "").strip(),
                snippet=str(item.get("content") or "").strip(),
                url=str(item.get("url") or "").strip(),
            )
        )
    return hits


def _search_duckduckgo_top3(query: str) -> list[SearchHit]:
    encoded = urllib.parse.quote_plus(query)
    url = f"https://api.duckduckgo.com/?q={encoded}&format=json&no_html=1&skip_disambig=1"
    data = _http_get_json(url, timeout=8.0)
    if not isinstance(data, dict):
        return []

    hits: list[SearchHit] = []
    abstract = str(data.get("AbstractText") or "").strip()
    heading = str(data.get("Heading") or query).strip()
    abstract_url = str(data.get("AbstractURL") or "").strip()
    if abstract:
        hits.append(SearchHit(title=heading, snippet=abstract, url=abstract_url))

    for topic in data.get("RelatedTopics") or []:
        if len(hits) >= 3:
            break
        if isinstance(topic, dict) and topic.get("Text"):
            txt = str(topic.get("Text") or "").strip()
            title = txt.split(" - ", 1)[0].strip()[:60]
            hits.append(SearchHit(title=title, snippet=txt, url=str(topic.get("FirstURL") or "").strip()))
        elif isinstance(topic, dict) and isinstance(topic.get("Topics"), list):
            for sub in topic["Topics"]:
                if len(hits) >= 3:
                    break
                if isinstance(sub, dict) and sub.get("Text"):
                    txt = str(sub.get("Text") or "").strip()
                    title = txt.split(" - ", 1)[0].strip()[:60]
                    hits.append(SearchHit(title=title, snippet=txt, url=str(sub.get("FirstURL") or "").strip()))

    return hits[:3]


_LAST_WEB_SEARCH: dict[str, object] = {
    "query": "",
    "provider": "none",
    "ok": False,
    "hits_count": 0,
    "urls": [],
    "errors": [],
    "summary_chars": 0,
}


def get_last_web_search() -> dict[str, object]:
    """Retorna o último diagnóstico interno de pesquisa web."""
    snap = dict(_LAST_WEB_SEARCH)
    snap["urls"] = list(_LAST_WEB_SEARCH.get("urls") or [])
    snap["errors"] = list(_LAST_WEB_SEARCH.get("errors") or [])
    return snap


def compact_web_summary(query: str, max_chars: int = MAX_SNIPPET_CHARS) -> str:
    clean_q = (query or "").strip()
    if not clean_q:
        return ""

    hits: list[SearchHit] = []
    provider = "none"
    errors: list[str] = []

    tavily_key = os.getenv("TAVILY_API_KEY", "").strip()
    if tavily_key:
        try:
            hits = _search_tavily_top3(clean_q, tavily_key)
            if hits:
                provider = "tavily"
        except Exception as exc:
            errors.append(f"tavily:{type(exc).__name__}:{exc}")

    if not hits:
        try:
            hits = _search_duckduckgo_top3(clean_q)
            if hits:
                provider = "duckduckgo"
        except Exception as exc:
            errors.append(f"duckduckgo:{type(exc).__name__}:{exc}")

    if not hits:
        _LAST_WEB_SEARCH.update({
            "query": clean_q,
            "provider": provider,
            "ok": False,
            "hits_count": 0,
            "urls": [],
            "errors": errors,
            "summary_chars": 0,
        })
        return f"Web ({clean_q[:40]}): sem resumo imediato."[:max_chars]

    pieces: list[str] = []
    urls: list[str] = []
    for h in hits[:3]:
        if h.url:
            urls.append(h.url)
        t = re.sub(r"\s+", " ", h.title).strip()[:45]
        s = re.sub(r"\s+", " ", h.snippet).strip()[:90]
        if t and s and s.lower().startswith(t.lower()):
            pieces.append(s)
        elif t and s:
            pieces.append(f"{t}: {s}")
        elif s or t:
            pieces.append(s or t)

    joined = " | ".join(pieces)
    joined = re.sub(r"\s+", " ", joined).strip()
    if len(joined) > max_chars:
        joined = joined[: max(0, max_chars - 1)].rstrip() + "…"

    _LAST_WEB_SEARCH.update({
        "query": clean_q,
        "provider": provider,
        "ok": True,
        "hits_count": len(hits[:3]),
        "urls": urls,
        "errors": errors,
        "summary_chars": len(joined),
    })
    return joined

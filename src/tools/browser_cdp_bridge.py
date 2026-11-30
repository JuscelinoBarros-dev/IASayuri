from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from typing import Any


@dataclass
class CdpActionResult:
    ok: bool
    action: str
    message: str
    data: dict[str, Any] | None = None


_LAST_CDP_STATUS: dict[str, Any] = {
    "action": "none",
    "ok": None,
    "endpoint": "",
    "detail": "",
    "timestamp": "",
}


def _record_cdp(action: str, ok: bool, endpoint: str, detail: str) -> None:
    _LAST_CDP_STATUS.update(
        {
            "action": action,
            "ok": ok,
            "endpoint": endpoint,
            "detail": detail,
            "timestamp": datetime.now().isoformat(timespec="seconds"),
        }
    )


def get_last_cdp_status() -> dict[str, Any]:
    """Retorna o último estado da ponte CDP com o navegador."""
    return dict(_LAST_CDP_STATUS)


def _cdp_base_url() -> str:
    port = (os.getenv("SAYURI_CDP_PORT") or "9222").strip()
    host = (os.getenv("SAYURI_CDP_HOST") or "127.0.0.1").strip()
    return f"http://{host}:{port}"


def list_cdp_tabs(timeout: float = 2.0) -> list[dict[str, Any]]:
    """Lista abas/targets disponíveis no endpoint CDP do navegador."""
    base = _cdp_base_url()
    url = f"{base}/json/list"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="ignore")
            items = json.loads(raw)
            tabs = [t for t in items if isinstance(t, dict) and t.get("type") == "page"]
            _record_cdp("list_tabs", True, base, f"{len(tabs)} aba(s)")
            return tabs
    except urllib.error.URLError as exc:
        _record_cdp("list_tabs", False, base, f"CDP indisponível: {exc.reason}")
        return []
    except Exception as exc:
        _record_cdp("list_tabs", False, base, f"{type(exc).__name__}:{exc}")
        return []


def _eval_js_via_ws(ws_url: str, expression: str, timeout: float = 3.0) -> tuple[bool, Any, str]:
    """Avalia expressão JavaScript via WebSocket CDP quando websocket-client está instalado."""
    try:
        import websocket  # type: ignore
    except Exception:
        return False, None, "websocket-client não instalado no ambiente"

    ws = None
    try:
        ws = websocket.create_connection(ws_url, timeout=timeout)
        payload = json.dumps(
            {
                "id": 1,
                "method": "Runtime.evaluate",
                "params": {"expression": expression, "returnByValue": True},
            }
        )
        ws.send(payload)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            msg = ws.recv()
            data = json.loads(msg)
            if data.get("id") == 1:
                res = data.get("result", {}).get("result", {})
                if "value" in res:
                    return True, res["value"], "ok"
                return True, None, "sem valor de retorno"
        return False, None, "timeout aguardando resposta CDP"
    except Exception as exc:
        return False, None, f"{type(exc).__name__}:{exc}"
    finally:
        if ws is not None:
            try:
                ws.close()
            except Exception:
                pass


def get_active_page_summary(max_chars: int = 800) -> CdpActionResult:
    """Lê título, URL e texto visível resumido da primeira aba/página CDP."""
    tabs = list_cdp_tabs()
    if not tabs:
        return CdpActionResult(False, "page_summary", "Nenhuma aba acessível via CDP (porta 9222).")

    target = tabs[0]
    title = str(target.get("title") or "")
    url = str(target.get("url") or "")
    ws_url = str(target.get("webSocketDebuggerUrl") or "")

    if not ws_url:
        _record_cdp("page_summary", True, _cdp_base_url(), f"metadados: {title}")
        return CdpActionResult(True, "page_summary", f"Aba ativa: {title} ({url}).", {"title": title, "url": url})

    js_expr = "(document.body && document.body.innerText ? document.body.innerText : '').replace(/\\s+/g, ' ').trim().slice(0, 1200)"
    ok_js, val, reason = _eval_js_via_ws(ws_url, js_expr)
    if ok_js and isinstance(val, str) and val.strip():
        clean = re.sub(r"\s+", " ", val).strip()[:max_chars]
        _record_cdp("page_summary", True, _cdp_base_url(), f"{len(clean)} chars em {title[:40]}")
        return CdpActionResult(True, "page_summary", f"{title}: {clean}", {"title": title, "url": url, "text": clean})

    _record_cdp("page_summary", False, _cdp_base_url(), reason)
    return CdpActionResult(False, "page_summary", f"Aba {title} encontrada, mas sem leitura DOM: {reason}.", {"title": title, "url": url})


def skip_youtube_ad_if_present(wait_seconds: float = 6.0) -> CdpActionResult:
    """Verifica/aguarda brevemente e clica em 'Pular anúncio' no YouTube via CDP."""
    tabs = list_cdp_tabs()
    yt_tabs = [t for t in tabs if "youtube.com" in str(t.get("url") or "").lower()]
    if not yt_tabs:
        _record_cdp("skip_ad", False, _cdp_base_url(), "nenhuma aba do YouTube via CDP")
        return CdpActionResult(False, "skip_ad", "Não encontrei aba do YouTube conectada via CDP.")

    ws_url = str(yt_tabs[0].get("webSocketDebuggerUrl") or "")
    if not ws_url:
        _record_cdp("skip_ad", False, _cdp_base_url(), "sem webSocketDebuggerUrl na aba do YouTube")
        return CdpActionResult(False, "skip_ad", "Aba do YouTube sem canal WebSocket CDP disponível.")

    check_and_click_js = """
(() => {
  const btns = Array.from(document.querySelectorAll('button, [role="button"]'));
  const skipBtn = btns.find((b) => {
    const txt = ((b.innerText || b.textContent || '') + ' ' + (b.getAttribute('aria-label') || '')).toLowerCase();
    const visible = b.offsetParent !== null;
    return visible && (txt.includes('pular anúncio') || txt.includes('pular anuncio') || txt.includes('skip ad') || txt.includes('skip ads'));
  });
  const adShowing = !!document.querySelector('.ad-showing, .ytp-ad-player-overlay, .ytp-ad-module');
  if (skipBtn) {
    skipBtn.click();
    return { status: 'clicked', adShowing };
  }
  return { status: adShowing ? 'ad_playing_no_button' : 'no_ad_button', adShowing };
})()
"""

    deadline = time.monotonic() + max(0.5, float(wait_seconds))
    last_info: dict[str, Any] = {}
    while time.monotonic() < deadline:
        ok_js, val, reason = _eval_js_via_ws(ws_url, check_and_click_js, timeout=2.5)
        if not ok_js:
            _record_cdp("skip_ad", False, _cdp_base_url(), reason)
            return CdpActionResult(False, "skip_ad", f"Falha ao inspecionar player do YouTube: {reason}.")
        if isinstance(val, dict):
            last_info = val
            if val.get("status") == "clicked":
                _record_cdp("skip_ad", True, _cdp_base_url(), "botão de pular anúncio clicado")
                return CdpActionResult(True, "skip_ad", "Cliquei em pular anúncio no YouTube.", val)
        time.sleep(0.5)

    status = str(last_info.get("status") or "timeout")
    _record_cdp("skip_ad", False, _cdp_base_url(), f"não clicado ({status})")
    if status == "ad_playing_no_button":
        return CdpActionResult(False, "skip_ad", "Há anúncio tocando, mas o botão de pular ainda não apareceu.", last_info)
    return CdpActionResult(False, "skip_ad", "Não encontrei botão visível de pular anúncio no momento.", last_info)
def read_active_article_text(max_chars: int = 2200) -> CdpActionResult:
    """Extrai o texto principal da aba ativa no Chrome via CDP sem clicar na página."""
    endpoint = _cdp_base_url()
    tabs = list_cdp_tabs()
    target = next((t for t in tabs if t.get("type") == "page" and t.get("webSocketDebuggerUrl")), None)
    if not target:
        res = CdpActionResult(False, "read_article", "nenhuma_aba_cdp", "")
        _record_cdp("read_article", False, endpoint, res.detail)
        return res

    js = f"""
    (() => {{
      const title = document.title || "";
      const url = location.href || "";
      const container = document.querySelector("article")
        || document.querySelector("main")
        || document.querySelector("[role='main']")
        || document.body;
      const blocks = Array.from(container ? container.querySelectorAll("h1, h2, h3, p") : []);
      const seen = new Set();
      const lines = [];
      for (const el of blocks) {{
        const txt = (el.innerText || el.textContent || "").replace(/\\s+/g, " ").trim();
        if (txt.length < 35) continue;
        if (seen.has(txt)) continue;
        seen.add(txt);
        lines.push(txt);
      }}
      const bodyText = lines.join("\n\n").slice(0, {int(max_chars)});
      return JSON.stringify({{ title, url, text: bodyText }});
    }})()
    """
    ok, val, err = _eval_js_via_ws(str(target["webSocketDebuggerUrl"]), js, timeout=4.0)
    if not ok or not val:
        res = CdpActionResult(False, "read_article", err or "falha_js_cdp", "")
        _record_cdp("read_article", False, endpoint, res.detail)
        return res

    import json
    try:
        payload = json.loads(str(val))
    except Exception:
        payload = {"title": target.get("title", ""), "url": target.get("url", ""), "text": str(val)[:max_chars]}

    text = str(payload.get("text") or "").strip()
    title = str(payload.get("title") or target.get("title") or "página").strip()
    if not text:
        res = CdpActionResult(False, "read_article", "sem_texto_artigo", "")
        _record_cdp("read_article", False, endpoint, res.detail)
        return res

    summary = f"{title}: {text}"
    res = CdpActionResult(True, "read_article", "ok", summary[:max_chars])
    _record_cdp("read_article", True, endpoint, f"len={len(summary)}")
    return res


def control_active_video(action: str, delta_seconds: float = 10.0) -> CdpActionResult:
    """Controla o elemento <video> da aba ativa no Chrome via CDP."""
    endpoint = _cdp_base_url()
    tabs = list_cdp_tabs()
    target = next((t for t in tabs if t.get("type") == "page" and t.get("webSocketDebuggerUrl")), None)
    if not target:
        res = CdpActionResult(False, f"video_{action}", "nenhuma_aba_cdp", "")
        _record_cdp(f"video_{action}", False, endpoint, res.detail)
        return res

    js = f"""
    (() => {{
      const act = {action!r};
      const delta = {float(delta_seconds)};
      const v = Array.from(document.querySelectorAll("video")).find(el => el.readyState >= 1 || el.duration > 0)
        || document.querySelector("video");
      if (!v) return JSON.stringify({{ ok: false, reason: "sem_video" }});

      if (act === "pause") {{
        v.pause();
        return JSON.stringify({{ ok: true, reason: "paused" }});
      }}
      if (act === "play") {{
        const p = v.play();
        if (p && typeof p.catch === "function") p.catch(() => {{}});
        return JSON.stringify({{ ok: true, reason: "playing" }});
      }}
      if (act === "toggle") {{
        if (v.paused) {{
          const p = v.play();
          if (p && typeof p.catch === "function") p.catch(() => {{}});
          return JSON.stringify({{ ok: true, reason: "playing" }});
        }}
        v.pause();
        return JSON.stringify({{ ok: true, reason: "paused" }});
      }}
      if (act === "mute") {{
        v.muted = true;
        return JSON.stringify({{ ok: true, reason: "muted" }});
      }}
      if (act === "unmute") {{
        v.muted = false;
        return JSON.stringify({{ ok: true, reason: "unmuted" }});
      }}
      if (act === "seek_forward") {{
        const maxT = Number.isFinite(v.duration) && v.duration > 0 ? v.duration : (v.currentTime + delta);
        v.currentTime = Math.min(maxT, (v.currentTime || 0) + delta);
        return JSON.stringify({{ ok: true, reason: "seek_forward" }});
      }}
      if (act === "seek_backward") {{
        v.currentTime = Math.max(0, (v.currentTime || 0) - delta);
        return JSON.stringify({{ ok: true, reason: "seek_backward" }});
      }}
      if (act === "fullscreen") {{
        const host = v.closest("video, .html5-video-player, [class*='player']") || v;
        if (!document.fullscreenElement && host.requestFullscreen) {{
          const rf = host.requestFullscreen();
          if (rf && typeof rf.catch === "function") rf.catch(() => {{}});
          return JSON.stringify({{ ok: true, reason: "fullscreen_on" }});
        }}
        if (document.fullscreenElement && document.exitFullscreen) {{
          const ef = document.exitFullscreen();
          if (ef && typeof ef.catch === "function") ef.catch(() => {{}});
          return JSON.stringify({{ ok: true, reason: "fullscreen_off" }});
        }}
        return JSON.stringify({{ ok: false, reason: "fullscreen_indisponivel" }});
      }}
      return JSON.stringify({{ ok: false, reason: "acao_desconhecida" }});
    }})()
    """
    ok, val, err = _eval_js_via_ws(str(target["webSocketDebuggerUrl"]), js, timeout=3.0)
    if not ok or not val:
        res = CdpActionResult(False, f"video_{action}", err or "falha_js_cdp", "")
        _record_cdp(f"video_{action}", False, endpoint, res.detail)
        return res

    import json
    try:
        data = json.loads(str(val))
    except Exception:
        data = {"ok": False, "reason": "resposta_invalida"}

    is_ok = bool(data.get("ok"))
    reason = str(data.get("reason") or "")
    res = CdpActionResult(is_ok, f"video_{action}", reason, "")
    _record_cdp(f"video_{action}", is_ok, endpoint, reason)
    return res
def focus_cdp_tab(query: str = "", index: int | None = None, timeout: float = 2.5) -> CdpActionResult:
    """Ativa/foca uma aba do Chrome via CDP por índice (1-based) ou título/URL."""
    endpoint = _cdp_base_url()
    tabs = [t for t in list_cdp_tabs(timeout=timeout) if t.get("type") == "page"]
    if not tabs:
        res = CdpActionResult(False, "focus_tab", "nenhuma_aba_cdp", "")
        _record_cdp("focus_tab", False, endpoint, res.detail)
        return res

    target = None
    if index is not None:
        if 1 <= index <= len(tabs):
            target = tabs[index - 1]
        else:
            res = CdpActionResult(False, "focus_tab", f"indice_fora_do_intervalo(1..{len(tabs)})", "")
            _record_cdp("focus_tab", False, endpoint, res.detail)
            return res
    else:
        q = (query or "").strip().lower()
        if q:
            for t in tabs:
                title = str(t.get("title") or "").lower()
                url = str(t.get("url") or "").lower()
                if q in title or q in url:
                    target = t
                    break
        if target is None:
            res = CdpActionResult(False, "focus_tab", "aba_nao_encontrada", "")
            _record_cdp("focus_tab", False, endpoint, res.detail)
            return res

    tab_id = str(target.get("id") or "").strip()
    if not tab_id:
        res = CdpActionResult(False, "focus_tab", "sem_id_aba", "")
        _record_cdp("focus_tab", False, endpoint, res.detail)
        return res

    activate_url = f"{endpoint}/json/activate/{urllib.parse.quote(tab_id, safe='')}"
    try:
        with urllib.request.urlopen(activate_url, timeout=timeout) as resp:
            _ = resp.read()
        title_label = str(target.get("title") or target.get("url") or tab_id).strip()
        res = CdpActionResult(True, "focus_tab", "ok", title_label)
        _record_cdp("focus_tab", True, endpoint, title_label[:80])
        return res
    except Exception as exc:
        res = CdpActionResult(False, "focus_tab", f"falha_activate:{exc}", "")
        _record_cdp("focus_tab", False, endpoint, res.detail)
        return res
def close_active_cdp_tab(timeout: float = 2.5) -> CdpActionResult:
    """Fecha a aba ativa/principal do Chrome via CDP (/json/close/<id>)."""
    endpoint = _cdp_base_url()
    tabs = [t for t in list_cdp_tabs(timeout=timeout) if t.get("type") == "page"]
    if not tabs:
        res = CdpActionResult(False, "close_tab", "nenhuma_aba_cdp", "")
        _record_cdp("close_tab", False, endpoint, res.detail)
        return res

    target = tabs[0]
    tab_id = str(target.get("id") or "").strip()
    if not tab_id:
        res = CdpActionResult(False, "close_tab", "sem_id_aba", "")
        _record_cdp("close_tab", False, endpoint, res.detail)
        return res

    close_url = f"{endpoint}/json/close/{urllib.parse.quote(tab_id, safe='')}"
    try:
        with urllib.request.urlopen(close_url, timeout=timeout) as resp:
            _ = resp.read()
        title_label = str(target.get("title") or target.get("url") or tab_id).strip()
        res = CdpActionResult(True, "close_tab", "ok", title_label)
        _record_cdp("close_tab", True, endpoint, title_label[:80])
        return res
    except Exception as exc:
        res = CdpActionResult(False, "close_tab", f"falha_close:{exc}", "")
        _record_cdp("close_tab", False, endpoint, res.detail)
        return res

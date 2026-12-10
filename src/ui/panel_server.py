from __future__ import annotations

import base64
import json
import mimetypes
import shutil
import subprocess
import tempfile
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from src.ui.animations_2d import ANIMATIONS_2D, Animation2DManager
from src.voice.runner import SayuriRuntime
from src.voice.wake_word import is_voice_command_decisive, strip_wake_word


import re

_TS_PREFIX_RE = re.compile(
    r"^(?:\[\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}\]\s*)?"
    r"(?:Sayuri\s*(?:\([^)]*\))?\s*:\s*)+",
    flags=re.IGNORECASE,
)


def _enforce_sayuri_female_ptbr(text: str) -> str:
    """Garante concordância de gênero feminina absoluta para auto-referências da Sayuri em pt-BR."""
    import re as _re
    if not text:
        return text
    replacements = [
        (r"\bsou\s+gostoso\b", "sou gostosa"),
        (r"\b[ée]\s+gostoso\b", "é gostosa"),
        (r"\bfico\s+gostoso\b", "fico gostosa"),
        (r"\bt[oô]\s+gostoso\b", "tô gostosa"),
        (r"\bestou\s+gostoso\b", "estou gostosa"),
        (r"\bestou\s+pronto\b", "estou pronta"),
        (r"\bt[oô]\s+pronto\b", "tô pronta"),
        (r"\bfico\s+pronto\b", "fico pronta"),
        (r"\bobrigado\b", "obrigada"),
        (r"\bsozinho\b", "sozinha"),
        (r"\bcansado\b", "cansada"),
        (r"\banimado\b", "animada"),
        (r"\batento\b", "atenta"),
        (r"\bfofo\b", "fofa"),
        (r"\blindo\b", "linda"),
        (r"\bbonito\b", "bonita"),
        (r"\bmaravilhoso\b", "maravilhosa"),
        (r"\bperfeito\b", "perfeita"),
        (r"\bcurioso\b", "curiosa"),
        (r"\bseguro\b", "segura"),
        (r"\btranquilo\b", "tranquila"),
        (r"\btranqüilo\b", "tranquila"),
        (r"\bsatisfeito\b", "satisfeita"),
        (r"\bchateado\b", "chateada"),
        (r"\bbravo\b", "brava"),
        (r"\bciumento\b", "ciumenta"),
        (r"\bprovocante\b", "provocante"),
    ]
    out = text
    for pat, rep in replacements:
        def _sub(m, _rep=rep):
            matched = m.group(0)
            if matched and matched[0].isupper():
                return _rep[0].upper() + _rep[1:]
            return _rep
        out = _re.sub(pat, _sub, out, flags=_re.IGNORECASE)
    return out


def _clean_sayuri_display_text(raw: str) -> str:
    """Remove timestamps, prefixos 'Sayuri (emoção):' e normaliza gênero feminino da fala."""
    import re as _re
    txt = (raw or "").strip()
    if not txt:
        return ""
    txt = _re.sub(r"^\s*\[\d{4}-\d{2}-\d{2}[\sT]\d{2}:\d{2}(?::\d{2})?\]\s*", "", txt)
    m = _re.search(r"(?:^|\s)Sayuri\s*(?:\([^)]*\))?\s*:\s*(.+)$", txt, flags=_re.IGNORECASE | _re.DOTALL)
    if m:
        txt = m.group(1).strip()
    else:
        txt = _re.sub(r"^\s*Sayuri\s*(?:\([^)]*\))?\s*:\s*", "", txt, flags=_re.IGNORECASE).strip()
    txt = _re.sub(r"\[\d{4}-\d{2}-\d{2}[\sT]\d{2}:\d{2}(?::\d{2})?\]\s*Sayuri\s*(?:\([^)]*\))?\s*:\s*", "", txt, flags=_re.IGNORECASE)
    txt = _enforce_sayuri_female_ptbr(txt)
    return txt.strip()


def _clean_text_for_speech(raw: str) -> str:
    """Extrai apenas a fala da Sayuri (sem mensagem do usuário, timestamp ou emojis)."""
    txt = (raw or "").strip()
    if not txt:
        return ""
    # Se houver marcador 'Sayuri (...):', pega o que vem depois dele
    m = re.search(r"Sayuri\s*(?:\([^)]*\))?\s*:\s*(.+)$", txt, flags=re.IGNORECASE | re.DOTALL)
    if m:
        txt = m.group(1).strip()
    else:
        txt = _TS_PREFIX_RE.sub("", txt).strip()
    # Remove linhas soltas que pareçam eco da fala do usuário
    lines = [
        ln.strip()
        for ln in txt.splitlines()
        if ln.strip() and not re.match(r"^(?:Juscelino|Usuário|User)\s*:", ln.strip(), flags=re.IGNORECASE)
    ]
    txt = " ".join(lines)
    txt = re.sub(
        r"[^\w\sÀ-ÿ.,!?;:()\-—/'’“”]",
        " ",
        txt,
        flags=re.UNICODE,
    )
    txt = re.sub(r"\s+", " ", txt).strip()
    txt = _enforce_sayuri_female_ptbr(txt)
    return txt

def _synthesize_speech_media(text: str, out_mp3: Path) -> tuple[bool, str]:
    """Gera áudio MP3 via edge-tts (FranciscaNeural) para o player do painel."""
    clean = (text or "").strip()
    if not clean:
        return False, ""
    edge_bin = shutil.which("edge-tts") or "/home/juscelino-barros/IASayuri/.venv/bin/edge-tts"
    if edge_bin and Path(edge_bin).exists():
        try:
            import os
            res = subprocess.run(
                [
                    edge_bin,
                    "--voice",
                    os.getenv("SAYURI_EDGE_VOICE", "pt-BR-FranciscaNeural"),
                    f"--pitch={os.getenv('SAYURI_EDGE_PITCH', '+34Hz')}",
                    f"--rate={os.getenv('SAYURI_EDGE_RATE', '-23%')}",
                    f"--volume={os.getenv('SAYURI_EDGE_VOLUME', '+0%')}",
                    "--text",
                    clean,
                    "--write-media",
                    str(out_mp3),
                ],
                capture_output=True,
                text=True,
                timeout=25,
            )
            if res.returncode == 0 and out_mp3.exists() and out_mp3.stat().st_size > 0:
                return True, "audio/mpeg"
            print(
                f"[SayuriV3 Panel TTS aviso] rc={res.returncode} stderr={(res.stderr or '').strip()}",
                flush=True,
            )
        except Exception as exc:
            print(f"[SayuriV3 Panel TTS erro] {exc}", flush=True)
    else:
        print(f"[SayuriV3 Panel TTS aviso] edge-tts não encontrado em {edge_bin}", flush=True)
    return False, ""


HTML_TEMPLATE = """<!doctype html>
<html lang="pt-BR">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Sayuri V3 — Painel, Voz, Anexos & Avatares 2D</title>
  <style>
    :root {
      --bg: #11111b;
      --card: #181825;
      --card2: #1e1e2e;
      --text: #cdd6f4;
      --muted: #a6adc8;
      --accent: #cba6f7;
      --border: #313244;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: system-ui, -apple-system, sans-serif;
      background: var(--bg);
      color: var(--text);
      display: grid;
      grid-template-columns: 360px 1fr;
      min-height: 100vh;
    }
    .sidebar {
      background: var(--card);
      border-right: 1px solid var(--border);
      padding: 16px;
      display: flex;
      flex-direction: column;
      gap: 14px;
    }
    .stage {
      background: var(--card2);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 12px;
      display: flex;
      flex-direction: column;
      align-items: center;
      gap: 8px;
      position: relative;
    }
    .avatar-wrap {
      position: relative;
      width: 220px;
      height: 220px;
      border-radius: 10px;
      overflow: hidden;
      background: #11111b;
      display: flex;
      align-items: center;
      justify-content: center;
    }
    .avatar-wrap img.avatar-png {
      width: 100%;
      height: 100%;
      object-fit: cover;
      display: none;
    }
    canvas {
      position: absolute;
      inset: 0;
      width: 220px;
      height: 220px;
    }
    .avatar-wrap.floating-mode {
      position: fixed;
      right: 24px;
      bottom: 24px;
      width: 300px;
      height: 380px;
      z-index: 9999;
      resize: both;
      overflow: hidden;
      box-shadow: 0 14px 36px rgba(0, 0, 0, 0.55);
      border: 1px solid #89b4fa;
      cursor: move;
    }
    select, button, input, textarea {
      font: inherit;
      color: var(--text);
      background: var(--card2);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 8px 10px;
    }
    button {
      cursor: pointer;
      background: var(--accent);
      color: #11111b;
      font-weight: 600;
      border: none;
    }
    button.secondary {
      background: var(--card2);
      color: var(--text);
      border: 1px solid var(--border);
    }
    .chat-col {
      display: flex;
      flex-direction: column;
      height: 100vh;
      padding: 16px;
      gap: 12px;
    }
    .topbar {
      display: flex;
      justify-content: space-between;
      align-items: center;
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 10px 14px;
      gap: 8px;
      flex-wrap: wrap;
    }
    .messages {
      flex: 1;
      overflow-y: auto;
      display: flex;
      flex-direction: column;
      gap: 10px;
      padding-right: 4px;
    }
    .msg {
      max-width: 78%;
      padding: 10px 14px;
      border-radius: 12px;
      line-height: 1.45;
      white-space: pre-wrap;
    }
    .msg.user { align-self: flex-end; background: #313244; }
    .msg.sayuri { align-self: flex-start; background: var(--card); border: 1px solid var(--border); }
    .msg img.chat-img {
      display: block;
      max-width: 260px;
      max-height: 220px;
      border-radius: 8px;
      margin-top: 8px;
      border: 1px solid var(--border);
    }
    .msg audio {
      display: none;
      margin-top: 8px;
      max-width: 100%;
      height: 32px;
    }
    .meta { font-size: 12px; color: var(--muted); margin-top: 4px; }
    .composer {
      display: flex;
      flex-direction: column;
      gap: 8px;
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 12px;
    }
    .row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
    textarea { flex: 1; min-height: 54px; resize: vertical; }
  </style>
  <script type="importmap">
    {
      "imports": {
        "three": "/avatar3d/vendor/three/three.module.js",
        "three/addons/": "/avatar3d/vendor/three/examples/jsm/"
      }
    }
  </script>
</head>
<body>
  <aside class="sidebar">
    <div>
      <strong>Sayuri V3 — Avatar & Voz</strong>
      <div class="meta" id="statusLine">Modo: local · Emoção: neutra · Voz: decisiva</div>
    </div>
    <div class="stage">
      <div class="avatar-wrap">
        <img id="avatarPng" class="avatar-png" alt="Avatar Sayuri" />
        <canvas id="avatarCanvas" width="220" height="220"></canvas>
        <div id="avatar3dMount" style="position:absolute;inset:0;display:none;z-index:3;"></div>
      </div>
      <div class="row" style="width:100%;justify-content:space-between;gap:6px;">
        <label class="row meta" style="cursor:pointer;">
          <input type="checkbox" id="use3dStage" checked /> Cena 3D Modular
        </label>
        <select id="outfitSelect" style="max-width:125px;font-size:12px;">
          <option value="base_only">Corpo Base (Núcleo)</option>
        </select>
      </div>
      <div id="animTitle">Respiração Base</div>
      <div class="row" style="width:100%;justify-content:space-between;gap:6px;">
        <button type="button" id="toggleFloatAvatarBtn" style="font-size:12px;padding:4px 8px;">Flutuar na tela</button>
        <select id="framingSelect3d" style="font-size:12px;padding:4px 6px;">
          <option value="full">Corpo 1,70m</option>
          <option value="bust">Busto / Rosto</option>
          <option value="1.35">Zoom 1.35x</option>
          <option value="0.75">Afastar 0.75x</option>
        </select>
      </div>
      <div class="row" style="width:100%;align-items:center;gap:6px;">
        <span class="meta">Tamanho:</span>
        <input type="range" id="avatarSizeRange" min="180" max="620" value="220" step="10" style="flex:1;" />
        <span class="meta" id="avatarSizeLabel">220px</span>
      </div>
    </div>
<button type="button" class="secondary" id="voicePriorityBtn">Voz Decisiva: ATIVA</button>
  </aside>

  <main class="chat-col">
    <div class="topbar">
      <strong>Chat, Imagens, Anexos & Áudio — Sayuri V3</strong>
      <div class="row">
        <label for="modeSelect" class="meta">Modo:</label>
        <select id="modeSelect">
          <option value="aberto" selected>aberto (GenAI)</option>
          <option value="local">local (Qwen3 8B)</option>
        </select>
        <label class="row meta" style="cursor:pointer;">
          <input type="checkbox" id="autoAudio" checked /> Áudio na resposta
        </label>
      </div>
    </div>

    <div class="messages" id="messages"></div>

    <form class="composer" id="chatForm">
      <div class="row">
        <input type="file" id="fileInput" multiple />
        <span class="meta" id="attachInfo">Nenhum anexo</span>
      </div>
      <div class="row">
        <textarea id="promptInput" placeholder="Fale ou digite... (ex.: Sayuri, o que você acha dessa imagem?)"></textarea>
        <button type="submit">Enviar</button>
      </div>
    </form>
  </main>

  <script>
    const ANIMS = __ANIMS_JSON__;
    let currentAnim = ANIMS[0];
    let currentEmotion = "neutra";
    let voiceDecisive = true;
    let phase = 0;

    const canvas = document.getElementById("avatarCanvas");
    const ctx = canvas.getContext("2d");
    const avatarPng = document.getElementById("avatarPng");
    const useLegacyPng = document.getElementById("useLegacyPng");
    const voicePriorityBtn = document.getElementById("voicePriorityBtn");
    const autoAudio = document.getElementById("autoAudio");
    const animSelect = document.getElementById("animSelect");
    const animTitle = document.getElementById("animTitle");
    const modeSelect = document.getElementById("modeSelect");
      if (modeSelect && !modeSelect.value) modeSelect.value = "aberto";
    const statusLine = document.getElementById("statusLine");
    const messagesEl = document.getElementById("messages");
    const fileInput = document.getElementById("fileInput");
    const attachInfo = document.getElementById("attachInfo");
    const promptInput = document.getElementById("promptInput");

    let poseTimer = null;
    let poseIdx = 0;

    function triggerPoseFlash() {
      avatarPng.style.filter = "brightness(1.22) drop-shadow(0 0 10px rgba(245, 194, 231, 0.45))";
      setTimeout(() => {
        avatarPng.style.filter = "";
      }, 220);
    }

    function getPoseSequenceForAnim(anim, emo) {
      const seq = Array.isArray(anim.pose_files) && anim.pose_files.length ? [...anim.pose_files] : [];
      if (anim.anim_id === "falar_onda") {
        const emoPose = {
          neutra: "17_parada.png",
          charmosa: "05_seduzindo.png",
          manhosa: "19_carente.png",
          determinada: "07_focada_olhar_fixo.png",
        }[emo] || "17_parada.png";
        return ["23_falando.png", emoPose, "23_falando.png", "22_feliz.png"];
      }
      if (!seq.length && anim.asset_rel) {
        seq.push(anim.asset_rel);
      }
      return seq;
    }

    function setCurrentPoseFile(fname) {
      if (!fname) return;
      const targetSrc = `/assets/poses/${encodeURIComponent(fname)}`;
      if (!avatarPng.src.endsWith(targetSrc)) {
        avatarPng.src = targetSrc;
      }
      avatarPng.style.display = "block";
      canvas.style.opacity = "0.18";
    }

    function refreshAvatarLayer(shouldFlash = false) {
      const emo = currentEmotion || currentAnim.emocao || "neutra";
      if (poseTimer) {
        clearInterval(poseTimer);
        poseTimer = null;
      }
      poseIdx = 0;

      if (!useLegacyPng || !useLegacyPng.checked) {
        avatarPng.style.display = "none";
        canvas.style.opacity = "1";
        return;
      }

      const seq = getPoseSequenceForAnim(currentAnim, emo);
      if (seq.length) {
        setCurrentPoseFile(seq[0]);
        if (shouldFlash) triggerPoseFlash();
        if (seq.length > 1) {
          const intervalMs = Math.max(260, Number(currentAnim.step_ms) || 550);
          poseTimer = setInterval(() => {
            poseIdx = (poseIdx + 1) % seq.length;
            setCurrentPoseFile(seq[poseIdx]);
          }, intervalMs);
        }
        return;
      }

      avatarPng.src = `/api/avatar/${encodeURIComponent(emo)}?t=${Date.now()}`;
      avatarPng.style.display = "block";
      canvas.style.opacity = "0.28";
      if (shouldFlash) triggerPoseFlash();
    }

    avatarPng.addEventListener("error", () => {
      if (poseTimer) {
        clearInterval(poseTimer);
        poseTimer = null;
      }
      avatarPng.style.display = "none";
      canvas.style.opacity = "1";
    });

    if (useLegacyPng) useLegacyPng.addEventListener("change", () => refreshAvatarLayer(true));

    voicePriorityBtn.addEventListener("click", () => {
      voiceDecisive = !voiceDecisive;
      voicePriorityBtn.textContent = `Voz Decisiva: ${voiceDecisive ? "ATIVA" : "PAUSADA"}`;
      updateStatus(modeSelect.value, currentEmotion);
    });

    function applyAnim(id, emotionOverride = null) {
      const found = ANIMS.find(a => a.anim_id === id) || ANIMS[0];
      const changed = !currentAnim || currentAnim.anim_id !== found.anim_id || Boolean(emotionOverride);
      currentAnim = found;
      if (emotionOverride) currentEmotion = emotionOverride;
      if (animSelect) animSelect.value = found.anim_id;
      animTitle.textContent = `${found.label} (${currentEmotion})`;
      refreshAvatarLayer(changed);
    }
modeSelect.addEventListener("change", async () => {
      const res = await fetch("/api/mode", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({mode: modeSelect.value})
      });
      const data = await res.json();
      updateStatus(data.mode, data.emocao || currentEmotion);
    });

    fileInput.addEventListener("change", () => {
      const names = [...fileInput.files].map(f => f.name);
      attachInfo.textContent = names.length ? `Anexos: ${names.join(", ")}` : "Nenhum anexo";
    });

    function updateStatus(mode, emocao) {
      currentEmotion = emocao || "neutra";
      const vTag = voiceDecisive ? "Voz: decisiva" : "Voz: padrão";
      statusLine.textContent = `Modo: ${mode} · Emoção: ${currentEmotion} · ${vTag}`;
    }

    function sanitizeSayuriTextClient(text) {
      let t = String(text || "").trim();
      if (!t) return "";
      t = t.replace(/\*\*\*[\s\S]*?\*\*\*/g, " ");
      t = t.replace(/\*\*\*/g, " ");
      t = t.replace(/^\s*\[\d{4}-\d{2}-\d{2}[\sT]\d{2}:\d{2}(?::\d{2})?\]\s*/g, "");
      const m = t.match(/(?:^|\s)sayuri\s*(?:\([^)]*\))?\s*:\s*([\s\S]+)$/i);
      if (m) {
        t = m[1].trim();
      } else {
        t = t.replace(/^\s*sayuri\s*(?:\([^)]*\))?\s*:\s*/i, "").trim();
      }
      t = t.replace(/\[\d{4}-\d{2}-\d{2}[\sT]\d{2}:\d{2}(?::\d{2})?\]\s*sayuri\s*(?:\([^)]*\))?\s*:\s*/gi, "");
      const femMap = [
        [/\bsou\s+gostoso\b/gi, "sou gostosa"],
        [/\b[ée]\s+gostoso\b/gi, "é gostosa"],
        [/\bfico\s+gostoso\b/gi, "fico gostosa"],
        [/\bt[oô]\s+gostoso\b/gi, "tô gostosa"],
        [/\bestou\s+gostoso\b/gi, "estou gostosa"],
        [/\bestou\s+pronto\b/gi, "estou pronta"],
        [/\bt[oô]\s+pronto\b/gi, "tô pronta"],
        [/\bfico\s+pronto\b/gi, "fico pronta"],
        [/\bobrigado\b/gi, "obrigada"],
        [/\bsozinho\b/gi, "sozinha"],
        [/\bcansado\b/gi, "cansada"],
        [/\banimado\b/gi, "animada"],
        [/\batento\b/gi, "atenta"],
        [/\bfofo\b/gi, "fofa"],
        [/\blindo\b/gi, "linda"],
        [/\bbonito\b/gi, "bonita"],
        [/\bmaravilhoso\b/gi, "maravilhosa"],
        [/\bperfeito\b/gi, "perfeita"],
        [/\bcurioso\b/gi, "curiosa"],
        [/\bseguro\b/gi, "segura"],
        [/\btranquilo\b/gi, "tranquila"],
        [/\bsatisfeito\b/gi, "satisfeita"],
        [/\bchateado\b/gi, "chateada"],
        [/\bbravo\b/gi, "brava"],
        [/\bciumento\b/gi, "ciumenta"]
      ];
      for (const [rx, rep] of femMap) {
        t = t.replace(rx, (match) => {
          if (match && match[0] === match[0].toUpperCase() && match[0] !== match[0].toLowerCase()) {
            return rep.charAt(0).toUpperCase() + rep.slice(1);
          }
          return rep;
        });
      }
      return t.trim();
    }

    function canonicalVisualText(text) {
      return sanitizeSayuriTextClient(text)
        .toLowerCase()
        .replace(/^\s*sayuri\s*[,:\-–—]*\s*/i, "")
        .replace(/[.!?;:…]+$/g, "")
        .replace(/\s+/g, " ")
        .trim();
    }

    function addMsg(role, text, meta = "", imageDataUrls = [], audioDataUrl = "") {
      if (role === "sayuri") {
        text = sanitizeSayuriTextClient(text);
      }
      const canon = canonicalVisualText(text);
      if (canon && (!imageDataUrls || imageDataUrls.length === 0)) {
        const existingMsgs = messagesEl.querySelectorAll(`.msg.${role}`);
        for (let i = existingMsgs.length - 1; i >= Math.max(0, existingMsgs.length - 6); i--) {
          const prevDiv = existingMsgs[i];
          const metaEl = prevDiv.querySelector(".meta");
          const prevText = (prevDiv.childNodes[0] && prevDiv.childNodes[0].nodeType === Node.TEXT_NODE)
            ? prevDiv.childNodes[0].textContent
            : prevDiv.textContent.replace(metaEl ? metaEl.textContent : "", "");
          if (canonicalVisualText(prevText) === canon) {
            if (audioDataUrl && autoAudio && autoAudio.checked) {
              const dupAud = document.createElement("audio");
              dupAud.preload = "auto";
              dupAud.autoplay = true;
              dupAud.style.display = "none";
              dupAud.src = audioDataUrl;
              document.body.appendChild(dupAud);
              dupAud.play().catch(() => {});
              dupAud.addEventListener("ended", () => dupAud.remove(), { once: true });
            }
            return;
          }
        }
      }
      const div = document.createElement("div");
      div.className = `msg ${role}`;
      div.textContent = text;
      for (const imgUrl of imageDataUrls) {
        const img = document.createElement("img");
        img.className = "chat-img";
        img.src = imgUrl;
        img.alt = "Imagem anexada";
        div.appendChild(img);
      }
      window.__sayuriTempAudios = window.__sayuriTempAudios || [];
      if (!window.__sayuriTempAudioCleanupBound) {
        window.__sayuriTempAudioCleanupBound = true;
        const cleanupTempAudios = () => {
          const list = window.__sayuriTempAudios || [];
          while (list.length > 0) {
            const item = list.pop();
            try {
              item.pause();
              item.removeAttribute("src");
              item.load();
            } catch (_e) {}
          }
        };
        window.addEventListener("pagehide", cleanupTempAudios);
        window.addEventListener("beforeunload", cleanupTempAudios);
      }

      if (audioDataUrl && autoAudio.checked) {
        window.__sayuriPendingAudios = window.__sayuriPendingAudios || [];
        for (const prevAud of [...(window.__sayuriTempAudios || [])]) {
          try {
            prevAud.pause();
            prevAud.removeAttribute("src");
            prevAud.load();
            if (prevAud.parentNode) prevAud.parentNode.removeChild(prevAud);
          } catch (_e) {}
        }
        window.__sayuriTempAudios = [];

        const tempAud = document.createElement("audio");
        tempAud.preload = "auto";
        tempAud.autoplay = true;
        tempAud.volume = 1.0;
        tempAud.style.display = "none";
        tempAud.src = audioDataUrl;
        document.body.appendChild(tempAud);
        window.__sayuriTempAudios.push(tempAud);

        let playedOk = false;

        const releaseAudio = () => {
          const idx = window.__sayuriTempAudios.indexOf(tempAud);
          if (idx !== -1) window.__sayuriTempAudios.splice(idx, 1);
          const pidx = window.__sayuriPendingAudios.indexOf(triggerPlay);
          if (pidx !== -1) window.__sayuriPendingAudios.splice(pidx, 1);
          try {
            tempAud.pause();
            tempAud.removeAttribute("src");
            tempAud.load();
            if (tempAud.parentNode) tempAud.parentNode.removeChild(tempAud);
          } catch (_e) {}
        };

        const triggerPlay = () => {
          if (playedOk) return Promise.resolve();
          try {
            if (!tempAud.getAttribute("src")) {
              tempAud.src = audioDataUrl;
            }
            const p = tempAud.play();
            if (p && typeof p.then === "function") {
              return p.then(() => {
                playedOk = true;
                const pidx = window.__sayuriPendingAudios.indexOf(triggerPlay);
                if (pidx !== -1) window.__sayuriPendingAudios.splice(pidx, 1);
              }).catch(() => {
                if (!playedOk && !window.__sayuriPendingAudios.includes(triggerPlay)) {
                  window.__sayuriPendingAudios.push(triggerPlay);
                }
              });
            }
          } catch (_e) {
            if (!playedOk && !window.__sayuriPendingAudios.includes(triggerPlay)) {
              window.__sayuriPendingAudios.push(triggerPlay);
            }
          }
          return Promise.resolve();
        };

        tempAud.addEventListener("canplay", () => {
          if (!playedOk) {
            triggerPlay();
          }
        }, { once: true });
        tempAud.addEventListener("error", () => {
          releaseAudio();
        });
        tempAud.addEventListener("ended", releaseAudio);
        triggerPlay();

        if (!window.__sayuriUnlockListenersBound) {
          window.__sayuriUnlockListenersBound = true;
          const flushPendingAudios = () => {
            const queue = [...(window.__sayuriPendingAudios || [])];
            window.__sayuriPendingAudios = [];
            for (const fn of queue) {
              try {
                const res = fn();
                if (res && typeof res.catch === "function") {
                  res.catch(() => {});
                }
              } catch (_e) {}
            }
          };
          window.addEventListener("pointerdown", flushPendingAudios, { passive: true });
          window.addEventListener("keydown", flushPendingAudios, { passive: true });
          window.addEventListener("focus", flushPendingAudios, { passive: true });
        }
      }
      if (meta) {
        const m = document.createElement("div");
        m.className = "meta";
        m.textContent = meta;
        div.appendChild(m);
      }
      messagesEl.appendChild(div);
      messagesEl.scrollTop = messagesEl.scrollHeight;
    }

    const seenHistoryKeys = new Set();
    let historySyncInFlight = false;
    let sessionBaselineTs = null;

    function formatNowTs() {
      const d = new Date();
      const pad = (n) => String(n).padStart(2, "0");
      return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
    }

    function registerSeenMsg(role, text) {
      const clean = (text || "").trim();
      if (!clean) return;
      seenHistoryKeys.add(`${role}|${clean}`);
    }

    async function syncHistoryFromFile() {
      if (historySyncInFlight) return;
      historySyncInFlight = true;
      try {
        const res = await fetch("/api/history?limit=60", { cache: "no-store" });
        if (!res.ok) return;
        const data = await res.json();
        const list = Array.isArray(data.entries) ? data.entries : [];
        if (sessionBaselineTs === null) {
          const lastTs = list.length > 0 ? (list[list.length - 1].ts || "") : "";
          sessionBaselineTs = lastTs || formatNowTs();
          for (const item of list) {
            const role = item.role === "user" ? "user" : "sayuri";
            const txt = (item.text || "").trim();
            if (txt) seenHistoryKeys.add(`${role}|${txt}`);
          }
          return;
        }
        for (const item of list) {
          const ts = (item.ts || "").trim();
          if (ts && sessionBaselineTs && ts < sessionBaselineTs) continue;
          const role = item.role === "user" ? "user" : "sayuri";
          const txt = (item.text || "").trim();
          if (!txt) continue;
          const sig = `${role}|${txt}`;
          if (seenHistoryKeys.has(sig)) continue;
          seenHistoryKeys.add(sig);
          const meta = role === "sayuri"
            ? `${ts || ""} · emo: ${item.emocao || "neutra"} · ao vivo`
            : `${ts || ""} · ao vivo`;
          addMsg(role, txt, meta, [], "");
        }
      } catch (_e) {
      } finally {
        historySyncInFlight = false;
      }
    }

    function startFreshChatView() {
      messagesEl.innerHTML = "";
      seenHistoryKeys.clear();
      sessionBaselineTs = formatNowTs();
  
    function isChatActiveOnScreen() {
      return document.visibilityState === "visible" && !document.hidden && document.hasFocus();
    }

    async function sendChatPresence() {
      try {
        await fetch("/api/ui-presence", {
          method: "POST",
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify({ active: isChatActiveOnScreen(), ts: Date.now() }),
          keepalive: true,
        });
      } catch (_e) {}
    }

    ["visibilitychange", "focus", "blur", "pagehide"].forEach((ev) => {
      window.addEventListener(ev, sendChatPresence);
    });
    sendChatPresence();
    setInterval(sendChatPresence, 1000);

    syncHistoryFromFile();
    }

    async function readFiles(files) {
      const out = [];
      for (const f of files) {
        const isImage = f.type.startsWith("image/") || /\.(png|jpe?g|webp|gif)$/i.test(f.name);
        const isText = !isImage && (f.type.startsWith("text/") || /\\.(py|md|json|txt|csv|log|sh|yaml|yml|html|js|css)$/i.test(f.name));
        if (isImage) {
          const dataUrl = await new Promise((resolve) => {
            const reader = new FileReader();
            reader.onload = () => resolve(reader.result);
            reader.readAsDataURL(f);
          });
          out.push({name: f.name, size: f.size, is_image: true, data_url: dataUrl});
        } else if (isText && f.size < 200000) {
          out.push({name: f.name, size: f.size, content: await f.text()});
        } else {
          const buf = await f.arrayBuffer();
          const bytes = new Uint8Array(buf.slice(0, 4096));
          let bin = "";
          for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
          out.push({name: f.name, size: f.size, b64_preview: btoa(bin)});
        }
      }
      return out;
    }

    const chatForm = document.getElementById("chatForm");
    const promptInputEl = document.getElementById("promptInput");
    const listContainer = (typeof chatBox !== "undefined" && chatBox) ? chatBox : messagesEl;

    if (promptInputEl && chatForm) {
      promptInputEl.addEventListener("keydown", (ev) => {
        if (ev.key === "Enter" && !ev.shiftKey && !ev.isComposing) {
          ev.preventDefault();
          if (typeof chatForm.requestSubmit === "function") {
            chatForm.requestSubmit();
          } else {
            chatForm.dispatchEvent(new Event("submit", { cancelable: true }));
          }
        }
      });
    }

    chatForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const inputEl = promptInputEl || document.getElementById("promptInput");
      const sendBtn = document.querySelector("#chatForm button[type='submit']");
      if (sendBtn && sendBtn.disabled) return;

      const text = (inputEl ? inputEl.value : "").trim();
      const attachments = await readFiles(fileInput.files);
      if (!text && !attachments.length) return;

      const imgs = attachments.filter(a => a.is_image && a.data_url).map(a => a.data_url);
      addMsg("user", text || "(enviou anexo)", attachments.length ? `Anexos: ${attachments.map(a => a.name).join(", ")}` : "", imgs);
      if (inputEl) {
        inputEl.value = "";
        inputEl.focus();
      }
      fileInput.value = "";
      attachInfo.textContent = "Nenhum anexo";

      if (sendBtn) sendBtn.disabled = true;
      const startTs = Date.now();
      const thinkingEl = document.createElement("div");
      thinkingEl.className = "msg sayuri";
      thinkingEl.id = "sayuriThinkingBubble";
      thinkingEl.innerHTML = `<div>Sayuri está pensando e escrevendo... <span id="thinkingElapsed">0s</span></div><div class="meta">status: gerando resposta local</div>`;
      if (listContainer) {
        listContainer.appendChild(thinkingEl);
        listContainer.scrollTop = listContainer.scrollHeight;
      }
      const elapsedTimer = setInterval(() => {
        const el = document.getElementById("thinkingElapsed");
        if (el) el.textContent = `${Math.floor((Date.now() - startTs) / 1000)}s`;
      }, 500);

      applyAnim("pensando_busca", currentEmotion);
      let res;
      try {
        res = await fetch("/api/chat", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({
          text,
          attachments,
          mode: modeSelect.value,
          want_audio: autoAudio.checked,
          voice_decisive: voiceDecisive,
          source: "chat_ui"
        })
      });
        const data = await res.json();
        const emo = data.emocao || "neutra";
        const styleLabel = data.visual_style || "gothic";
        if (typeof window.applyAvatarVisualFromChat === "function") {
          const chosenVisual = data.visual_style || data.avatar_model || styleLabel;
          window.applyAvatarVisualFromChat(chosenVisual, {
            emotion: emo,
            aiVisual3D: chosenVisual,
            promptText: text,
            replyText: data.text_to_speak || "",
            channel: voiceDecisive ? "voice" : "chat",
            modeUsed: data.mode_used || modeSelect.value || "local",
            hasOthers: Boolean(data.has_others || data.third_party_present || data.public_context),
          });
        }
        if (data.anim_id) applyAnim(data.anim_id, emo);
        updateStatus(data.mode_used || modeSelect.value, emo);
        registerSeenMsg("sayuri", data.text_to_speak || "");
        addMsg(
          "sayuri",
          data.text_to_speak || "",
          `emoção: ${emo} · modo: ${data.mode_used} · visual: ${styleLabel} · anim: ${data.anim_id}`,
          [],
          data.audio_data_url || ""
        );
      } catch (err) {
        addMsg("sayuri", `[Erro ao consultar o chat]: ${err}`, "status: erro na requisição");
      } finally {
        clearInterval(elapsedTimer);
        const bubble = document.getElementById("sayuriThinkingBubble");
        if (bubble) bubble.remove();
        if (sendBtn) sendBtn.disabled = false;
      }
    });

    function drawFrame() {
      phase += 0.04 * (currentAnim.fps / 12);
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      const cx = canvas.width / 2;
      const cy = canvas.height / 2 + Math.sin(phase) * 5;
      if (avatarPng && avatarPng.style.display !== "none") {
        avatarPng.style.transform = `translateY(${(Math.sin(phase) * 3).toFixed(2)}px) scale(${(1 + Math.sin(phase * 0.8) * 0.012).toFixed(4)})`;
      }
      const r = 52 + Math.sin(phase * 1.3) * 3;

      ctx.strokeStyle = currentAnim.accent;
      ctx.lineWidth = 4;
      ctx.beginPath();
      ctx.arc(cx, cy, r + 14 + Math.cos(phase * 2) * 4, 0, Math.PI * 2);
      ctx.stroke();

      if (!useLegacyPng || !useLegacyPng.checked || avatarPng.style.display === "none") {
        ctx.fillStyle = currentAnim.accent;
        ctx.beginPath();
        ctx.arc(cx, cy, r, 0, Math.PI * 2);
        ctx.fill();

        ctx.fillStyle = "#11111b";
        const blink = Math.abs(Math.sin(phase * 0.7)) < 0.06;
        if (blink) {
          ctx.fillRect(cx - 24, cy - 10, 14, 3);
          ctx.fillRect(cx + 10, cy - 10, 14, 3);
        } else {
          ctx.beginPath();
          ctx.arc(cx - 17, cy - 10, 5, 0, Math.PI * 2);
          ctx.arc(cx + 17, cy - 10, 5, 0, Math.PI * 2);
          ctx.fill();
        }

        ctx.strokeStyle = "#11111b";
        ctx.lineWidth = 3;
        ctx.beginPath();
        const mouthOpen = currentAnim.anim_id === "falar_onda" ? Math.abs(Math.sin(phase * 3)) * 12 + 2 : 6;
        ctx.arc(cx, cy + 10, mouthOpen * 0.6 + 6, 0.15 * Math.PI, 0.85 * Math.PI);
        ctx.stroke();
      }

      requestAnimationFrame(drawFrame);
    }
    refreshAvatarLayer();
    drawFrame();
    syncHistoryFromFile();
    setInterval(syncHistoryFromFile, 2500);
    (async () => {
      const mount3d = document.getElementById("avatar3dMount");
      const use3dStage = document.getElementById("use3dStage");
      const outfitSelect = document.getElementById("outfitSelect");
      if (!mount3d || !use3dStage) return;

      let stage3d = null;
      try {
        const mod = await import("/avatar3d/scene/sayuri_3d_stage.js");
        stage3d = new mod.Sayuri3DStage(mount3d, { wardrobeUrl: "/avatar3d/wardrobe/wardrobe.json" });
        stage3d.onVariantChange = (variantKey, mappedOutfitId) => {
          _currentVisualVariant = variantKey === "adulto" ? "adulto" : "gotic";
          if (outfitSelect && mappedOutfitId && outfitSelect.value !== mappedOutfitId) {
            const hasOption = Array.from(outfitSelect.options).some((opt) => opt.value === mappedOutfitId);
            if (hasOption) outfitSelect.value = mappedOutfitId;
          }
        };

        const resp = await fetch("/avatar3d/wardrobe/wardrobe.json", { cache: "no-store" });
        if (resp.ok && outfitSelect) {
          const wData = await resp.json();
          if (Array.isArray(wData.outfits) && wData.outfits.length) {
            outfitSelect.innerHTML = wData.outfits
              .map((o) => `<option value="${o.id}">${o.label}</option>`)
              .join("");
            outfitSelect.value = wData.default_outfit || wData.outfits[0].id;
            stage3d.setOutfit(outfitSelect.value);
          }
        }
      } catch (err) {
        console.warn("[Sayuri3D] Fallback 2D:", err);
        use3dStage.checked = false;
      }

      const avatarWrap = document.querySelector(".avatar-wrap");
      const toggleFloatBtn = document.getElementById("toggleFloatAvatarBtn");
      const framingSelect = document.getElementById("framingSelect3d");
      const sizeRange = document.getElementById("avatarSizeRange");
      const sizeLabel = document.getElementById("avatarSizeLabel");

      function applyAvatarSize(px) {
        const val = Math.max(160, Math.min(720, Number(px) || 220));
        if (avatarWrap) {
          avatarWrap.style.width = `${val}px`;
          avatarWrap.style.height = avatarWrap.classList.contains("floating-mode")
            ? `${Math.round(val * 1.25)}px`
            : `${val}px`;
        }
        if (sizeRange) sizeRange.value = String(val);
        if (sizeLabel) sizeLabel.textContent = `${val}px`;
        if (stage3d && typeof stage3d.resizeToContainer === "function") {
          requestAnimationFrame(() => stage3d.resizeToContainer());
        }
      }

      if (sizeRange) {
        sizeRange.addEventListener("input", () => applyAvatarSize(sizeRange.value));
      }

      if (framingSelect) {
        framingSelect.addEventListener("change", () => {
          if (stage3d && typeof stage3d.setFraming === "function") {
            stage3d.setFraming(framingSelect.value);
          }
        });
      }

      if (toggleFloatBtn && avatarWrap) {
        let dragging = false;
        let offsetX = 0;
        let offsetY = 0;

        toggleFloatBtn.addEventListener("click", () => {
          const isFloating = avatarWrap.classList.toggle("floating-mode");
          toggleFloatBtn.textContent = isFloating ? "Encaixar no painel" : "Flutuar na tela";
          const currentW = parseInt(sizeRange ? sizeRange.value : "220", 10) || 220;
          if (!isFloating) {
            avatarWrap.style.left = "";
            avatarWrap.style.top = "";
            avatarWrap.style.right = "";
            avatarWrap.style.bottom = "";
          }
          applyAvatarSize(isFloating ? Math.max(currentW, 280) : currentW);
        });

        avatarWrap.addEventListener("mousedown", (e) => {
          if (!avatarWrap.classList.contains("floating-mode")) return;
          if (e.target && e.target.tagName === "SELECT") return;
          dragging = true;
          const rect = avatarWrap.getBoundingClientRect();
          offsetX = e.clientX - rect.left;
          offsetY = e.clientY - rect.top;
          avatarWrap.style.right = "auto";
          avatarWrap.style.bottom = "auto";
          avatarWrap.style.left = `${rect.left}px`;
          avatarWrap.style.top = `${rect.top}px`;
        });

        window.addEventListener("mousemove", (e) => {
          if (!dragging) return;
          const maxX = Math.max(0, window.innerWidth - avatarWrap.offsetWidth);
          const maxY = Math.max(0, window.innerHeight - avatarWrap.offsetHeight);
          const nx = Math.max(0, Math.min(maxX, e.clientX - offsetX));
          const ny = Math.max(0, Math.min(maxY, e.clientY - offsetY));
          avatarWrap.style.left = `${nx}px`;
          avatarWrap.style.top = `${ny}px`;
        });

        window.addEventListener("mouseup", () => {
          if (!dragging) return;
          dragging = false;
          if (stage3d && typeof stage3d.resizeToContainer === "function") {
            stage3d.resizeToContainer();
          }
        });
      }

      function sync3dMode() {
        const active = Boolean(use3dStage.checked && stage3d);
        mount3d.style.display = active ? "block" : "none";
        if (active) {
          avatarPng.style.display = "none";
          canvas.style.opacity = "0";
          stage3d.setEmotion(currentEmotion);
          if (typeof stage3d.resizeToContainer === "function") {
            requestAnimationFrame(() => stage3d.resizeToContainer());
          }
        } else {
          refreshAvatarLayer(false);
        }
      }

      if (outfitSelect) {
        outfitSelect.addEventListener("change", () => {
          if (stage3d) stage3d.setOutfit(outfitSelect.value);
        });
      }
      use3dStage.addEventListener("change", sync3dMode);

      const origRefresh = refreshAvatarLayer;
      refreshAvatarLayer = function(shouldFlash = false) {
        origRefresh(shouldFlash);
        if (use3dStage.checked && stage3d) {
          avatarPng.style.display = "none";
          canvas.style.opacity = "0";
        }
      };

      const origUpdateStatus = updateStatus;
      updateStatus = function(mode, emocao) {
        origUpdateStatus(mode, emocao);
        if (stage3d) stage3d.setEmotion(currentEmotion);
      };

      const origApplyAnim = applyAnim;
      applyAnim = function(id, emotionOverride = null) {
        origApplyAnim(id, emotionOverride);
        if (stage3d) {
          stage3d.setEmotion(currentEmotion);
          stage3d.setSpeaking(id === "falar_onda");
        }
      };

      document.addEventListener("play", (ev) => {
        if (ev.target && ev.target.tagName === "AUDIO" && stage3d) {
          stage3d.attachAudioElement(ev.target);
          stage3d.setSpeaking(true);
        }
      }, true);

      document.addEventListener("ended", (ev) => {
        if (ev.target && ev.target.tagName === "AUDIO" && stage3d) {
          stage3d.setSpeaking(false);
          if (typeof stage3d.setPosture === "function" && stage3d.posture === "jumping") {
            stage3d.setPosture("standing", { intimate: false });
          }
        }
      }, true);

      let _lastIntimateVariantTs = 0;
      let _currentVisualVariant = "gotic";
      let _currentVisualPosture = "standing";

      window.syncVisual3DStateToBackend = async function(extra = {}) {
        try {
          const v = (stage3d && typeof stage3d.baseVariant === "string" && stage3d.baseVariant)
            ? stage3d.baseVariant
            : _currentVisualVariant;
          const normVariant = (String(v).toLowerCase().includes("adulto") || String(v).toLowerCase().includes("base"))
            ? "adulto"
            : "gotic";
          _currentVisualVariant = normVariant;
          if (extra.posture) {
            _currentVisualPosture = String(extra.posture);
          }
          await fetch("/api/visual_3d_state", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              variant: _currentVisualVariant,
              posture: _currentVisualPosture,
              intimate_allowed: Boolean(extra.intimateAllowed),
              source: extra.source || "panel_3d",
            }),
          });
        } catch (_err) {}
      };

      window.applyAvatarVisualFromChat = function(styleOrModel, meta = {}) {
        if (!stage3d || typeof stage3d.setBaseVariant !== "function") return;
        const raw = String(styleOrModel || "").toLowerCase();
        const explicitVariant =
          (raw.includes("base") || raw.includes("adulto") || raw.includes("mais_18")) && !raw.includes("gotic")
            ? "adulto"
            : "gotic";

        const combinedText = `${String(meta.promptText || "")} ${String(meta.replyText || "")}`.toLowerCase();
        const emo = String(meta.emotion || currentEmotion || "neutra").toLowerCase();
        const modeUsed = String(meta.modeUsed || modeSelect.value || "local").toLowerCase();

        // Nunca assume aparência intimista se houver terceiros/ambiente público ou contexto técnico/missão
        const thirdPartySignal =
          Boolean(meta.hasOthers) ||
          /\b(outras pessoas|tem gente|na sala|escola|aula|trabalho|reuniao|reunião|apresentacao|apresentação|publico|público|compartilhando tela|visita)\b/i.test(combinedText);
        const technicalOrMissionSignal =
          modeUsed.includes("mission") ||
          modeUsed.includes("code") ||
          /\b(modo missao|modo missão|rodar script|executar comando|debugar codigo|debugar código|revisar codigo|revisar código|corrigir bug)\b/i.test(combinedText);

        const intimateAllowed = !(thirdPartySignal || technicalOrMissionSignal);
        if (typeof stage3d.setContextAwareness === "function") {
          stage3d.setContextAwareness({
            hasOthers: thirdPartySignal,
            isTechnical: technicalOrMissionSignal,
            intimateAllowed,
          });
        }

        // Detecta comandos de aprendizagem e poses no texto da conversa
        const learnMatch = combinedText.match(/\b(?:aprenda|salva|salve|guarda|guarde)\s+(?:a\s+)?(?:pose|posi[cç][aã]o)\s+([a-z0-9_-]{2,24})\b/i);
        const recallMatch = combinedText.match(/\b(?:faz|fa[cç]a|entra|entre|vai|v[aá])\s+(?:na\s+|em\s+)?(?:pose|posi[cç][aã]o)\s+([a-z0-9_-]{2,24})\b/i);

        let targetPosture = null;
        if (/\b(quatro apoios|de quatro|quatro pernas|all.?fours)\b/i.test(combinedText)) {
          targetPosture = "all_fours";
        } else if (/\b(de costas|vira de costas|virada de costas|mostra as costas|turned.?back)\b/i.test(combinedText)) {
          targetPosture = "turned_back";
        } else if (/\b(dan[cç]a|dan[cç]ando|rebola|mexe o corpo|dancing)\b/i.test(combinedText)) {
          targetPosture = "dancing";
        } else if (/\b(pula|pulando|salta|saltando|jumping)\b/i.test(combinedText)) {
          targetPosture = "jumping";
        } else if (/\b(agacha|agachada|abaixa|abaixada|crouching)\b/i.test(combinedText)) {
          targetPosture = "crouching";
        } else if (/\b(senta|sentada|sitting)\b/i.test(combinedText)) {
          targetPosture = "sitting";
        } else if (/\b(levanta|em p[eé]|normal|standing)\b/i.test(combinedText)) {
          targetPosture = "standing";
        }

        if (thirdPartySignal || technicalOrMissionSignal) {
          _currentVisualVariant = "gotic";
          _currentVisualPosture = "standing";
          stage3d.setBaseVariant("gotic", { smooth: true });
          if (typeof stage3d.setPosture === "function") {
            stage3d.setPosture("standing", { intimate: false });
          }
          window.syncVisual3DStateToBackend({
            posture: _currentVisualPosture,
            intimateAllowed: false,
            source: "applyAvatarVisualFromChat_guard",
          });
          return;
        }

        if (learnMatch && typeof stage3d.learnPose === "function") {
          const poseName = learnMatch[1];
          const spec = targetPosture
            ? {
                ...( {
                  standing: { yOffset: 0.0, cameraY: 1.05, targetY: 0.92, bodyTiltX: 0.0, yawOffset: 0.0, scaleY: 1.0, motion: "idle", intimate: false },
                  sitting: { yOffset: -0.22, cameraY: 0.92, targetY: 0.82, bodyTiltX: 0.04, yawOffset: 0.0, scaleY: 0.88, motion: "idle", intimate: false },
                  turned_back: { yOffset: 0.0, cameraY: 1.05, targetY: 0.92, bodyTiltX: 0.02, yawOffset: Math.PI, scaleY: 1.0, motion: "glance_back", intimate: true },
                  crouching: { yOffset: -0.34, cameraY: 0.80, targetY: 0.70, bodyTiltX: 0.24, yawOffset: 0.0, scaleY: 0.78, motion: "crouch_pulse", intimate: false },
                  jumping: { yOffset: 0.05, cameraY: 1.12, targetY: 0.96, bodyTiltX: -0.04, yawOffset: 0.0, scaleY: 1.02, motion: "jump_loop", intimate: false },
                  dancing: { yOffset: -0.04, cameraY: 1.04, targetY: 0.90, bodyTiltX: 0.05, yawOffset: 0.0, scaleY: 0.96, motion: "dance_groove", intimate: false },
                  all_fours: { yOffset: -0.42, cameraY: 0.72, targetY: 0.60, bodyTiltX: 0.68, yawOffset: 0.0, scaleY: 0.72, motion: "all_fours_shift", intimate: true },
                }[targetPosture] || {} ),
              }
            : {
                yOffset: -0.10,
                cameraY: 0.98,
                targetY: 0.86,
                bodyTiltX: 0.08,
                yawOffset: 0.25,
                scaleY: 0.95,
                motion: "glance_back",
                intimate: false,
              };
          stage3d.learnPose(poseName, spec);
        }

        if (recallMatch && typeof stage3d.applyLearnedPose === "function") {
          stage3d.applyLearnedPose(recallMatch[1]);
        } else if (targetPosture && typeof stage3d.setPosture === "function") {
          stage3d.setPosture(targetPosture, {
            intimate: false,
          });
        }

        if (targetPosture) {
          _currentVisualPosture = targetPosture;
        }

        const setPersistentVariant = (nextVariant, { bypassCooldown = false } = {}) => {
          const now = Date.now();
          if (_currentVisualVariant === nextVariant) {
            return;
          }
          if (!bypassCooldown && now - _lastIntimateVariantTs < 15000) {
            return;
          }
          _lastIntimateVariantTs = now;
          _currentVisualVariant = nextVariant;
          stage3d.setBaseVariant(nextVariant, { smooth: true });
          window.syncVisual3DStateToBackend({
            posture: _currentVisualPosture,
            intimateAllowed,
            source: "applyAvatarVisualFromChat_switch",
          });
        };

        if (!intimateAllowed) {
          _currentVisualPosture = "standing";
          setPersistentVariant("gotic", { bypassCooldown: true });
          return;
        }

        const aiChoice = String(meta.aiVisual3D || "").toLowerCase().trim();
        if (
          aiChoice === "gotic" ||
          aiChoice === "gótica" ||
          aiChoice === "gotica" ||
          aiChoice === "gothic" ||
          aiChoice.includes("gotic") ||
          aiChoice.includes("gothic")
        ) {
          setPersistentVariant("gotic");
          return;
        }
        if (
          aiChoice === "adulto" ||
          aiChoice === "base" ||
          aiChoice === "mais_18" ||
          aiChoice.includes("adulto") ||
          aiChoice.includes("base")
        ) {
          setPersistentVariant("adulto");
          return;
        }
        setPersistentVariant(explicitVariant);
      };
      sync3dMode();
    })();
  </script>
</body>
</html>
"""


def _resolve_history_file(project_root: Path) -> Path:
    primary = project_root / "memory" / "historico_sayuri.txt"
    if primary.exists():
        return primary
    fallback = project_root / "historico_sayuri.txt"
    return fallback if fallback.exists() else primary


def _parse_history_entries(history_path: Path, limit: int = 80) -> list[dict]:
    if not history_path.exists():
        return []
    try:
        raw_text = history_path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return []

    header_re = re.compile(r"^\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\]\s+(Você|Sayuri(?:\s*\(([^)]+)\))?):\s*(.*)$")
    entries: list[dict] = []
    current: dict | None = None

    for line in raw_text.splitlines():
        if set(line.strip()) == {"-"} and len(line.strip()) >= 10:
            continue
        m = header_re.match(line)
        if m:
            if current is not None:
                current["text"] = current["text"].strip()
                if current["text"]:
                    entries.append(current)
            ts, speaker_raw, emo_raw, first_msg = m.groups()
            is_user = speaker_raw.startswith("Você")
            role = "user" if is_user else "sayuri"
            emo = (emo_raw or "neutra").strip() if not is_user else ""
            current = {
                "ts": ts,
                "role": role,
                "emocao": emo,
                "text": first_msg or "",
            }
        elif current is not None:
            current["text"] += ("\n" + line)

    if current is not None:
        current["text"] = current["text"].strip()
        if current["text"]:
            entries.append(current)

    sliced = entries[-limit:] if limit > 0 else entries
    for idx, item in enumerate(sliced):
        item["id"] = f"{item['ts']}|{item['role']}|{item['text']}|{idx}"
    return sliced


import os as _os_think
_DEFAULT_THINKING = _os_think.getenv("SAYURI_THINKING_DEFAULT", "false").strip().lower() in ("1", "true", "yes", "on")
_CHAT_THINKING_STATE: dict[str, bool] = {}


def _parse_think_chat_command(raw_text: str) -> tuple[bool | None, str | None]:
    """
    Retorna:
      - (True/False, None): comando isolado (/think on ou /think off), sem texto extra.
      - (True/False, resto): comando junto com texto, deve prosseguir com 'resto'.
      - (None, None): não é comando /think.
    """
    txt = (raw_text or "").strip()
    low = txt.lower()
    if low == "/think on" or low.startswith("/think on "):
        resto = txt[9:].strip()
        return True, (resto if resto else None)
    if low == "/think off" or low.startswith("/think off "):
        resto = txt[10:].strip()
        return False, (resto if resto else None)
    return None, None


def _extract_explicit_mission_goal(text: str) -> str | None:
    """Retorna o objetivo apenas quando houver solicitação explícita de missão no chat."""
    cleaned = (text or "").strip()
    if not cleaned:
        return None
    low = cleaned.lower()
    prefixes = (
        "defina como missão:",
        "defina como missao:",
        "define como missão:",
        "define como missao:",
        "defina como missão",
        "defina como missao",
        "define como missão",
        "define como missao",
    )
    for pref in prefixes:
        if low.startswith(pref):
            return cleaned[len(pref):].lstrip(" :-").strip()
    return None


def run_panel(project_root: Path, host: str = "127.0.0.1", port: int = 7860) -> None:
    runtime = SayuriRuntime(project_root=project_root)
    history_file = _resolve_history_file(project_root)
    anim_mgr = Animation2DManager(project_root / "assets" / "animations_2d")

    options_html = "\n".join(
        f'<option value="{a.anim_id}">{a.label} [{a.emocao}]</option>' for a in ANIMATIONS_2D
    )
    anims_json = json.dumps([a.__dict__ for a in ANIMATIONS_2D], ensure_ascii=False)
    html_page = HTML_TEMPLATE.replace("__ANIM_OPTIONS__", options_html).replace("__ANIMS_JSON__", anims_json)

    class Handler(BaseHTTPRequestHandler):
        def _send_json(self, payload: dict, status: int = 200) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:
            if self.path in ("/", "/index.html"):
                raw = html_page.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return

            if self.path.startswith("/assets/poses/"):
                fname = Path(self.path.split("/assets/poses/", 1)[1].split("?", 1)[0]).name
                png_path = anim_mgr.pose_path(fname)
                if png_path and png_path.exists():
                    raw = png_path.read_bytes()
                    ctype = mimetypes.guess_type(png_path.name)[0] or "image/png"
                    self.send_response(200)
                    self.send_header("Content-Type", ctype)
                    self.send_header("Cache-Control", "public, max-age=3600")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                    return
                self._send_json({"error": "pose_not_found"}, 404)
                return

            if self.path.startswith("/avatar3d/"):
                rel_raw = self.path.split("/avatar3d/", 1)[1].split("?", 1)[0]
                avatar3d_root = (project_root / "assets/avatar_3d").resolve()
                target = (avatar3d_root / rel_raw).resolve()
                if avatar3d_root == target or avatar3d_root in target.parents:
                    if target.exists() and target.is_file():
                        raw = target.read_bytes()
                        if target.suffix == ".js":
                            ctype = "application/javascript; charset=utf-8"
                        elif target.suffix == ".json":
                            ctype = "application/json; charset=utf-8"
                        elif target.suffix in (".glb", ".vrm"):
                            ctype = "model/gltf-binary"
                        else:
                            ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
                        self.send_response(200)
                        self.send_header("Content-Type", ctype)
                        self.send_header("Content-Length", str(len(raw)))
                        self.end_headers()
                        self.wfile.write(raw)
                        return
                self._send_json({"error": "avatar3d_not_found"}, 404)
                return

            if self.path.startswith("/api/avatar/"):
                emo = self.path.split("/api/avatar/", 1)[1].split("?", 1)[0]
                png_path = anim_mgr.legacy_avatar_path(emo)
                if png_path and png_path.exists():
                    raw = png_path.read_bytes()
                    ctype = mimetypes.guess_type(png_path.name)[0] or "image/png"
                    self.send_response(200)
                    self.send_header("Content-Type", ctype)
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                    return
                self._send_json({"error": "avatar_not_found"}, 404)
                return

            if self.path.startswith("/api/history"):
                limit = 60
                if "?" in self.path:
                    qs = self.path.split("?", 1)[1]
                    for part in qs.split("&"):
                        if part.startswith("limit="):
                            try:
                                limit = max(1, min(200, int(part.split("=", 1)[1])))
                            except ValueError:
                                pass
                entries = _parse_history_entries(history_file, limit=limit)
                self._send_json({"entries": entries, "path": str(history_file)})
                return

            self._send_json({"error": "not_found"}, 404)

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8") or "{}")

            if self.path == "/api/visual_3d_state":
                from src.voice.runner import read_visual_3d_state, write_visual_3d_state
                cur = read_visual_3d_state(project_root)
                variant = body.get("variant", cur.get("variant", "gotic"))
                posture = body.get("posture", cur.get("posture", "standing"))
                intimate_allowed = bool(body.get("intimate_allowed", cur.get("intimate_allowed", False)))
                saved = write_visual_3d_state(
                    variant=variant,
                    posture=posture,
                    intimate_allowed=intimate_allowed,
                    project_root=project_root,
                )
                self._send_json({"ok": True, "state": saved})
                return

            if self.path == "/api/mode":
                mode = body.get("mode", "local")
                if mode in ("local", "aberto"):
                    runtime.set_mode(mode)
                spec = anim_mgr.sync_from_turn("neutra", mode=runtime.mode)
                self._send_json({"mode": runtime.mode, "anim_id": spec.anim_id, "emocao": spec.emocao})
                return

            if self.path == "/api/chat":
                req_mode = body.get("mode")
                if req_mode in ("local", "aberto") and req_mode != runtime.mode:
                    runtime.set_mode(req_mode)

                raw_text = (body.get("text") or "").strip()
                session_key = str(
                    body.get("session_id")
                    or body.get("chat_id")
                    or body.get("thread_id")
                    or "default"
                ).strip() or "default"
                current_think = _CHAT_THINKING_STATE.get(session_key, _DEFAULT_THINKING)
                think_cmd, think_remainder = _parse_think_chat_command(raw_text)
                if think_cmd is not None:
                    _CHAT_THINKING_STATE[session_key] = think_cmd
                    current_think = think_cmd
                    if think_remainder is None:
                        reply = (
                            "Modo pensamento ativado neste chat."
                            if think_cmd
                            else "Modo pensamento desativado neste chat."
                        )
                        spec = anim_mgr.sync_from_turn("determinada", mode=runtime.mode, speaking=False)
                        self._send_json({
                            "text_to_speak": reply,
                            "emocao": spec.emocao,
                            "mode_used": runtime.mode,
                            "model_used": "think_toggle",
                            "anim_id": spec.anim_id,
                            "thinking_enabled": current_think,
                            "voice_decisive": bool(body.get("voice_decisive", True)),
                            "wake_matched": False,
                            "audio_data_url": "",
                        })
                        return
                    raw_text = think_remainder
                has_wake, cleaned_text = strip_wake_word(raw_text, require_wake=False)
                text = cleaned_text if has_wake else raw_text

                mission_goal = _extract_explicit_mission_goal(text)
                if mission_goal is not None:
                    if not mission_goal:
                        reply = "Diga qual objetivo você quer que eu defina como missão para eu estudar, testar, calcular e implementar enquanto você estiver fora do chat."
                        spec = anim_mgr.sync_from_turn("neutra", mode=runtime.mode)
                        self._send_json({
                            "text_to_speak": reply,
                            "emocao": spec.emocao,
                            "mode_used": runtime.mode,
                            "model_used": "mission_runner",
                            "anim_id": spec.anim_id,
                            "topic": "missao",
                            "visual_style": "gothic",
                            "avatar_model": "gothic",
                        })
                        return
                    from src.core.mission_runner import queue_mission_from_chat
                    queued = queue_mission_from_chat(mission_goal, background=True, sleep_between_cycles=5.0)
                    created = queued.get("created") or {}
                    bg = queued.get("background") or {}
                    mid = created.get("mission_id", "")
                    mkind = created.get("kind", "")
                    pid = bg.get("pid", "")
                    reply = (
                        f"Missão definida e iniciada em segundo plano ({mid}, tipo {mkind}, PID {pid}). "
                        f"Vou estudar, testar, calcular e implementar '{mission_goal}' enquanto você estiver fora do chat, "
                        f"acelerando o ritmo quando a tela estiver bloqueada ou ociosa."
                    )
                    spec = anim_mgr.sync_from_turn("determinada", mode=runtime.mode)
                    self._send_json({
                        "text_to_speak": reply,
                        "emocao": spec.emocao,
                        "mode_used": runtime.mode,
                        "model_used": "mission_runner",
                        "anim_id": spec.anim_id,
                        "topic": "missao",
                        "visual_style": "gothic",
                        "avatar_model": "gothic",
                        "mission": queued,
                    })
                    return

                attachments = body.get("attachments") or []
                attach_parts: list[str] = []
                for att in attachments:
                    name = att.get("name", "anexo")
                    if att.get("is_image"):
                        attach_parts.append(f"[Imagem anexada: {name}]")
                    elif "content" in att:
                        snippet = str(att["content"])[:800]
                        attach_parts.append(f"[Anexo {name}]: {snippet}")
                    elif "b64_preview" in att:
                        raw_b64 = base64.b64decode(att["b64_preview"])
                        attach_parts.append(f"[Anexo binário {name}, {att.get('size', len(raw_b64))} bytes]")

                full_prompt = "\n".join([p for p in (text, *attach_parts) if p]).strip()
                t_req_start = time.perf_counter()
                try:
                    out = runtime.handle_utterance(full_prompt, from_chat_ui=(body.get("source") == "chat_ui"), thinking=current_think)
                except Exception as exc:
                    print(f"[SayuriV3 Panel] Erro em /api/chat: {exc}", flush=True)
                    spec = anim_mgr.sync_from_turn("determinada", mode=runtime.mode, speaking=False)
                    self._send_json({
                        "text_to_speak": f"[Aviso no modo {runtime.mode}]: {exc}",
                        "emocao": "determinada",
                        "mode_used": runtime.mode,
                        "model_used": "",
                        "anim_id": spec.anim_id,
                        "voice_decisive": bool(body.get("voice_decisive", True)),
                        "wake_matched": is_voice_command_decisive(raw_text),
                        "audio_data_url": "",
                    })
                    return
                t_llm_done = time.perf_counter()
                spec = anim_mgr.sync_from_turn(out.emocao, mode=out.mode_used, speaking=True)

                audio_data_url = ""
                t_tts_start = time.perf_counter()
                if body.get("want_audio"):
                    with tempfile.TemporaryDirectory() as tmpd:
                        mp3_file = Path(tmpd) / "sayuri_reply.mp3"
                        ok_audio, mime = _synthesize_speech_media(_clean_text_for_speech(out.text_to_speak or ""), mp3_file)
                        if ok_audio and mime:
                            b64_aud = base64.b64encode(mp3_file.read_bytes()).decode("ascii")
                            audio_data_url = f"data:{mime};base64,{b64_aud}"
                t_tts_done = time.perf_counter()
                print(
                    f"[SayuriV3 Panel] Timing /api/chat: runtime={t_llm_done - t_req_start:.2f}s | tts={t_tts_done - t_tts_start:.2f}s | total={t_tts_done - t_req_start:.2f}s | want_audio={bool(body.get('want_audio'))}",
                    flush=True,
                )

                from src.voice.runner import read_visual_3d_state
                from src.voice.topic_style import build_agent_payload
                v3d_state = read_visual_3d_state(project_root)
                hist_attr = getattr(runtime, "history", None)
                recent_entries = list(hist_attr)[-6:] if isinstance(hist_attr, (list, tuple)) else None
                style_payload = build_agent_payload(
                    text or raw_text,
                    emocao=out.emocao,
                    anim_id=spec.anim_id,
                    recent_history=recent_entries,
                    current_visual_state=v3d_state,
                    reply_text=out.text_to_speak or "",
                    ai_visual_3d=getattr(out, "visual_3d", "manter"),
                )
                clean_reply_text = _clean_sayuri_display_text(out.text_to_speak or "")
                self._send_json({
                    "text_to_speak": clean_reply_text,
                    "visual_3d": style_payload.get("visual_3d", getattr(out, "visual_3d", "manter")),
                    "emocao": out.emocao,
                    "mode_used": out.mode_used,
                    "model_used": out.model_used,
                    "anim_id": spec.anim_id,
                    "topic": style_payload["topic"],
                    "visual_style": style_payload["visual_style"],
                    "avatar_model": style_payload["avatar_model"],
                    "voice_decisive": bool(body.get("voice_decisive", True)),
                    "wake_matched": is_voice_command_decisive(raw_text),
                    "audio_data_url": audio_data_url,
                })
                return

            self._send_json({"error": "not_found"}, 404)

        def log_message(self, format: str, *args) -> None:
            return

    server = ThreadingHTTPServer((host, port), Handler)
    print(f"[SayuriV3 Panel] Rodando em http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()

from __future__ import annotations

import base64
import json
import mimetypes
import shutil
import subprocess
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from src.ui.animations_2d import ANIMATIONS_2D, Animation2DManager
from src.voice.runner import SayuriRuntime
from src.voice.wake_word import is_voice_command_decisive, strip_wake_word


def _synthesize_speech_wav(text: str, out_wav: Path) -> bool:
    """Tenta gerar um WAV curto com ferramentas locais disponíveis (espeak/pico2wave)."""
    clean = (text or "").strip()
    if not clean:
        return False
    if shutil.which("pico2wave"):
        res = subprocess.run(
            ["pico2wave", "-l=pt-BR", f"-w={out_wav}", clean],
            capture_output=True,
            text=True,
            timeout=15,
        )
        return res.returncode == 0 and out_wav.exists()
    if shutil.which("espeak-ng"):
        res = subprocess.run(
            ["espeak-ng", "-v", "pt-br", "-w", str(out_wav), clean],
            capture_output=True,
            text=True,
            timeout=15,
        )
        return res.returncode == 0 and out_wav.exists()
    if shutil.which("espeak"):
        res = subprocess.run(
            ["espeak", "-v", "pt-br", "-w", str(out_wav), clean],
            capture_output=True,
            text=True,
            timeout=15,
        )
        return res.returncode == 0 and out_wav.exists()
    return False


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
      display: block;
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
      </div>
      <div id="animTitle">Respiração Base</div>
      <label class="row meta" style="cursor:pointer;">
        <input type="checkbox" id="useLegacyPng" checked /> Usar avatar PNG da emoção quando disponível
      </label>
    </div>
    <label for="animSelect"><strong>12 Animações 2D</strong></label>
    <select id="animSelect">__ANIM_OPTIONS__</select>
    <button type="button" class="secondary" id="voicePriorityBtn">Voz Decisiva: ATIVA</button>
  </aside>

  <main class="chat-col">
    <div class="topbar">
      <strong>Chat, Imagens, Anexos & Áudio — Sayuri V3</strong>
      <div class="row">
        <label for="modeSelect" class="meta">Modo:</label>
        <select id="modeSelect">
          <option value="local">local (Qwen3 8B)</option>
          <option value="aberto">aberto (GenAI)</option>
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
    const statusLine = document.getElementById("statusLine");
    const messagesEl = document.getElementById("messages");
    const fileInput = document.getElementById("fileInput");
    const attachInfo = document.getElementById("attachInfo");
    const promptInput = document.getElementById("promptInput");

    function refreshAvatarLayer() {
      const emo = currentEmotion || currentAnim.emocao || "neutra";
      if (useLegacyPng.checked) {
        avatarPng.src = `/api/avatar/${encodeURIComponent(emo)}?t=${Date.now()}`;
        avatarPng.style.display = "block";
        canvas.style.opacity = "0.28";
      } else {
        avatarPng.style.display = "none";
        canvas.style.opacity = "1";
      }
    }

    avatarPng.addEventListener("error", () => {
      avatarPng.style.display = "none";
      canvas.style.opacity = "1";
    });

    useLegacyPng.addEventListener("change", refreshAvatarLayer);

    voicePriorityBtn.addEventListener("click", () => {
      voiceDecisive = !voiceDecisive;
      voicePriorityBtn.textContent = `Voz Decisiva: ${voiceDecisive ? "ATIVA" : "PAUSADA"}`;
      updateStatus(modeSelect.value, currentEmotion);
    });

    function applyAnim(id, emotionOverride = null) {
      const found = ANIMS.find(a => a.anim_id === id) || ANIMS[0];
      currentAnim = found;
      if (emotionOverride) currentEmotion = emotionOverride;
      animSelect.value = found.anim_id;
      animTitle.textContent = `${found.label} (${currentEmotion})`;
      refreshAvatarLayer();
    }

    animSelect.addEventListener("change", () => {
      const chosen = ANIMS.find(a => a.anim_id === animSelect.value) || ANIMS[0];
      applyAnim(chosen.anim_id, chosen.emocao);
    });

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

    function addMsg(role, text, meta = "", imageDataUrls = [], audioDataUrl = "") {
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
      if (audioDataUrl) {
        const aud = document.createElement("audio");
        aud.controls = true;
        aud.src = audioDataUrl;
        if (autoAudio.checked) aud.autoplay = true;
        div.appendChild(aud);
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

    document.getElementById("chatForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const text = promptInput.value.trim();
      const attachments = await readFiles(fileInput.files);
      if (!text && !attachments.length) return;

      const imgs = attachments.filter(a => a.is_image && a.data_url).map(a => a.data_url);
      addMsg("user", text || "(enviou anexo)", attachments.length ? `Anexos: ${attachments.map(a => a.name).join(", ")}` : "", imgs);
      promptInput.value = "";
      fileInput.value = "";
      attachInfo.textContent = "Nenhum anexo";

      applyAnim("pensando_busca", currentEmotion);
      const res = await fetch("/api/chat", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({
          text,
          attachments,
          mode: modeSelect.value,
          want_audio: autoAudio.checked,
          voice_decisive: voiceDecisive
        })
      });
      const data = await res.json();
      const emo = data.emocao || "neutra";
      if (data.anim_id) applyAnim(data.anim_id, emo);
      updateStatus(data.mode_used || modeSelect.value, emo);
      addMsg(
        "sayuri",
        data.text_to_speak || "",
        `emoção: ${emo} · modo: ${data.mode_used} · anim: ${data.anim_id}`,
        [],
        data.audio_data_url || ""
      );
    });

    function drawFrame() {
      phase += 0.04 * (currentAnim.fps / 12);
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      const cx = canvas.width / 2;
      const cy = canvas.height / 2 + Math.sin(phase) * 5;
      const r = 52 + Math.sin(phase * 1.3) * 3;

      ctx.strokeStyle = currentAnim.accent;
      ctx.lineWidth = 4;
      ctx.beginPath();
      ctx.arc(cx, cy, r + 14 + Math.cos(phase * 2) * 4, 0, Math.PI * 2);
      ctx.stroke();

      if (!useLegacyPng.checked || avatarPng.style.display === "none") {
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
  </script>
</body>
</html>
"""


def run_panel(project_root: Path, host: str = "127.0.0.1", port: int = 7860) -> None:
    runtime = SayuriRuntime(project_root=project_root)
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

            self._send_json({"error": "not_found"}, 404)

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8") or "{}")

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
                has_wake, cleaned_text = strip_wake_word(raw_text, require_wake=False)
                text = cleaned_text if has_wake else raw_text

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
                try:
                    out = runtime.handle_utterance(full_prompt)
                except Exception as exc:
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
                spec = anim_mgr.sync_from_turn(out.emocao, mode=out.mode_used, speaking=True)

                audio_data_url = ""
                if body.get("want_audio"):
                    with tempfile.TemporaryDirectory() as tmpd:
                        wav_file = Path(tmpd) / "sayuri_reply.wav"
                        if _synthesize_speech_wav(out.text_to_speak or "", wav_file):
                            b64_wav = base64.b64encode(wav_file.read_bytes()).decode("ascii")
                            audio_data_url = f"data:audio/wav;base64,{b64_wav}"

                self._send_json({
                    "text_to_speak": out.text_to_speak,
                    "emocao": out.emocao,
                    "mode_used": out.mode_used,
                    "model_used": out.model_used,
                    "anim_id": spec.anim_id,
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

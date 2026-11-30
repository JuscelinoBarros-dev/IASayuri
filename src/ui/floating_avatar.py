from __future__ import annotations

import json
import math
import queue
import threading
import time
from pathlib import Path
import tkinter as tk
from PIL import Image, ImageEnhance, ImageTk

from src.ui.animations_2d import ANIMATIONS_2D, EMOTION_TO_ANIMATION, Animation2DManager


from src.core.secure_cache import SecureCache

_AVATAR_STATE_CACHE = SecureCache(max_size=32, ttl=30.0, queue_maxsize=128)


def _write_json_atomic(target: Path, payload: dict) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.with_name(f".{target.name}.tmp")
    tmp_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    tmp_path.replace(target)


class FloatingSayuriAvatar:
    """Janela flutuante borderless em Tkinter usando os 25 PNGs da Sayuri e estados de voz/emoção."""

    def __init__(
        self,
        project_root: Path | None = None,
        *,
        width: int = 138,
        height: int = 168,
        x: int | None = None,
        y: int | None = None,
        state_file: Path | None = None,
    ) -> None:
        self.project_root = Path(project_root) if project_root else Path.cwd()
        self.width = width
        self.height = height
        self._init_x = x
        self._init_y = y
        self.state_file = state_file or (self.project_root / "memory" / "floating_avatar_state.json")
        self.manual_file = self.project_root / "memory" / "floating_avatar_manual.json"
        self.presence_file = self.project_root / "memory" / "chat_ui_presence.json"
        self._hidden_for_chat: bool = False
        self.presence_file = self.project_root / "memory" / "chat_ui_presence.json"
        self._hidden_for_chat: bool = False

        self.anim_mgr = Animation2DManager(
            assets_dir=self.project_root / "assets" / "animations_2d",
            poses_dir=self.project_root / "assets" / "sayuri_poses",
        )
        self._events: queue.Queue[tuple[str, str, str]] = queue.Queue()
        self._photo_cache: dict[tuple[str, bool], ImageTk.PhotoImage] = {}

        self.current_emotion: str = "neutra"
        self.current_activity: str = "idle"
        self.current_context: str = "coding"
        self.current_anim_id: str = "idle_respirar"
        self._seq_files: list[str] = ["17_parada.png"]
        self._seq_idx: int = 0
        self._step_ms: int = 750
        self._flash_until: float = 0.0
        self._phase: float = 0.0
        self._drag_x: int = 0
        self._drag_y: int = 0
        self._last_file_mtime: float = 0.0

        self.root: tk.Tk | None = None
        self.canvas: tk.Canvas | None = None
        self._img_item: int | None = None
        self._badge_item: int | None = None

    def _normalize_emotion(self, emo: str | None) -> str:
        val = (emo or "").strip().lower()
        mapping = {
            "neutral": "neutra",
            "calm": "neutra",
            "attentive": "neutra",
            "neutra": "neutra",
            "charmosa": "charmosa",
            "engaged": "charmosa",
            "surprised_playful": "charmosa",
            "manhosa": "manhosa",
            "determinada": "determinada",
            "focused": "determinada",
        }
        return mapping.get(val, "neutra")

    def _choose_anim_for_state(self, emotion: str, activity: str) -> str:
        act = (activity or "idle").strip().lower()
        if act in ("listening", "ouvindo"):
            return "ouvindo_atento"
        if act in ("thinking", "pensando", "searching"):
            return "pensando_busca"
        if act in ("speaking", "falando"):
            return "falar_onda"
        if act in ("interrupted", "barge_in"):
            return "brilho_encanto"
        return EMOTION_TO_ANIMATION.get(emotion, "idle_respirar")

    def _build_sequence(self, anim_id: str, emotion: str) -> tuple[list[str], int]:
        spec = self.anim_mgr.get(anim_id)
        if anim_id == "falar_onda":
            emo_pose = {
                "neutra": "17_parada.png",
                "charmosa": "05_seduzindo.png",
                "manhosa": "19_carente.png",
                "determinada": "07_focada_olhar_fixo.png",
            }.get(emotion, "17_parada.png")
            seq = ["23_falando.png", emo_pose, "23_falando.png", "22_feliz.png"]
            return seq, max(280, spec.step_ms)
        if spec.pose_files:
            return list(spec.pose_files), max(280, spec.step_ms)
        return [spec.asset_rel or "17_parada.png"], max(350, spec.step_ms)

    def _persist_state(self) -> None:
        try:
            payload = {
                "emotion": self.current_emotion,
                "activity": self.current_activity,
                "vscode_context": self.current_context,
                "anim_id": self.current_anim_id,
                "ts": time.time(),
            }
            cache_key = f"avatar_state:{self.state_file.resolve()}"
            _AVATAR_STATE_CACHE.enqueue_write(
                writer_fn=lambda data, p=self.state_file: _write_json_atomic(p, data),
                payload=payload,
                cache_key=cache_key,
                cache_value=dict(payload),
            )
        except Exception:
            pass

    def set_avatar_state(self, emotion: str, activity: str = "idle", vscode_context: str = "coding") -> None:
        emo = self._normalize_emotion(emotion)
        act = (activity or "idle").strip().lower()
        ctx = (vscode_context or "coding").strip()
        self._events.put((emo, act, ctx))

    def on_state_change(self, emotion: str, activity: str = "idle", vscode_context: str = "coding") -> None:
        self.set_avatar_state(emotion, activity, vscode_context)

    def _apply_state_now(self, emotion: str, activity: str, vscode_context: str) -> None:
        changed = (
            emotion != self.current_emotion
            or activity != self.current_activity
            or vscode_context != self.current_context
        )
        self.current_emotion = emotion
        self.current_activity = activity
        self.current_context = vscode_context
        self.current_anim_id = self._choose_anim_for_state(emotion, activity)
        self._seq_files, self._step_ms = self._build_sequence(self.current_anim_id, emotion)
        self._seq_idx = 0
        if changed:
            self._flash_until = time.monotonic() + 0.28
        self._persist_state()
        self._render_pose()

    def _get_photo(self, filename: str, flashed: bool) -> ImageTk.PhotoImage | None:
        key = (filename, flashed)
        if key in self._photo_cache:
            return self._photo_cache[key]
        path = self.anim_mgr.pose_path(filename)
        if not path or not path.exists():
            return None
        with Image.open(path) as raw:
            im = raw.convert("RGBA")
            im.thumbnail((self.width - 20, self.height - 46), Image.Resampling.LANCZOS)
            if flashed:
                im = ImageEnhance.Brightness(im).enhance(1.22)
            photo = ImageTk.PhotoImage(im)
        self._photo_cache[key] = photo
        return photo

    def _render_pose(self) -> None:
        if not self.canvas or self._img_item is None:
            return
        fname = self._seq_files[self._seq_idx % len(self._seq_files)]
        flashed = time.monotonic() < self._flash_until
        photo = self._get_photo(fname, flashed) or self._get_photo("17_parada.png", flashed)
        if photo is not None:
            self._current_photo = photo
            bob_y = int(round(math.sin(self._phase) * 3))
            cx = self.width // 2
            cy = (self.height // 2) + 6 + bob_y
            self.canvas.itemconfigure(self._img_item, image=photo)
            self.canvas.coords(self._img_item, cx, cy)
        if self._badge_item is not None:
            self.canvas.itemconfigure(
                self._badge_item,
                text=f"{self.current_emotion} · {self.current_activity}",
            )

    def _poll_external_state_file(self) -> None:
        try:
            if not self.state_file.exists():
                return
            mtime = self.state_file.stat().st_mtime
            cache_key = f"avatar_state:{self.state_file.resolve()}"
            data = None
            if mtime > self._last_file_mtime:
                self._last_file_mtime = mtime
                cached = _AVATAR_STATE_CACHE.get(cache_key)
                if isinstance(cached, dict) and float(cached.get("_mtime", -1)) == mtime:
                    data = cached
                else:
                    parsed = json.loads(self.state_file.read_text(encoding="utf-8"))
                    if isinstance(parsed, dict):
                        data = dict(parsed)
                        data["_mtime"] = mtime
                        _AVATAR_STATE_CACHE.set(cache_key, dict(data))
            else:
                cached = _AVATAR_STATE_CACHE.get(cache_key)
                if isinstance(cached, dict):
                    data = cached

            if isinstance(data, dict):
                emo = self._normalize_emotion(data.get("emotion"))
                act = str(data.get("activity") or "idle").lower()
                ctx = str(data.get("vscode_context") or "coding")
                if (emo, act, ctx) != (self.current_emotion, self.current_activity, self.current_context):
                    self._apply_state_now(emo, act, ctx)
        except Exception:
            pass



    def _is_manually_enabled(self) -> bool:
        try:
            if not self.manual_file.exists():
                return True
            data = json.loads(self.manual_file.read_text(encoding="utf-8"))
            if isinstance(data, dict) and "enabled" in data:
                return bool(data["enabled"])
        except Exception:
            pass
        return True

    def _is_chat_currently_visible(self) -> bool:
        try:
            if not self.presence_file.exists():
                return False
            data = json.loads(self.presence_file.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                return False
            active = bool(data.get("active", False))
            ts = float(data.get("ts", 0.0))
            return active and ((time.time() - ts) <= 2.6)
        except Exception:
            return False

    def _sync_visibility_with_chat(self) -> None:
        if not self.root:
            return
        manual_on = self._is_manually_enabled()
        chat_visible = self._is_chat_currently_visible()
        should_hide = (not manual_on) or chat_visible
        if should_hide:
            try:
                self.root.attributes("-topmost", False)
                self.root.withdraw()
                self.root.update_idletasks()
            except Exception as exc:
                print(f"[FloatingAvatar] erro ao esconder: {exc}", flush=True)
            if not self._hidden_for_chat:
                self._hidden_for_chat = True
                print(f"[FloatingAvatar] escondida (manual_on={manual_on}, chat_visible={chat_visible})", flush=True)
        else:
            if self._hidden_for_chat:
                self._hidden_for_chat = False
                try:
                    self.root.deiconify()
                    self.root.attributes("-topmost", True)
                    self.root.update_idletasks()
                except Exception as exc:
                    print(f"[FloatingAvatar] erro ao reexibir: {exc}", flush=True)
                self._render_pose()
                print(f"[FloatingAvatar] reexibida (manual_on={manual_on}, chat_visible={chat_visible})", flush=True)

    def _on_tick(self) -> None:
        if not self.root:
            return
        self._sync_visibility_with_chat()
        drained = False
        while not self._events.empty():
            emo, act, ctx = self._events.get_nowait()
            self._apply_state_now(emo, act, ctx)
            drained = True
        if not drained:
            self._poll_external_state_file()

        try:
            self._phase += 0.14
            self._render_pose()
        except Exception as exc:
            print(f"[FloatingAvatar] erro no _on_tick: {exc}", flush=True)
        self.root.after(110, self._on_tick)

    def _on_sequence_step(self) -> None:
        if not self.root:
            return
        if len(self._seq_files) > 1:
            self._seq_idx = (self._seq_idx + 1) % len(self._seq_files)
            self._render_pose()
        self.root.after(self._step_ms, self._on_sequence_step)

    def _start_drag(self, event: tk.Event) -> None:
        self._drag_x = event.x
        self._drag_y = event.y

    def _do_drag(self, event: tk.Event) -> None:
        if not self.root:
            return
        nx = self.root.winfo_x() + (event.x - self._drag_x)
        ny = self.root.winfo_y() + (event.y - self._drag_y)
        self.root.geometry(f"+{nx}+{ny}")

    def run(self) -> None:
        root = tk.Tk()
        self.root = root
        root.title("Sayuri Floating Avatar")
        root.overrideredirect(True)
        root.attributes("-topmost", True)

        bg_color = "#11111b"
        root.configure(bg=bg_color)

        screen_w = root.winfo_screenwidth()
        screen_h = root.winfo_screenheight()
        pos_x = self._init_x if self._init_x is not None else 24
        pos_y = self._init_y if self._init_y is not None else max(36, screen_h - self.height - 56)
        root.geometry(f"{self.width}x{self.height}+{pos_x}+{pos_y}")

        canvas = tk.Canvas(
            root,
            width=self.width,
            height=self.height,
            bg=bg_color,
            highlightthickness=1,
            highlightbackground="#313244",
            bd=0,
        )
        canvas.pack(fill="both", expand=True)
        self.canvas = canvas

        self._img_item = canvas.create_image(self.width // 2, self.height // 2 + 6, anchor="center")
        self._badge_item = canvas.create_text(
            self.width // 2,
            14,
            text=f"{self.current_emotion} · {self.current_activity}",
            fill="#cdd6f4",
            font=("Sans", 7, "bold"),
        )

        canvas.bind("<ButtonPress-1>", self._start_drag)
        canvas.bind("<B1-Motion>", self._do_drag)
        canvas.bind("<Double-Button-1>", lambda _e: root.destroy())

        self._apply_state_now(self.current_emotion, self.current_activity, self.current_context)
        root.after(110, self._on_tick)
        root.after(self._step_ms, self._on_sequence_step)
        root.mainloop()


def publish_floating_state(
    emotion: str,
    activity: str = "idle",
    vscode_context: str = "coding",
    state_file: Path | None = None,
) -> None:
    target = state_file or (Path.cwd() / "memory" / "floating_avatar_state.json")
    try:
        payload = {
            "emotion": emotion,
            "activity": activity,
            "vscode_context": vscode_context,
            "ts": time.time(),
        }
        cache_key = f"avatar_state:{target.resolve()}"
        _AVATAR_STATE_CACHE.enqueue_write(
            writer_fn=lambda data, p=target: _write_json_atomic(p, data),
            payload=payload,
            cache_key=cache_key,
            cache_value=dict(payload),
        )
    except Exception:
        pass




def set_floating_avatar_enabled(enabled: bool, manual_file: Path | None = None) -> None:
    root_dir = Path(__file__).resolve().parents[2]
    target = manual_file or (root_dir / "memory" / "floating_avatar_manual.json")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = {"enabled": bool(enabled), "ts": time.time()}
        target.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass

def main() -> None:
    root_dir = Path(__file__).resolve().parents[2]
    FloatingSayuriAvatar(project_root=root_dir).run()


if __name__ == "__main__":
    main()

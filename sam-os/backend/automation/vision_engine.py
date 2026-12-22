from __future__ import annotations

import base64
import io
import json
import os
import re
import subprocess
import time
from typing import Any, Optional

import mss
from PIL import Image


class VisionEngine:
    """Lightweight Vision & Coordinate Grounding Engine for SAM OS 8.1.

    Features:
    - Zero-occlusion 6ms RAM screen capture via `mss` + X11 unmap/remap.
    - Zero local vision LLMs, zero Tesseract OCR dependencies.
    - Gemini & NVIDIA Native 2D Bounding Box (`box_2d` [ymin, xmin, ymax, xmax]) and
      normalized point (0..1000) coordinate math.
    - Display metrics caching in ~/.config/sam-os/display_metrics.json.
    - On-the-fly element localization via `locate_element_box2d()`.
    """

    def __init__(self) -> None:
        self._metrics_path = os.path.expanduser("~/.config/sam-os/display_metrics.json")
        self._last_metrics: dict[str, int] = {}
        self._load_cached_metrics()

    def _load_cached_metrics(self) -> None:
        try:
            if os.path.isfile(self._metrics_path):
                with open(self._metrics_path, "r", encoding="utf-8") as f:
                    self._last_metrics = json.load(f)
        except Exception:
            pass

    def _save_cached_metrics(self, screen_w: int, screen_h: int, img_w: int, img_h: int) -> None:
        try:
            os.makedirs(os.path.dirname(self._metrics_path), exist_ok=True)
            metrics = {
                "screen_w": screen_w,
                "screen_h": screen_h,
                "img_w": img_w,
                "img_h": img_h,
                "timestamp": time.time(),
            }
            self._last_metrics = metrics
            with open(self._metrics_path, "w", encoding="utf-8") as f:
                json.dump(metrics, f, indent=2)
        except Exception:
            pass

    def get_screen_dimensions(self) -> tuple[int, int]:
        """Return native (screen_w, screen_h) via cached metrics or direct mss probe."""
        if self._last_metrics.get("screen_w") and self._last_metrics.get("screen_h"):
            return int(self._last_metrics["screen_w"]), int(self._last_metrics["screen_h"])
        try:
            with mss.MSS() as sct:
                mon = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
                return mon["width"], mon["height"]
        except Exception:
            return 1920, 1080

    @property
    def screen_w(self) -> int:
        return self.get_screen_dimensions()[0]

    @property
    def screen_h(self) -> int:
        return self.get_screen_dimensions()[1]

    def capture_clean_screen(
        self,
        max_width: int = 1280,
        quality: int = 65,
        hide_sam_window: bool = False,
    ) -> dict[str, Any]:
        """Capture desktop screen into RAM via mss, with optional focus-safe SAM unmapping.

        Returns:
            dict containing:
                jpeg_bytes: raw JPEG byte stream
                base64: base64-encoded JPEG image string
                screen_w: native display width in pixels
                screen_h: native display height in pixels
                img_w: downscaled image width
                img_h: downscaled image height
                latency_ms: capture and encoding time in milliseconds
        """
        start_time = time.perf_counter()
        win_state: Optional[dict[str, Any]] = None

        try:
            # 1. Focus-safe SAM window auto-hide
            if hide_sam_window:
                try:
                    from automation.os_desktop_compat import (
                        hide_sam_windows_for_screenshot,
                        restore_sam_windows,
                    )
                except ImportError:
                    from backend.automation.os_desktop_compat import (
                        hide_sam_windows_for_screenshot,
                        restore_sam_windows,
                    )
                win_state = hide_sam_windows_for_screenshot()
                if win_state.get("hidden_ids"):
                    time.sleep(0.025)

            # 2. Grab screen buffer directly in RAM via mss
            with mss.MSS() as sct:
                mon = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
                raw = sct.grab(mon)
                native_w = raw.width
                native_h = raw.height
                # Convert BGRA buffer to RGB PIL Image
                img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")

        finally:
            # 3. Always restore SAM windows and active window focus
            if hide_sam_window and win_state and win_state.get("hidden_ids"):
                try:
                    from automation.os_desktop_compat import restore_sam_windows
                except ImportError:
                    from backend.automation.os_desktop_compat import restore_sam_windows
                restore_sam_windows(win_state)

        # 4. Proportional downscaling
        orig_w, orig_h = img.size
        if orig_w > max_width:
            scale = max_width / float(orig_w)
            target_w = max_width
            target_h = int(round(orig_h * scale))
            img = img.resize((target_w, target_h), Image.Resampling.LANCZOS)
        else:
            target_w, target_h = orig_w, orig_h

        # 5. JPEG encoding
        buffer = io.BytesIO()
        img.save(buffer, format="JPEG", quality=quality, optimize=True)
        jpeg_bytes = buffer.getvalue()
        b64_str = base64.b64encode(jpeg_bytes).decode("utf-8")

        # 6. Cache metrics
        self._save_cached_metrics(native_w, native_h, target_w, target_h)

        latency_ms = (time.perf_counter() - start_time) * 1000.0

        return {
            "jpeg_bytes": jpeg_bytes,
            "base64": b64_str,
            "screen_w": native_w,
            "screen_h": native_h,
            "img_w": target_w,
            "img_h": target_h,
            "latency_ms": round(latency_ms, 2),
        }

    # Backward compatibility alias
    def capture_screen(
        self,
        max_width: int = 1280,
        quality: int = 65,
        hide_sam_window: bool = False,
    ) -> dict[str, Any]:
        """Alias for capture_clean_screen for backward compatibility."""
        return self.capture_clean_screen(
            max_width=max_width, quality=quality, hide_sam_window=hide_sam_window
        )

    def norm_to_native(
        self,
        x_norm: float,
        y_norm: float,
        screen_w: Optional[int] = None,
        screen_h: Optional[int] = None,
    ) -> tuple[int, int]:
        """Convert normalized 0..1000 coordinates to native desktop pixel coordinates."""
        if screen_w is None or screen_h is None:
            screen_w, screen_h = self.get_screen_dimensions()

        # If passed values > 1000, they are already native pixels
        if float(x_norm) > 1000.0 or float(y_norm) > 1000.0:
            nx = int(round(float(x_norm)))
            ny = int(round(float(y_norm)))
            return max(0, min(screen_w - 1, nx)), max(0, min(screen_h - 1, ny))

        nx = int(round((float(x_norm) / 1000.0) * screen_w))
        ny = int(round((float(y_norm) / 1000.0) * screen_h))
        return max(0, min(screen_w - 1, nx)), max(0, min(screen_h - 1, ny))

    def box2d_to_native(
        self,
        box_2d: list[float],
        screen_w: Optional[int] = None,
        screen_h: Optional[int] = None,
    ) -> tuple[int, int]:
        """Convert Gemini native box_2d [ymin, xmin, ymax, xmax] (0..1000) to native center (nx, ny)."""
        if not box_2d or len(box_2d) != 4:
            raise ValueError(f"Invalid box_2d format: {box_2d}. Expected [ymin, xmin, ymax, xmax].")

        ymin, xmin, ymax, xmax = [float(v) for v in box_2d]
        cx_norm = (xmin + xmax) / 2.0
        cy_norm = (ymin + ymax) / 2.0
        return self.norm_to_native(cx_norm, cy_norm, screen_w, screen_h)

    def scale_to_native(
        self,
        x: float,
        y: float,
        img_w: Optional[int] = None,
        img_h: Optional[int] = None,
    ) -> tuple[int, int]:
        """Convert coordinates from normalized 0..1000 or scaled image space to native monitor resolution."""
        screen_w, screen_h = self.get_screen_dimensions()
        if img_w is None or img_h is None or (img_w == 1000 and img_h == 1000):
            return self.norm_to_native(x, y, screen_w, screen_h)

        # Scaled image coordinates (if image width/height differs from 1000)
        scale_x = float(screen_w) / float(img_w)
        scale_y = float(screen_h) / float(img_h)
        native_x = int(round(x * scale_x))
        native_y = int(round(y * scale_y))
        return max(0, min(screen_w - 1, native_x)), max(0, min(screen_h - 1, native_y))

    def get_box_coordinates(
        self,
        box_id: int,
        cols: int = 50,
        rows: int = 50,
        screen_w: Optional[int] = None,
        screen_h: Optional[int] = None,
    ) -> tuple[int, int]:
        """Convert a 1-based grid box number to native desktop center pixel coordinates."""
        if screen_w is None or screen_h is None:
            screen_w, screen_h = self.get_screen_dimensions()

        total = max(1, cols * rows)
        clamped_id = max(1, min(total, int(box_id)))
        idx = clamped_id - 1
        r = idx // cols
        c = idx % cols

        cell_w = screen_w / float(cols)
        cell_h = screen_h / float(rows)

        cx = int(round((c + 0.5) * cell_w))
        cy = int(round((r + 0.5) * cell_h))
        return max(0, min(screen_w - 1, cx)), max(0, min(screen_h - 1, cy))

    def get_all_grid_boxes(
        self,
        cols: int = 50,
        rows: int = 50,
        screen_w: Optional[int] = None,
        screen_h: Optional[int] = None,
    ) -> list[dict[str, Any]]:
        """Generate structured metadata for all boxes in the normalized 1000x1000 grid."""
        if screen_w is None or screen_h is None:
            screen_w, screen_h = self.get_screen_dimensions()

        boxes = []
        cell_w = screen_w / float(cols)
        cell_h = screen_h / float(rows)

        for r in range(rows):
            for c in range(cols):
                box_id = r * cols + c + 1
                x1 = int(round(c * cell_w))
                x2 = int(round((c + 1) * cell_w))
                y1 = int(round(r * cell_h))
                y2 = int(round((r + 1) * cell_h))
                cx = int(round((c + 0.5) * cell_w))
                cy = int(round((r + 0.5) * cell_h))
                norm_x = int(round((c + 0.5) * (1000.0 / cols)))
                norm_y = int(round((r + 0.5) * (1000.0 / rows)))

                boxes.append({
                    "id": box_id,
                    "col": c,
                    "row": r,
                    "center_x": cx,
                    "center_y": cy,
                    "norm_x": norm_x,
                    "norm_y": norm_y,
                    "bounds": {
                        "left": x1,
                        "top": y1,
                        "right": x2,
                        "bottom": y2,
                        "width": x2 - x1,
                        "height": y2 - y1,
                    },
                })
        return boxes

    def capture_grid_screen(
        self,
        cols: int = 50,
        rows: int = 50,
        max_width: int = 1600,
        quality: int = 75,
        hide_sam_window: bool = False,
        draw_grid_on_image: bool = True,
        show_labels: bool = True,
    ) -> dict[str, Any]:
        """Capture screen and render a normalized numbered grid overlay (default 50x50 = 2500 boxes)."""
        from PIL import ImageDraw, ImageFont

        start_time = time.perf_counter()
        cols = max(1, min(100, int(cols)))
        rows = max(1, min(100, int(rows)))

        # Ensure adequate resolution for dense grids (e.g. 50x50)
        if cols >= 40 and max_width < 1600:
            max_width = 1600

        # 1. Grab raw screen buffer
        with mss.MSS() as sct:
            mon = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
            raw = sct.grab(mon)
            native_w = raw.width
            native_h = raw.height
            clean_img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")

        # 2. Clean Image downscaled & encoded
        orig_w, orig_h = clean_img.size
        scale = min(1.0, max_width / float(orig_w)) if orig_w > max_width else 1.0
        target_w = int(round(orig_w * scale))
        target_h = int(round(orig_h * scale))

        clean_scaled = clean_img.resize((target_w, target_h), Image.Resampling.LANCZOS) if scale < 1.0 else clean_img.copy()
        clean_buf = io.BytesIO()
        clean_scaled.save(clean_buf, format="JPEG", quality=quality, optimize=True)
        clean_b64 = f"data:image/jpeg;base64,{base64.b64encode(clean_buf.getvalue()).decode('utf-8')}"

        # 3. Create Grid Overlay Image
        grid_img = clean_img.copy()
        draw = ImageDraw.Draw(grid_img, "RGBA")

        cell_w = native_w / float(cols)
        cell_h = native_h / float(rows)

        # Select adaptive font size
        font_path = "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"
        font_size = 8 if cols >= 45 else (9 if cols >= 25 else 11)
        try:
            if os.path.exists(font_path):
                font = ImageFont.truetype(font_path, font_size)
            else:
                font = ImageFont.load_default()
        except Exception:
            font = ImageFont.load_default()

        if draw_grid_on_image:
            is_dense = cols >= 35

            # User requirement:
            # - Grid lines: Bright Cyan (#00FFFF) with 40% Opacity => RGBA(0, 255, 255, 102)
            # - Major lines (multiples of 10) have slightly higher opacity (60%) or thickness
            cyan_grid_color = (0, 255, 255, 102)  # Bright Cyan, 40% opacity
            cyan_major_color = (0, 255, 255, 153)  # Bright Cyan, 60% opacity

            # Draw vertical grid lines
            for c in range(1, cols):
                x = int(round(c * cell_w))
                if is_dense:
                    if c % 10 == 0:
                        fill_color = cyan_major_color
                        line_w = 2
                    else:
                        fill_color = cyan_grid_color
                        line_w = 1
                else:
                    fill_color = cyan_major_color if c % 5 == 0 else cyan_grid_color
                    line_w = 1
                draw.line([(x, 0), (x, native_h)], fill=fill_color, width=line_w)

            # Draw horizontal grid lines
            for r in range(1, rows):
                y = int(round(r * cell_h))
                if is_dense:
                    if r % 10 == 0:
                        fill_color = cyan_major_color
                        line_w = 2
                    else:
                        fill_color = cyan_grid_color
                        line_w = 1
                else:
                    fill_color = cyan_major_color if r % 5 == 0 else cyan_grid_color
                    line_w = 1
                draw.line([(0, y), (native_w, y)], fill=fill_color, width=line_w)

            # Draw box number labels and center targets
            # User requirement:
            # - Numbers: Bright Yellow (#FFFF00) with 80% opacity => RGBA(255, 255, 0, 204)
            # - Outline: Solid Black Outline (#000000) with 80% opacity => RGBA(0, 0, 0, 204)
            # - Keep numbers small but sharp so they could be easily visible
            text_fill_color = (255, 255, 0, 204)
            outline_color = (0, 0, 0, 204)

            if show_labels:
                for r in range(rows):
                    for c in range(cols):
                        box_id = r * cols + c + 1
                        bx = int(round(c * cell_w + 2))
                        by = int(round(r * cell_h + 1))

                        # Center marker (+) only when cells are large enough
                        if cell_w >= 45 and cell_h >= 35:
                            cx = int(round((c + 0.5) * cell_w))
                            cy = int(round((r + 0.5) * cell_h))
                            draw.line([(cx - 3, cy), (cx + 3, cy)], fill=(0, 255, 255, 120), width=1)
                            draw.line([(cx, cy - 3), (cx, cy + 3)], fill=(0, 255, 255, 120), width=1)

                        # Box number with 1px black outline for sharpness without dark blocking box
                        text_str = str(box_id)
                        # 8-direction stroke outline for solid black border around each glyph
                        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (1, -1), (-1, 1), (1, 1)):
                            draw.text((bx + dx, by + dy), text_str, font=font, fill=outline_color)
                        # Yellow foreground text
                        draw.text((bx, by), text_str, font=font, fill=text_fill_color)

        grid_scaled = grid_img.resize((target_w, target_h), Image.Resampling.LANCZOS) if scale < 1.0 else grid_img
        grid_buf = io.BytesIO()
        grid_scaled.save(grid_buf, format="JPEG", quality=quality, optimize=True)
        grid_b64 = f"data:image/jpeg;base64,{base64.b64encode(grid_buf.getvalue()).decode('utf-8')}"

        # 4. Generate structured boxes list
        boxes = self.get_all_grid_boxes(cols=cols, rows=rows, screen_w=native_w, screen_h=native_h)

        # 5. Cache metrics
        self._save_cached_metrics(native_w, native_h, target_w, target_h)

        latency_ms = (time.perf_counter() - start_time) * 1000.0

        return {
            "success": True,
            "grid_base64": grid_b64,
            "clean_base64": clean_b64,
            "screen_w": native_w,
            "screen_h": native_h,
            "img_w": target_w,
            "img_h": target_h,
            "cols": cols,
            "rows": rows,
            "total_boxes": cols * rows,
            "boxes": boxes,
            "latency_ms": round(latency_ms, 2),
        }

    async def locate_element_box2d(
        self,
        target_description: str,
        llm_client: Any = None,
    ) -> dict[str, Any]:
        """Dynamically detect an on-screen element by description using a clean screenshot.

        Returns:
            dict containing:
                box_2d: [ymin, xmin, ymax, xmax] in 0..1000 scale
                native_x: native X coordinate of center
                native_y: native Y coordinate of center
                label: target label or description
        """
        if llm_client is None:
            from core.gemini_client import GeminiClient
            llm_client = GeminiClient()

        # Capture fresh clean screen
        snap = self.capture_clean_screen(max_width=1280, quality=65, hide_sam_window=False)
        screen_w = snap["screen_w"]
        screen_h = snap["screen_h"]

        prompt = (
            f"Locate the UI element on screen described as: '{target_description}'.\n"
            "Return ONLY a JSON object with this exact schema:\n"
            "```json\n"
            "{\n"
            '  "box_2d": [ymin, xmin, ymax, xmax],\n'
            f'  "label": "{target_description}"\n'
            "}\n"
            "```\n"
            "Where ymin, xmin, ymax, xmax are normalized integers between 0 and 1000 representing "
            "the bounding box on the screen (0,0 is top-left, 1000,1000 is bottom-right)."
        )

        resp_text = await llm_client.generate_multimodal(
            prompt=prompt,
            image_bytes=snap["jpeg_bytes"],
            mime_type="image/jpeg",
        )

        # Parse JSON from response
        box_2d = [0, 0, 0, 0]
        label = target_description
        try:
            json_match = re.search(r"\{.*\}", resp_text, re.DOTALL)
            if json_match:
                parsed = json.loads(json_match.group(0))
                if "box_2d" in parsed and len(parsed["box_2d"]) == 4:
                    box_2d = [float(v) for v in parsed["box_2d"]]
                    label = parsed.get("label", target_description)
        except Exception:
            # Fallback: search for 4 numbers
            numbers = re.findall(r"\b\d+\b", resp_text)
            if len(numbers) >= 4:
                box_2d = [float(n) for n in numbers[:4]]

        nx, ny = self.box2d_to_native(box_2d, screen_w, screen_h)
        return {
            "box_2d": box_2d,
            "native_x": nx,
            "native_y": ny,
            "label": label,
            "screen_w": screen_w,
            "screen_h": screen_h,
        }

    # Backward compatibility mock for legacy Set-of-Mark callers
    def capture_annotated_desktop(self, *args, **kwargs) -> tuple[dict[str, Any], dict[int, Any]]:
        """Backward compatibility for legacy SoM callers: returns clean capture and empty badges."""
        snap = self.capture_clean_screen(hide_sam_window=False)
        return snap, {}


# Module-level convenience functions
_global_engine: Optional[VisionEngine] = None


def get_vision_engine() -> VisionEngine:
    global _global_engine
    if _global_engine is None:
        _global_engine = VisionEngine()
    return _global_engine


def capture_clean_screen(max_width: int = 1280, quality: int = 65, hide_sam_window: bool = False) -> dict[str, Any]:
    return get_vision_engine().capture_clean_screen(
        max_width=max_width, quality=quality, hide_sam_window=hide_sam_window
    )


def norm_to_native(x_norm: float, y_norm: float, screen_w: Optional[int] = None, screen_h: Optional[int] = None) -> tuple[int, int]:
    return get_vision_engine().norm_to_native(x_norm, y_norm, screen_w, screen_h)


def box2d_to_native(box_2d: list[float], screen_w: Optional[int] = None, screen_h: Optional[int] = None) -> tuple[int, int]:
    return get_vision_engine().box2d_to_native(box_2d, screen_w, screen_h)


def scale_to_native(x: float, y: float, img_w: Optional[int] = None, img_h: Optional[int] = None) -> tuple[int, int]:
    return get_vision_engine().scale_to_native(x, y, img_w, img_h)

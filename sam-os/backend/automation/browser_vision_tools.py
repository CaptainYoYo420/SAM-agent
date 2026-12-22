from __future__ import annotations

import base64
import json
import re
import uuid
from pathlib import Path
from typing import Any, Dict, Optional

from automation.media_downloader import get_media_cache_dir
from automation.samtools_bridge import get_samtools_bridge


def _locate_target_in_png(png_bytes: bytes, target_desc: str, width: int, height: int) -> Dict[str, Any]:
    """Use Gemini Vision to locate a UI target in a screenshot as normalized 0..1000 box -> CSS (x, y)."""
    from core.gemini_client import GeminiClient
    from google import genai
    from google.genai import types

    gc = GeminiClient()
    api_key = gc._gemini_api_key
    if not api_key:
        for prof in gc._key_profiles:
            if prof.get("provider") == "gemini" and prof.get("apiKey"):
                api_key = prof["apiKey"]
                break
    if not api_key:
        return {"ok": False, "error": "Gemini API key not configured for visual target location."}

    model = gc._gemini_model or "gemini-3.5-flash"
    if not model.startswith("gemini-"):
        model = "gemini-3.5-flash"

    prompt = (
        f"Locate the UI element described as: {json.dumps(target_desc)}.\n"
        f"Viewport size is {width}x{height} CSS pixels.\n"
        "Return ONLY valid JSON with a bounding box in normalized 0..1000 coordinates: "
        '{"found": true, "box_2d": [ymin, xmin, ymax, xmax], "label": "short label"} '
        'or {"found": false, "reason": "not visible"}.'
    )

    client = genai.Client(api_key=api_key)
    resp = client.models.generate_content(
        model=model,
        contents=[types.Part.from_bytes(data=png_bytes, mime_type="image/png"), prompt],
        config=types.GenerateContentConfig(temperature=0.1, max_output_tokens=256),
    )
    raw = (resp.text or "").strip()
    m = re.search(r"\{[\s\S]*\}", raw)
    if not m:
        return {"ok": False, "error": f"Could not parse vision coordinates from: {raw[:160]}"}
    data = json.loads(m.group(0))
    if not data.get("found"):
        return {"ok": False, "error": str(data.get("reason") or f"Target '{target_desc}' not visible on screenshot.")}
    box = data.get("box_2d")
    if not isinstance(box, list) or len(box) != 4:
        return {"ok": False, "error": f"Invalid box_2d returned: {box}"}
    ymin, xmin, ymax, xmax = [float(v) for v in box]
    x = max(1, min(width - 1, round(((xmin + xmax) / 2000.0) * width)))
    y = max(1, min(height - 1, round(((ymin + ymax) / 2000.0) * height)))
    return {"ok": True, "x": x, "y": y, "box_2d": box, "label": data.get("label", target_desc)}


def capture_browser_screenshot_file(
    tab_name: Optional[str] = None,
    find_target: str = "",
) -> Dict[str, Any]:
    """Capture Chrome tab viewport PNG to ~/.sam/media_cache/ and optionally locate a UI target via Vision."""
    bridge = get_samtools_bridge()
    if not bridge.is_connected:
        return {"status": "failed", "error": "SamTools Chrome extension is not connected."}

    shot_res = bridge.capture_screenshot(tab_name=tab_name)
    if shot_res.get("status") != "SUCCESS" or not shot_res.get("screenshot"):
        return {"status": "failed", "error": shot_res.get("error", "Failed capturing screenshot.")}

    raw_b64 = str(shot_res["screenshot"]).strip()
    if "," in raw_b64 and raw_b64.startswith("data:"):
        raw_b64 = raw_b64.split(",", 1)[1]
    png_bytes = base64.b64decode(raw_b64)

    vp = bridge.get_viewport_size(tab_name=tab_name)
    width = int(vp.get("width") or 1280)
    height = int(vp.get("height") or 800)

    out_path = get_media_cache_dir() / f"screen_{uuid.uuid4().hex[:8]}.png"
    out_path.write_bytes(png_bytes)

    result: Dict[str, Any] = {
        "status": "success",
        "file_path": str(out_path),
        "width": width,
        "height": height,
    }

    target_q = str(find_target or "").strip()
    if target_q:
        try:
            loc = _locate_target_in_png(png_bytes, target_q, width, height)
            if loc.get("ok"):
                result["x"] = loc["x"]
                result["y"] = loc["y"]
                result["box_2d"] = loc.get("box_2d")
                result["target_label"] = loc.get("label")
            else:
                result["locate_error"] = loc.get("error")
        except Exception as exc:
            result["locate_error"] = str(exc)

    return result


def coordinate_click_and_type(
    x: Optional[int] = None,
    y: Optional[int] = None,
    action: str = "click",
    text: str = "",
    press_enter: bool = False,
    visual_target: str = "",
    tab_name: Optional[str] = None,
) -> Dict[str, Any]:
    """Click, type, or clear at viewport CSS (x, y) coordinates (or locate automatically via visual_target)."""
    bridge = get_samtools_bridge()
    if not bridge.is_connected:
        return {"status": "failed", "error": "SamTools Chrome extension is not connected."}

    screenshot_path = ""
    if x is None or y is None:
        v_target = str(visual_target or "").strip()
        if not v_target:
            return {"status": "failed", "error": "Provide (x, y) coordinates or visual_target description."}
        cap = capture_browser_screenshot_file(tab_name=tab_name, find_target=v_target)
        if cap.get("status") != "success":
            return {"status": "failed", "error": cap.get("error", "Screenshot capture failed.")}
        screenshot_path = cap.get("file_path", "")
        if "x" not in cap or "y" not in cap:
            return {
                "status": "failed",
                "error": cap.get("locate_error") or f"Could not locate '{v_target}' visually on screenshot.",
                "file_path": screenshot_path,
            }
        x = int(cap["x"])
        y = int(cap["y"])

    act = str(action or "click").lower().strip()
    if act == "clear_and_type":
        clr_res = bridge.execute_coordinate_action(int(x), int(y), action_type="clear", tab_name=tab_name)
        if clr_res.get("status") != "SUCCESS":
            return {"status": "failed", "error": clr_res.get("error", "Coordinate clear failed.")}
        act_res = bridge.execute_coordinate_action(int(x), int(y), action_type="type", text_value=str(text or ""), tab_name=tab_name)
    elif act == "type":
        act_res = bridge.execute_coordinate_action(int(x), int(y), action_type="type", text_value=str(text or ""), tab_name=tab_name)
    elif act == "clear":
        act_res = bridge.execute_coordinate_action(int(x), int(y), action_type="clear", tab_name=tab_name)
    else:
        act = "click"
        act_res = bridge.execute_coordinate_action(int(x), int(y), action_type="click", tab_name=tab_name)

    if act_res.get("status") != "SUCCESS":
        return {"status": "failed", "error": act_res.get("error", f"Coordinate {act} failed at ({x}, {y}).")}

    if press_enter:
        bridge.simulate_key("Enter")

    return {
        "status": "success",
        "x": int(x),
        "y": int(y),
        "action": act,
        "text": str(text or ""),
        "press_enter": bool(press_enter),
        "file_path": screenshot_path,
    }

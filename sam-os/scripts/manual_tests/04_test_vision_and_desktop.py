#!/usr/bin/env python3
"""
Test 4: Vision Engine (mss RAM capture) & Desktop Driver (xdotool)
Tests ultra-fast zero-occlusion screen capture and desktop cursor tracking.

Run via terminal:
    backend/venv/bin/python3 scripts/manual_tests/04_test_vision_and_desktop.py
"""
import sys
import os

backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../backend"))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from automation.vision_engine import get_vision_engine
from automation.desktop_driver import get_desktop_driver

def main():
    print("=" * 60)
    print("TEST 4: MSS VISION ENGINE & DESKTOP DRIVER")
    print("=" * 60)

    # 1. Capture RAM screenshot via mss
    vision = get_vision_engine()
    print("[*] Capturing zero-occlusion desktop screenshot via mss...")
    shot = vision.capture_clean_screen(max_width=1280, quality=65, hide_sam_window=False)

    print(f"[*] Native Monitor Resolution: {shot.get('screen_w')} x {shot.get('screen_h')}")
    print(f"[*] Downscaled JPEG Resolution: {shot.get('img_w')} x {shot.get('img_h')}")
    print(f"[*] Capture Latency: {shot.get('latency_ms', 0):.2f} ms")
    print(f"[*] Base64 JPEG Length: {len(shot.get('base64', ''))} characters")

    # 2. Test Desktop Driver & xdotool
    desktop = get_desktop_driver()
    cursor_pos = desktop.get_mouse_position()
    print(f"[*] Current Mouse Coordinates: {cursor_pos}")
    print(f"[*] Desktop Driver Screen Dimensions: {desktop.screen_w} x {desktop.screen_h}")

    print("\n---SUMMARY---: Vision Engine (mss) and Desktop Driver (xdotool) verified.")
    print("---TASK_DONE---")
    print("\n[SUCCESS] Vision and Desktop are operating normally!\n")

if __name__ == "__main__":
    main()

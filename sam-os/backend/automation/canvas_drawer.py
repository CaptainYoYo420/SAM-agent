from __future__ import annotations

import math
import subprocess
import time
from typing import Any, Optional

from automation.vision_engine import get_vision_engine


def _generate_circle_points(cx: float, cy: float, r: float, num_points: int = 36, start_angle: float = 0.0, end_angle: float = 2 * math.pi) -> list[tuple[int, int]]:
    """Generate points along a circular arc."""
    points = []
    angle_step = (end_angle - start_angle) / float(num_points)
    for i in range(num_points + 1):
        theta = start_angle + i * angle_step
        x = int(cx + r * math.cos(theta))
        y = int(cy + r * math.sin(theta))
        points.append((x, y))
    return points


def _generate_ellipse_points(cx: float, cy: float, rx: float, ry: float, num_points: int = 32) -> list[tuple[int, int]]:
    """Generate points along an ellipse."""
    points = []
    for i in range(num_points + 1):
        theta = (2 * math.pi * i) / float(num_points)
        x = int(cx + rx * math.cos(theta))
        y = int(cy + ry * math.sin(theta))
        points.append((x, y))
    return points


def get_doraemon_strokes(cx: int, cy: int, scale: float = 120.0) -> list[list[tuple[int, int]]]:
    """Generate structured multi-stroke coordinate paths for Doraemon character."""
    strokes: list[list[tuple[int, int]]] = []

    # 1. Outer Head Circle (Blue boundary)
    r_head = scale
    strokes.append(_generate_circle_points(cx, cy, r_head, num_points=36))

    # 2. Inner Face Ellipse (White area)
    rx_face = scale * 0.82
    ry_face = scale * 0.72
    cy_face = cy + int(scale * 0.15)
    strokes.append(_generate_ellipse_points(cx, cy_face, rx_face, ry_face, num_points=32))

    # 3. Left Eye (Oval)
    eye_rx = scale * 0.18
    eye_ry = scale * 0.24
    left_eye_cx = cx - int(scale * 0.20)
    eye_cy = cy - int(scale * 0.38)
    strokes.append(_generate_ellipse_points(left_eye_cx, eye_cy, eye_rx, eye_ry, num_points=20))
    # Left Pupil
    strokes.append(_generate_circle_points(left_eye_cx + int(eye_rx * 0.3), eye_cy, eye_rx * 0.3, num_points=12))

    # 4. Right Eye (Oval)
    right_eye_cx = cx + int(scale * 0.20)
    strokes.append(_generate_ellipse_points(right_eye_cx, eye_cy, eye_rx, eye_ry, num_points=20))
    # Right Pupil
    strokes.append(_generate_circle_points(right_eye_cx - int(eye_rx * 0.3), eye_cy, eye_rx * 0.3, num_points=12))

    # 5. Nose (Red Circle in center)
    nose_r = scale * 0.13
    nose_cy = cy - int(scale * 0.12)
    strokes.append(_generate_circle_points(cx, nose_cy, nose_r, num_points=16))

    # 6. Vertical Philtrum Line
    mouth_bottom = cy + int(scale * 0.45)
    strokes.append([(cx, nose_cy + int(nose_r)), (cx, mouth_bottom)])

    # 7. Big Smile Curve
    mouth_rx = scale * 0.55
    mouth_ry = scale * 0.38
    mouth_pts = []
    for i in range(17):
        t = math.pi * 0.15 + (math.pi * 0.7) * (i / 16.0)
        x = int(cx + mouth_rx * math.cos(t))
        y = int(cy + int(scale * 0.1) + mouth_ry * math.sin(t))
        mouth_pts.append((x, y))
    strokes.append(mouth_pts)

    # 8. Whiskers (3 on Left, 3 on Right)
    w_len = int(scale * 0.38)
    # Left Whiskers
    w_y1 = cy - int(scale * 0.06)
    strokes.append([(cx - int(scale * 0.2), w_y1), (cx - int(scale * 0.2) - w_len, w_y1 - int(scale * 0.08))])
    strokes.append([(cx - int(scale * 0.2), cy), (cx - int(scale * 0.2) - w_len, cy)])
    strokes.append([(cx - int(scale * 0.2), cy + int(scale * 0.06)), (cx - int(scale * 0.2) - w_len, cy + int(scale * 0.08))])
    # Right Whiskers
    strokes.append([(cx + int(scale * 0.2), w_y1), (cx + int(scale * 0.2) + w_len, w_y1 - int(scale * 0.08))])
    strokes.append([(cx + int(scale * 0.2), cy), (cx + int(scale * 0.2) + w_len, cy)])
    strokes.append([(cx + int(scale * 0.2), cy + int(scale * 0.06)), (cx + int(scale * 0.2) + w_len, cy + int(scale * 0.08))])

    # 9. Collar Band & Bell
    collar_y = cy + int(scale * 0.88)
    collar_half_w = int(scale * 0.65)
    strokes.append([(cx - collar_half_w, collar_y), (cx + collar_half_w, collar_y)])
    # Bell (Circle)
    bell_r = scale * 0.16
    bell_cy = collar_y + int(bell_r * 0.8)
    strokes.append(_generate_circle_points(cx, bell_cy, bell_r, num_points=16))

    return strokes


def get_shape_strokes(subject: str, cx: int, cy: int, size: float = 100.0) -> list[list[tuple[int, int]]]:
    """Retrieve geometric or character stroke path for given subject."""
    s = subject.lower().strip()
    if "doraemon" in s:
        return get_doraemon_strokes(cx, cy, scale=size)

    if s in ("star", "5-star"):
        pts = []
        outer_r = size
        inner_r = size * 0.42
        for i in range(11):
            angle = -math.pi / 2.0 + (i * math.pi / 5.0)
            r = outer_r if (i % 2 == 0) else inner_r
            pts.append((int(cx + r * math.cos(angle)), int(cy + r * math.sin(angle))))
        return [pts]

    if s in ("heart", "love"):
        pts = []
        for i in range(41):
            t = (2 * math.pi * i) / 40.0
            # Parametric heart curve
            x = int(cx + (size / 16.0) * (16 * (math.sin(t) ** 3)))
            y = int(cy - (size / 16.0) * (13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t)))
            pts.append((x, y))
        return [pts]

    if s in ("circle", "oval"):
        return [_generate_circle_points(cx, cy, size, num_points=36)]

    if s in ("rectangle", "square", "box"):
        half = int(size)
        return [[(cx - half, cy - half), (cx + half, cy - half), (cx + half, cy + half), (cx - half, cy + half), (cx - half, cy - half)]]

    # Fallback to star
    return get_shape_strokes("star", cx, cy, size)


def draw_shape_or_character(
    subject: str = "doraemon",
    canvas_center: Optional[tuple[int, int]] = None,
    size: float = 110.0,
    speed: float = 0.015,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Execute smooth drawing of a character or shape on the active screen canvas via xdotool."""
    screen_w, screen_h = get_vision_engine().get_screen_dimensions()
    cx, cy = canvas_center or (screen_w // 2, screen_h // 2)

    strokes = get_shape_strokes(subject, cx, cy, size=size)
    total_strokes = len(strokes)
    total_points = sum(len(st) for st in strokes)

    t0 = time.time()
    if not dry_run:
        from automation.os_desktop_compat import mouse_down, mouse_move, mouse_up
        for stroke in strokes:
            if not stroke:
                continue
            # Move without drag to first point
            start_x, start_y = stroke[0]
            mouse_move(start_x, start_y, sync=True)
            time.sleep(0.02)

            # Mouse down to start drawing stroke
            mouse_down(1)
            for x, y in stroke[1:]:
                mouse_move(x, y, sync=True)
                if speed > 0:
                    time.sleep(speed)
            mouse_up(1)
            time.sleep(0.02)

    duration = round(time.time() - t0, 2)
    return {
        "success": True,
        "subject": subject,
        "center": (cx, cy),
        "total_strokes": total_strokes,
        "total_points": total_points,
        "duration_sec": duration,
        "dry_run": dry_run,
    }


class CanvasDrawer:
    """Parametric canvas drawer helper class."""

    def draw(
        self,
        subject: str = "doraemon",
        canvas_center: Optional[tuple[int, int]] = None,
        size: float = 110.0,
        speed: float = 0.015,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        return draw_shape_or_character(
            subject=subject,
            canvas_center=canvas_center,
            size=size,
            speed=speed,
            dry_run=dry_run,
        )


canvas_drawer = CanvasDrawer()

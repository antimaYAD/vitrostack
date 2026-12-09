"""Sliding-window design: split a window opening into 2, 3 or 4 shutters and check each shutter's glass.

Geometry follows a typical aluminium sliding section (domal / slim series):
- Shutters run into jamb pockets: the frame takes `FRAME_SIDE_MM` off each side of the opening width
  and `FRAME_HEIGHT_MM` off the height.
- Neighbouring shutters on different tracks overlap at an interlock of `INTERLOCK_MM`.
  Two shutters on the same track (centre of a 4-shutter window) meet at a meeting stile with no overlap.
- Glass sits inside the shutter frame: `SASH_W_DED_MM` off the shutter width, `SASH_H_DED_MM` off its height.
Each shutter's glass is checked as a four-edge supported pane at the project's IS 875 design pressure.
"""
from __future__ import annotations

from .glass import check_plate, parse_glass_spec

FRAME_SIDE_MM = 25
FRAME_HEIGHT_MM = 50
INTERLOCK_MM = 30
SASH_W_DED_MM = 80
SASH_H_DED_MM = 90
GLASS_KG_PER_M2_MM = 2.5
MAX_SHUTTER_WIDTH_MM = 1200   # used to suggest a shutter count
MIN_GLASS_WIDTH_MM = 300
MAX_SHUTTER_KG = 100          # typical twin-roller limit

SHUTTER_OPTIONS = (2, 3, 4)
# Track of each shutter, left to right. 0 = front (room side) track.
TRACK_LAYOUT = {2: [0, 1], 3: [0, 1, 2], 4: [0, 1, 1, 0]}
# Direction each shutter opens: -1 left, +1 right, 0 both.
SLIDE_DIR = {2: [1, -1], 3: [1, 0, -1], 4: [1, -1, 1, -1]}
LAYOUT_LABEL = {2: "2 shutters · 2 tracks", 3: "3 shutters · 3 tracks", 4: "4 shutters · 2 tracks (centre meeting)"}

ASSUMPTIONS = [
    f"Frame takes {FRAME_SIDE_MM} mm per side off the width and {FRAME_HEIGHT_MM} mm off the height.",
    f"Interlock overlap {INTERLOCK_MM} mm between shutters on different tracks; centre meeting stile has no overlap.",
    f"Glass = shutter − {SASH_W_DED_MM} mm (width) and − {SASH_H_DED_MM} mm (height).",
    "Each shutter's glass checked as a four-edge supported pane at the IS 875 design pressure.",
    "Typical aluminium sliding section – confirm deductions against your profile system's catalogue.",
]


def suggest_shutters(width_mm: int) -> int:
    for n in SHUTTER_OPTIONS:
        if shutter_width(width_mm, n) <= MAX_SHUTTER_WIDTH_MM:
            return n
    return SHUTTER_OPTIONS[-1]


def _overlaps(n: int) -> int:
    t = TRACK_LAYOUT[n]
    return sum(1 for a, b in zip(t, t[1:]) if a != b)


def shutter_width(width_mm: int, n: int) -> int:
    return round((width_mm - 2 * FRAME_SIDE_MM + _overlaps(n) * INTERLOCK_MM) / n)


def design_window(width_mm: int, height_mm: int, shutters: int | None, glass_spec: str,
                  pressure_kpa: float, quantity: int = 1) -> dict:
    auto = suggest_shutters(width_mm)
    n = shutters if shutters in SHUTTER_OPTIONS else auto
    spec = parse_glass_spec(glass_spec)
    sw, sh = shutter_width(width_mm, n), height_mm - FRAME_HEIGHT_MM
    gw, gh = sw - SASH_W_DED_MM, sh - SASH_H_DED_MM
    warnings: list[str] = []
    if gw < MIN_GLASS_WIDTH_MM:
        warnings.append(f"Glass only {gw} mm wide with {n} shutters – use fewer shutters or a fixed window.")
    if gh <= 0 or gw <= 0:
        raise ValueError(f"{width_mm} × {height_mm} mm is too small for a {n}-shutter sliding window")
    chk = check_plate(spec, gw, gh, pressure_kpa)
    weight = round(gw * gh / 1e6 * spec.nominal_mm * GLASS_KG_PER_M2_MM, 1)
    if weight > MAX_SHUTTER_KG:
        warnings.append(f"Shutter glass weighs {weight} kg – above {MAX_SHUTTER_KG} kg for standard rollers; use heavy-duty rollers or more shutters.")
    # Drawing positions (mm from the window's top-left corner).
    tracks, xs = TRACK_LAYOUT[n], [FRAME_SIDE_MM]
    for i in range(1, n):
        xs.append(xs[-1] + sw - (INTERLOCK_MM if tracks[i] != tracks[i - 1] else 0))
    y = FRAME_HEIGHT_MM / 2
    items = [{"index": i + 1, "track": tracks[i], "slide": SLIDE_DIR[n][i], "width_mm": sw,
              "height_mm": sh, "glass_width_mm": gw, "glass_height_mm": gh,
              "x_mm": xs[i], "y_mm": y, "glass_x_mm": xs[i] + SASH_W_DED_MM / 2,
              "glass_y_mm": y + SASH_H_DED_MM / 2} for i in range(n)]
    return {
        "shutters": n, "auto_shutters": auto, "saved": shutters in SHUTTER_OPTIONS,
        "tracks": max(TRACK_LAYOUT[n]) + 1, "layout_label": LAYOUT_LABEL[n],
        "shutter_width_mm": sw, "shutter_height_mm": sh, "glass_width_mm": gw, "glass_height_mm": gh,
        "glass_weight_kg": weight, "check": chk, "pass": chk["pass"] and weight <= MAX_SHUTTER_KG,
        "items": items, "warnings": warnings,
        "glass_pieces": n * quantity, "glass_area_m2": round(gw * gh * n * quantity / 1e6, 2),
        "options": {str(k): {"shutter_width_mm": shutter_width(width_mm, k),
                             "glass_width_mm": shutter_width(width_mm, k) - SASH_W_DED_MM} for k in SHUTTER_OPTIONS},
    }


def design_project(p) -> dict:
    if not p.wind:
        raise ValueError("Run the IS 875 check first – the shutter glass is checked at its design pressure.")
    pressure = p.wind["design_pressure_kpa"]
    windows = []
    for x in p.panels:
        d = design_window(x.width_mm, x.height_mm, x.shutters, p.glass_spec, pressure, x.quantity)
        windows.append({"panel_id": x.id, "tag": x.tag, "width_mm": x.width_mm, "height_mm": x.height_mm,
                        "quantity": x.quantity, **d})
    return {"design_pressure_kpa": pressure, "glass_spec": p.glass_spec,
            "glass_label": parse_glass_spec(p.glass_spec).label, "windows": windows,
            "all_pass": all(w["pass"] for w in windows),
            "total_glass_pieces": sum(w["glass_pieces"] for w in windows),
            "total_glass_area_m2": round(sum(w["glass_area_m2"] for w in windows), 2),
            "assumptions": ASSUMPTIONS}

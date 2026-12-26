#!/usr/bin/env python3
# Copyright 2026 meso4444
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""
octo_generator_v2.py — OctoMatrix animated avatar generator (v2)

Drop-in replacement for octo_generator.py (v1).
Only difference: generates animated WebM (VP9, 512×512, transparent) instead of static PNG.

Avatar deployment flow (identical to v1):
  First-blood  → generates all moods, packs ZIP, extracts to local avatar/ dir
  Has avatar   → generates all moods, packs ZIP, POSTs to router /api/internal/avatar/update

CLI (mirrors v1 exactly):
    python3 octo_generator_v2.py --color R G B --headgear crown --token TOKEN
    python3 octo_generator_v2.py --color 130 80 200 --eyewear glasses --blush_style hearts --token abc123
"""

import os, sys, io, re, zipfile, argparse, requests


import math, subprocess, shutil, random, time
from PIL import Image, ImageDraw

try:      # shared module for the avatar parameter file (avatar_params.json); an old toolbox copy without it still generates, it just does not write the file
    import octo_avatar_params as _avatar_params
except Exception:
    _avatar_params = None

# ─── Phase 4: Cat / Devil shape library (merged from octo_generator_cat_series.py /
# octo_generator_devil_series.py, merged directly into this file on 2026-07-20 at Kenzan's
# instruction instead of a separate octo_generator_pro.py) ─────────────────────────────
#
# When shape != 'default' the headgear field becomes a shape-style key (the original
# scripts' encoding is kept as is, not redesigned), and the original scripts' "headgear
# style -> force-override body_rgb" binding logic is kept (Kenzan warned that this binding
# is easy to drop during a merge: if only the ear/horn drawing is moved and this part is
# left out, the skin colour no longer matches the style).

CAT_STARRY_STYLES = ['cat_starry_midnight', 'cat_starry_twilight', 'cat_starry_nebula',
                      'cat_starry_ocean', 'cat_starry_aurora']

CAT_BODY_COLOR_MAP = {
    'white': (240, 240, 240), 'black': (60, 60, 60), 'pink': (255, 182, 193),
    'blue': (135, 206, 235), 'brown': (210, 180, 140), 'yellow': (255, 235, 59),
    'calico': (250, 235, 215), 'tiger': (255, 165, 0), 'galaxy': (40, 40, 80),
    'floral': (144, 238, 144),
    'starry_midnight': (30, 45, 80), 'starry_twilight': (50, 35, 80), 'starry_nebula': (70, 35, 90),
    'starry_ocean': (30, 70, 100), 'starry_aurora': (30, 100, 70),
}

DEVIL_BODY_COLOR_MAP = {
    'devil_leopard': (255, 200, 50), 'devil_fire': (255, 80, 40),
    'devil_steampunk': (189, 195, 199), 'devil_crystal': (220, 240, 255),
    'devil_shadow': (40, 20, 60), 'devil_galaxy': (50, 30, 80),
}

SHAPE_OPTS = ['default', 'cat', 'devil']


def resolve_shape(headgear, shape, body_rgb):
    """Single source of truth for the shape/headgear → (cat_ear_version, cat_ear_style,
    devil_style, body_rgb) resolution. Must be called once per frame BEFORE body_rgb is
    used anywhere (generate_octopus_image's own body fill, and every draw_overlay/
    make_*_frame erase-fill that redraws body-coloured patches on top) — resolving it
    only inside generate_octopus_image() is not enough, since generate_frame() and the
    make_*_frame helpers also paint body_rgb directly for their own erase/redraw steps,
    and would otherwise still use the un-overridden colour, producing a colour-mismatched
    patch (caught via actual webm frame inspection, see Kenzan's "headgear/skin colour binding" warning).

    Public headgear names carry no version numbers: every cat-ear style name is
    prefixed with the shared cat_ family tag (mirroring devil_'s own-series prefix),
    and each of the five cat-ear art generations then keeps its own descriptive
    sub-family prefix (cat_round/cat_classic/cat_mecha/cat_crystal/cat_fairy) instead
    of v10/v13/v15/v18/v19; cat_starry_* follows the same cat_ prefix convention.
    cat_ear_version below stays an internal v10/v13/v15/v18/v19 tag purely to pick
    which _draw_cat_ears() branch renders the ears — it is never user-facing, and
    cat_ear_style itself stays the bare colour/theme key (cat_ prefix and sub-family
    prefix both stripped) so the existing _draw_cat_ears() elif chains need no change."""
    cat_ear_version = cat_ear_style = None
    devil_style = None
    if shape == "cat":
        if headgear.startswith("cat_round_"):     cat_ear_version, cat_ear_style = "v10", headgear[10:]
        elif headgear.startswith("cat_classic_"): cat_ear_version, cat_ear_style = "v13", headgear[12:]
        elif headgear.startswith("cat_mecha_"):   cat_ear_version, cat_ear_style = "v15", headgear[10:]
        elif headgear.startswith("cat_crystal_"): cat_ear_version, cat_ear_style = "v18", headgear[12:]
        elif headgear.startswith("cat_fairy_"):   cat_ear_version, cat_ear_style = "v19", headgear[10:]
        elif headgear in CAT_STARRY_STYLES: cat_ear_version, cat_ear_style = "v15", headgear[4:]
        else: cat_ear_version, cat_ear_style = "none", headgear
        if cat_ear_style in CAT_BODY_COLOR_MAP:
            body_rgb = CAT_BODY_COLOR_MAP[cat_ear_style]
    elif shape == "devil":
        devil_style = headgear
        if devil_style in DEVIL_BODY_COLOR_MAP:
            body_rgb = DEVIL_BODY_COLOR_MAP[devil_style]
    return cat_ear_version, cat_ear_style, devil_style, body_rgb


def rotate_points(points, angle_degrees, center):
    angle_rad = math.radians(angle_degrees)
    cos_val = math.cos(angle_rad); sin_val = math.sin(angle_rad)
    cx, cy = center
    return [(cos_val * (x - cx) - sin_val * (y - cy) + cx,
              sin_val * (x - cx) + cos_val * (y - cy) + cy) for x, y in points]


def _draw_cat_ears(draw, px, cat_ear_version, cat_ear_style):
    """Cat-ear drawing logic merged verbatim from octo_generator_cat_series.py (five generations of art style: v10/v13/v15/v18/v19)."""
    B = (44, 44, 44, 255); GOLD = (255, 215, 0, 255); W = (255, 255, 255, 255)
    RED = (255, 90, 90, 255); SKY = (135, 206, 235, 255); YELLOW = (255, 235, 59, 255)
    PINK = (255, 182, 193, 255); GREEN = (46, 204, 113, 255); PURPLE = (155, 89, 182, 255)
    SILVER = (189, 195, 199, 255); TAN = (210, 180, 140, 255); ORANGE = (255, 127, 80, 255)

    if cat_ear_version in ["v10", "v13"]:
        def draw_ref_ears_base(main_color, inner_color, outline_color=None, version="v13"):
            fill_out = outline_color if outline_color else main_color
            l_center = (24, 23) if version == "v10" else (23, 23)
            r_center = (41, 23) if version == "v10" else (42, 23)
            if version == "v10":
                l_outline = rotate_points([(19, 25), (21, 15), (24, 11), (29, 16), (30, 21), (26, 21), (22, 23)], -15, l_center)
                r_outline = rotate_points([(46, 25), (44, 15), (41, 11), (36, 16), (35, 21), (39, 21), (43, 23)], 15, r_center)
                l_inner = rotate_points([(23, 19), (24, 16), (25, 15), (26, 16), (27, 19), (25, 20)], -15, l_center)
                r_inner = rotate_points([(42, 19), (41, 16), (40, 15), (39, 16), (38, 19), (40, 20)], 15, r_center)
                l_fluff = rotate_points([(20, 25), (22, 20), (23, 23), (26, 19), (27, 22), (29, 20), (30, 21), (26, 21), (22, 23)], -15, l_center)
                r_fluff = rotate_points([(45, 25), (43, 20), (42, 23), (39, 19), (38, 22), (36, 20), (35, 21), (39, 21), (43, 23)], 15, r_center)
                l_fluff_line = rotate_points([(22, 20), (23, 23), (26, 19), (27, 22), (29, 20)], -15, l_center)
                r_fluff_line = rotate_points([(43, 20), (42, 23), (39, 19), (38, 22), (36, 20)], 15, r_center)
                if outline_color:
                    l_outer = rotate_points([(20, 24), (22, 16), (24, 12), (28, 16), (29, 20), (26, 21), (23, 22)], -15, l_center)
                    r_outer = rotate_points([(45, 24), (43, 16), (41, 12), (37, 16), (36, 20), (39, 21), (42, 22)], 15, r_center)
            else:  # v13
                l_outline = rotate_points([(20, 24), (19, 19), (20, 15), (23, 11), (28, 16), (29, 21), (25, 21), (21, 23)], -15, l_center)
                r_outline = rotate_points([(45, 24), (46, 19), (45, 15), (42, 11), (37, 16), (36, 21), (40, 21), (44, 23)], 15, r_center)
                l_inner = rotate_points([(22, 19), (23, 16), (24, 15), (25, 16), (26, 19), (24, 20)], -15, l_center)
                r_inner = rotate_points([(43, 19), (42, 16), (41, 15), (40, 16), (39, 19), (41, 20)], 15, r_center)
                l_fluff = rotate_points([(20, 24), (20, 20), (22, 23), (25, 19), (26, 22), (28, 20), (29, 21), (25, 21), (21, 23)], -15, l_center)
                r_fluff = rotate_points([(45, 24), (45, 20), (43, 23), (40, 19), (39, 22), (37, 20), (36, 21), (40, 21), (44, 23)], 15, r_center)
                l_fluff_line = rotate_points([(21, 20), (22, 23), (25, 19), (26, 22), (28, 20)], -15, l_center)
                r_fluff_line = rotate_points([(44, 20), (43, 23), (40, 19), (39, 22), (37, 20)], 15, r_center)
                if outline_color:
                    l_outer = rotate_points([(21, 23), (20, 19), (21, 16), (23, 12), (27, 16), (28, 20), (25, 21), (22, 22)], -15, l_center)
                    r_outer = rotate_points([(44, 23), (45, 19), (44, 16), (42, 12), (38, 16), (37, 20), (40, 21), (43, 22)], 15, r_center)

            draw.polygon(l_outline, fill=fill_out)
            draw.polygon(r_outline, fill=fill_out)
            if outline_color:
                draw.polygon(l_outer, fill=main_color)
                draw.polygon(r_outer, fill=main_color)
            draw.polygon(l_inner, fill=inner_color)
            draw.polygon(r_inner, fill=inner_color)
            draw.polygon(l_fluff, fill=main_color)
            draw.polygon(r_fluff, fill=main_color)
            draw.line(l_fluff_line, fill=main_color)
            draw.line(r_fluff_line, fill=main_color)

        if cat_ear_style == "pink":
            draw_ref_ears_base(PINK, (255, 150, 180, 255), PINK, cat_ear_version)
        elif cat_ear_style == "blue":
            draw_ref_ears_base(SKY, (150, 200, 255, 255), SKY, cat_ear_version)
        elif cat_ear_style == "white":
            draw_ref_ears_base(W, W, W, cat_ear_version)
        elif cat_ear_style == "black":
            draw_ref_ears_base((70, 70, 70, 255), (100, 100, 100, 255), (70, 70, 70, 255), cat_ear_version)
        elif cat_ear_style == "brown":
            draw_ref_ears_base(TAN, (220, 190, 150, 255), TAN, cat_ear_version)
        elif cat_ear_style == "yellow":
            draw_ref_ears_base(YELLOW, (255, 240, 150, 255), YELLOW, cat_ear_version)
        elif cat_ear_style == "calico":
            CALICO_BASE = (250, 235, 215, 255) if cat_ear_version == "v13" else W
            draw_ref_ears_base(CALICO_BASE, PINK, CALICO_BASE, cat_ear_version)
            draw.ellipse([(15, 17), (19, 21)], fill=ORANGE)
            draw.ellipse([(45, 13), (49, 17)], fill=B)
        elif cat_ear_style == "tiger":
            draw_ref_ears_base(ORANGE, W, ORANGE, cat_ear_version)
            draw.line([(20, 15), (24, 13)], fill=B); draw.line([(44, 15), (40, 13)], fill=B)
        elif cat_ear_style == "galaxy":
            draw_ref_ears_base((30, 30, 60, 255), PINK, (30, 30, 60, 255), cat_ear_version)
            draw.point([(21, 15), (24, 13), (23, 17), (25, 21)], fill=W)
            draw.point([(43, 15), (40, 13), (41, 17), (39, 21)], fill=W)
        elif cat_ear_style == "floral":
            draw_ref_ears_base(GREEN, PINK, GREEN, cat_ear_version)
            draw.ellipse([(20, 23), (22, 25)], fill=PINK)
            draw.ellipse([(42, 23), (44, 25)], fill=PINK)

    elif cat_ear_version == "v15":
        STARRY_COLORS = {
            "starry_midnight": {"ear": (26, 43, 77, 255), "inner": (74, 123, 167, 255), "outline": (74, 123, 167, 255), "glow": (168, 216, 255, 200), "stars": (255, 255, 255, 255)},
            "starry_twilight": {"ear": (43, 27, 77, 255), "inner": (107, 75, 167, 255), "outline": (107, 75, 167, 255), "glow": (216, 168, 255, 200), "stars": (255, 220, 255, 255)},
            "starry_nebula": {"ear": (61, 26, 77, 255), "inner": (139, 75, 167, 255), "outline": (139, 75, 167, 255), "glow": (255, 136, 255, 200), "stars": (255, 200, 255, 255)},
            "starry_ocean": {"ear": (26, 61, 92, 255), "inner": (90, 157, 191, 255), "outline": (90, 157, 191, 255), "glow": (168, 255, 255, 200), "stars": (200, 255, 255, 255)},
            "starry_aurora": {"ear": (26, 77, 61, 255), "inner": (90, 191, 157, 255), "outline": (90, 191, 157, 255), "glow": (168, 255, 136, 200), "stars": (200, 255, 168, 255)},
        }

        def draw_starry_ears(main_color, inner_color, outline_color, glow_color, star_color):
            l_center = (23, 23); r_center = (42, 23)
            l_outline = rotate_points([(20, 24), (19, 19), (20, 15), (23, 11), (28, 16), (29, 21), (25, 21), (21, 23)], -15, l_center)
            r_outline = rotate_points([(45, 24), (46, 19), (45, 15), (42, 11), (37, 16), (36, 21), (40, 21), (44, 23)], 15, r_center)
            l_inner = rotate_points([(22, 19), (23, 16), (24, 15), (25, 16), (26, 19), (24, 20)], -15, l_center)
            r_inner = rotate_points([(43, 19), (42, 16), (41, 15), (40, 16), (39, 19), (41, 20)], 15, r_center)
            draw.polygon(l_outline, outline=glow_color, width=2)
            draw.polygon(r_outline, outline=glow_color, width=2)
            draw.polygon(l_outline, outline=outline_color, width=1)
            draw.polygon(r_outline, outline=outline_color, width=1)
            draw.polygon(l_inner, outline=inner_color, width=1)
            draw.polygon(r_inner, outline=inner_color, width=1)
            random.seed(hash(cat_ear_style) % 2**32)
            for _ in range(random.randint(8, 12)):
                lx_star = random.randint(22, 28); ly_star = random.randint(15, 22)
                l_star = rotate_points([(lx_star, ly_star)], -15, l_center)[0]
                if 20 <= l_star[0] <= 29 and 11 <= l_star[1] <= 24:
                    px[l_star[0], l_star[1]] = star_color
            random.seed(hash(cat_ear_style) % 2**32 + 1)
            for _ in range(random.randint(8, 12)):
                rx_star = random.randint(37, 43); ry_star = random.randint(15, 22)
                r_star = rotate_points([(rx_star, ry_star)], 15, r_center)[0]
                if 36 <= r_star[0] <= 45 and 11 <= r_star[1] <= 24:
                    px[r_star[0], r_star[1]] = star_color

        def draw_mecha_ears(main_color, neon_color, panel_color):
            l_center = (23, 23); r_center = (42, 23)
            l_outline = rotate_points([(20, 24), (19, 19), (20, 15), (23, 11), (28, 16), (29, 21), (25, 21), (21, 23)], -15, l_center)
            r_outline = rotate_points([(45, 24), (46, 19), (45, 15), (42, 11), (37, 16), (36, 21), (40, 21), (44, 23)], 15, r_center)
            l_inner = rotate_points([(22, 19), (23, 16), (24, 15), (25, 16), (26, 19), (24, 20)], -15, l_center)
            r_inner = rotate_points([(43, 19), (42, 16), (41, 15), (40, 16), (39, 19), (41, 20)], 15, r_center)
            draw.polygon(l_outline, fill=main_color)
            draw.polygon(r_outline, fill=main_color)
            l_gap = rotate_points([(23, 11), (25, 21)], -15, l_center)
            r_gap = rotate_points([(42, 11), (40, 21)], 15, r_center)
            draw.line(l_gap, fill=(30, 30, 30, 255), width=1)
            draw.line(r_gap, fill=(30, 30, 30, 255), width=1)
            draw.polygon(l_inner, fill=panel_color)
            draw.polygon(r_inner, fill=panel_color)
            l_neon = rotate_points([(24, 16), (25, 19)], -15, l_center)
            r_neon = rotate_points([(41, 16), (40, 19)], 15, r_center)
            draw.line(l_neon, fill=neon_color, width=2)
            draw.line(r_neon, fill=neon_color, width=2)
            l_ant_base = rotate_points([(20, 15), (18, 9)], -15, l_center)
            r_ant_base = rotate_points([(45, 15), (47, 9)], 15, r_center)
            draw.line(l_ant_base, fill=(100, 100, 100, 255), width=1)
            draw.line(r_ant_base, fill=(100, 100, 100, 255), width=1)
            l_ant_tip = rotate_points([(18, 9)], -15, l_center)[0]
            r_ant_tip = rotate_points([(47, 9)], 15, r_center)[0]
            draw.ellipse([l_ant_tip[0] - 1, l_ant_tip[1] - 1, l_ant_tip[0] + 1, l_ant_tip[1] + 1], fill=neon_color)
            draw.ellipse([r_ant_tip[0] - 1, r_ant_tip[1] - 1, r_ant_tip[0] + 1, r_ant_tip[1] + 1], fill=neon_color)

        if cat_ear_style == "white": draw_mecha_ears((220, 220, 220, 255), SKY, (80, 80, 80, 255))
        elif cat_ear_style == "black": draw_mecha_ears((50, 50, 50, 255), RED, (20, 20, 20, 255))
        elif cat_ear_style == "pink": draw_mecha_ears(PINK, W, (150, 80, 100, 255))
        elif cat_ear_style == "blue": draw_mecha_ears(SKY, W, (50, 100, 150, 255))
        elif cat_ear_style == "brown": draw_mecha_ears(TAN, ORANGE, (80, 60, 40, 255))
        elif cat_ear_style == "yellow": draw_mecha_ears(YELLOW, (255, 100, 0, 255), (150, 130, 20, 255))
        elif cat_ear_style == "calico":
            draw_mecha_ears((250, 235, 215, 255), SKY, (80, 80, 80, 255))
            draw.rectangle([(16, 17), (18, 19)], fill=ORANGE)
            draw.rectangle([(46, 14), (48, 16)], fill=B)
        elif cat_ear_style == "tiger":
            draw_mecha_ears(ORANGE, W, (80, 50, 20, 255))
            draw.line([(20, 15), (23, 14)], fill=B, width=1); draw.line([(45, 15), (42, 14)], fill=B, width=1)
        elif cat_ear_style == "galaxy": draw_mecha_ears((40, 40, 80, 255), (0, 255, 255, 255), (20, 20, 40, 255))
        elif cat_ear_style == "floral": draw_mecha_ears(GREEN, PINK, (50, 100, 50, 255))
        elif cat_ear_style in STARRY_COLORS:
            colors = STARRY_COLORS[cat_ear_style]
            draw_starry_ears(colors["ear"], colors["inner"], colors["outline"], colors["glow"], colors["stars"])

    elif cat_ear_version == "v18":
        def draw_crystal_ears(main_color, facet1_color, facet2_color, highlight_color=W):
            l_center = (23, 23); r_center = (42, 23)
            l_outline = rotate_points([(20, 24), (19, 19), (20, 15), (23, 11), (28, 16), (29, 21), (25, 21), (21, 23)], -15, l_center)
            r_outline = rotate_points([(45, 24), (46, 19), (45, 15), (42, 11), (37, 16), (36, 21), (40, 21), (44, 23)], 15, r_center)
            l_mid = rotate_points([(21, 21), (21, 16), (23, 13), (26, 16), (27, 20), (24, 20)], -15, l_center)
            r_mid = rotate_points([(44, 21), (44, 16), (42, 13), (39, 16), (38, 20), (41, 20)], 15, r_center)
            l_core = rotate_points([(22, 19), (23, 15), (25, 16), (25, 19), (24, 19)], -15, l_center)
            r_core = rotate_points([(43, 19), (42, 15), (40, 16), (40, 19), (41, 19)], 15, r_center)
            draw.polygon(l_outline, fill=main_color)
            draw.polygon(r_outline, fill=main_color)
            draw.polygon(l_mid, fill=facet1_color)
            draw.polygon(r_mid, fill=facet1_color)
            draw.polygon(l_core, fill=facet2_color)
            draw.polygon(r_core, fill=facet2_color)
            l_sparkle = rotate_points([(22, 13)], -15, l_center)[0]
            r_sparkle = rotate_points([(43, 13)], 15, r_center)[0]

            def draw_sparkle(cx, cy, color):
                draw.line([(cx - 2, cy), (cx + 2, cy)], fill=color, width=1)
                draw.line([(cx, cy - 2), (cx, cy + 2)], fill=color, width=1)
                draw.point((cx, cy), fill=W)
            draw_sparkle(l_sparkle[0], l_sparkle[1], highlight_color)
            draw_sparkle(r_sparkle[0], r_sparkle[1], highlight_color)
            l_edge = rotate_points([(23, 11), (20, 15), (19, 19)], -15, l_center)
            r_edge = rotate_points([(42, 11), (45, 15), (46, 19)], 15, r_center)
            draw.line(l_edge, fill=highlight_color, width=1)
            draw.line(r_edge, fill=highlight_color, width=1)

        if cat_ear_style == "white": draw_crystal_ears((200, 200, 210, 255), (230, 230, 240, 255), W, SKY)
        elif cat_ear_style == "black": draw_crystal_ears((40, 40, 40, 255), (80, 80, 80, 255), (120, 120, 120, 255), SILVER)
        elif cat_ear_style == "pink": draw_crystal_ears((220, 100, 150, 255), (250, 150, 180, 255), (255, 200, 220, 255), W)
        elif cat_ear_style == "blue": draw_crystal_ears((50, 100, 200, 255), (100, 150, 230, 255), (150, 200, 255, 255), W)
        elif cat_ear_style == "brown": draw_crystal_ears((139, 69, 19, 255), (180, 110, 50, 255), (210, 160, 90, 255), YELLOW)
        elif cat_ear_style == "yellow": draw_crystal_ears((200, 150, 20, 255), (230, 200, 40, 255), (255, 240, 100, 255), W)
        elif cat_ear_style == "calico": draw_crystal_ears((200, 180, 150, 255), (230, 210, 180, 255), W, ORANGE)
        elif cat_ear_style == "tiger": draw_crystal_ears((200, 100, 0, 255), (230, 150, 50, 255), (255, 200, 100, 255), W)
        elif cat_ear_style == "galaxy": draw_crystal_ears((30, 20, 60, 255), (70, 50, 120, 255), (120, 100, 200, 255), PINK)
        elif cat_ear_style == "floral": draw_crystal_ears((50, 150, 80, 255), (100, 200, 120, 255), (150, 240, 170, 255), W)

    elif cat_ear_version == "v19":
        def draw_fairy_ears(main_color, membrane_color, vein_color):
            l_center = (23, 23); r_center = (42, 23)
            l_outline = rotate_points([(20, 24), (19, 19), (20, 15), (23, 11), (28, 16), (29, 21), (25, 21), (21, 23)], -15, l_center)
            r_outline = rotate_points([(45, 24), (46, 19), (45, 15), (42, 11), (37, 16), (36, 21), (40, 21), (44, 23)], 15, r_center)
            l_inner = rotate_points([(21, 21), (21, 16), (23, 13), (26, 16), (27, 20), (24, 20)], -15, l_center)
            r_inner = rotate_points([(44, 21), (44, 16), (42, 13), (39, 16), (38, 20), (41, 20)], 15, r_center)
            draw.polygon(l_outline, fill=main_color)
            draw.polygon(r_outline, fill=main_color)
            draw.polygon(l_inner, fill=membrane_color)
            draw.polygon(r_inner, fill=membrane_color)
            l_vein1 = rotate_points([(25, 21), (21, 16)], -15, l_center)
            l_vein2 = rotate_points([(25, 21), (23, 13)], -15, l_center)
            l_vein3 = rotate_points([(25, 21), (26, 16)], -15, l_center)
            r_vein1 = rotate_points([(40, 21), (44, 16)], 15, r_center)
            r_vein2 = rotate_points([(40, 21), (42, 13)], 15, r_center)
            r_vein3 = rotate_points([(40, 21), (39, 16)], 15, r_center)
            draw.line(l_vein1, fill=vein_color, width=1)
            draw.line(l_vein2, fill=vein_color, width=1)
            draw.line(l_vein3, fill=vein_color, width=1)
            draw.line(r_vein1, fill=vein_color, width=1)
            draw.line(r_vein2, fill=vein_color, width=1)
            draw.line(r_vein3, fill=vein_color, width=1)
            l_dust = rotate_points([(20, 15), (24, 12), (28, 16)], -15, l_center)
            r_dust = rotate_points([(45, 15), (41, 12), (37, 16)], 15, r_center)
            for pt in l_dust:
                draw.point(pt, fill=vein_color)
                draw.point((pt[0] - 1, pt[1]), fill=W)
            for pt in r_dust:
                draw.point(pt, fill=vein_color)
                draw.point((pt[0] + 1, pt[1]), fill=W)

        if cat_ear_style == "white": draw_fairy_ears((220, 230, 240, 255), (200, 240, 255, 255), SKY)
        elif cat_ear_style == "black": draw_fairy_ears((40, 30, 50, 255), (70, 50, 90, 255), PINK)
        elif cat_ear_style == "pink": draw_fairy_ears((255, 180, 200, 255), (255, 210, 230, 255), W)
        elif cat_ear_style == "blue": draw_fairy_ears((100, 150, 220, 255), (150, 200, 250, 255), W)
        elif cat_ear_style == "brown": draw_fairy_ears((160, 110, 70, 255), (200, 160, 110, 255), YELLOW)
        elif cat_ear_style == "yellow": draw_fairy_ears((240, 200, 50, 255), (255, 240, 150, 255), W)
        elif cat_ear_style == "calico": draw_fairy_ears((230, 200, 180, 255), (250, 230, 210, 255), ORANGE)
        elif cat_ear_style == "tiger": draw_fairy_ears((230, 130, 20, 255), (255, 180, 80, 255), YELLOW)
        elif cat_ear_style == "galaxy": draw_fairy_ears((20, 20, 50, 255), (60, 40, 100, 255), SKY)
        elif cat_ear_style == "floral": draw_fairy_ears((100, 180, 120, 255), (160, 240, 180, 255), PINK)


def _draw_devil_horns(draw, px, devil_style):
    """Horn drawing logic merged verbatim from octo_generator_devil_series.py."""
    B = (44, 44, 44, 255); W = (255, 255, 255, 255); RED = (255, 90, 90, 255)
    SKY = (135, 206, 235, 255); YELLOW = (255, 235, 59, 255); BROWN = (121, 85, 72, 255)
    PURPLE = (155, 89, 182, 255); SILVER = (189, 195, 199, 255); ORANGE = (255, 127, 80, 255)
    GOLD = (255, 215, 0, 255)

    if devil_style == "devil_steampunk":
        draw.polygon([(21, 24), (24, 8), (29, 20)], fill=BROWN, outline=GOLD)
        draw.polygon([(43, 24), (40, 8), (35, 20)], fill=BROWN, outline=GOLD)
        draw.polygon([(23, 21), (24, 12), (27, 18)], fill=SILVER)
        draw.polygon([(41, 21), (40, 12), (37, 18)], fill=SILVER)
        draw.ellipse([(23, 16), (25, 18)], fill=GOLD)
        draw.ellipse([(39, 16), (41, 18)], fill=GOLD)
    elif devil_style == "devil_leopard":
        draw.polygon([(21, 24), (24, 8), (29, 20)], fill=YELLOW, outline=B)
        draw.polygon([(43, 24), (40, 8), (35, 20)], fill=YELLOW, outline=B)
        draw.polygon([(23, 21), (24, 12), (27, 18)], fill=W)
        draw.polygon([(41, 21), (40, 12), (37, 18)], fill=W)
        draw.point([(23, 14), (25, 18), (27, 15)], fill=B)
        draw.point([(41, 14), (39, 18), (37, 15)], fill=B)
    elif devil_style == "devil_fire":
        draw.polygon([(21, 24), (24, 8), (29, 20)], fill=RED, outline=ORANGE)
        draw.polygon([(43, 24), (40, 8), (35, 20)], fill=RED, outline=ORANGE)
        draw.polygon([(23, 21), (24, 12), (27, 18)], fill=YELLOW)
        draw.polygon([(41, 21), (40, 12), (37, 18)], fill=YELLOW)
    elif devil_style == "devil_shadow":
        draw.polygon([(21, 24), (24, 8), (29, 20)], fill=B, outline=PURPLE)
        draw.polygon([(43, 24), (40, 8), (35, 20)], fill=B, outline=PURPLE)
        draw.polygon([(23, 21), (24, 12), (27, 18)], fill=PURPLE)
        draw.polygon([(41, 21), (40, 12), (37, 18)], fill=PURPLE)
    elif devil_style == "devil_galaxy":
        draw.polygon([(21, 24), (24, 8), (29, 20)], fill=(20, 20, 50, 255), outline=PURPLE)
        draw.polygon([(43, 24), (40, 8), (35, 20)], fill=(20, 20, 50, 255), outline=PURPLE)
        draw.polygon([(23, 21), (24, 12), (27, 18)], fill=(255, 182, 193, 255))
        draw.polygon([(41, 21), (40, 12), (37, 18)], fill=(255, 182, 193, 255))
        draw.point([(23, 12), (26, 10), (25, 14), (27, 18)], fill=W)
        draw.point([(41, 12), (38, 10), (39, 14), (37, 18)], fill=W)
    elif devil_style == "devil_crystal":
        draw.polygon([(21, 24), (24, 8), (29, 20)], fill=W, outline=SKY)
        draw.polygon([(43, 24), (40, 8), (35, 20)], fill=W, outline=SKY)
        draw.polygon([(23, 21), (24, 12), (27, 18)], fill=SKY)
        draw.polygon([(41, 21), (40, 12), (37, 18)], fill=SKY)
        draw.line([(24, 8), (27, 18)], fill=SKY)
        draw.line([(40, 8), (37, 18)], fill=SKY)


# ── Mage-themed headgear helpers (scarves around the neck, ancient pointed hat, owl) ──
_MAGE_SCARF = {  # name: (main, accent, shade)
    "red": ((178, 28, 38, 255), (240, 192, 56, 255), (120, 16, 26, 255)),
    "green":  ((34, 125, 66, 255), (196, 202, 206, 255), (20, 84, 42, 255)),
    "blue":  ((44, 86, 178, 255), (196, 136, 66, 255), (28, 56, 128, 255)),
    "yellow": ((248, 208, 44, 255), (44, 44, 44, 255), (200, 160, 20, 255)),
}


def _draw_mage_scarf(d, tone):
    """Neck scarf; must be drawn AFTER the tentacles so it wraps over their roots."""
    main, acc, shade = _MAGE_SCARF[tone]
    for x in range(19, 46):
        off = int(round(2 * (1 - ((x - 32) / 13.0) ** 2)))
        col = acc if (x - 19) % 6 in (4, 5) else main
        d.line([x, 38 + off, x, 41 + off], fill=col)
        d.point([x, 42 + off], fill=shade)
    # hanging tail on the right with horizontal stripes and fringe
    for y in range(42, 53):
        col = acc if (y - 42) % 5 in (3, 4) else main
        d.line([37, y, 41, y], fill=col)
        d.point([42, y], fill=shade)
        d.point([36, y], fill=shade)
    for x in (37, 39, 41):
        d.point([x, 53], fill=main)
    d.point([39, 54], fill=main)


def _draw_mage_hat_ancient(d):
    hat = (150, 108, 68, 255); hat_d = (108, 72, 42, 255); hat_l = (178, 136, 92, 255)
    d.polygon([(24, 18), (29, 10), (35, 11), (40, 18)], fill=hat)
    d.polygon([(29, 10), (33, 5), (41, 4), (40, 7), (35, 8), (34, 11)], fill=hat)
    d.line([41, 4, 40, 7], fill=hat_d, width=1)
    d.ellipse([19, 16, 45, 21], fill=hat, outline=hat_d)
    d.line([25, 15, 39, 15], fill=hat_d, width=1)
    d.line([28, 12, 31, 12], fill=hat_l, width=1)
    for x in (28, 33, 37):
        d.point([x, 14], fill=hat_l)


def _draw_mage_owl(d):
    W_ = (250, 250, 252, 255); S_ = (200, 205, 212, 255); Y_ = (255, 205, 40, 255)
    d.ellipse([27, 10, 37, 20], fill=W_, outline=S_)
    d.ellipse([28, 6, 36, 14], fill=W_, outline=S_)
    d.line([26, 13, 26, 18], fill=S_, width=1)
    d.line([38, 13, 38, 18], fill=S_, width=1)
    d.point([30, 9], fill=Y_); d.point([34, 9], fill=Y_)
    d.point([30, 10], fill=(30, 30, 30, 255)); d.point([34, 10], fill=(30, 30, 30, 255))
    d.point([32, 11], fill=(255, 150, 60, 255)); d.point([32, 12], fill=(255, 150, 60, 255))
    for x, y in ((29, 16), (33, 17), (31, 18), (35, 15)):
        d.point([x, y], fill=S_)


_MAGE_HAT_BAND = {  # tone: band colour
    "red": (178, 28, 38, 255), "green": (34, 125, 66, 255),
    "blue": (44, 86, 178, 255), "yellow": (248, 208, 44, 255),
}


def _draw_mage_hat_black(d, tone):
    blk = (38, 38, 48, 255); blk_d = (20, 20, 28, 255); blk_l = (70, 70, 86, 255)
    d.polygon([(25, 18), (32, 3), (39, 18)], fill=blk)
    d.line([32, 4, 28, 16], fill=blk_l, width=1)
    d.ellipse([17, 16, 47, 22], fill=blk, outline=blk_d)
    d.rectangle([26, 14, 38, 17], fill=_MAGE_HAT_BAND[tone])
    d.rectangle([31, 14, 33, 17], fill=(196, 202, 206, 255))
    d.point([32, 15], fill=blk_d)


def _draw_mage_hat_midnight(d):
    navy = (32, 42, 108, 255); navy_d = (18, 26, 74, 255); G_ = (255, 215, 0, 255)
    d.polygon([(25, 18), (32, 3), (39, 18)], fill=navy)
    d.ellipse([17, 16, 47, 22], fill=navy, outline=navy_d)
    d.rectangle([26, 15, 38, 17], fill=navy_d)
    d.point([32, 8], fill=G_); d.point([31, 8], fill=G_); d.point([33, 8], fill=G_); d.point([32, 7], fill=G_); d.point([32, 9], fill=G_)
    d.point([29, 13], fill=G_); d.point([36, 12], fill=G_); d.point([34, 15], fill=G_)
    d.arc([26, 14, 31, 19], start=90, end=270, fill=G_, width=1)
    d.point([36, 18], fill=G_); d.point([22, 19], fill=G_); d.point([42, 19], fill=G_)


def _draw_mage_hat_floppy(d):
    pu = (128, 66, 178, 255); pu_d = (88, 40, 130, 255); G_ = (255, 215, 0, 255)
    d.polygon([(24, 18), (28, 9), (35, 8), (40, 18)], fill=pu)
    d.polygon([(28, 9), (31, 4), (40, 3), (46, 8), (43, 9), (39, 6), (35, 8)], fill=pu)
    d.line([42, 7, 46, 8], fill=pu_d, width=1)
    d.ellipse([17, 16, 47, 22], fill=pu, outline=pu_d)
    d.line([25, 15, 39, 15], fill=G_, width=1)
    d.point([32, 12], fill=G_); d.point([31, 12], fill=G_); d.point([33, 12], fill=G_); d.point([32, 11], fill=G_)






def _draw_mage_wand(d, cx, cy, kind):
    G_ = (255, 220, 90, 255); W_ = (255, 255, 255, 255)
    def spark(c):
        d.point([cx, cy - 13], fill=c); d.point([cx, cy - 11], fill=c)
        d.point([cx - 1, cy - 12], fill=c); d.point([cx + 1, cy - 12], fill=c); d.point([cx, cy - 12], fill=W_)
    if kind == "smooth":      # smooth light-brown, darker knobbed handle
        d.rectangle([cx, cy - 9, cx, cy + 3], fill=(176, 120, 64, 255))
        d.rectangle([cx - 1, cy + 3, cx + 1, cy + 9], fill=(110, 66, 32, 255))
        d.point([cx, cy + 10], fill=(110, 66, 32, 255)); spark(G_)
    elif kind == "knobbly":    # knobbly: pale, knobbly bumps
        d.rectangle([cx, cy - 9, cx, cy + 9], fill=(226, 220, 200, 255))
        for y in (-5, 0, 5):
            d.rectangle([cx - 1, cy + y, cx + 1, cy + y + 1], fill=(196, 188, 164, 255))
        d.rectangle([cx - 1, cy + 7, cx + 1, cy + 10], fill=(150, 140, 116, 255)); spark((255, 240, 160, 255))
    elif kind == "twisted":     # twisted: brown with green leaves
        for i, y in enumerate(range(cy - 9, cy + 10)):
            d.point([cx + (1 if (i // 3) % 2 else 0), y], fill=(112, 78, 44, 255))
        for x, y in ((cx - 1, cy - 4), (cx + 2, cy), (cx - 1, cy + 5)):
            d.point([x, y], fill=(70, 160, 76, 255))
        d.rectangle([cx, cy + 7, cx + 1, cy + 10], fill=(80, 52, 28, 255)); spark((150, 235, 150, 255))
    elif kind == "ridged":     # bone-white, ridged, sharp
        d.rectangle([cx, cy - 9, cx, cy + 9], fill=(242, 238, 226, 255))
        for y in range(cy - 6, cy + 9, 3):
            d.point([cx - 1, y], fill=(190, 184, 170, 255)); d.point([cx + 1, y], fill=(190, 184, 170, 255))
        d.rectangle([cx - 1, cy + 5, cx + 1, cy + 10], fill=(214, 208, 192, 255)); spark((110, 225, 130, 255))
    elif kind == "rough":   # chestnut, rough and notched
        d.rectangle([cx, cy - 9, cx, cy + 9], fill=(150, 74, 40, 255))
        for x, y in ((cx - 1, cy - 3), (cx + 1, cy + 1), (cx - 1, cy + 4)):
            d.point([x, y], fill=(150, 74, 40, 255))
        d.rectangle([cx - 1, cy + 6, cx + 1, cy + 10], fill=(96, 44, 24, 255)); spark((255, 160, 80, 255))


# ── Bloom flower headgear (big flower on a short stem; flower centre (32,8)) ──────
_BL_STEM = (60, 160, 70, 255); _BL_STEM_D = (35, 110, 45, 255); _BL_LEAF = (80, 190, 85, 255)
_BL_CLASSIC = {  # name: (petal, petal shade)
    "red":    ((225, 55, 60, 255),   (170, 30, 40, 255)),
    "blue":   ((70, 130, 225, 255),  (40, 85, 175, 255)),
    "white":  ((250, 248, 250, 255), (205, 200, 215, 255)),
    "pink":   ((255, 140, 185, 255), (215, 95, 145, 255)),
    "purple": ((160, 100, 220, 255), (115, 65, 175, 255)),
}


def _draw_bloom_flower(d, kind):
    if kind in ("leaf", "sprout"):
        _draw_bloom_leaf(d, kind); return
    CX, CY = 32, 8
    d.line([CX, CY + 4, CX, 19], fill=_BL_STEM, width=2)
    d.line([CX + 1, CY + 4, CX + 1, 19], fill=_BL_STEM_D, width=1)
    d.polygon([(CX + 1, 16), (CX + 6, 13), (CX + 5, 17)], fill=_BL_LEAF)

    def ring(n, r, pr, color, shade=None, start=-math.pi / 2):
        for i in range(n):
            a = start + i * 2 * math.pi / n
            x = CX + round(math.cos(a) * r); y = CY + round(math.sin(a) * r)
            d.ellipse([x - pr, y - pr, x + pr, y + pr], fill=color)
            if shade: d.point([x, y + pr], fill=shade)

    if kind in _BL_CLASSIC:
        pc, pd = _BL_CLASSIC[kind]
        for i in range(5):
            a = -math.pi / 2 + i * 2 * math.pi / 5
            x = CX + round(math.cos(a) * 4.5); y = CY + round(math.sin(a) * 4.5)
            d.ellipse([x - 3, y - 3, x + 3, y + 3], fill=pc)
            d.point([x + 1, y + 2], fill=pd); d.point([x, y + 3], fill=pd)
        d.ellipse([CX - 2, CY - 2, CX + 2, CY + 2], fill=(255, 215, 60, 255))
        d.point([CX + 1, CY + 1], fill=(220, 165, 20, 255)); d.point([CX, CY + 2], fill=(220, 165, 20, 255))
    elif kind == "sakura":
        P, PD = (255, 175, 205, 255), (235, 120, 165, 255)
        ring(5, 4, 3, P, PD)
        for i in range(5):
            a = -math.pi / 2 + i * 2 * math.pi / 5
            d.point([CX + round(math.cos(a) * 7), CY + round(math.sin(a) * 7)], fill=(0, 0, 0, 0))
        d.ellipse([CX - 2, CY - 2, CX + 2, CY + 2], fill=(255, 235, 200, 255))
        for ox, oy in [(0, -1), (-1, 1), (1, 1)]: d.point([CX + ox, CY + oy], fill=PD)
    elif kind == "sunflower":
        ring(8, 5, 2, (255, 205, 40, 255), (230, 150, 20, 255))
        d.ellipse([CX - 3, CY - 3, CX + 3, CY + 3], fill=(110, 65, 25, 255))
        for ox, oy in [(-1, -1), (1, 0), (-1, 1), (0, -2)]: d.point([CX + ox, CY + oy], fill=(70, 40, 15, 255))
        d.point([CX + 1, CY - 1], fill=(160, 105, 45, 255))
    elif kind == "daisy":
        for i in range(10):
            a = -math.pi / 2 + i * 2 * math.pi / 10
            x1 = CX + round(math.cos(a) * 7); y1 = CY + round(math.sin(a) * 7)
            d.line([CX, CY, x1, y1], fill=(255, 255, 255, 255), width=2)
            d.point([x1, y1], fill=(225, 225, 235, 255))
        d.ellipse([CX - 2, CY - 2, CX + 2, CY + 2], fill=(255, 205, 40, 255))
        d.point([CX + 1, CY + 1], fill=(225, 160, 20, 255))
    elif kind == "tulip":
        R, RD, RL = (225, 50, 70, 255), (170, 25, 45, 255), (250, 110, 120, 255)
        d.polygon([(CX - 5, CY - 6), (CX - 5, CY + 2), (CX, CY + 4), (CX, CY - 3)], fill=R)
        d.polygon([(CX + 5, CY - 6), (CX + 5, CY + 2), (CX, CY + 4), (CX, CY - 3)], fill=R)
        d.polygon([(CX - 3, CY - 4), (CX - 3, CY + 3), (CX, CY + 5), (CX + 3, CY + 3), (CX + 3, CY - 4), (CX, CY - 7)], fill=RL)
        d.line([CX, CY - 6, CX, CY + 4], fill=RD, width=1)
        d.point([CX - 4, CY - 6], fill=(0, 0, 0, 0)); d.point([CX + 4, CY - 6], fill=(0, 0, 0, 0))
    elif kind == "morning_glory":
        B, BD = (95, 110, 225, 255), (60, 70, 175, 255)
        d.ellipse([CX - 6, CY - 6, CX + 6, CY + 6], fill=B)
        for i in range(5):
            a = -math.pi / 2 + i * 2 * math.pi / 5
            d.line([CX, CY, CX + round(math.cos(a) * 4), CY + round(math.sin(a) * 4)], fill=(210, 220, 255, 255), width=1)
            d.point([CX + round(math.cos(a + math.pi / 5) * 6), CY + round(math.sin(a + math.pi / 5) * 6)], fill=BD)
        d.ellipse([CX - 1, CY - 1, CX + 1, CY + 1], fill=(255, 245, 160, 255))
    elif kind == "rose":
        R1, R2, R3, RD = (215, 40, 60, 255), (240, 80, 95, 255), (190, 25, 50, 255), (140, 15, 35, 255)
        d.ellipse([CX - 6, CY - 6, CX + 6, CY + 6], fill=R1)
        d.ellipse([CX - 4, CY - 4, CX + 4, CY + 4], fill=R2, outline=R3)
        d.ellipse([CX - 2, CY - 3, CX + 3, CY + 2], fill=R1, outline=RD)
        d.arc([CX - 1, CY - 2, CX + 2, CY + 1], 0, 270, fill=RD)
        d.point([CX - 5, CY - 3], fill=R3); d.point([CX + 5, CY + 2], fill=R3)
    elif kind == "cosmos":
        P = (255, 130, 175, 255)
        ring(8, 4, 2, P, (225, 85, 135, 255))
        d.ellipse([CX - 3, CY - 3, CX + 3, CY + 3], fill=P)
        d.ellipse([CX - 1, CY - 1, CX + 1, CY + 1], fill=(255, 205, 40, 255))
        for i in range(8):
            a = -math.pi / 2 + i * 2 * math.pi / 8
            d.point([CX + round(math.cos(a) * 6), CY + round(math.sin(a) * 6)], fill=(0, 0, 0, 0))
    elif kind == "lotus":
        PL, PM, PD = (255, 205, 225, 255), (250, 150, 190, 255), (225, 100, 150, 255)
        d.polygon([(CX - 7, CY - 2), (CX - 3, CY + 3), (CX - 1, CY - 1)], fill=PL)
        d.polygon([(CX + 7, CY - 2), (CX + 3, CY + 3), (CX + 1, CY - 1)], fill=PL)
        d.polygon([(CX - 5, CY - 6), (CX - 4, CY + 3), (CX, CY + 1)], fill=PM)
        d.polygon([(CX + 5, CY - 6), (CX + 4, CY + 3), (CX, CY + 1)], fill=PM)
        d.polygon([(CX, CY - 7), (CX - 3, CY + 3), (CX + 3, CY + 3)], fill=PD)
        d.line([CX, CY - 5, CX, CY + 1], fill=PM, width=1)
        d.rectangle([CX - 2, CY + 3, CX + 2, CY + 4], fill=(255, 215, 70, 255))
    elif kind == "poppy":
        ring(4, 3, 3, (255, 95, 45, 255), (215, 55, 25, 255), start=-math.pi / 4)
        d.ellipse([CX - 2, CY - 2, CX + 2, CY + 2], fill=(45, 30, 40, 255))
        for ox, oy in [(-3, 0), (3, 0), (0, -3), (0, 3)]: d.point([CX + ox, CY + oy], fill=(45, 30, 40, 255))
        d.point([CX, CY], fill=(120, 130, 60, 255))
    elif kind == "hydrangea":
        cols = [(95, 125, 230, 255), (140, 110, 230, 255), (120, 165, 245, 255), (185, 130, 235, 255)]
        d.ellipse([CX - 6, CY - 6, CX + 6, CY + 6], fill=(120, 140, 235, 255))
        spots = [(-4, -3), (0, -5), (4, -3), (-5, 1), (-1, -1), (3, 1), (5, -1), (-3, 4), (1, 3), (4, 4), (-1, 5), (0, 1)]
        for i, (ox, oy) in enumerate(spots):
            for dx, dy in [(0, 0), (-1, 0), (1, 0), (0, -1), (0, 1)]:
                d.point([CX + ox + dx, CY + oy + dy], fill=cols[i % 4])
            d.point([CX + ox, CY + oy], fill=(235, 240, 255, 255))
    elif kind == "pansy":
        PU, PUD, YE = (150, 85, 210, 255), (100, 50, 160, 255), (255, 215, 70, 255)
        d.ellipse([CX - 6, CY - 6, CX - 1, CY - 1], fill=PU); d.ellipse([CX + 1, CY - 6, CX + 6, CY - 1], fill=PU)
        d.ellipse([CX - 7, CY - 2, CX - 2, CY + 3], fill=PU); d.ellipse([CX + 2, CY - 2, CX + 7, CY + 3], fill=PU)
        d.ellipse([CX - 4, CY, CX + 4, CY + 6], fill=YE)
        d.ellipse([CX - 2, CY - 2, CX + 2, CY + 2], fill=PUD)
        d.point([CX, CY], fill=YE)
        for ox in (-2, 0, 2): d.line([CX + ox, CY + 2, CX + ox, CY + 5], fill=PUD, width=1)


# ── Sprout leaves (one leaf slanting up = leaf, two leaves = sprout), reusing the short stem ──
_BL_LEAF_A = (96, 205, 92, 255); _BL_LEAF_B = (58, 160, 70, 255)
_BL_LEAF_L = (150, 230, 130, 255); _BL_RIB = (40, 125, 55, 255)


def _bl_leaf_shape(d, base, tip, width, bend):
    bx, by = base; tx, ty = tip
    L = math.hypot(tx - bx, ty - by)
    ax, ay = (tx - bx) / L, (ty - by) / L
    nx, ny = -ay, ax
    up, low = [], []
    for i in range(13):
        u = i / 12
        w = width * (math.sin(math.pi * u) ** 0.85)
        cx = bx + (tx - bx) * u + nx * bend * math.sin(math.pi * u)
        cy = by + (ty - by) * u + ny * bend * math.sin(math.pi * u)
        up.append((cx - nx * w, cy - ny * w)); low.append((cx + nx * w, cy + ny * w))
    d.polygon(up + low[::-1], fill=_BL_LEAF_A)
    d.polygon(low + [(tx, ty), (bx, by)], fill=_BL_LEAF_B)
    d.line([bx, by, tx, ty], fill=_BL_RIB, width=1)
    d.point([round(up[4][0]), round(up[4][1])], fill=_BL_LEAF_L)
    d.point([round(up[6][0]), round(up[6][1])], fill=_BL_LEAF_L)


def _draw_bloom_leaf(d, kind):
    d.line([32, 13, 32, 19], fill=_BL_STEM, width=2)
    d.line([33, 13, 33, 19], fill=_BL_STEM_D, width=1)
    if kind == "leaf":
        _bl_leaf_shape(d, (32, 13), (45, 4), 3.6, 1.2)
    else:  # sprout
        _bl_leaf_shape(d, (32, 13), (21, 5), 3.2, -1.0)
        _bl_leaf_shape(d, (33, 13), (44, 5), 3.2, 1.0)


_BLOOM_KINDS = ["leaf", "sprout"] + list(_BL_CLASSIC) + ["sakura", "sunflower", "daisy", "tulip", "morning_glory",
                                     "rose", "cosmos", "lotus", "poppy", "hydrangea", "pansy"]


def generate_octopus_image(body_rgb=(150, 150, 150),
                            mood="base", eyewear="none",
                            headgear="none", item_r="none", item_l="none",
                            blush_style="oval", has_gold=False, size=64, scale=8,
                            shape="default", **_kw):
    """Standalone v2 octopus generator. Full replication of v1 component logic with targeted fixes:
    - chef hat: rectangle [28,14,36,18] (centered; was [24,14,32,18]); drawn before ellipse
    - love mood: blush_style is respected (v1 forced 'hearts')
    - all blush colors use alpha=255 (solid)
    - shape='cat'/'devil' (Phase 4): headgear is reinterpreted as the ear/horn style key
      (see CAT_BODY_COLOR_MAP/DEVIL_BODY_COLOR_MAP for the forced body-color pairing)
    """
    img  = Image.new('RGBA', (size, size), (0, 0, 0, 0))
    px   = img.load()
    draw = ImageDraw.Draw(img)
    B      = ( 44,  44,  44, 255); GOLD   = (255, 215,   0, 255); W      = (255, 255, 255, 255)
    E      = (  0,   0,   0, 255); RED    = (255,  90,  90, 255); BLUE   = ( 52, 152, 219, 255)
    PINK   = (255, 182, 193, 255); SKY    = (135, 206, 235, 255); YELLOW = (255, 235,  59, 255)
    GREEN  = ( 46, 204, 113, 255); BROWN  = (121,  85,  72, 255); PURPLE = (155,  89, 182, 255)
    SILVER = (189, 195, 199, 255); TAN    = (210, 180, 140, 255); ORANGE = (255, 127,  80, 255)

    # Phase 4: when shape != 'default', headgear becomes a shape-style key; the original
    # scripts' version-prefix parsing and the "headgear -> skin colour" forced-override
    # binding are kept, and the override must be done before body_color is computed below.
    # (resolve_shape is also called once up-front by generate_frame(), so that the erase-and-redraw
    # steps of draw_overlay / make_*_frame get the same overridden body_rgb; calling it again
    # here is an idempotent safety net for callers that invoke generate_octopus_image() directly.)
    cat_ear_version, cat_ear_style, devil_style, body_rgb = resolve_shape(headgear, shape, body_rgb)

    def _beanie(dome, cuff, pom, stripes=(), stripe_c=None, zig=None, dots=()):
        draw.chord([23,8,41,26],start=180,end=0,fill=dome)
        for _y in stripes:
            _hw=int(9*math.sqrt(max(0,1-((_y-17)/9.0)**2))); draw.line([32-_hw,_y,32+_hw,_y],fill=stripe_c)
        if zig:
            for _x in range(26,39): px[_x,12+((_x//2)%2)]=zig
        for _dx,_dy in dots: px[_dx,_dy]=W
        draw.rectangle([22,17,42,20],fill=cuff); [px.__setitem__((_x,18),(225,225,230,255)) for _x in range(23,42,3)]
        draw.ellipse([29,3,35,9],fill=pom); px[31,5]=(235,235,240,255)
    body_color = (*body_rgb, 255)
    _is_gold = has_gold or globals().get('CURRENT_HAS_GOLD', False)
    for y in range(size):
        for x in range(size):
            dist_sq = (x - 32)**2 + (y - 32)**2
            if dist_sq < 14**2:
                px[x, y] = body_color
                if _is_gold and y < 26 and dist_sq > 12**2:
                    px[x, y] = GOLD


    lx, ly = 24, 30; rx, ry = 40, 30
    blush_y = ly + 6   # 36
    cur_blush_color = (255, 100, 150, 255)
    cur_blush_style = blush_style

    def draw_eye(ex, ey, eye_mood="standard"):
        if   eye_mood == "standard": draw.ellipse([ex-2,ey-2,ex+2,ey+2],fill=E); px[ex-1,ey-1]=W
        elif eye_mood == "smile":    draw.arc([ex-2,ey-2,ex+2,ey+2],start=200,end=340,fill=E,width=2)
        elif eye_mood == "closed":   draw.line([ex-2,ey+1,ex+2,ey+1],fill=E,width=2); draw.point([ex+2,ey],fill=E)
        elif eye_mood == "heart":    draw.polygon([(ex,ey+3),(ex-3,ey),(ex-1,ey-3),(ex,ey-1),(ex+1,ey-3),(ex+3,ey)],fill=RED); px[ex+1,ey-1]=W
        elif eye_mood == "star":     draw.ellipse([ex-2,ey-2,ex+2,ey+2],fill=E); draw.line([ex-2,ey,ex+2,ey],fill=W); draw.line([ex,ey-2,ex,ey+2],fill=W)
        elif eye_mood == "angry":    draw.polygon([(ex-2,ey-2),(ex+2,ey),(ex-2,ey+2)],fill=E)
        elif eye_mood == "smart":    draw.rectangle([ex-3,ey-2,ex+3,ey+2],fill=W,outline=GOLD)

    if   mood == "base":      draw_eye(lx,ly); draw_eye(rx,ry)
    elif mood == "happy":     draw_eye(lx,ly,"smile"); draw_eye(rx,ry,"smile")
    elif mood == "love":
        draw_eye(lx,ly,"heart"); draw_eye(rx,ry,"heart")
        # v2: do NOT force cur_blush_style="hearts" — caller's blush_style is used
    elif mood == "wink":
        draw_eye(lx,ly,"closed"); draw_eye(rx,ry,"standard")
        px[lx-3,ly-1]=YELLOW; px[lx-4,ly-2]=YELLOW
    elif mood == "surprised":
        draw.ellipse([lx-3,ly-3,lx+3,ly+3],fill=E); draw.ellipse([rx-3,ry-3,rx+3,ry+3],fill=E)
        px[lx-1,ly-1]=W; px[rx-1,ry-1]=W
    elif mood == "thinking":
        draw_eye(lx,ly); draw_eye(rx,ry)
        px[49,10]=YELLOW; px[50,10]=YELLOW; px[51,11]=YELLOW; px[50,12]=YELLOW; px[50,14]=YELLOW
    elif mood == "angry":
        draw_eye(lx,ly,"angry"); draw_eye(rx,ry,"angry")
        cur_blush_color = (200, 50, 50, 255)
        px[44,24]=RED; px[46,24]=RED; px[45,23]=RED; px[45,25]=RED
    elif mood == "sad":
        draw.line([lx-2,ly+1,lx+2,ly+1],fill=E); draw.line([rx-2,ry+1,rx+2,ry+1],fill=E)
        px[lx-1,ly+3]=BLUE; px[lx-1,ly+4]=BLUE
    elif mood == "excited":
        draw_eye(lx,ly,"star"); draw_eye(rx,ry,"star")
        px[lx-3,ly-3]=GOLD; px[rx+3,ry-3]=GOLD
    elif mood == "cool":
        draw.rectangle([lx-5,ly-2,rx+5,ry+2],fill=B,outline=SILVER); draw.line([lx-5,ly-1,rx+5,ly-1],fill=W)
    elif mood == "sleepy":
        draw.line([lx-2,ly,lx+2,ly],fill=E); draw.line([rx-2,ry,rx+2,ry],fill=E)
        px[48,12]=BLUE; px[50,10]=BLUE; px[52,8]=BLUE
    elif mood == "sleeping":
        draw.line([lx-2,ly,lx+2,ly],fill=E); draw.line([rx-2,ry,rx+2,ry],fill=E)
    elif mood in ("embarrassed","shy"):
        draw.line([(22,27),(26,30),(22,33)],fill=E,width=2); draw.line([(42,27),(38,30),(42,33)],fill=E,width=2)
        cur_blush_color=(255,100,150,255); px[20,24]=SKY
    elif mood == "smart":
        draw_eye(lx,ly,"smart"); draw_eye(rx,ry,"smart")
        draw.line([50,10,50,14],fill=YELLOW); px[50,16]=YELLOW; px[20,21]=GOLD

    for ox in [lx, rx]:
        if   cur_blush_style == "oval":      draw.ellipse([ox-2,blush_y,ox+2,blush_y+2],fill=cur_blush_color)
        elif cur_blush_style == "lightning": px[ox-2,blush_y]=cur_blush_color; px[ox-1,blush_y-1]=cur_blush_color; px[ox,blush_y]=cur_blush_color; px[ox+1,blush_y-1]=cur_blush_color; px[ox+2,blush_y]=cur_blush_color
        elif cur_blush_style == "stars":     px[ox,blush_y-1]=cur_blush_color; px[ox-1,blush_y]=cur_blush_color; px[ox,blush_y]=cur_blush_color; px[ox+1,blush_y]=cur_blush_color; px[ox,blush_y+1]=cur_blush_color
        elif cur_blush_style == "hearts":    px[ox-2,blush_y]=RED; px[ox-1,blush_y]=RED; px[ox+1,blush_y]=RED; px[ox+2,blush_y]=RED; px[ox-2,blush_y+1]=RED; px[ox-1,blush_y+1]=RED; px[ox,blush_y+1]=RED; px[ox+1,blush_y+1]=RED; px[ox+2,blush_y+1]=RED; px[ox-1,blush_y+2]=RED; px[ox,blush_y+2]=RED; px[ox+1,blush_y+2]=RED; px[ox,blush_y+3]=RED
        elif cur_blush_style == "dots":      px[ox-2,blush_y+1]=cur_blush_color; px[ox,blush_y+1]=cur_blush_color; px[ox+2,blush_y+1]=cur_blush_color
        elif cur_blush_style == "swirls":    draw.rectangle([ox-1,blush_y,ox+1,blush_y+2],fill=cur_blush_color)

    if   eyewear == "monocle":         draw.ellipse([rx-4,ry-4,rx+4,ry+4],outline=GOLD,width=1)
    elif eyewear == "monocle_left":    draw.ellipse([lx-4,ly-4,lx+4,ly+4],outline=GOLD,width=1)
    elif eyewear == "glasses":         draw.rectangle([lx-4,ly-4,lx+4,ly+4],outline=B); draw.rectangle([rx-4,ry-4,rx+4,ry+4],outline=B); draw.line([lx+4,ly,rx-4,ly],fill=B)
    elif eyewear == "round_glasses":   draw.ellipse([lx-4,ly-4,lx+4,ly+4],outline=B); draw.ellipse([rx-4,ry-4,rx+4,ry+4],outline=B); draw.line([lx+4,ly,rx-4,ly],fill=B)
    elif eyewear == "half_rim_glasses":
        for ex,ey in [(lx,ly),(rx,ry)]:
            draw.line([ex-4,ey-4,ex+4,ey-4],fill=B); draw.line([ex-4,ey-4,ex-4,ey+2],fill=B); draw.line([ex+4,ey-4,ex+4,ey+2],fill=B)
        draw.line([lx+4,ly,rx-4,ly],fill=B)

    if   shape == "cat":              _draw_cat_ears(draw, px, cat_ear_version, cat_ear_style)
    elif shape == "devil":           _draw_devil_horns(draw, px, devil_style)
    elif headgear == "grad":         draw.rectangle([22,17,42,20],fill=B); draw.polygon([(32,9),(44,14),(32,19),(20,14)],fill=B); draw.line([32,9,44,14],fill=(70,70,70,255),width=1); px[32,9]=GOLD; draw.line([44,14,46,18],fill=GOLD,width=1); draw.line([46,18,45,22],fill=GOLD,width=1); draw.line([46,18,46,22],fill=GOLD,width=1); draw.line([46,18,47,22],fill=GOLD,width=1)
    elif headgear == "crown":        draw.polygon([(24,18),(24,12),(28,16),(32,10),(36,16),(40,12),(40,18)],fill=GOLD,outline=B); px[32,14]=RED
    elif headgear == "viking":       draw.ellipse([24,12,40,20],fill=SILVER,outline=B); draw.polygon([(24,16),(18,8),(26,14)],fill=W); draw.polygon([(40,16),(46,8),(38,14)],fill=W)
    elif headgear == "wizard":       draw.polygon([(22,18),(32,6),(42,18)],fill=PURPLE,outline=B); draw.rectangle([18,18,46,20],fill=PURPLE,outline=B)
    elif headgear == "ninja":        draw.rectangle([20,20,25,23],fill=(30,60,140,255)); draw.rectangle([39,20,44,23],fill=(30,60,140,255)); draw.rectangle([25,18,39,25],fill=(160,170,180,255)); draw.rectangle([25,18,39,25],outline=(80,90,100,255)); draw.line([28,21,36,21],fill=(80,90,100,255),width=1); draw.line([32,19,32,24],fill=(80,90,100,255),width=1)
    elif headgear == "flower_crown":
        draw.ellipse([22,16,42,20],outline=GREEN,width=1)
        for _cx,_cy in [(26,17),(32,15),(38,17)]: draw.ellipse([_cx-2,_cy-2,_cx+2,_cy+2],fill=PINK); px[_cx,_cy]=YELLOW
    elif headgear == "fish":
        _fc=(255,127,80,255); draw.ellipse([22,12,42,20],fill=_fc); draw.polygon([(42,16),(48,12),(48,20)],fill=_fc); draw.polygon([(28,12),(33,10),(38,12)],fill=_fc); px[26,15]=W; draw.line([30,16,38,16],fill=B,width=1)
    elif headgear == "frog":
        draw.ellipse([24,14,40,20],fill=GREEN); draw.ellipse([25,10,31,16],fill=GREEN); draw.ellipse([33,10,39,16],fill=GREEN); draw.point([28,12],fill=E); draw.point([36,12],fill=E); draw.line([30,17,34,17],fill=B,width=1)
    elif headgear == "ribbon":       draw.polygon([(22,14),(32,18),(22,22)],fill=RED); draw.polygon([(42,14),(32,18),(42,22)],fill=RED); draw.ellipse([29,16,35,20],fill=(200,40,40,255))
    elif headgear == "tophat":       draw.rectangle([24,10,40,18],fill=B); draw.rectangle([20,18,44,20],fill=B); draw.line([24,16,40,16],fill=RED)
    elif headgear == "halo":         draw.ellipse([24,8,40,12],outline=GOLD,width=2)
    elif headgear == "chef":
        draw.rectangle([28, 14, 36, 18], fill=W, outline=B)   # v2: centered [28,14,36,18] (v1 was [24,14,32,18])
        draw.ellipse([24, 8, 40, 16], fill=W, outline=B)      # ellipse on top of rectangle
    elif headgear == "propeller":
        draw.chord([26,17,38,21],start=180,end=0,fill=RED)  # upper arc dome: top at y=17, flat base at y=19
        draw.line([32,17,32,13],fill=BROWN,width=1)          # spindle from dome peak to blade
        draw.line([24,13,40,13],fill=SILVER,width=2)         # blade
    elif headgear == "straw_hat":    draw.ellipse([16,16,48,20],fill=YELLOW,outline=B); draw.ellipse([24,10,40,18],fill=YELLOW,outline=B); draw.line([24,16,40,16],fill=RED)
    elif headgear == "cowboy_hat":        draw.ellipse([18,19,46,23],fill=TAN,outline=(130,90,40,255)); draw.polygon([(18,21),(15,17),(18,19)],fill=TAN); draw.line([15,17,18,19],fill=(130,90,40,255),width=1); draw.polygon([(46,21),(49,17),(46,19)],fill=TAN); draw.line([49,17,46,19],fill=(130,90,40,255),width=1); draw.rectangle([24,10,40,20],fill=TAN); draw.chord([24,8,40,14],start=180,end=0,fill=TAN); draw.line([24,10,24,20],fill=(130,90,40,255),width=1); draw.line([40,10,40,20],fill=(130,90,40,255),width=1); draw.line([32,8,32,12],fill=(130,90,40,255),width=1); draw.rectangle([24,17,40,20],fill=(100,60,20,255)); px[32,18]=GOLD
    elif headgear == "cowboy_hat_brown":  draw.ellipse([18,19,46,23],fill=(140,90,45,255),outline=(80,45,10,255)); draw.polygon([(18,21),(15,17),(18,19)],fill=(140,90,45,255)); draw.line([15,17,18,19],fill=(80,45,10,255),width=1); draw.polygon([(46,21),(49,17),(46,19)],fill=(140,90,45,255)); draw.line([49,17,46,19],fill=(80,45,10,255),width=1); draw.rectangle([24,10,40,20],fill=(140,90,45,255)); draw.chord([24,8,40,14],start=180,end=0,fill=(140,90,45,255)); draw.line([24,10,24,20],fill=(80,45,10,255),width=1); draw.line([40,10,40,20],fill=(80,45,10,255),width=1); draw.line([32,8,32,12],fill=(80,45,10,255),width=1); draw.rectangle([24,17,40,20],fill=RED); px[32,18]=GOLD
    elif headgear == "kabuto":             draw.ellipse([21,13,43,25],fill=SILVER,outline=B); draw.rectangle([21,22,43,25],fill=(100,110,120,255)); draw.polygon([(19,20),(12,20),(10,35),(18,35)],fill=SILVER,outline=B); draw.line([11,26,18,26],fill=(170,180,190,255),width=1); draw.line([10,31,18,31],fill=(170,180,190,255),width=1); draw.polygon([(45,20),(52,20),(54,35),(46,35)],fill=SILVER,outline=B); draw.line([46,26,53,26],fill=(170,180,190,255),width=1); draw.line([46,31,54,31],fill=(170,180,190,255),width=1); draw.line([30,14,27,9],fill=GOLD,width=2); draw.line([34,14,37,9],fill=GOLD,width=2)
    elif headgear == "kabuto_red":         draw.ellipse([21,13,43,25],fill=RED,outline=B); draw.rectangle([21,22,43,25],fill=GOLD); draw.polygon([(19,20),(12,20),(10,35),(18,35)],fill=RED,outline=B); draw.line([11,26,18,26],fill=(180,40,40,255),width=1); draw.line([10,31,18,31],fill=(180,40,40,255),width=1); draw.polygon([(45,20),(52,20),(54,35),(46,35)],fill=RED,outline=B); draw.line([46,26,53,26],fill=(180,40,40,255),width=1); draw.line([46,31,54,31],fill=(180,40,40,255),width=1); draw.arc([28,8,36,16],start=0,end=180,fill=GOLD,width=2)
    elif headgear == "kabuto_black":       draw.ellipse([21,13,43,25],fill=B,outline=(60,60,60,255)); draw.rectangle([21,22,43,25],fill=SILVER); draw.polygon([(19,20),(12,20),(10,35),(18,35)],fill=B,outline=(60,60,60,255)); draw.line([11,26,18,26],fill=(70,70,70,255),width=1); draw.line([10,31,18,31],fill=(70,70,70,255),width=1); draw.polygon([(45,20),(52,20),(54,35),(46,35)],fill=B,outline=(60,60,60,255)); draw.line([46,26,53,26],fill=(70,70,70,255),width=1); draw.line([46,31,54,31],fill=(70,70,70,255),width=1); draw.line([30,14,27,9],fill=SILVER,width=2); draw.line([34,14,37,9],fill=SILVER,width=2); draw.line([26,18,38,18],fill=RED,width=1)
    elif headgear == "cap":          draw.chord([24,10,40,20],start=180,end=0,fill=BLUE); draw.rectangle([24,17,40,19],fill=(30,80,160,255)); draw.rectangle([31,9,33,11],fill=(30,80,160,255)); draw.rectangle([18,17,26,18],fill=(30,80,160,255))
    elif headgear == "cap_red":          draw.chord([24,10,40,20],start=180,end=0,fill=RED); draw.rectangle([24,17,40,19],fill=(180,30,30,255)); draw.rectangle([31,9,33,11],fill=(180,30,30,255)); draw.rectangle([18,17,26,18],fill=(180,30,30,255))
    elif headgear == "cap_black":        draw.chord([24,10,40,20],start=180,end=0,fill=(60,60,60,255)); draw.rectangle([24,17,40,19],fill=(30,30,30,255)); draw.rectangle([31,9,33,11],fill=(30,30,30,255)); draw.rectangle([18,17,26,18],fill=(30,30,30,255))
    elif headgear == "hard_hat":     draw.ellipse([19,16,45,21],fill=YELLOW); draw.ellipse([24,10,40,20],fill=YELLOW)
    elif headgear == "beret":        draw.ellipse([22,12,40,18],fill=RED); draw.rectangle([30,10,32,12],fill=(160,20,20,255))
    elif headgear == "pirate":       draw.polygon([(18,18),(20,13),(26,18)],fill=B); draw.polygon([(46,18),(44,13),(38,18)],fill=B); draw.rectangle([24,10,40,18],fill=B); draw.rectangle([20,17,44,19],fill=B); draw.ellipse([29,11,35,16],fill=W); draw.rectangle([30,13,31,13],fill=B); draw.rectangle([33,13,34,13],fill=B); draw.line([30,15,34,15],fill=B,width=1)
    elif headgear == "nurse":        draw.ellipse([26,12,38,18],fill=W,outline=B); draw.line([32,14,32,16],fill=RED); draw.line([31,15,33,15],fill=RED)
    elif headgear == "police":       draw.ellipse([26,12,38,18],fill=BLUE); draw.rectangle([24,18,40,20],fill=B); draw.ellipse([31,14,33,16],fill=GOLD)
    elif headgear == "jester":       draw.rectangle([20,16,44,19],fill=GOLD); draw.chord([22,9,42,21],start=180,end=0,fill=RED); draw.polygon([(32,19),(32,11),(37,9),(42,11),(42,19)],fill=BLUE); draw.polygon([(20,15),(26,15),(14,23),(10,23)],fill=RED); draw.polygon([(38,15),(44,15),(54,23),(50,23)],fill=BLUE); draw.ellipse([7,21,14,28],fill=GOLD); draw.ellipse([50,21,57,28],fill=GOLD)
    elif headgear == "sombrero":     draw.ellipse([14,16,50,20],fill=GREEN); draw.polygon([(26,16),(32,6),(38,16)],fill=GREEN); draw.line([28,14,36,14],fill=RED); [[draw.line([x,20,x,21],fill=YELLOW,width=1),draw.point((x,22),fill=ORANGE)] for x in range(15,50,4)]
    elif headgear == "santa":        draw.polygon([(24,18),(32,6),(40,18)],fill=RED); draw.ellipse([30,4,34,8],fill=W); draw.rectangle([22,16,42,20],fill=W)
    elif headgear == "reindeer_antlers":
        _ac=(130,85,45,255)
        for _sx in (1,-1):
            _x=lambda v,_sx=_sx: 32+_sx*(v-32)
            draw.line([_x(26),21,_x(23),9],fill=_ac,width=2)
            draw.line([_x(24),14,_x(19),11],fill=_ac,width=1)
            draw.line([_x(23),10,_x(20),6],fill=_ac,width=1)
    elif headgear == "xmas_tree_hat":
        _tg=(34,139,75,255)
        draw.polygon([(22,19),(32,7),(42,19)],fill=_tg); draw.polygon([(25,14),(32,5),(39,14)],fill=(46,170,95,255)); draw.rectangle([22,18,42,20],fill=(110,70,35,255))
        px[28,16]=RED; px[35,13]=YELLOW; px[31,10]=RED; px[37,17]=YELLOW
        draw.polygon([(32,1),(33,3),(35,3),(33,5),(34,7),(32,6),(30,7),(31,5),(29,3),(31,3)],fill=GOLD)
    elif headgear == "pompom_beanie":
        draw.chord([23,8,41,26],start=180,end=0,fill=RED); draw.line([26,13,38,13],fill=GREEN,width=1); draw.line([24,16,40,16],fill=W,width=1)
        draw.rectangle([22,17,42,20],fill=W); [px.__setitem__((_x,18),(225,225,230,255)) for _x in range(23,42,3)]
        draw.ellipse([29,3,35,9],fill=W); px[31,5]=(225,225,230,255)
    elif headgear == "pompom_beanie_green": _beanie((40,150,85,255),W,RED,stripes=(13,),stripe_c=RED)
    elif headgear == "pompom_beanie_stripe": _beanie(RED,(34,139,75,255),W,stripes=(11,14),stripe_c=W)
    elif headgear == "pompom_beanie_nordic": _beanie((45,60,110,255),RED,W,zig=W,dots=((28,15),(32,15),(36,15)))
    elif headgear == "pompom_beanie_pink": _beanie((255,170,190,255),W,W,dots=((28,12),(35,14),(31,10)))

    elif headgear == "traffic_cone": draw.polygon([(26,18),(32,6),(38,18)],fill=ORANGE); draw.line([28,14,36,14],fill=W); draw.line([29,10,35,10],fill=W)
    elif headgear == "apple":        draw.ellipse([26,10,38,20],fill=RED); draw.line([32,10,32,8],fill=BROWN); draw.ellipse([32,8,36,10],fill=GREEN)
    elif headgear == "cherry":       draw.ellipse([24,13,30,19],fill=RED); draw.ellipse([34,13,40,19],fill=RED); draw.line([32,8,32,12],fill=(30,130,70,255),width=1); draw.line([32,12,27,13],fill=(30,130,70,255),width=1); draw.line([32,12,37,13],fill=(30,130,70,255),width=1); draw.ellipse([31,6,36,10],fill=GREEN)
    elif headgear == "mushroom":     draw.ellipse([22,7,42,17],fill=RED); draw.ellipse([26,9,30,13],fill=W); draw.ellipse([34,11,38,15],fill=W); draw.rectangle([28,17,36,19],fill=W)
    elif headgear == "shiitake":     draw.ellipse([20,11,44,18],fill=(75,45,20,255)); draw.ellipse([25,9,39,15],fill=(75,45,20,255)); draw.ellipse([27,10,37,14],fill=(58,34,12,255)); draw.rectangle([28,17,36,19],fill=TAN)

    elif headgear == "ice_crown":    draw.polygon([(24,18),(24,10),(28,14),(32,8),(36,14),(40,10),(40,18)],fill=SKY); [draw.line([32,13,32,10],fill=W,width=1),draw.line([32,13,35,12],fill=W,width=1),draw.line([32,13,35,14],fill=W,width=1),draw.line([32,13,32,16],fill=W,width=1),draw.line([32,13,29,14],fill=W,width=1),draw.line([32,13,29,12],fill=W,width=1),draw.line([31,11,33,11],fill=W,width=1),draw.line([34,13,34,12],fill=W,width=1),draw.line([30,13,30,12],fill=W,width=1),draw.line([31,15,33,15],fill=W,width=1)]
    elif headgear == "paper_boat":   draw.polygon([(22,18),(32,8),(42,18)],fill=W); draw.polygon([(28,18),(32,8),(32,18)],fill=SILVER); draw.rectangle([20,18,44,20],fill=W)
    elif headgear == "magic_hat":    draw.polygon([(24,18),(32,6),(40,18)],fill=BROWN); draw.ellipse([20,16,44,20],fill=BROWN)

    elif headgear == "headphones":   draw.arc([16,17,48,35],start=180,end=0,fill=B,width=3); draw.ellipse([13,26,19,34],fill=B); draw.ellipse([45,26,51,34],fill=B); draw.ellipse([14,27,18,33],fill=(80,80,80,255)); draw.ellipse([46,27,50,33],fill=(80,80,80,255))
    elif headgear == "antenna":      draw.line([32,18,32,8],fill=SILVER,width=1); draw.ellipse([30,6,34,10],fill=RED)
    elif headgear == "bunny_ears":   draw.arc([19,16,45,48],start=207,end=333,fill=W,width=3); draw.polygon([(22,21),(22,9),(25,4),(27,9),(27,19)],fill=W); draw.polygon([(42,21),(42,9),(39,4),(37,9),(37,19)],fill=W); draw.polygon([(23,19),(23,10),(25,6),(26,10),(26,19)],fill=PINK); draw.polygon([(41,19),(41,10),(39,6),(38,10),(38,19)],fill=PINK)
    elif headgear == "bear_ears":    draw.arc([14,18,50,54],start=225,end=315,fill=(140,90,50,255),width=2); draw.ellipse([19,15,27,21],fill=(165,110,65,255)); draw.ellipse([37,15,45,21],fill=(165,110,65,255)); draw.ellipse([21,16,25,20],fill=(215,170,115,255)); draw.ellipse([39,16,43,20],fill=(215,170,115,255))
    elif headgear == "mage_scarf_red":     pass  # drawn after the tentacles (see below)
    elif headgear == "mage_scarf_green":      pass  # drawn after the tentacles (see below)
    elif headgear == "mage_scarf_blue":      pass  # drawn after the tentacles (see below)
    elif headgear == "mage_scarf_yellow":     pass  # drawn after the tentacles (see below)
    elif headgear == "mage_hat_ancient":          _draw_mage_hat_ancient(draw)
    elif headgear == "mage_owl":                  _draw_mage_owl(draw)
    elif headgear == "mage_hat_red":       _draw_mage_hat_black(draw, "red")
    elif headgear == "mage_hat_green":        _draw_mage_hat_black(draw, "green")
    elif headgear == "mage_hat_blue":        _draw_mage_hat_black(draw, "blue")
    elif headgear == "mage_hat_yellow":       _draw_mage_hat_black(draw, "yellow")
    elif headgear == "mage_hat_midnight":         _draw_mage_hat_midnight(draw)
    elif headgear == "mage_hat_floppy":           _draw_mage_hat_floppy(draw)
    elif headgear == "mage_set_ancient_red":_draw_mage_hat_ancient(draw)
    elif headgear == "mage_set_black_red": _draw_mage_hat_black(draw, "red")
    elif headgear == "mage_set_midnight_red":_draw_mage_hat_midnight(draw)
    elif headgear == "mage_set_floppy_red":_draw_mage_hat_floppy(draw)
    elif headgear == "mage_set_owl_red":   _draw_mage_owl(draw)
    elif headgear == "mage_set_ancient_green":_draw_mage_hat_ancient(draw)
    elif headgear == "mage_set_black_green":  _draw_mage_hat_black(draw, "green")
    elif headgear == "mage_set_midnight_green":_draw_mage_hat_midnight(draw)
    elif headgear == "mage_set_floppy_green": _draw_mage_hat_floppy(draw)
    elif headgear == "mage_set_owl_green":    _draw_mage_owl(draw)
    elif headgear == "mage_set_ancient_blue":_draw_mage_hat_ancient(draw)
    elif headgear == "mage_set_black_blue":  _draw_mage_hat_black(draw, "blue")
    elif headgear == "mage_set_midnight_blue":_draw_mage_hat_midnight(draw)
    elif headgear == "mage_set_floppy_blue": _draw_mage_hat_floppy(draw)
    elif headgear == "mage_set_owl_blue":    _draw_mage_owl(draw)
    elif headgear == "mage_set_ancient_yellow":_draw_mage_hat_ancient(draw)
    elif headgear == "mage_set_black_yellow": _draw_mage_hat_black(draw, "yellow")
    elif headgear == "mage_set_midnight_yellow":_draw_mage_hat_midnight(draw)
    elif headgear == "mage_set_floppy_yellow":_draw_mage_hat_floppy(draw)
    elif headgear == "mage_set_owl_yellow":   _draw_mage_owl(draw)
    elif headgear.startswith("bloom_") and headgear[6:] in _BLOOM_KINDS: _draw_bloom_flower(draw, headgear[6:])
    elif headgear == "bucket_hat":   draw.ellipse([14,18,50,26],fill=TAN); draw.rectangle([22,12,42,19],fill=TAN); draw.ellipse([22,10,42,13],fill=TAN); draw.rectangle([22,11,42,12],fill=TAN); draw.rectangle([22,16,42,17],fill=(160,130,100,255))

    def draw_fleshy_tentacle(anchor_x, anchor_y, side, stretch, hook_w, hook_h):
        for i in range(11):
            t=i/10.0; _cx=anchor_x+(side*stretch)*t; _cy=anchor_y+4*t
            draw.ellipse([_cx-2,_cy-2,_cx+2,_cy+2],fill=body_color)
        mid_x=anchor_x+side*stretch; mid_y=anchor_y+4
        for i in range(11):
            t=i/10.0; _cx=mid_x+(side*hook_w)*t; _cy=mid_y-hook_h*t
            draw.ellipse([_cx-2,_cy-2,_cx+2,_cy+2],fill=body_color)
    draw_fleshy_tentacle(23,44,-1,4,4,5); draw_fleshy_tentacle(41,44,1,4,4,5)
    draw_fleshy_tentacle(29,46,-1,2,2,3); draw_fleshy_tentacle(35,46,1,2,2,3)
    if headgear.startswith("mage_scarf_"): _draw_mage_scarf(draw, headgear[len("mage_scarf_"):])
    elif headgear.startswith("mage_set_"): _draw_mage_scarf(draw, headgear.rsplit("_", 1)[1])

    def draw_handheld(item_type, side):
        _cx=52 if side=='r' else 12; _cy=38
        if   item_type=="flower":        draw.line([_cx,_cy,_cx,_cy+6],fill=GREEN); draw.point((_cx-1,_cy+3),fill=GREEN); draw.ellipse([_cx-3,_cy-5,_cx+3,_cy+1],fill=RED); px[_cx,_cy-2]=YELLOW; px[_cx-2,_cy-4]=PINK; px[_cx+2,_cy-4]=PINK
        elif item_type=="sword":         draw.rectangle([_cx-2,_cy-8,_cx+2,_cy+3],fill=SILVER,outline=B); draw.polygon([(_cx-2,_cy-8),(_cx,_cy-13),(_cx+2,_cy-8)],fill=SILVER,outline=B); draw.line([_cx,_cy-11,_cx,_cy+2],fill=W); draw.line([_cx-5,_cy+3,_cx+5,_cy+3],fill=GOLD,width=2); draw.rectangle([_cx-1,_cy+4,_cx+1,_cy+8],fill=BROWN,outline=B); draw.point([_cx,_cy+9],fill=GOLD)
        elif item_type=="shield":        draw.polygon([(_cx-5,_cy-5),(_cx+5,_cy-5),(_cx+5,_cy+2),(_cx,_cy+8),(_cx-5,_cy+2)],fill=SILVER,outline=B); draw.rectangle([_cx-2,_cy-5,_cx+2,_cy+3],fill=BLUE); draw.line([_cx,_cy-3,_cx,_cy+1],fill=W)
        elif item_type=="mage_wand_smooth":   _draw_mage_wand(draw, _cx, _cy, "smooth")
        elif item_type=="mage_wand_knobbly":   _draw_mage_wand(draw, _cx, _cy, "knobbly")
        elif item_type=="mage_wand_twisted":    _draw_mage_wand(draw, _cx, _cy, "twisted")
        elif item_type=="mage_wand_ridged":    _draw_mage_wand(draw, _cx, _cy, "ridged")
        elif item_type=="mage_wand_rough":  _draw_mage_wand(draw, _cx, _cy, "rough")
        elif item_type=="wand":          draw.line([_cx,_cy-8,_cx,_cy+8],fill=BROWN,width=1); draw.line([_cx-3,_cy-11,_cx+3,_cy-11],fill=GOLD,width=1); draw.line([_cx,_cy-14,_cx,_cy-8],fill=GOLD,width=1); px[_cx-2,_cy-13]=GOLD; px[_cx+2,_cy-13]=GOLD; px[_cx-2,_cy-9]=GOLD; px[_cx+2,_cy-9]=GOLD; px[_cx,_cy-11]=W
        elif item_type=="chinese_lantern": draw.line([_cx,_cy-6,_cx,_cy-3],fill=B,width=1); draw.rectangle([_cx-1,_cy-4,_cx+1,_cy-3],fill=GOLD); draw.polygon([(_cx-3,_cy-3),(_cx+3,_cy-3),(_cx+5,_cy),(_cx+5,_cy+4),(_cx+3,_cy+6),(_cx-3,_cy+6),(_cx-5,_cy+4),(_cx-5,_cy)],fill=RED,outline=B); draw.line([_cx-5,_cy+2,_cx+5,_cy+2],fill=GOLD,width=1); px[_cx,_cy+3]=(255,180,100,255); draw.line([_cx,_cy+6,_cx,_cy+10],fill=ORANGE); draw.line([_cx-1,_cy+7,_cx-1,_cy+10],fill=RED); draw.line([_cx+1,_cy+7,_cx+1,_cy+10],fill=RED)
        elif item_type=="candle_lantern": draw.arc([_cx-3,_cy-11,_cx+3,_cy-6],180,360,fill=(42,42,48,255),width=2); draw.line([_cx-3,_cy-9,_cx-3,_cy-7],fill=(42,42,48,255),width=1); draw.line([_cx+3,_cy-9,_cx+3,_cy-7],fill=(42,42,48,255),width=1); draw.rectangle([_cx-3,_cy-7,_cx+3,_cy-6],fill=(42,42,48,255)); draw.ellipse([_cx-4,_cy-6,_cx+4,_cy+5],fill=(155,208,232,185)); draw.ellipse([_cx-3,_cy-5,_cx-1,_cy-3],fill=(205,238,250,200)); draw.point([(_cx-4,_cy-5),(_cx+4,_cy-5),(_cx-4,_cy+4),(_cx+4,_cy+4)],fill=(42,42,48,255)); draw.ellipse([_cx-1,_cy-5,_cx+1,_cy-2],fill=(255,220,35,255)); draw.ellipse([_cx-2,_cy-3,_cx+2,_cy+1],fill=(238,105,28,255)); draw.ellipse([_cx-1,_cy,_cx+1,_cy+2],fill=(195,52,15,255)); draw.line([_cx,_cy+2,_cx,_cy+3],fill=(55,40,22,255),width=1); draw.rectangle([_cx-2,_cy+3,_cx+2,_cy+5],fill=(82,70,52,255)); draw.line([_cx-2,_cy+3,_cx+2,_cy+3],fill=(115,100,75,255),width=1); draw.rectangle([_cx-3,_cy+5,_cx+3,_cy+6],fill=(42,42,48,255)); draw.rectangle([_cx-3,_cy+6,_cx+3,_cy+8],fill=(42,42,48,255)); draw.rectangle([_cx-4,_cy+8,_cx+4,_cy+9],fill=(42,42,48,255))
        elif item_type=="book":          draw.rectangle([_cx-5,_cy-6,_cx-2,_cy+6],fill=BROWN); draw.rectangle([_cx-2,_cy-6,_cx+5,_cy+6],fill=RED,outline=B); draw.line([_cx+5,_cy-5,_cx+5,_cy+5],fill=TAN); draw.line([_cx+4,_cy-5,_cx+4,_cy+5],fill=(230,200,160,255)); draw.rectangle([_cx+2,_cy-7,_cx+3,_cy-4],fill=YELLOW)
        elif item_type=="book_blue":     draw.rectangle([_cx-5,_cy-6,_cx-2,_cy+6],fill=(30,50,120,255)); draw.rectangle([_cx-2,_cy-6,_cx+5,_cy+6],fill=BLUE,outline=B); draw.line([_cx+5,_cy-5,_cx+5,_cy+5],fill=TAN); draw.line([_cx+4,_cy-5,_cx+4,_cy+5],fill=(230,200,160,255)); draw.rectangle([_cx+2,_cy-7,_cx+3,_cy-4],fill=GOLD); draw.ellipse([_cx+1,_cy-1,_cx+4,_cy+2],fill=SILVER); px[_cx+2,_cy]=W
        elif item_type=="book_magic":    draw.rectangle([_cx-5,_cy-6,_cx-2,_cy+6],fill=(90,40,140,255)); draw.rectangle([_cx-2,_cy-6,_cx+5,_cy+6],fill=PURPLE,outline=B); draw.line([_cx+5,_cy-5,_cx+5,_cy+5],fill=TAN); draw.line([_cx+4,_cy-5,_cx+4,_cy+5],fill=(230,200,160,255)); draw.rectangle([_cx+2,_cy-7,_cx+3,_cy-4],fill=GOLD); px[_cx+2,_cy-2]=GOLD; px[_cx+1,_cy-1]=GOLD; px[_cx+3,_cy-1]=GOLD; px[_cx,_cy]=GOLD; px[_cx+2,_cy]=GOLD; px[_cx+4,_cy]=GOLD; px[_cx+1,_cy+1]=GOLD; px[_cx+3,_cy+1]=GOLD; px[_cx+2,_cy+2]=GOLD; px[_cx+2,_cy-1]=W
        elif item_type=="journal":       draw.rectangle([_cx-5,_cy-6,_cx-2,_cy+6],fill=(100,60,20,255)); draw.rectangle([_cx-2,_cy-6,_cx+5,_cy+6],fill=(180,130,70,255),outline=B); draw.line([_cx+5,_cy-5,_cx+5,_cy+5],fill=TAN); draw.line([_cx+4,_cy-5,_cx+4,_cy+5],fill=(230,200,160,255)); draw.rectangle([_cx+2,_cy-7,_cx+3,_cy-4],fill=RED); draw.rectangle([_cx-2,_cy-6,_cx-1,_cy-5],fill=(100,60,20,255)); draw.rectangle([_cx+4,_cy-6,_cx+5,_cy-5],fill=(100,60,20,255)); draw.rectangle([_cx-2,_cy+5,_cx-1,_cy+6],fill=(100,60,20,255)); draw.rectangle([_cx+4,_cy+5,_cx+5,_cy+6],fill=(100,60,20,255))
        elif item_type=="textbook":      draw.rectangle([_cx-5,_cy-6,_cx-2,_cy+6],fill=(40,100,40,255)); draw.rectangle([_cx-2,_cy-6,_cx+5,_cy+6],fill=GREEN,outline=B); draw.line([_cx+5,_cy-5,_cx+5,_cy+5],fill=TAN); draw.line([_cx+4,_cy-5,_cx+4,_cy+5],fill=(230,200,160,255)); draw.rectangle([_cx+2,_cy-7,_cx+3,_cy-4],fill=YELLOW); draw.rectangle([_cx-1,_cy-4,_cx+4,_cy-2],fill=W); draw.line([_cx,_cy-3,_cx+3,_cy-3],fill=(160,160,160,255))
        elif item_type=="book_pink":     draw.rectangle([_cx-5,_cy-6,_cx-2,_cy+6],fill=(200,80,120,255)); draw.rectangle([_cx-2,_cy-6,_cx+5,_cy+6],fill=PINK,outline=B); draw.line([_cx+5,_cy-5,_cx+5,_cy+5],fill=TAN); draw.line([_cx+4,_cy-5,_cx+4,_cy+5],fill=(230,200,160,255)); draw.rectangle([_cx+2,_cy-7,_cx+3,_cy-4],fill=PURPLE); px[_cx+1,_cy-1]=W; px[_cx+3,_cy-1]=W; px[_cx+2,_cy]=W; px[_cx+1,_cy]=W; px[_cx+3,_cy]=W; px[_cx+2,_cy+1]=W
        elif item_type=="duck":          draw.ellipse([_cx-2,_cy-4,_cx+2,_cy],fill=YELLOW); draw.point([_cx-1,_cy-2],fill=E); draw.ellipse([_cx-5,_cy-1,_cx+5,_cy+5],fill=YELLOW); px[_cx+3 if side=='r' else _cx-3,_cy-2]=ORANGE
        elif item_type=="axe":           draw.line([_cx,_cy-6,_cx,_cy+8],fill=BROWN,width=2); draw.polygon([(_cx,_cy-6),(_cx+6 if side=='r' else _cx-6,_cy-10),(_cx+6 if side=='r' else _cx-6,_cy-2)],fill=SILVER,outline=B)
        elif item_type=="umbrella":      draw.chord([_cx-7,_cy-10,_cx+7,_cy-2],start=180,end=0,fill=BLUE,outline=B); draw.line([_cx,_cy-6,_cx,_cy+6],fill=B,width=1); draw.arc([_cx,_cy+4,_cx+3,_cy+7],start=0,end=180,fill=B)
        elif item_type=="balloon":       draw.ellipse([_cx-5,_cy-11,_cx+5,_cy-1],fill=RED); draw.polygon([(_cx-1,_cy-1),(_cx+1,_cy-1),(_cx,_cy+1)],fill=RED); draw.line([_cx,_cy+1,_cx,_cy+6],fill=B)
        elif item_type=="magnifier":     draw.line([_cx,_cy,_cx,_cy+7],fill=BROWN,width=2); draw.ellipse([_cx-4,_cy-8,_cx+4,_cy],outline=(180,150,30,255),width=2); draw.ellipse([_cx-3,_cy-7,_cx+3,_cy-1],fill=(175,220,255,255)); px[_cx-2,_cy-6]=W; px[_cx-2,_cy-5]=W
        elif item_type=="bow":
            _s = 1 if side=='r' else -1
            if side=='r': draw.arc([_cx-8,_cy-8,_cx+2,_cy+8],start=270,end=90,fill=BROWN,width=2)
            else:         draw.arc([_cx-2,_cy-8,_cx+8,_cy+8],start=90,end=270,fill=BROWN,width=2)
            draw.line([_cx-3*_s,_cy-8,_cx-3*_s,_cy+8],fill=W)
            draw.line([_cx-8*_s,_cy,_cx+3*_s,_cy],fill=SILVER)
            draw.polygon([(_cx+3*_s,_cy-2),(_cx+7*_s,_cy),(_cx+3*_s,_cy),(_cx+3*_s,_cy+2)],fill=SILVER,outline=B)
        elif item_type=="spear":         draw.line([_cx,_cy-9,_cx,_cy+10],fill=BROWN,width=2); draw.polygon([(_cx-3,_cy-9),(_cx,_cy-21),(_cx+3,_cy-9)],fill=SILVER); draw.line([_cx,_cy-19,_cx,_cy-10],fill=(230,235,240,255),width=1); draw.line([_cx-2,_cy-10,_cx-2,_cy-16],fill=B,width=1); draw.rectangle([_cx-2,_cy-10,_cx+2,_cy-9],fill=(150,155,160,255))
        elif item_type=="crystal_ball":  draw.polygon([(_cx-4,_cy+6),(_cx+4,_cy+6),(_cx,_cy+2)],fill=GOLD,outline=B); draw.ellipse([_cx-4,_cy-6,_cx+4,_cy+2],fill=(160,80,240,255),outline=(200,150,255,255)); px[_cx-1,_cy-4]=W; px[_cx+1,_cy-5]=W
        elif item_type=="ice_cream":     draw.polygon([(_cx-3,_cy+2),(_cx+3,_cy+2),(_cx,_cy+8)],fill=BROWN,outline=B); draw.ellipse([_cx-3,_cy-2,_cx+3,_cy+3],fill=PINK,outline=B); draw.ellipse([_cx-3,_cy-6,_cx+3,_cy-1],fill=W,outline=B); px[_cx+1,_cy-7]=RED
        elif item_type=="key":           draw.ellipse([_cx-3,_cy-3,_cx+3,_cy+3],outline=GOLD,width=2); draw.line([_cx+3 if side=='r' else _cx-3,_cy,_cx+9 if side=='r' else _cx-9,_cy],fill=GOLD,width=2); draw.line([_cx+6 if side=='r' else _cx-6,_cy,_cx+6 if side=='r' else _cx-6,_cy+3],fill=GOLD); draw.line([_cx+8 if side=='r' else _cx-8,_cy,_cx+8 if side=='r' else _cx-8,_cy+3],fill=GOLD)
        elif item_type=="letter":        draw.rectangle([_cx-5,_cy-3,_cx+5,_cy+3],fill=W,outline=B); draw.line([_cx-5,_cy-3,_cx,_cy],fill=B); draw.line([_cx+5,_cy-3,_cx,_cy],fill=B); draw.ellipse([_cx-1,_cy-1,_cx+1,_cy+1],fill=RED)
        elif item_type=="laptop":        draw.polygon([(_cx-6,_cy+4),(_cx+6,_cy+4),(_cx+4,_cy+1),(_cx-4,_cy+1)],fill=SILVER,outline=B); draw.rectangle([_cx-4,_cy-5,_cx+4,_cy+1],fill=B,outline=SILVER); draw.rectangle([_cx-3,_cy-4,_cx+3,_cy],fill=SKY)
        elif item_type=="smartphone":    draw.rectangle([_cx-3,_cy-5,_cx+3,_cy+5],fill=B,outline=SILVER); draw.rectangle([_cx-2,_cy-4,_cx+2,_cy+3],fill=SKY); px[_cx,_cy+4]=W; px[_cx-1,_cy-4]=GREEN
        elif item_type=="battery":       draw.rectangle([_cx-3,_cy-4,_cx+3,_cy+6],fill=GREEN,outline=B); draw.rectangle([_cx-1,_cy-6,_cx+1,_cy-4],fill=SILVER,outline=B); draw.line([_cx-1,_cy+1,_cx+1,_cy+1],fill=W); draw.line([_cx,_cy,_cx,_cy+2],fill=W)
        elif item_type=="telescope":     draw.rectangle([_cx-3,_cy-6,_cx+3,_cy-2],fill=BROWN,outline=B); draw.rectangle([_cx-2,_cy-2,_cx+2,_cy+4],fill=BROWN,outline=B); draw.rectangle([_cx-1,_cy+4,_cx+1,_cy+8],fill=BROWN,outline=B); px[_cx,_cy-5]=SKY
        elif item_type=="burger":        draw.ellipse([_cx-4,_cy-4,_cx+4,_cy-1],fill=ORANGE); draw.rectangle([_cx-4,_cy-1,_cx+4,_cy+1],fill=BROWN); draw.line([_cx-4,_cy-1,_cx+4,_cy-1],fill=GREEN); draw.ellipse([_cx-4,_cy+1,_cx+4,_cy+4],fill=ORANGE)
        elif item_type=="compass":       draw.ellipse([_cx-5,_cy-5,_cx+5,_cy+5],outline=GOLD,width=2); draw.polygon([(_cx-2,_cy),(_cx+2,_cy),(_cx,_cy-4)],fill=RED); draw.polygon([(_cx-2,_cy),(_cx+2,_cy),(_cx,_cy+4)],fill=SILVER)
        elif item_type=="medal":         draw.polygon([(_cx-3,_cy-8),(_cx+3,_cy-8),(_cx+2,_cy-2),(_cx-2,_cy-2)],fill=BLUE); [px.__setitem__((_cx,y),(180,150,30,255)) for y in range(_cy-7,_cy-1)]; draw.rectangle([_cx-3,_cy-9,_cx+3,_cy-8],fill=(180,150,30,255)); draw.ellipse([_cx-4,_cy-2,_cx+4,_cy+5],fill=GOLD,outline=(180,150,30,255)); draw.ellipse([_cx-2,_cy,_cx+2,_cy+3],fill=(255,240,120,255)); px.__setitem__((_cx,_cy+1),(255,255,255,255))
        elif item_type=="medal_star":    draw.line([_cx-2,_cy-8,_cx,_cy-2],fill=RED,width=2); draw.line([_cx+2,_cy-8,_cx,_cy-2],fill=BLUE,width=2); draw.ellipse([_cx-4,_cy-2,_cx+4,_cy+6],fill=GOLD,outline=B); px.__setitem__((_cx,_cy-1),W); px.__setitem__((_cx-2,_cy+1),W); px.__setitem__((_cx-1,_cy+1),W); px.__setitem__((_cx,_cy+1),W); px.__setitem__((_cx+1,_cy+1),W); px.__setitem__((_cx+2,_cy+1),W); px.__setitem__((_cx-1,_cy+3),W); px.__setitem__((_cx+1,_cy+3),W); px.__setitem__((_cx,_cy+4),W)
        elif item_type=="candy_cane":
            _d=1 if side=='r' else -1
            _path=[(_cx-1,_cy+6-_k) for _k in range(0,11)]
            _hxc=_cx-1+_d*3.5; _hyc=_cy-4.5
            for _k in range(1,11):
                _a=math.pi*_k/10.0
                _path.append((round(_hxc-_d*3.5*math.cos(_a)),round(_hyc-3.5*math.sin(_a))))
            _seen=[]
            for _pt in _path:
                if _pt not in _seen: _seen.append(_pt)
            for _px,_py in _seen: draw.rectangle([_px-1,_py-1,_px+2,_py+2],fill=(185,60,70,255))
            for _n,(_px,_py) in enumerate(_seen):
                draw.rectangle([_px,_py,_px+1,_py+1],fill=RED if (_n//3)%2==0 else W)
        elif item_type=="wreath":
            draw.ellipse([_cx-6,_cy-6,_cx+6,_cy+6],outline=(34,139,75,255),width=3); draw.ellipse([_cx-4,_cy-4,_cx+4,_cy+4],outline=(46,170,95,255),width=1)
            px[_cx-5,_cy-1]=RED; px[_cx+4,_cy-4]=RED; px[_cx+5,_cy+2]=RED; px[_cx-3,_cy-5]=RED
            draw.polygon([(_cx,_cy+5),(_cx-4,_cy+3),(_cx-4,_cy+8)],fill=RED); draw.polygon([(_cx,_cy+5),(_cx+4,_cy+3),(_cx+4,_cy+8)],fill=RED); draw.ellipse([_cx-1,_cy+4,_cx+1,_cy+6],fill=(200,40,40,255))
        elif item_type=="tree_star":
            draw.line([_cx,_cy-1,_cx,_cy+9],fill=BROWN,width=1)
            _pts=[]
            for _k in range(10):
                _r=6 if _k%2==0 else 2.6; _a=-math.pi/2+_k*math.pi/5
                _pts.append((_cx+_r*math.cos(_a),_cy-6+_r*math.sin(_a)))
            draw.polygon(_pts,fill=GOLD,outline=(230,170,0,255)); px[_cx,_cy-7]=W
        elif item_type=="xmas_stocking":
            _d=1 if side=='r' else -1; _dk=(150,30,40,255); _gy=(190,195,205,255)
            def _rx(a,b,y0,y1,**kw):
                _l,_r=sorted((_cx+_d*a,_cx+_d*b)); draw.rectangle([_l,y0,_r,y1],**kw)
            def _ex(a,b,y0,y1,**kw):
                _l,_r=sorted((_cx+_d*a,_cx+_d*b)); draw.ellipse([_l,y0,_r,y1],**kw)
            _rx(-3,3,_cy+1,_cy+6,fill=RED); _ex(-1,9,_cy-1,_cy+6,fill=RED); _rx(-3,2,_cy-6,_cy+3,fill=RED)
            _rx(-2,1,_cy+1,_cy+5,fill=RED); _rx(-2,5,_cy+2,_cy+5,fill=RED)
            _rx(-4,3,_cy-8,_cy-5,fill=W); px[_cx+_d*-2,_cy-7]=_gy; px[_cx+_d*2,_cy-7]=_gy
            _ex(6,9,_cy+1,_cy+5,fill=W); px[_cx+_d*-2,_cy+5]=GREEN; px[_cx,_cy-2]=GREEN; px[_cx+_d*1,_cy]=GOLD
            px[_cx,_cy-9]=GOLD
        elif item_type=="gingerbread":
            _gc=(176,110,60,255); _gd=(120,70,30,255)
            draw.ellipse([_cx-3,_cy-9,_cx+3,_cy-3],fill=_gc,outline=_gd); draw.rectangle([_cx-3,_cy-3,_cx+3,_cy+3],fill=_gc)
            draw.rectangle([_cx-7,_cy-3,_cx+7,_cy-1],fill=_gc); draw.rectangle([_cx-3,_cy+3,_cx-1,_cy+8],fill=_gc); draw.rectangle([_cx+1,_cy+3,_cx+3,_cy+8],fill=_gc)
            px[_cx-1,_cy-6]=W; px[_cx+1,_cy-6]=W; px[_cx,_cy]=RED; px[_cx,_cy+2]=GREEN
            px[_cx-7,_cy-2]=W; px[_cx+7,_cy-2]=W; px[_cx-3,_cy+8]=W; px[_cx+3,_cy+8]=W
        elif item_type=="bell":          draw.rectangle([_cx-1,_cy-2,_cx+1,_cy+2],fill=BROWN); draw.polygon([(_cx-4,_cy+8),(_cx+4,_cy+8),(_cx+2,_cy+2),(_cx-2,_cy+2)],fill=GOLD,outline=B); draw.point([_cx,_cy+9],fill=B)
        elif item_type=="baguette":      draw.ellipse([_cx-2,_cy-8,_cx+2,_cy+8],fill=TAN); draw.line([_cx-1,_cy-4,_cx+1,_cy-2],fill=BROWN); draw.line([_cx-1,_cy+2,_cx+1,_cy+4],fill=BROWN)
        elif item_type=="coffee_cup":   draw.rectangle([_cx-4,_cy-5,_cx+3,_cy+5],fill=(245,235,210,255),outline=B); draw.rectangle([_cx-3,_cy-4,_cx+2,_cy-3],fill=(90,55,30,255)); draw.arc([_cx+2,_cy-2,_cx+6,_cy+2],start=270,end=90,fill=B,width=1); draw.line([_cx-4,_cy+1,_cx+3,_cy+1],fill=(200,190,180,255),width=1)
        elif item_type=="onigiri":
            RICE_=(245,240,220,255); NORI_=(20,35,15,255)
            draw.polygon([(_cx,_cy-8),(_cx+2,_cy-7),(_cx+5,_cy-4),(_cx+7,_cy),(_cx+6,_cy+4),(_cx-6,_cy+4),(_cx-7,_cy),(_cx-5,_cy-4),(_cx-2,_cy-7)],fill=RICE_)
            draw.rectangle([_cx-2,_cy-1,_cx+2,_cy+4],fill=NORI_)
        elif item_type=="lollipop":
            draw.line([_cx,_cy-1,_cx,_cy+8],fill=(139,90,43,255),width=1)
            draw.ellipse([_cx-4,_cy-8,_cx+4,_cy],fill=(255,160,200,255))
            draw.arc([_cx-3,_cy-7,_cx+1,_cy-3],start=0,end=180,fill=(255,100,160,255),width=2)
            draw.arc([_cx,_cy-5,_cx+3,_cy-1],start=180,end=360,fill=(255,100,160,255),width=2)
            px[_cx-1,_cy-6]=W
        elif item_type=="gift_box_red":
            _B=(210,50,50,255); _R=(255,210,0,255); _L=(230,80,80,255)
            draw.rectangle([_cx-5,_cy-2,_cx+5,_cy+6],fill=_B)
            draw.rectangle([_cx-5,_cy-4,_cx+5,_cy-1],fill=_L)
            draw.line([_cx,_cy-4,_cx,_cy+6],fill=_R,width=2)
            draw.line([_cx-5,_cy+1,_cx+5,_cy+1],fill=_R,width=2)
            draw.ellipse([_cx-3,_cy-7,_cx-1,_cy-4],fill=_R)
            draw.ellipse([_cx+1,_cy-7,_cx+3,_cy-4],fill=_R)
        elif item_type=="gift_box_purple":
            _B=(140,80,200,255); _R=(255,140,180,255); _L=(160,100,220,255)
            draw.rectangle([_cx-5,_cy-2,_cx+5,_cy+6],fill=_B)
            draw.rectangle([_cx-5,_cy-4,_cx+5,_cy-1],fill=_L)
            draw.line([_cx,_cy-4,_cx,_cy+6],fill=_R,width=2)
            draw.line([_cx-5,_cy+1,_cx+5,_cy+1],fill=_R,width=2)
            draw.ellipse([_cx-3,_cy-7,_cx-1,_cy-4],fill=_R)
            draw.ellipse([_cx+1,_cy-7,_cx+3,_cy-4],fill=_R)
        elif item_type=="gift_box_blue":
            _B=(50,130,210,255); _R=(255,220,50,255); _L=(80,160,230,255)
            draw.rectangle([_cx-5,_cy-2,_cx+5,_cy+6],fill=_B)
            draw.rectangle([_cx-5,_cy-4,_cx+5,_cy-1],fill=_L)
            draw.line([_cx,_cy-4,_cx,_cy+6],fill=_R,width=2)
            draw.line([_cx-5,_cy+1,_cx+5,_cy+1],fill=_R,width=2)
            draw.ellipse([_cx-3,_cy-7,_cx-1,_cy-4],fill=_R)
            draw.ellipse([_cx+1,_cy-7,_cx+3,_cy-4],fill=_R)
        elif item_type=="potion_purple":
            _G=(210,235,255,255); _K=(180,140,80,255); _Q=(160,80,240,255)
            draw.rectangle([_cx-1,_cy-8,_cx+1,_cy-6],fill=_K)
            draw.rectangle([_cx-1,_cy-6,_cx+1,_cy-3],fill=_G)
            draw.ellipse([_cx-4,_cy-4,_cx+4,_cy+5],fill=_G)
            draw.ellipse([_cx-3,_cy-1,_cx+3,_cy+4],fill=_Q)
            px[_cx-2,_cy-3]=W
        elif item_type=="potion_red":
            _G=(210,235,255,255); _K=(180,140,80,255); _Q=(220,50,80,255)
            draw.rectangle([_cx-1,_cy-8,_cx+1,_cy-6],fill=_K)
            draw.rectangle([_cx-1,_cy-6,_cx+1,_cy-3],fill=_G)
            draw.ellipse([_cx-4,_cy-4,_cx+4,_cy+5],fill=_G)
            draw.ellipse([_cx-3,_cy-1,_cx+3,_cy+4],fill=_Q)
            px[_cx-2,_cy-3]=W
        elif item_type=="potion_green":
            _G=(210,235,255,255); _K=(180,140,80,255); _Q=(60,200,80,255)
            draw.rectangle([_cx-1,_cy-8,_cx+1,_cy-6],fill=_K)
            draw.rectangle([_cx-1,_cy-6,_cx+1,_cy-3],fill=_G)
            draw.ellipse([_cx-4,_cy-4,_cx+4,_cy+5],fill=_G)
            draw.ellipse([_cx-3,_cy-1,_cx+3,_cy+4],fill=_Q)
            px[_cx-2,_cy-3]=W
        elif item_type=="camera_a":    _BD=(55,60,70,255); _LO=(100,105,115,255); _LI=(20,25,40,255); draw.rectangle([_cx-5,_cy-3,_cx+5,_cy+4],fill=_BD); draw.rectangle([_cx-2,_cy-5,_cx,_cy-3],fill=_BD); draw.ellipse([_cx-3,_cy-2,_cx+3,_cy+3],fill=_LO); draw.ellipse([_cx-2,_cy-1,_cx+2,_cy+2],fill=_LI); px[_cx-1,_cy-1]=(200,220,255,255); draw.rectangle([_cx+2,_cy-5,_cx+4,_cy-4],fill=YELLOW)
        elif item_type=="camera_b":    _BD=(215,205,185,255); _TR=(70,65,55,255); _LI=(30,30,50,255); draw.rectangle([_cx-5,_cy-3,_cx+5,_cy+4],fill=_BD); draw.rectangle([_cx-3,_cy-5,_cx+3,_cy-3],fill=_BD); draw.rectangle([_cx-5,_cy-3,_cx+5,_cy-2],fill=_TR); draw.ellipse([_cx-3,_cy-2,_cx+3,_cy+3],fill=_TR); draw.ellipse([_cx-2,_cy-1,_cx+2,_cy+2],fill=_LI); px[_cx-1,_cy-1]=W; draw.rectangle([_cx+3,_cy-5,_cx+4,_cy-4],fill=(180,50,50,255))
        elif item_type=="camera_c":    _BD=(170,175,180,255); _GR=(60,60,65,255); _LO=(80,82,90,255); _LI=(20,22,35,255); draw.rectangle([_cx-5,_cy-4,_cx+5,_cy+5],fill=_BD); draw.rectangle([_cx-5,_cy-4,_cx-2,_cy+5],fill=_GR); draw.ellipse([_cx-2,_cy-3,_cx+4,_cy+3],fill=_LO); draw.ellipse([_cx-1,_cy-2,_cx+3,_cy+2],fill=_LI); px[_cx,_cy-1]=W; draw.rectangle([_cx+2,_cy-5,_cx+4,_cy-4],fill=(200,80,80,255))
        elif item_type=="fan_a":         draw.pieslice([_cx-8,_cy-4,_cx+8,_cy+12],start=210,end=330,fill=(220,50,50,255)); draw.line([_cx,_cy+4,_cx-7,_cy],fill=YELLOW,width=1); draw.line([_cx,_cy+4,_cx-4,_cy-3],fill=YELLOW,width=1); draw.line([_cx,_cy+4,_cx,_cy-4],fill=YELLOW,width=1); draw.line([_cx,_cy+4,_cx+4,_cy-3],fill=YELLOW,width=1); draw.line([_cx,_cy+4,_cx+7,_cy],fill=YELLOW,width=1)
        elif item_type=="fan_b":         draw.pieslice([_cx-8,_cy-4,_cx+8,_cy+12],start=210,end=330,fill=(80,140,210,255)); draw.line([_cx,_cy+4,_cx-7,_cy],fill=W,width=1); draw.line([_cx,_cy+4,_cx-4,_cy-3],fill=W,width=1); draw.line([_cx,_cy+4,_cx,_cy-4],fill=W,width=1); draw.line([_cx,_cy+4,_cx+4,_cy-3],fill=W,width=1); draw.line([_cx,_cy+4,_cx+7,_cy],fill=W,width=1)
        elif item_type=="fan_c":         draw.pieslice([_cx-8,_cy-4,_cx+8,_cy+12],start=210,end=330,fill=(255,160,190,255)); draw.line([_cx,_cy+4,_cx-7,_cy],fill=(200,80,120,255),width=1); draw.line([_cx,_cy+4,_cx-4,_cy-3],fill=(200,80,120,255),width=1); draw.line([_cx,_cy+4,_cx,_cy-4],fill=(200,80,120,255),width=1); draw.line([_cx,_cy+4,_cx+4,_cy-3],fill=(200,80,120,255),width=1); draw.line([_cx,_cy+4,_cx+7,_cy],fill=(200,80,120,255),width=1); px[_cx-3,_cy-2]=W; px[_cx+3,_cy-2]=W
        elif item_type=="donut_a":
            draw.ellipse([_cx-5,_cy-5,_cx+5,_cy+5],fill=(210,165,90,255))
            draw.chord([_cx-4,_cy-5,_cx+4,_cy],start=180,end=0,fill=(255,160,200,255))
            px[_cx-1,_cy-4]=(255,220,80,255); px[_cx+1,_cy-4]=(100,210,120,255); px[_cx+3,_cy-3]=(100,160,255,255); px[_cx-3,_cy-3]=(255,100,100,255)
            draw.ellipse([_cx-2,_cy-2,_cx+2,_cy+2],fill=(0,0,0,0))
        elif item_type=="donut_b":
            draw.ellipse([_cx-5,_cy-5,_cx+5,_cy+5],fill=(210,165,90,255))
            draw.chord([_cx-4,_cy-5,_cx+4,_cy],start=180,end=0,fill=(100,55,20,255))
            px[_cx-1,_cy-4]=(255,220,80,255); px[_cx+1,_cy-4]=(255,160,200,255); px[_cx+3,_cy-3]=(100,210,120,255); px[_cx-3,_cy-3]=(100,160,255,255)
            draw.ellipse([_cx-2,_cy-2,_cx+2,_cy+2],fill=(0,0,0,0))
        elif item_type=="donut_c":
            draw.ellipse([_cx-5,_cy-5,_cx+5,_cy+5],fill=(210,165,90,255))
            draw.chord([_cx-4,_cy-5,_cx+4,_cy],start=180,end=0,fill=(120,180,80,255))
            px[_cx-1,_cy-4]=W; px[_cx+1,_cy-4]=W; px[_cx+3,_cy-3]=W; px[_cx-3,_cy-3]=W
            draw.ellipse([_cx-2,_cy-2,_cx+2,_cy+2],fill=(0,0,0,0))
        elif item_type=="brush_a":       draw.polygon([(_cx-2,_cy-4),(_cx+2,_cy-4),(_cx,_cy-9)],fill=(25,20,15,255)); draw.rectangle([_cx-2,_cy-4,_cx+2,_cy-2],fill=(180,185,190,255)); draw.rectangle([_cx-1,_cy-2,_cx+1,_cy+8],fill=(175,140,75,255)); draw.line([_cx-1,_cy+1,_cx+1,_cy+1],fill=(140,110,55,255))
        elif item_type=="microphone":     draw.ellipse([_cx-2,_cy-7,_cx+2,_cy-2],fill=(60,65,70,255)); draw.line([_cx-1,_cy-6,_cx+1,_cy-6],fill=(95,100,105,255),width=1); draw.line([_cx-1,_cy-4,_cx+1,_cy-4],fill=(95,100,105,255),width=1); draw.rectangle([_cx-2,_cy-2,_cx+2,_cy-1],fill=(180,185,190,255)); draw.rectangle([_cx-1,_cy-1,_cx+1,_cy+7],fill=(50,55,60,255))
        elif item_type=="dumbbell":      draw.polygon([(_cx-4,_cy-6),(_cx+4,_cy-6),(_cx+5,_cy-5),(_cx+5,_cy-4),(_cx+4,_cy-3),(_cx-4,_cy-3),(_cx-5,_cy-4),(_cx-5,_cy-5)],fill=(75,75,75,255),outline=B); draw.line([_cx-3,_cy-6,_cx,_cy-6],fill=(170,170,170,255),width=1); draw.rectangle([_cx-1,_cy-3,_cx+1,_cy+3],fill=(130,130,130,255)); draw.polygon([(_cx-4,_cy+3),(_cx+4,_cy+3),(_cx+5,_cy+4),(_cx+5,_cy+5),(_cx+4,_cy+6),(_cx-4,_cy+6),(_cx-5,_cy+5),(_cx-5,_cy+4)],fill=(75,75,75,255),outline=B); draw.line([_cx-3,_cy+3,_cx,_cy+3],fill=(170,170,170,255),width=1)
        elif item_type=="candy":         draw.polygon([(_cx-8,_cy-3),(_cx-8,_cy+3),(_cx-4,_cy+1),(_cx-4,_cy-1)],fill=W); draw.ellipse([_cx-4,_cy-3,_cx+4,_cy+3],fill=(230,60,60,255)); draw.line([_cx-3,_cy+2,_cx+2,_cy-2],fill=W,width=1); draw.line([_cx-1,_cy+3,_cx+4,_cy-1],fill=W,width=1); draw.polygon([(_cx+4,_cy-1),(_cx+4,_cy+1),(_cx+8,_cy+3),(_cx+8,_cy-3)],fill=W)
        elif item_type=="candy_purple":  draw.polygon([(_cx-8,_cy-3),(_cx-8,_cy+3),(_cx-4,_cy+1),(_cx-4,_cy-1)],fill=(255,160,200,255)); draw.ellipse([_cx-4,_cy-3,_cx+4,_cy+3],fill=(150,70,200,255)); draw.line([_cx-3,_cy+2,_cx+2,_cy-2],fill=(255,160,200,255),width=1); draw.line([_cx-1,_cy+3,_cx+4,_cy-1],fill=(255,160,200,255),width=1); draw.polygon([(_cx+4,_cy-1),(_cx+4,_cy+1),(_cx+8,_cy+3),(_cx+8,_cy-3)],fill=(255,160,200,255))
        elif item_type=="candy_orange":  draw.polygon([(_cx-8,_cy-3),(_cx-8,_cy+3),(_cx-4,_cy+1),(_cx-4,_cy-1)],fill=W); draw.ellipse([_cx-4,_cy-3,_cx+4,_cy+3],fill=(255,150,50,255)); draw.line([_cx-3,_cy+2,_cx+2,_cy-2],fill=W,width=1); draw.line([_cx-1,_cy+3,_cx+4,_cy-1],fill=W,width=1); draw.polygon([(_cx+4,_cy-1),(_cx+4,_cy+1),(_cx+8,_cy+3),(_cx+8,_cy-3)],fill=W)
        elif item_type=="candy_blue":    draw.polygon([(_cx-8,_cy-3),(_cx-8,_cy+3),(_cx-4,_cy+1),(_cx-4,_cy-1)],fill=W); draw.ellipse([_cx-4,_cy-3,_cx+4,_cy+3],fill=BLUE); draw.line([_cx-3,_cy+2,_cx+2,_cy-2],fill=W,width=1); draw.line([_cx-1,_cy+3,_cx+4,_cy-1],fill=W,width=1); draw.polygon([(_cx+4,_cy-1),(_cx+4,_cy+1),(_cx+8,_cy+3),(_cx+8,_cy-3)],fill=W)
        elif item_type=="candy_pink":    draw.polygon([(_cx-8,_cy-3),(_cx-8,_cy+3),(_cx-4,_cy+1),(_cx-4,_cy-1)],fill=W); draw.ellipse([_cx-4,_cy-3,_cx+4,_cy+3],fill=(255,120,160,255)); draw.line([_cx-3,_cy+2,_cx+2,_cy-2],fill=W,width=1); draw.line([_cx-1,_cy+3,_cx+4,_cy-1],fill=W,width=1); draw.polygon([(_cx+4,_cy-1),(_cx+4,_cy+1),(_cx+8,_cy+3),(_cx+8,_cy-3)],fill=W)
        elif item_type=="candy_yellow":  draw.polygon([(_cx-8,_cy-3),(_cx-8,_cy+3),(_cx-4,_cy+1),(_cx-4,_cy-1)],fill=(255,140,30,255)); draw.ellipse([_cx-4,_cy-3,_cx+4,_cy+3],fill=(255,220,50,255)); draw.line([_cx-3,_cy+2,_cx+2,_cy-2],fill=(255,140,30,255),width=1); draw.line([_cx-1,_cy+3,_cx+4,_cy-1],fill=(255,140,30,255),width=1); draw.polygon([(_cx+4,_cy-1),(_cx+4,_cy+1),(_cx+8,_cy+3),(_cx+8,_cy-3)],fill=(255,140,30,255))
        elif item_type=="alarm_clock":        draw.ellipse([_cx-5,_cy-10,_cx-1,_cy-6],fill=SILVER,outline=B); draw.ellipse([_cx+1,_cy-10,_cx+5,_cy-6],fill=SILVER,outline=B); draw.rectangle([_cx-1,_cy-8,_cx+1,_cy-7],fill=B); draw.ellipse([_cx-5,_cy-5,_cx+5,_cy+5],fill=SILVER,outline=B); draw.ellipse([_cx-4,_cy-4,_cx+4,_cy+4],fill=W); px[_cx,_cy-3]=B; px[_cx+3,_cy]=B; px[_cx,_cy+3]=B; px[_cx-3,_cy]=B; draw.line([_cx,_cy,_cx-2,_cy+2],fill=B,width=1); draw.line([_cx,_cy,_cx,_cy-3],fill=RED,width=1); draw.line([_cx-4,_cy+5,_cx-5,_cy+7],fill=SILVER,width=1); draw.line([_cx+4,_cy+5,_cx+5,_cy+7],fill=SILVER,width=1)
        elif item_type=="alarm_clock_yellow": draw.ellipse([_cx-5,_cy-10,_cx-1,_cy-6],fill=(255,120,160,255),outline=B); draw.ellipse([_cx+1,_cy-10,_cx+5,_cy-6],fill=(255,120,160,255),outline=B); draw.rectangle([_cx-1,_cy-8,_cx+1,_cy-7],fill=B); draw.ellipse([_cx-5,_cy-5,_cx+5,_cy+5],fill=YELLOW,outline=B); draw.ellipse([_cx-4,_cy-4,_cx+4,_cy+4],fill=W); px[_cx,_cy-3]=B; px[_cx+3,_cy]=B; px[_cx,_cy+3]=B; px[_cx-3,_cy]=B; draw.line([_cx,_cy,_cx-2,_cy+2],fill=B,width=1); draw.line([_cx,_cy,_cx,_cy-3],fill=RED,width=1); draw.line([_cx-4,_cy+5,_cx-5,_cy+7],fill=YELLOW,width=1); draw.line([_cx+4,_cy+5,_cx+5,_cy+7],fill=YELLOW,width=1)
        elif item_type=="alarm_clock_red":    draw.ellipse([_cx-5,_cy-10,_cx-1,_cy-6],fill=GOLD,outline=B); draw.ellipse([_cx+1,_cy-10,_cx+5,_cy-6],fill=GOLD,outline=B); draw.rectangle([_cx-1,_cy-8,_cx+1,_cy-7],fill=B); draw.ellipse([_cx-5,_cy-5,_cx+5,_cy+5],fill=RED,outline=B); draw.ellipse([_cx-4,_cy-4,_cx+4,_cy+4],fill=W); px[_cx,_cy-3]=GOLD; px[_cx+3,_cy]=GOLD; px[_cx,_cy+3]=GOLD; px[_cx-3,_cy]=GOLD; draw.line([_cx,_cy,_cx-2,_cy+2],fill=B,width=1); draw.line([_cx,_cy,_cx,_cy-3],fill=GOLD,width=1); draw.line([_cx-4,_cy+5,_cx-5,_cy+7],fill=GOLD,width=1); draw.line([_cx+4,_cy+5,_cx+5,_cy+7],fill=GOLD,width=1)
        elif item_type=="plant_cactus":  draw.rectangle([_cx+2,_cy-5,_cx+5,_cy-2],fill=(50,140,50,255)); draw.line([_cx+3,_cy-5,_cx+3,_cy-2],fill=(80,180,80,255),width=1); draw.rectangle([_cx-5,_cy-4,_cx-2,_cy-1],fill=(50,140,50,255)); draw.line([_cx-4,_cy-4,_cx-4,_cy-1],fill=(80,180,80,255),width=1); draw.rectangle([_cx-2,_cy-8,_cx+2,_cy+3],fill=(50,140,50,255)); draw.line([_cx-1,_cy-8,_cx-1,_cy+3],fill=(80,180,80,255),width=1); draw.line([_cx-2,_cy-6,_cx-4,_cy-7],fill=W,width=1); draw.line([_cx+2,_cy-4,_cx+4,_cy-5],fill=W,width=1); draw.line([_cx,_cy-8,_cx,_cy-10],fill=W,width=1); draw.polygon([(_cx-4,_cy+1),(_cx+4,_cy+1),(_cx+3,_cy+8),(_cx-3,_cy+8)],fill=(160,100,60,255)); draw.rectangle([_cx-4,_cy,_cx+4,_cy+2],fill=(200,120,70,255)); draw.line([_cx-4,_cy,_cx+4,_cy],fill=B,width=1); draw.line([_cx-4,_cy,_cx-3,_cy+8],fill=B,width=1); draw.line([_cx+4,_cy,_cx+3,_cy+8],fill=B,width=1); draw.line([_cx-3,_cy+8,_cx+3,_cy+8],fill=B,width=1)
        elif item_type=="plant_leaf":    draw.line([_cx,_cy-4,_cx,_cy+3],fill=(40,120,40,255),width=2); draw.ellipse([_cx-6,_cy-8,_cx,_cy-2],fill=(80,190,80,255)); draw.line([_cx-3,_cy-8,_cx-3,_cy-2],fill=(60,160,60,255),width=1); draw.ellipse([_cx,_cy-9,_cx+6,_cy-3],fill=(80,190,80,255)); draw.line([_cx+3,_cy-9,_cx+3,_cy-3],fill=(60,160,60,255),width=1); draw.ellipse([_cx-1,_cy-9,_cx+1,_cy-5],fill=(140,220,100,255)); draw.polygon([(_cx-4,_cy+1),(_cx+4,_cy+1),(_cx+3,_cy+8),(_cx-3,_cy+8)],fill=(80,140,200,255)); draw.rectangle([_cx-4,_cy,_cx+4,_cy+2],fill=(110,170,230,255)); draw.line([_cx-3,_cy+4,_cx+3,_cy+4],fill=W,width=1); draw.line([_cx-4,_cy,_cx+4,_cy],fill=B,width=1); draw.line([_cx-4,_cy,_cx-3,_cy+8],fill=B,width=1); draw.line([_cx+4,_cy,_cx+3,_cy+8],fill=B,width=1); draw.line([_cx-3,_cy+8,_cx+3,_cy+8],fill=B,width=1)
        elif item_type=="bouquet_lavender": draw.polygon([(_cx-5,_cy-5),(_cx+5,_cy-5),(_cx+3,_cy+8),(_cx-3,_cy+8)],fill=(220,205,240,255)); draw.polygon([(_cx,_cy-5),(_cx+5,_cy-5),(_cx+3,_cy+8),(_cx+1,_cy+8)],fill=(240,230,255,255)); draw.line([_cx,_cy-5,_cx+1,_cy+8],fill=(220,205,240,255),width=1); draw.line([_cx,_cy-5,_cx,_cy-7],fill=(40,120,30,255),width=1); draw.ellipse([_cx-6,_cy-9,_cx-2,_cy-6],fill=(70,170,50,255)); draw.ellipse([_cx+2,_cy-8,_cx+6,_cy-5],fill=(70,170,50,255)); draw.ellipse([_cx-6,_cy-14,_cx-1,_cy-9],fill=(255,140,170,255)); draw.ellipse([_cx-5,_cy-13,_cx-2,_cy-10],fill=(255,210,225,255)); draw.ellipse([_cx+1,_cy-13,_cx+6,_cy-8],fill=(230,90,130,255)); draw.ellipse([_cx+2,_cy-12,_cx+5,_cy-9],fill=(255,180,200,255)); draw.ellipse([_cx-3,_cy-15,_cx+3,_cy-9],fill=(210,50,90,255)); draw.ellipse([_cx-2,_cy-14,_cx+2,_cy-10],fill=(255,120,150,255)); px[_cx,_cy-12]=YELLOW
        elif item_type=="bouquet_kraft":    draw.polygon([(_cx-5,_cy-5),(_cx+5,_cy-5),(_cx+3,_cy+8),(_cx-3,_cy+8)],fill=(210,175,120,255)); draw.polygon([(_cx,_cy-5),(_cx+5,_cy-5),(_cx+3,_cy+8),(_cx+1,_cy+8)],fill=(235,200,145,255)); draw.line([_cx,_cy-5,_cx+1,_cy+8],fill=(210,175,120,255),width=1); draw.line([_cx-4,_cy-1,_cx+3,_cy-1],fill=(190,155,100,255),width=1); draw.line([_cx-3,_cy+2,_cx+2,_cy+2],fill=(190,155,100,255),width=1); draw.line([_cx-3,_cy+5,_cx+2,_cy+5],fill=(190,155,100,255),width=1); draw.line([_cx,_cy-5,_cx,_cy-7],fill=(40,120,30,255),width=1); draw.ellipse([_cx-6,_cy-9,_cx-2,_cy-6],fill=(60,160,40,255)); draw.ellipse([_cx+2,_cy-8,_cx+6,_cy-5],fill=(60,160,40,255)); draw.ellipse([_cx-6,_cy-14,_cx-1,_cy-9],fill=YELLOW); px[_cx-3,_cy-11]=(100,60,20,255); draw.ellipse([_cx+1,_cy-13,_cx+6,_cy-8],fill=YELLOW); px[_cx+3,_cy-10]=(100,60,20,255); draw.ellipse([_cx-3,_cy-15,_cx+3,_cy-9],fill=(255,220,30,255)); px[_cx,_cy-12]=(120,70,20,255)
        elif item_type=="bouquet_green":    draw.polygon([(_cx-5,_cy-5),(_cx+5,_cy-5),(_cx+3,_cy+8),(_cx-3,_cy+8)],fill=(190,230,190,255)); draw.polygon([(_cx,_cy-5),(_cx+5,_cy-5),(_cx+3,_cy+8),(_cx+1,_cy+8)],fill=(215,245,215,255)); draw.line([_cx,_cy-5,_cx+1,_cy+8],fill=(190,230,190,255),width=1); draw.line([_cx-4,_cy-3,_cx-1,_cy],fill=(170,215,170,255),width=1); draw.line([_cx,_cy-1,_cx+3,_cy+2],fill=(170,215,170,255),width=1); draw.line([_cx-3,_cy+3,_cx,_cy+6],fill=(170,215,170,255),width=1); draw.line([_cx,_cy-5,_cx,_cy-7],fill=(40,120,30,255),width=1); draw.ellipse([_cx-6,_cy-9,_cx-2,_cy-6],fill=(70,170,50,255)); draw.ellipse([_cx+2,_cy-8,_cx+6,_cy-5],fill=(70,170,50,255)); draw.ellipse([_cx-6,_cy-14,_cx-1,_cy-9],fill=(255,140,170,255)); px[_cx-4,_cy-12]=YELLOW; draw.ellipse([_cx+1,_cy-13,_cx+6,_cy-8],fill=(180,100,220,255)); draw.ellipse([_cx+2,_cy-12,_cx+5,_cy-9],fill=(210,160,240,255)); px[_cx+3,_cy-11]=YELLOW; draw.ellipse([_cx-3,_cy-15,_cx+3,_cy-9],fill=YELLOW); px[_cx,_cy-12]=(180,120,20,255)
        elif item_type=="cake": draw.ellipse([_cx-5,_cy+4,_cx+5,_cy+7],fill=(220,220,220,255)); draw.rectangle([_cx-4,_cy+1,_cx+4,_cy+5],fill=(220,180,120,255)); draw.line([_cx-4,_cy+2,_cx+4,_cy+2],fill=(255,245,220,255),width=1); draw.ellipse([_cx-4,_cy-2,_cx+4,_cy+2],fill=(255,245,220,255)); draw.ellipse([_cx-2,_cy-5,_cx+2,_cy-2],fill=(210,50,50,255)); draw.rectangle([_cx-1,_cy-6,_cx+1,_cy-5],fill=(60,160,60,255))
        elif item_type=="guitar":   draw.rectangle([_cx-2,_cy-7,_cx+2,_cy-5],fill=(140,85,25,255),outline=B); draw.point([(_cx-3,_cy-6),(_cx+3,_cy-6)],fill=(190,190,190,255)); draw.rectangle([_cx-1,_cy-5,_cx+1,_cy+2],fill=(195,145,60,255),outline=B); draw.line([_cx-1,_cy-2,_cx+1,_cy-2],fill=(230,215,185,255),width=1); draw.ellipse([_cx-3,_cy+1,_cx+3,_cy+5],fill=(190,115,35,255),outline=B); draw.ellipse([_cx-5,_cy+4,_cx+5,_cy+12],fill=(190,115,35,255),outline=B); draw.ellipse([_cx-2,_cy+7,_cx+2,_cy+10],fill=(90,50,15,255)); draw.rectangle([_cx-3,_cy+11,_cx+3,_cy+12],fill=(130,75,25,255))
        elif item_type=="switch":    draw.rectangle([_cx-6,_cy-2,_cx+6,_cy+3],fill=(50,50,55,255),outline=B); draw.rectangle([_cx-6,_cy-2,_cx-4,_cy+3],fill=(210,35,35,255),outline=B); draw.rectangle([_cx+4,_cy-2,_cx+6,_cy+3],fill=(25,85,215,255),outline=B); draw.rectangle([_cx-3,_cy-1,_cx+3,_cy+2],fill=(15,15,20,255)); draw.rectangle([_cx-2,_cy-1,_cx+2,_cy+1],fill=(80,130,210,255)); draw.point([_cx-5,_cy],fill=(190,30,30,255)); draw.point([_cx+5,_cy+1],fill=(20,65,190,255)); draw.point([_cx+5,_cy-1],fill=(30,170,30,255))
        elif item_type=="gameboy":   draw.rectangle([_cx-3,_cy-8,_cx+3,_cy+6],fill=(185,180,170,255),outline=B); draw.rectangle([_cx-3,_cy-8,_cx+3,_cy-2],fill=(160,155,145,255)); draw.rectangle([_cx-2,_cy-7,_cx+2,_cy-3],fill=(125,160,95,255),outline=(90,120,65,255)); draw.rectangle([_cx-1,_cy-6,_cx+1,_cy-4],fill=(85,115,65,255)); draw.line([_cx-2,_cy,_cx,_cy],fill=(80,75,70,255),width=1); draw.line([_cx-1,_cy-1,_cx-1,_cy+1],fill=(80,75,70,255),width=1); draw.point([_cx+2,_cy],fill=(190,35,65,255)); draw.point([_cx+1,_cy+1],fill=(190,35,65,255)); draw.point([_cx-1,_cy+3],fill=(120,115,108,255)); draw.point([_cx+1,_cy+3],fill=(120,115,108,255)); draw.point([(_cx+1,_cy+5),(_cx+2,_cy+5),(_cx+3,_cy+5)],fill=(155,150,140,255))
        elif item_type=="drumstick":   draw.rectangle([_cx-1,_cy+1,_cx+1,_cy+8],fill=(240,228,205,255)); draw.ellipse([_cx-2,_cy+6,_cx+2,_cy+10],fill=(240,228,205,255),outline=(200,180,145,255)); draw.ellipse([_cx-6,_cy-13,_cx+4,_cy-3],fill=(200,100,35,255)); draw.ellipse([_cx-3,_cy-7,_cx+5,_cy+2],fill=(200,100,35,255)); draw.ellipse([_cx-4,_cy-11,_cx,_cy-6],fill=(225,135,60,255)); draw.point([(_cx-3,_cy-10)],fill=W)
        elif item_type=="handbag_a":     draw.line([_cx-2,_cy,_cx-2,_cy+4],fill=(155,105,48,255),width=1); draw.line([_cx+2,_cy,_cx+2,_cy+4],fill=(155,105,48,255),width=1); draw.line([_cx-2,_cy,_cx+2,_cy],fill=(155,105,48,255),width=1); draw.rectangle([_cx-4,_cy+4,_cx+4,_cy+11],fill=(228,192,150,255)); draw.rectangle([_cx-1,_cy+4,_cx+1,_cy+5],fill=(210,175,58,255)); draw.line([_cx-4,_cy+9,_cx+4,_cy+9],fill=(200,163,120,255),width=1)
        elif item_type=="handbag_b":     draw.line([_cx-2,_cy+1,_cx-2,_cy+4],fill=(155,105,48,255),width=1); draw.line([_cx+2,_cy+1,_cx+2,_cy+4],fill=(155,105,48,255),width=1); draw.line([_cx-2,_cy+1,_cx+2,_cy+1],fill=(155,105,48,255),width=1); draw.rectangle([_cx-4,_cy+4,_cx+4,_cy+8],fill=(240,178,198,255)); draw.ellipse([_cx-4,_cy+6,_cx+4,_cy+12],fill=(240,178,198,255)); draw.line([_cx-3,_cy+4,_cx+3,_cy+4],fill=(215,148,170,255),width=1); draw.point([(_cx-1,_cy+4),(_cx+1,_cy+4)],fill=(195,128,150,255))
        elif item_type=="handbag_c":     draw.line([_cx-2,_cy,_cx-2,_cy+4],fill=(140,90,35,255),width=1); draw.line([_cx+2,_cy,_cx+2,_cy+4],fill=(140,90,35,255),width=1); draw.line([_cx-2,_cy,_cx+2,_cy],fill=(140,90,35,255),width=1); draw.rectangle([_cx-5,_cy+4,_cx+5,_cy+10],fill=(188,130,68,255)); draw.ellipse([_cx-5,_cy+3,_cx+5,_cy+7],fill=(162,105,45,255)); draw.ellipse([_cx-1,_cy+5,_cx+1,_cy+7],fill=(210,175,58,255)); draw.line([_cx-4,_cy+5,_cx-4,_cy+9],fill=(168,112,52,255),width=1); draw.line([_cx+4,_cy+5,_cx+4,_cy+9],fill=(168,112,52,255),width=1)
    draw_handheld(item_r, 'r')
    draw_handheld(item_l, 'l')

    return img.resize((size * scale, size * scale), Image.NEAREST)

SCALE   = 8
NFRAMES = 12
FPS     = 10

LX, LY = 24*SCALE, 30*SCALE   # 192, 240
RX, RY = 40*SCALE, 30*SCALE   # 320, 240

DARK   = (0,   0,   0,   255)
WHITE  = (255, 255, 255, 255)
GOLD   = (255, 215,   0,   255)
RED    = (255,  90,  90,   255)
BLUE   = ( 52, 152, 219,   255)
YELLOW = (255, 235,  59,   255)

def S(v): return v * SCALE

# ─── helpers ─────────────────────────────────────────────────────────────────

def draw_star(d, cx, cy, r, color):
    w = max(2, r // 3)
    d.line([cx-r, cy, cx+r, cy], fill=color, width=w)
    d.line([cx, cy-r, cx, cy+r], fill=color, width=w)
    d.ellipse([cx-r//3, cy-r//3, cx+r//3, cy+r//3], fill=color)

def draw_heart(d, cx, cy, r, color):
    d.ellipse([cx-r-1, cy-r, cx-1,   cy+2], fill=color)
    d.ellipse([cx+1,   cy-r, cx+r+1, cy+2], fill=color)
    d.polygon([(cx-r-2,cy+2),(cx+r+2,cy+2),(cx,cy+r+4)], fill=color)

def draw_smooth_heart(d, cx, cy, r, color):
    """Smooth heart via parametric equations: x=r·sin³t, y scaled from heart formula."""
    pts = []
    for i in range(60):
        t = -math.pi + 2 * math.pi * i / 60
        px = cx + int(r * math.sin(t)**3)
        py_val = 13*math.cos(t) - 5*math.cos(2*t) - 2*math.cos(3*t) - math.cos(4*t)
        py = cy - int(r * py_val * 0.65 / 13)
        pts.append((px, py))
    if len(pts) >= 3:
        d.polygon(pts, fill=color)

def draw_z(d, cx, cy, sz, color):
    d.line([cx,    cy,    cx+sz, cy],    fill=color, width=max(2,sz//5))
    d.line([cx+sz, cy,    cx,    cy+sz], fill=color, width=max(2,sz//5))
    d.line([cx,    cy+sz, cx+sz, cy+sz], fill=color, width=max(2,sz//5))

def blink_stars(d, ex, ey):
    draw_star(d, ex+34, ey-22, 9,  GOLD)
    draw_star(d, ex-34, ey-22, 7,  YELLOW)

def _draw_eyewear64(d, eyewear, lx64=24, ly64=30, rx64=40):
    """Draw eyewear on a 64-unit ImageDraw target. Shared by draw_overlay (redraws on
    top of mood overlays) and the wink frame builders (redraws on top of the wink
    eye-region erase/redraw steps) — both need this because whichever draws the eye
    state last can otherwise punch a body-coloured hole through eyewear that was
    already baked into the base image (reported by Kenzan: a chunk of the left lens
    going missing during the wink-closed frame)."""
    _B    = (44,  44,  44,  255)
    _GOLD = (255, 215,   0,  255)
    if eyewear == 'glasses':
        d.rectangle([lx64-4, ly64-4, lx64+4, ly64+4], outline=_B)
        d.rectangle([rx64-4, ly64-4, rx64+4, ly64+4], outline=_B)
        d.line([lx64+4, ly64, rx64-4, ly64], fill=_B)
    elif eyewear == 'round_glasses':
        d.ellipse([lx64-4, ly64-4, lx64+4, ly64+4], outline=_B)
        d.ellipse([rx64-4, ly64-4, rx64+4, ly64+4], outline=_B)
        d.line([lx64+4, ly64, rx64-4, ly64], fill=_B)
    elif eyewear == 'monocle':
        d.ellipse([rx64-4, ly64-4, rx64+4, ly64+4], outline=_GOLD, width=1)
    elif eyewear == 'monocle_left':
        d.ellipse([lx64-4, ly64-4, lx64+4, ly64+4], outline=_GOLD, width=1)
    elif eyewear == 'half_rim_glasses':
        for ex, ey in [(lx64, ly64), (rx64, ly64)]:
            d.line([ex-4, ey-4, ex+4, ey-4], fill=_B)
            d.line([ex-4, ey-4, ex-4, ey+2], fill=_B)
            d.line([ex+4, ey-4, ex+4, ey+2], fill=_B)
        d.line([lx64+4, ly64, rx64-4, ly64], fill=_B)

def _draw_blush64(d, px64, ox, style, color, enlarged=False):
    """Draw one cheek blush on a 64×64 pixel-art canvas at cheek x=ox.
    enlarged=True → angry scale (9×7 at y=34-40); False → standard (5×3 at y=36-38)."""
    if enlarged:
        by, r, h = 34, 4, 6   # angry: 9px wide × 7px tall
    else:
        by, r, h = 36, 2, 2   # normal: 5px wide × 3px tall
    cy = by + h // 2

    if style == 'oval':
        # Explicit pixel rows to avoid PIL small-ellipse diamond artifact
        if enlarged:
            # 9×7 oval: rows narrow→wide→narrow
            for hx in (-1, 0, 1):
                if 0<=ox+hx<64: px64[ox+hx, by] = color; px64[ox+hx, by+6] = color
            for hx in range(-2, 3):
                if 0<=ox+hx<64: px64[ox+hx, by+1] = color; px64[ox+hx, by+5] = color
            for hx in range(-3, 4):
                if 0<=ox+hx<64: px64[ox+hx, by+2] = color; px64[ox+hx, by+4] = color
            for hx in range(-r, r+1):
                if 0<=ox+hx<64: px64[ox+hx, by+3] = color
        else:
            # 5×3 oval
            for hx in (-1, 0, 1):
                if 0<=ox+hx<64: px64[ox+hx, by] = color; px64[ox+hx, by+2] = color
            for hx in range(-r, r+1):
                if 0<=ox+hx<64: px64[ox+hx, by+1] = color

    elif style == 'stars':
        d.rectangle([ox-r, cy-1, ox+r, cy+1], fill=color)
        d.rectangle([ox-1, by,   ox+1, by+h], fill=color)

    elif style == 'dots':
        if enlarged:
            # Three 3×3 square blocks with 1px gap between each (spans ox-5 to ox+5)
            for tx in (ox-5, ox-1, ox+3):
                d.rectangle([tx, cy-1, tx+2, cy+1], fill=color)
        else:
            # Three 2×2 square blocks with 1px gap between each (spans ox-4 to ox+3)
            for tx in (ox-4, ox-1, ox+2):
                d.rectangle([tx, cy-1, tx+1, cy], fill=color)

    elif style == 'lightning':
        half = h // 2
        q = (r + 1) // 2   # r=4→q=2, r=2→q=1 (all segments 45°)
        pts = [ox-r, by, ox-q, by+half, ox, by, ox+q, by+half, ox+r, by]
        d.line(pts, fill=color, width=max(1, h//4))

    elif style == 'swirls':
        sq = h  # enlarged: 6×6 block, normal: 2×2 block
        d.rectangle([ox - sq//2, by, ox + sq//2, by + sq], fill=color)

    elif style == 'hearts':
        if enlarged:
            # Angry enlarged heart: 9px wide × 7 rows (bigger than embarrassed's 7×6)
            for hx, hy in [(-4,-2),(-3,-2),(+3,-2),(+4,-2),
                           (-4,-1),(-3,-1),(-2,-1),(-1,-1),(+1,-1),(+2,-1),(+3,-1),(+4,-1),
                           (-4, 0),(-3, 0),(-2, 0),(-1, 0),(0, 0),(+1, 0),(+2, 0),(+3, 0),(+4, 0),
                           (-3, 1),(-2, 1),(-1, 1),(0, 1),(+1, 1),(+2, 1),(+3, 1),
                           (-2, 2),(-1, 2),(0, 2),(+1, 2),(+2, 2),
                           (-1, 3),(0, 3),(+1, 3),
                           (0, 4)]:
                nx, ny = ox+hx, cy+hy
                if 0 <= nx < 64 and 0 <= ny < 64: px64[nx, ny] = color
        else:
            # Normal 5×4 heart
            for hx, hy in [(-2,0),(-1,0),(1,0),(2,0),
                           (-2,1),(-1,1),(0,1),(1,1),(2,1),
                           (-1,2),(0,2),(1,2),(0,3)]:
                nx, ny = ox+hx, by+hy
                if 0 <= nx < 64 and 0 <= ny < 64: px64[nx, ny] = color

# ─── motion config (vertical bob + tentacle stretch, no sway) ─────────────────
# (bob_amp, stretch_range, bob_freq)
# bob_amp      : vertical shift amplitude in scaled pixels (very gentle)
# stretch_range: tentacle vertical stretch ±range (e.g. 0.06 = ±6%)
# bob_freq     : cycles per 12-frame loop (2 = double-bounce for energetic moods)

_PI = math.pi
MOTION = {
    'base':      (5,  0.05, 1),
    'happy':     (7,  0.06, 1),
    'love':      (4,  0.04, 1),
    'wink':      (6,  0.05, 1),
    'surprised': (5,  0.07, 2),   # fast double-shake
    'thinking':  (4,  0.04, 1),
    'angry':     (4,  0.03, 1),   # tremor added in code
    'sad':       (5,  0.04, 1),
    'excited':   (9,  0.09, 2),   # big double-bounce
    'cool':      (5,  0.05, 1),
    'sleepy':    (3,  0.02, 1),
    'sleeping':  (2,  0.01, 1),
    'embarrassed':(3,  0.03, 1),
}

# ─── blink / alternation frames (at 64×64 logical scale, then ×8 resize) ────
#
# happy:   smile arc ↔ standard circle (prototype eye), no stars
# base:    both eyes close (flat line), no stars
# wink:    left eye open (prototype eye) ↔ left eye closed, stars on close
#
BLINK_FRAMES          = {4, 5}
SURPRISED_BIG_FRAMES  = {1, 2, 3, 4, 5, 6, 7, 8, 9, 10}   # big eye stays 10 frames (≈83% of cycle)

def make_blink_frame(mood, body_rgb, headgear, eyewear, item_r, item_l, blush_style='oval', shape='default'):
    """Generate alternation frame at 64×64 then resize ×8."""
    img64 = generate_octopus_image(
        body_rgb=body_rgb, mood=mood,
        eyewear=eyewear, headgear=headgear,
        item_r=item_r, item_l=item_l,
        blush_style=blush_style, shape=shape,
        size=64, scale=1
    ).convert('RGBA')
    d  = ImageDraw.Draw(img64)
    px = img64.load()

    if mood == 'happy':
        # Alternate smile arcs → standard circles (prototype eye), no blink-close, no stars
        for ex, ey in [(24, 30), (40, 30)]:
            d.ellipse([ex-3, ey-3, ex+3, ey+3], fill=(*body_rgb, 255))  # erase smile arc
            d.ellipse([ex-2, ey-2, ex+2, ey+2], fill=DARK)              # standard circle
            px[ex-1, ey-1] = (255, 255, 255, 255)                       # highlight

    else:  # base: both eyes close flat-line style, no stars
        for ex, ey in [(24, 30), (40, 30)]:
            d.ellipse([ex-3, ey-3, ex+3, ey+3], fill=(*body_rgb, 255))  # erase
            d.line([ex-2, ey+1, ex+2, ey+1], fill=DARK, width=2)
            d.point([ex+2, ey], fill=DARK)

    # Redraw eyewear on top: same fix as make_wink_open/closed_frame — headgear like
    # bucket_hat can overlap the eyewear border, and this frame skips draw_overlay()'s
    # own eyewear redraw, so without this the lens border gets clipped (pipi report).
    if eyewear != 'none':
        _draw_eyewear64(d, eyewear)

    return img64.resize((512, 512), Image.NEAREST)


def make_wink_open_frame(body_rgb, headgear, eyewear, item_r, item_l, blush_style='oval', shape='default'):
    """Wink open state: left eye shows as standard circle (prototype eye), right stays standard."""
    img64 = generate_octopus_image(
        body_rgb=body_rgb, mood='wink', eyewear=eyewear, headgear=headgear,
        item_r=item_r, item_l=item_l, blush_style=blush_style, shape=shape, size=64, scale=1
    ).convert('RGBA')
    d  = ImageDraw.Draw(img64)
    px = img64.load()
    lx, ly = 24, 30  # left eye logical coords
    # Erase yellow sparkle pixels (lx-4,ly-2) and (lx-3,ly-1) from wink mood
    px[lx-4, ly-2] = (*body_rgb, 255)
    px[lx-3, ly-1] = (*body_rgb, 255)
    d.ellipse([lx-3, ly-3, lx+3, ly+3], fill=(*body_rgb, 255))  # erase closed-wink eye
    d.ellipse([lx-2, ly-2, lx+2, ly+2], fill=DARK)              # standard circle
    px[lx-1, ly-1] = (255, 255, 255, 255)                       # highlight
    # Redraw eyewear on top: the erase steps above paint body_rgb over pixels that can
    # fall on the eyewear border (Kenzan reported a chunk of the left lens going
    # missing on the wink-closed frame; the open frame's erase radius happens not to
    # touch the border, but redraw defensively here too for any future radius change).
    if eyewear != 'none':
        _draw_eyewear64(d, eyewear)
    return img64.resize((512, 512), Image.NEAREST)


def make_wink_closed_frame(body_rgb, headgear, eyewear, item_r, item_l, blush_style='oval', shape='default'):
    """Wink closed state: left eye wink-closed with star sparkles (yellow sparkle pixels removed)."""
    img64 = generate_octopus_image(
        body_rgb=body_rgb, mood='wink', eyewear=eyewear, headgear=headgear,
        item_r=item_r, item_l=item_l, blush_style=blush_style, shape=shape, size=64, scale=1
    ).convert('RGBA')
    d  = ImageDraw.Draw(img64)
    px = img64.load()
    lx, ly = 24, 30
    # Erase yellow sparkle pixels from wink mood
    px[lx-4, ly-2] = (*body_rgb, 255)
    px[lx-3, ly-1] = (*body_rgb, 255)
    # Redraw eyewear on top: (lx-4,ly-2) sits exactly on the left lens border for
    # 'glasses'/'half_rim_glasses', so the erase above punches a body-coloured notch
    # into it — this is the bug Kenzan reported (missing chunk of left lens on wink).
    if eyewear != 'none':
        _draw_eyewear64(d, eyewear)
    img512 = img64.resize((512, 512), Image.NEAREST)
    ov  = Image.new('RGBA', (512, 512), (0, 0, 0, 0))
    dov = ImageDraw.Draw(ov)
    blink_stars(dov, LX, LY)  # stars beside left (wink) eye
    return Image.alpha_composite(img512, ov)


def make_surprised_frame(fi, body_rgb, headgear, eyewear, item_r, item_l, blush_style='oval', shape='default'):
    """Normal frames: standard eye (5×5); SURPRISED_BIG_FRAMES: big surprised eye (7×7)."""
    img64 = generate_octopus_image(
        body_rgb=body_rgb, mood='surprised', eyewear=eyewear, headgear=headgear,
        item_r=item_r, item_l=item_l, blush_style=blush_style, shape=shape, size=64, scale=1
    ).convert('RGBA')
    px = img64.load()
    d  = ImageDraw.Draw(img64)
    if fi not in SURPRISED_BIG_FRAMES:
        for ex, ey in [(24, 30), (40, 30)]:
            d.ellipse([ex-3, ey-3, ex+3, ey+3], fill=(*body_rgb, 255))  # erase big eye
            d.ellipse([ex-2, ey-2, ex+2, ey+2], fill=DARK)              # standard eye
            px[ex-1, ey-1] = (255, 255, 255, 255)                        # highlight center-left
    else:
        for ex, ey in [(24, 30), (40, 30)]:
            px[ex-1, ey-1] = DARK                   # fill old highlight with black (inside eye)
            px[ex-2, ey-2] = (255, 255, 255, 255)   # highlight upper-left corner of big eye
        # "!" near upper-left of face — 1px wide bar + dot, GOLD, synced with big eye
        for y in range(14, 19):        # bar: 5px tall, beside face
            px[12, y] = GOLD
        px[12, 21] = GOLD              # dot
    return img64.resize((512, 512), Image.NEAREST)


def make_love_base_img(fi, body_rgb, headgear, eyewear, item_r, item_l, blush_style='oval', shape='default'):
    """Generate love base at 64×64, draw pixel-art eye hearts, resize.
    fi drives heart size variation: small ↔ large alternates every 6 frames."""

    # Small heart (5 wide × 5 tall) — blush + extra middle row for roundness
    HEART_SM = [
        (-2,-2),(-1,-2),(1,-2),(2,-2),              # two 2px humps, gap at x=0
        (-2,-1),(-1,-1),(0,-1),(1,-1),(2,-1),        # 5px
        (-2, 0),(-1, 0),(0, 0),(1, 0),(2, 0),        # 5px (extra row → rounder)
        (-1, 1),(0, 1),(1, 1),                        # 3px
        (0, 2),                                       # tip
    ]
    # Large heart (7 wide × 7 tall) — full 7×7 bounding box
    HEART_LG = [
        (-3,-3),(-2,-3),(-1,-3),(1,-3),(2,-3),(3,-3),          # 6px top (gap only at x=0)
        (-3,-2),(-2,-2),(-1,-2),(0,-2),(1,-2),(2,-2),(3,-2),   # 7px (y=-2)
        (-3,-1),(-2,-1),(-1,-1),(0,-1),(1,-1),(2,-1),(3,-1),   # 7px (y=-1)
        (-2, 0),(-1, 0),(0, 0),(1, 0),(2, 0),                  # 5px (y=0)
        (-2, 1),(-1, 1),(0, 1),(1, 1),(2, 1),                  # 5px (y=1)
        (-1, 2),(0, 2),(1, 2),                                  # 3px (y=2)
        (0, 3),                                                 # tip (y=3)
    ]
    heart_pts = HEART_LG if fi >= NFRAMES // 2 else HEART_SM
    erase_r   = 3 if fi < NFRAMES // 2 else 5

    img64 = generate_octopus_image(
        body_rgb=body_rgb, mood='love', eyewear=eyewear, headgear=headgear,
        item_r=item_r, item_l=item_l, blush_style=blush_style, shape=shape, size=64, scale=1
    ).convert('RGBA')
    px = img64.load()
    d  = ImageDraw.Draw(img64)

    # Replace octo_generator heart eyes with pixel-art hearts (no white pixel — adds 8×8 block)
    RED_PX = (255, 90, 90, 255)
    for ex, ey in [(24, 30), (40, 30)]:
        d.ellipse([ex-erase_r, ey-erase_r, ex+erase_r, ey+erase_r], fill=(*body_rgb, 255))
        for dx, dy in heart_pts:
            nx, ny = ex+dx, ey+dy
            if 0 <= nx < 64 and 0 <= ny < 64:
                px[nx, ny] = RED_PX

    return img64.resize((512, 512), Image.NEAREST)


# ─── vertical float + tentacle stretch ───────────────────────────────────────

STRETCH_SPLIT = 340   # below body equator, above tentacle anchors

def apply_vertical_float(img, bob_px, stretch_ratio):
    """
    Shift whole image up/down by bob_px.
    Additionally stretch/compress the tentacle region vertically.
    stretch_ratio > 1 → tentacles extend; < 1 → tentacles contract.
    """
    # 1. Body bob: shift entire image
    shifted = Image.new('RGBA', (512, 512), (0,0,0,0))
    shifted.paste(img, (0, -bob_px))

    # 2. Tentacle vertical stretch
    if abs(stretch_ratio - 1.0) < 0.001:
        return shifted

    split_y = STRETCH_SPLIT - bob_px
    split_y = max(100, min(460, split_y))   # clamp to safe range

    top    = shifted.crop((0, 0,       512, split_y))
    bottom = shifted.crop((0, split_y, 512, 512))

    new_h  = max(1, int(bottom.height * stretch_ratio))
    stretched = bottom.resize((512, new_h), Image.BILINEAR)

    result = Image.new('RGBA', (512, 512), (0,0,0,0))
    result.paste(top,      (0, 0))
    result.paste(stretched, (0, split_y), stretched)
    return result


# ─── per-mood facial overlays ────────────────────────────────────────────────

def draw_overlay(img, mood, fi, nf, body_rgb, blush_style='oval', eyewear='none'):
    overlay = Image.new('RGBA', img.size, (0,0,0,0))
    d = ImageDraw.Draw(overlay)
    t     = fi / nf
    phase = t * 2 * _PI

    if mood == 'love':
        # Floating hearts: 2 hearts alternating between upper-left and upper-right corners
        # Eye hearts are drawn as pixel-art in make_love_base_img (8-bit style)
        corner_x = [S(16), S(48)]   # left x=128, right x=384 (near body sides)
        for i in range(2):
            ht = (t + i * 0.5) % 1.0
            hx = corner_x[i]
            hy = int(S(20) - ht * S(17))
            ha = int(255 * max(0, 1 - ht * 1.1))
            if ha > 0:
                draw_heart(d, hx, hy, int(7 + 2*math.sin(phase+i)), (*RED[:3], ha))

    elif mood == 'thinking':
        # Erase ? pixels precisely at exact logical positions (transparent bg — alpha=0, not body_rgb)
        px_src = img.load()
        for lx, ly in [(49,10),(50,10),(51,11),(50,12),(50,14)]:
            for ix in range(lx*8, lx*8+8):
                for iy in range(ly*8, ly*8+8):
                    px_src[ix, iy] = (0, 0, 0, 0)

        # 8-bit pixel-art thought bubbles + lightbulb (all drawn as 8×8 logical blocks)
        # fi 0:    nothing
        # fi 1:    bubble 1 (circle, near head)
        # fi 2:    bubble 1 + bubble 2 (same size circle, higher)
        # fi 3-11: both bubbles + lightbulb (9 frames)

        def lp(lx, ly, color):
            if 0 <= lx < 64 and 0 <= ly < 64:
                d.rectangle([lx*8, ly*8, lx*8+7, ly*8+7], fill=color)

        WCLOUD = (255, 255, 255, 220)
        YBULB  = (255, 220,   0, 255)
        GBULB  = (185, 150,   0, 255)
        SBULB  = (255, 255, 255, 255)
        FBULB  = (255, 248, 130, 220)

        # Two same-size 3×3 circles — cross shape (cut 4 corners for round look)
        BUBBLE_PX = [
                    (0,-1),
            (-1,0),(0,0),(1,0),
                    (0,1),
        ]

        B1_CX, B1_CY = 46, 18   # bubble 1: near head
        B2_CX, B2_CY = 50, 14   # bubble 2: above bubble 1

        # Lightbulb: bigger (3→5→7→7→7→5→3 + base), center logical (51, 4)
        BL_CX, BL_CY = 51, 4
        BL_GLASS = [
            (-1,-3),(0,-3),(1,-3),                                        # 3-wide rounded top
            (-2,-2),(-1,-2),(0,-2),(1,-2),(2,-2),                        # 5-wide
            (-3,-1),(-2,-1),(-1,-1),(0,-1),(1,-1),(2,-1),(3,-1),         # 7-wide
            (-3,0),(-2,0),(-1,0),(0,0),(1,0),(2,0),(3,0),                # 7-wide
            (-3,1),(-2,1),(-1,1),(0,1),(1,1),(2,1),(3,1),                # 7-wide
            (-2,2),(-1,2),(0,2),(1,2),(2,2),                             # 5-wide
            (-1,3),(0,3),(1,3),                                          # 3-wide neck
        ]
        BL_BASE = [
            (-1,4),(0,4),(1,4),   # 3-wide base (flush with neck, no side protrusion)
            (-1,5),(0,5),(1,5),   # 3-wide bottom
        ]
        BL_RAYS = [(-5,-3),(0,-3),(5,-3), (-6,0),(6,0), (-5,3),(5,3)]

        if fi >= 1:
            for dx, dy in BUBBLE_PX:
                lp(B1_CX+dx, B1_CY+dy, WCLOUD)
            lp(B1_CX, B1_CY-1, SBULB)          # bubble 1 shine (top pixel)

        if fi >= 2:
            for dx, dy in BUBBLE_PX:
                lp(B2_CX+dx, B2_CY+dy, WCLOUD)
            lp(B2_CX, B2_CY-1, SBULB)          # bubble 2 shine (top pixel)

        if fi >= 3:
            for dx, dy in BL_GLASS:
                lp(BL_CX+dx, BL_CY+dy, YBULB)
            for dx, dy in BL_BASE:
                lp(BL_CX+dx, BL_CY+dy, GBULB)
            lp(BL_CX-1, BL_CY-3, SBULB)        # bulb shine (near rounded top)
            if fi % 2 == 1:                     # twinkling rays on odd frames
                for dx, dy in BL_RAYS:
                    lp(BL_CX+dx, BL_CY+dy, FBULB)
            # Eyes → happy smile-arc when lightbulb is lit (exact match to happy.webm)
            # Erase circular eyes directly on img
            for ex, ey in [(24, 30), (40, 30)]:
                for ix in range((ex-3)*8, (ex+4)*8):
                    for iy in range((ey-3)*8, (ey+4)*8):
                        px_src[ix, iy] = (*body_rgb, 255)
            # Draw smile arc at 64×64 then NEAREST scale ×8 → composite onto img
            eye64 = Image.new('RGBA', (64, 64), (0, 0, 0, 0))
            ed = ImageDraw.Draw(eye64)
            for ex, ey in [(24, 30), (40, 30)]:
                ed.arc([ex-2, ey-2, ex+2, ey+2], start=200, end=340, fill=DARK, width=2)
            img.alpha_composite(eye64.resize((512, 512), Image.NEAREST))

    elif mood == 'angry':
        # fi=0-2 round eyes; fi=3-11 V-eyes (75% dwell, like thinking)
        angry_eyes = fi >= 3

        # 1. Erase base triangular angry eyes + vein pixels on img
        px_a = img.load()
        for ex, ey in [(24, 30), (40, 30)]:
            for ix in range((ex - 3) * 8, (ex + 4) * 8):
                for iy in range((ey - 3) * 8, (ey + 4) * 8):
                    px_a[ix, iy] = (*body_rgb, 255)
        for vx, vy in [(44, 24), (46, 24), (45, 23), (45, 25)]:
            for ix in range(vx * 8, vx * 8 + 8):
                for iy in range(vy * 8, vy * 8 + 8):
                    px_a[ix, iy] = (0, 0, 0, 0)   # Transparent removal

        # 2. Draw eyes (+ brows/blush if V-eye frame) at 64×64 → NEAREST ×8
        face64 = Image.new('RGBA', (64, 64), (0, 0, 0, 0))
        fd = ImageDraw.Draw(face64)
        if angry_eyes:
            # Filled circle eyes (brow inner tip dips into eye top → natural half-moon inwards)
            for ex, ey in [(24, 30), (40, 30)]:
                fd.ellipse([ex-2, ey-2, ex+2, ey+2], fill=DARK)
            # V-brows: inner tips press DOWN to eye upper edge → merge with inner-upper eye
            # Left brow \: outer (21,25) high → inner (26,29) dips to eye top
            fd.line([21, 25, 26, 29], fill=DARK, width=2)
            # Right brow /: inner (38,29) dips to eye top → outer (43,25) high
            fd.line([38, 29, 43, 25], fill=DARK, width=2)
            # Erase base small blush from img so it doesn't show through enlarged blush gaps
            # Only overwrite non-transparent pixels to avoid painting body_rgb outside octopus outline
            for ox_b in (24, 40):
                for ix in range((ox_b - 5) * 8, (ox_b + 6) * 8):
                    for iy in range(33 * 8, 42 * 8):
                        if 0 <= ix < 512 and 0 <= iy < 512 and px_a[ix, iy][3] > 0:
                            px_a[ix, iy] = (*body_rgb, 255)
            # Enlarged blush — style follows blush_style parameter
            BLUSH_C = (200, 50, 50, 255)
            px64_angry = face64.load()
            for ox in (24, 40):
                _draw_blush64(fd, px64_angry, ox, blush_style, BLUSH_C, enlarged=True)
        else:
            # Round eyes with highlight
            for ex, ey in [(24, 30), (40, 30)]:
                fd.ellipse([ex-2, ey-2, ex+2, ey+2], fill=DARK)
                face64.load()[ex-1, ey-1] = WHITE
        img.alpha_composite(face64.resize((512, 512), Image.NEAREST))

        # 3. Smoke from head top when V-eyes showing
        if angry_eyes:
            for i in range(3):
                st = (t + i * 0.33) % 1.0
                sx = S(26) + i * S(4)
                sy = int(S(11) - st * S(9))
                sr = int(5 + int(st * 5))
                sa = int(160 * (1 - st))
                d.ellipse([sx-sr, sy-sr, sx+sr, sy+sr], fill=(210, 210, 210, sa))

    elif mood == 'sad':
        # 1. Erase existing eye + brow region on base image
        px_s = img.load()
        for ex, ey in [(24, 30), (40, 30)]:
            for ix in range((ex-4)*8, (ex+5)*8):
                for iy in range((ey-6)*8, (ey+4)*8):
                    if px_s[ix, iy][3] > 0:   # only erase non-transparent pixels
                        px_s[ix, iy] = (*body_rgb, 255)

        # 2. Draw watery eyes at 64×64 → NEAREST ×8
        face64 = Image.new('RGBA', (64, 64), (0, 0, 0, 0))
        fd = ImageDraw.Draw(face64)
        px64 = face64.load()

        # Watery large eyes: radius 3 + v1 cross-style highlight
        for ex, ey in [(24, 30), (40, 30)]:
            fd.ellipse([ex-3, ey-3, ex+3, ey+3], fill=DARK)
            fd.ellipse([ex-2, ey-2, ex,   ey  ], fill=WHITE)   # main highlight
            if 0 <= ex+1 < 64 and 0 <= ey-2 < 64:
                px64[ex+1, ey-2] = WHITE                        # sparkle dot

        img.alpha_composite(face64.resize((512, 512), Image.NEAREST))

        # 3. Tearful: wide oval tear pools below each eye (first ref style)
        TEAR_C = (150, 190, 230, 200)
        for i, cx in enumerate([LX, RX]):
            ty = LY + S(3)   # just below eye
            tw = 20 + int(3 * math.sin(phase + i * _PI))   # gentle width pulse
            ta = int(185 + 55 * math.sin(phase * 1.5 + i * _PI))  # opacity trembling
            d.ellipse([cx - tw, ty, cx + tw, ty + 14],
                      fill=(*TEAR_C[:3], min(255, ta)))
            # Small white glint inside tear pool
            d.ellipse([cx - tw//2 + 2, ty + 2, cx - tw//4 + 2, ty + 6],
                      fill=(225, 242, 255, 130))

    elif mood == 'excited':
        for i in range(5):
            ang = phase + i*(2*_PI/5)
            sx  = int(S(32) + S(17)*math.cos(ang))
            sy  = int(S(32) + S(17)*math.sin(ang))
            sr  = int(7 + 3*math.sin(ang*2))
            draw_star(d, sx, sy, sr, (*GOLD[:3], 210))

    elif mood == 'cool':
        # Draw 8-bit oval sunglasses at 64×64 → NEAREST ×8 on base image
        sg64  = Image.new('RGBA', (64, 64), (0, 0, 0, 0))
        sgd   = ImageDraw.Draw(sg64)
        LENS  = (15, 15, 20, 230)        # dark tinted lens
        FRAME = (200, 200, 210, 255)     # silver frame
        lx64, rx64, ly64 = 24, 40, 30
        # Left lens: 10×6 square
        sgd.rectangle([lx64-5, ly64-3, lx64+5, ly64+3], fill=LENS, outline=FRAME)
        # Right lens: 10×6 square
        sgd.rectangle([rx64-5, ly64-3, rx64+5, ly64+3], fill=LENS, outline=FRAME)
        # Bridge between lenses
        sgd.line([lx64+5, ly64, rx64-5, ly64], fill=FRAME, width=1)
        img.alpha_composite(sg64.resize((512, 512), Image.NEAREST))

        # Animated glint sweep left→right across each lens
        for lx_gl in (LX, RX):
            gx = int(lx_gl - S(4) + (t * S(8)) % S(8))
            for j in range(2):
                d.point([gx + j*2, LY - S(1)], fill=(*WHITE[:3], 170))

        # Handsome cross light — flashes at top-right corner of right lens
        # Right lens top-right corner in 512px: (RX+S(5), LY-S(3)) = (360, 216)
        star_cx = RX + S(5)       # 360
        star_cy = LY - S(3)       # 216
        star_a  = int(max(0, math.sin(phase * 2)) * 235)   # 2 flashes per cycle
        if star_a > 20:
            sr   = 18 + int(6 * star_a / 235)   # ray length 18-24px
            STAR = (255, 255, 210)
            # Main cross (4 rays)
            d.line([star_cx - sr, star_cy, star_cx + sr, star_cy], fill=(*STAR, star_a), width=2)
            d.line([star_cx, star_cy - sr, star_cx, star_cy + sr], fill=(*STAR, star_a), width=2)
            # Diagonal rays (shorter)
            sd = sr * 2 // 3
            d.line([star_cx-sd, star_cy-sd, star_cx+sd, star_cy+sd], fill=(*STAR, star_a*2//3), width=1)
            d.line([star_cx-sd, star_cy+sd, star_cx+sd, star_cy-sd], fill=(*STAR, star_a*2//3), width=1)
            # Bright center
            d.ellipse([star_cx-5, star_cy-5, star_cx+5, star_cy+5],
                      fill=(255, 255, 255, min(255, star_a + 30)))

    elif mood == 'sleepy':
        # 8-bit pixel art eyes: down-arc (fi 0-6), pop (fi 6), shocked (fi 7-11)
        px_s = img.load()
        # Erase base eyes (all frames) — zone ±S(5) to fit shocked circle r=4+outline
        for ex in (LX, RX):
            for ix in range(ex - S(5), ex + S(5) + 1):
                for iy in range(LY - S(5), LY + S(5) + 1):
                    if 0 <= ix < 512 and 0 <= iy < 512 and px_s[ix, iy][3] > 0:
                        px_s[ix, iy] = (*body_rgb, 255)

        ARC_PX = [(-3,0),(-2,1),(-1,2),(0,2),(1,2),(2,1),(3,0)]
        bx, by = 256, LY + S(4)

        if fi <= 6:  # sleeping: 8-bit arc eyes + bubble
            for ex64, ey64 in [(24, 30), (40, 30)]:
                for dx, dy in ARC_PX:
                    d.rectangle([S(ex64+dx), S(ey64+dy),
                                 S(ex64+dx)+SCALE-1, S(ey64+dy)+SCALE-1],
                                fill=(*DARK[:3], 255))
            if fi <= 4:
                br = 6 + fi * 5
                d.ellipse([bx-br, by-br, bx+br, by+br],
                          outline=(*DARK[:3], 210), fill=(255,255,255,45), width=2)
                hl = max(2, br // 4)
                d.ellipse([bx-br//2-hl, by-br//2-hl, bx-br//2+hl, by-br//2+hl],
                          fill=(255,255,255,180))
            elif fi == 5:
                br = 32
                d.ellipse([bx-br, by-br, bx+br, by+br],
                          outline=(*DARK[:3], 210), fill=(255,255,255,45), width=2)
                d.ellipse([bx-19, by-19, bx-11, by-11], fill=(255,255,255,180))
            elif fi == 6:  # pop burst
                for ang in range(0, 360, 45):
                    rad = math.radians(ang)
                    d.line([int(bx+18*math.cos(rad)), int(by+18*math.sin(rad)),
                            int(bx+38*math.cos(rad)), int(by+38*math.sin(rad))],
                           fill=(*DARK[:3], 210), width=2)
                for ang in range(22, 360, 45):
                    rad = math.radians(ang)
                    d.ellipse([int(bx+28*math.cos(rad))-3, int(by+28*math.sin(rad))-3,
                               int(bx+28*math.cos(rad))+3, int(by+28*math.sin(rad))+3],
                              fill=(*DARK[:3], 180))

        else:  # fi 7-11: shocked awake (5 frames) — 8-bit round eyes (5×5 minus corners)
            for ex64, ey64 in [(24, 30), (40, 30)]:
                # Dark outer: 5×5 with 4 corners cut → proper 8-bit circle look
                for dy in range(-2, 3):
                    for dx in range(-2, 3):
                        if abs(dx) == 2 and abs(dy) == 2:
                            continue  # cut corners to avoid diamond shape
                        d.rectangle([S(ex64+dx), S(ey64+dy),
                                     S(ex64+dx)+SCALE-1, S(ey64+dy)+SCALE-1],
                                    fill=(*DARK[:3], 255))
                # White inner: 3×3 solid
                for dy in range(-1, 2):
                    for dx in range(-1, 2):
                        d.rectangle([S(ex64+dx), S(ey64+dy),
                                     S(ex64+dx)+SCALE-1, S(ey64+dy)+SCALE-1],
                                    fill=(*WHITE[:3], 255))

    elif mood == 'sleeping':
        # 8-bit down-arc eyes (all frames) + Z-bubbles on right side of head
        px_s = img.load()
        for ex in (LX, RX):
            for ix in range(ex - S(4), ex + S(4) + 1):
                for iy in range(LY - S(4), LY + S(4) + 1):
                    if 0 <= ix < 512 and 0 <= iy < 512 and px_s[ix, iy][3] > 0:
                        px_s[ix, iy] = (*body_rgb, 255)

        ARC_PX = [(-3,0),(-2,1),(-1,2),(0,2),(1,2),(2,1),(3,0)]
        for ex64, ey64 in [(24, 30), (40, 30)]:
            for dx, dy in ARC_PX:
                d.rectangle([S(ex64+dx), S(ey64+dy),
                             S(ex64+dx)+SCALE-1, S(ey64+dy)+SCALE-1],
                            fill=(*DARK[:3], 255))

        # Z-bubbles: start from face right edge, float diagonally upper-right
        bx_orig, by_orig = 396, LY + S(2)
        for t_off, br, zsz in [(0.0, 8, 6), (0.33, 16, 12), (0.66, 24, 18)]:
            bt = (t + t_off) % 1.0
            bx   = int(bx_orig + bt * S(9))   # drift right +72px
            by_b = int(by_orig - bt * S(16))  # rise up  -128px
            ba   = int(210 * (1.0 - bt))
            if ba > 15:
                d.ellipse([bx-br, by_b-br, bx+br, by_b+br],
                          outline=(*DARK[:3], ba), fill=(255,255,255, ba//6), width=2)
                hl = max(2, br // 4)
                d.ellipse([bx-br//2-hl, by_b-br//2-hl,
                           bx-br//2+hl, by_b-br//2+hl],
                          fill=(255, 255, 255, min(255, ba+40)))
                hz = zsz // 2
                draw_z(d, bx - hz, by_b - hz, zsz, (*BLUE[:3], ba))

    elif mood == 'embarrassed':
        # Base image uses 'base' mood (no SKY pixel, clean base)
        px_s = img.load()
        # Erase base circle eyes (r=2 in 64-unit, erase ±5 to be safe)
        for ex in (LX, RX):
            for ix in range(ex - S(5), ex + S(5) + 1):
                for iy in range(LY - S(5), LY + S(5) + 1):
                    if 0 <= ix < 512 and 0 <= iy < 512 and px_s[ix, iy][3] > 0:
                        px_s[ix, iy] = (*body_rgb, 255)
        # Erase base blush (y=35~41 in 64-unit) so animated blush can fully fade to transparent
        for ox in (LX, RX):
            for ix in range(ox - S(5), ox + S(5) + 1):
                for iy in range(S(34), S(42)):
                    if 0 <= ix < 512 and 0 <= iy < 512 and px_s[ix, iy][3] > 0:
                        px_s[ix, iy] = (*body_rgb, 255)
        face64 = Image.new('RGBA', (64, 64), (0, 0, 0, 0))
        fd = ImageDraw.Draw(face64)
        # Upward arc eyes: explicit pixel list guarantees left-right symmetry
        # Peak at dy=-3 (more pronounced than happy's r=2 arc), 2-pixel thick toward baseline
        ARC_UP = [(-3,0),(-2,-1),(-1,-2),(0,-3),(1,-2),(2,-1),(3,0)]
        for ex64, ey64 in [(24, 30), (40, 30)]:
            for dx, dy in ARC_UP:
                fd.point([ex64+dx, ey64+dy], fill=(*DARK[:3], 255))
                if dy < 0:  # thicken inward (toward baseline)
                    fd.point([ex64+dx, ey64+dy+1], fill=(*DARK[:3], 255))
        # Blush: medium size, synced with sweat drop — both peak when drop reaches bottom
        sd_t  = (t * 0.9) % 1.0   # same timeline as sweat drop below
        ba = int(220 * (0.30 + 0.70 * sd_t))  # 66→193: lightest at top, darkest at bottom
        BLUSH_C = (255, 120, 160, min(255, ba))
        px64_emb = face64.load()
        by_m, r_m, h_m = 35, 3, 4   # medium: 6×4 in 64px (normal=4×2, angry=8×6)
        cy_m = by_m + h_m // 2       # 37
        for ox in (24, 40):
            if blush_style == 'oval':
                # Explicit pixel oval (PIL small ellipse renders as diamond artifact)
                for hx in (-1, 0, 1):
                    px64_emb[ox+hx, by_m] = BLUSH_C
                    px64_emb[ox+hx, by_m+h_m] = BLUSH_C
                for hx in range(-2, 3):
                    px64_emb[ox+hx, by_m+1] = BLUSH_C
                    px64_emb[ox+hx, by_m+h_m-1] = BLUSH_C
                for hx in range(-r_m, r_m+1):
                    px64_emb[ox+hx, by_m+2] = BLUSH_C
            elif blush_style == 'stars':
                fd.rectangle([ox-r_m, cy_m-1, ox+r_m, cy_m+1], fill=BLUSH_C)
                fd.rectangle([ox-1, by_m, ox+1, by_m+h_m], fill=BLUSH_C)
            elif blush_style == 'dots':
                # Three 2×2 square blocks, 1px gap between each
                for tx in (ox-4, ox-1, ox+2):
                    fd.rectangle([tx, cy_m-1, tx+1, cy_m], fill=BLUSH_C)
            elif blush_style == 'lightning':
                # r=4 (even) → q=2, all segments are 45°, perfectly symmetrical W shape
                rl = 4; ql = 2; half = h_m // 2
                pts = [ox-rl, by_m, ox-ql, by_m+half, ox, by_m, ox+ql, by_m+half, ox+rl, by_m]
                fd.line(pts, fill=BLUSH_C, width=max(1, h_m//4))
            elif blush_style == 'swirls':
                fd.rectangle([ox-2, by_m, ox+2, by_m+h_m], fill=BLUSH_C)
            elif blush_style == 'hearts':
                # Enlarged heart: 7px wide × 6px tall (normal is 5×4)
                for hx, hy in [(-3,-2),(-2,-2),(+2,-2),(+3,-2),
                               (-3,-1),(-2,-1),(-1,-1),(+1,-1),(+2,-1),(+3,-1),
                               (-3, 0),(-2, 0),(-1, 0),(0, 0),(+1, 0),(+2, 0),(+3, 0),
                               (-2, 1),(-1, 1),(0, 1),(+1, 1),(+2, 1),
                               (-1, 2),(0, 2),(+1, 2),
                               (0, 3)]:
                    nx, ny = ox+hx, cy_m+hy
                    if 0 <= nx < 64 and 0 <= ny < 64:
                        px64_emb[nx, ny] = BLUSH_C
            else:
                fd.ellipse([ox-r_m, by_m, ox+r_m, by_m+h_m], fill=BLUSH_C)
        # 8-bit sweat drop: water-drop silhouette (pointed top, fat bottom = 1,3,5,5,3)
        SWEAT_PX = [
            (0,-2),
            (-1,-1),(0,-1),(1,-1),
            (-2,0),(-1,0),(0,0),(1,0),(2,0),
            (-2,1),(-1,1),(0,1),(1,1),(2,1),
            (-1,2),(0,2),(1,2),
        ]
        # sd_t already computed above (synced with blush)
        sd_y  = int(22 + sd_t * 5)       # slides y=22→27 in 64×64
        sd_a  = int(255 * sd_t)           # Fade then deepen: transparent→opaque, deepest at bottom
        SWEAT = (*BLUE[:3], min(255, sd_a))
        if sd_a > 10:
            for dx, dy in SWEAT_PX:
                px_x, px_y = 47+dx, sd_y+dy
                if 0 <= px_x < 64 and 0 <= px_y < 64:
                    fd.point([px_x, px_y], fill=SWEAT)
            if sd_a > 60:   # Lower threshold: let highlights appear halfway
                hl_x, hl_y = 46, sd_y-1
                if 0 <= hl_x < 64 and 0 <= hl_y < 64:
                    face64.load()[hl_x, hl_y] = (220, 240, 255, min(255, sd_a))
        img.alpha_composite(face64.resize((512, 512), Image.NEAREST))

    # Redraw eyewear on top so it's never covered by face overlays
    # Skip for 'cool' — it has its own sunglasses overlay
    if eyewear != 'none' and mood != 'cool':
        ew64 = Image.new('RGBA', (64, 64), (0, 0, 0, 0))
        ew_d = ImageDraw.Draw(ew64)
        _draw_eyewear64(ew_d, eyewear)
        img.alpha_composite(ew64.resize((512, 512), Image.NEAREST))

    return Image.alpha_composite(img.convert('RGBA'), overlay)


# ─── main frame generator ────────────────────────────────────────────────────

BLINK_MOODS = {'base', 'happy'}

def generate_frame(fi, mood, body_rgb, headgear='crown', eyewear='none',
                   item_r='none', item_l='none', blush_style='oval', shape='default'):
    # Phase 4: resolve the shape/headgear → body_rgb override once, up-front, so every
    # branch below (draw_overlay's erase-and-redraw steps, the make_*_frame helpers'
    # own body_rgb-filled erase steps) uses the same overridden colour that
    # generate_octopus_image() paints the body with — otherwise those branches would
    # still see the caller's original body_rgb and paint a colour-mismatched patch
    # over the ears/horns region (confirmed via actual frame rendering).
    _, _, _, body_rgb = resolve_shape(headgear, shape, body_rgb)

    t     = fi / NFRAMES
    phase = t * 2 * _PI
    bob_amp, stretch_range, bob_freq = MOTION[mood]

    # ── 1. Base image ──────────────────────────────────────────────────────
    if mood == 'happy' and fi in {0, 1, 2}:
        img = make_blink_frame(mood, body_rgb, headgear, eyewear, item_r, item_l, blush_style, shape)

    elif mood in BLINK_MOODS and mood != 'happy' and fi in BLINK_FRAMES:
        img = make_blink_frame(mood, body_rgb, headgear, eyewear, item_r, item_l, blush_style, shape)
    elif mood == 'wink':
        if fi in BLINK_FRAMES:
            img = make_wink_closed_frame(body_rgb, headgear, eyewear, item_r, item_l, blush_style, shape)
        else:
            img = make_wink_open_frame(body_rgb, headgear, eyewear, item_r, item_l, blush_style, shape)
    elif mood == 'love':
        img = make_love_base_img(fi, body_rgb, headgear, eyewear, item_r, item_l, blush_style, shape)
        img = draw_overlay(img, mood, fi, NFRAMES, body_rgb, blush_style, eyewear)
    elif mood == 'surprised':
        img = make_surprised_frame(fi, body_rgb, headgear, eyewear, item_r, item_l, blush_style, shape)
    elif mood in ('sleepy', 'sleeping'):
        # Use base mood so overlay can replace eyes with down-arc
        img = generate_octopus_image(
            body_rgb=body_rgb, mood='base',
            eyewear=eyewear, headgear=headgear,
            item_r=item_r, item_l=item_l,
            blush_style=blush_style, shape=shape,
            size=64, scale=SCALE
        ).convert('RGBA')
        img = draw_overlay(img, mood, fi, NFRAMES, body_rgb, blush_style, eyewear)
    elif mood == 'cool':
        # Use base mood (no visor); overlay draws its own sunglasses — eyewear is suppressed
        img = generate_octopus_image(
            body_rgb=body_rgb, mood='base',
            eyewear='none', headgear=headgear,
            item_r=item_r, item_l=item_l,
            blush_style=blush_style, shape=shape,
            size=64, scale=SCALE
        ).convert('RGBA')
        img = draw_overlay(img, mood, fi, NFRAMES, body_rgb, blush_style, 'none')
    elif mood == 'embarrassed':
        # Use base mood: embarrassed generator draws SKY blue pixel + fixed blush that break overlay
        img = generate_octopus_image(
            body_rgb=body_rgb, mood='base',
            eyewear=eyewear, headgear=headgear,
            item_r=item_r, item_l=item_l,
            blush_style=blush_style, shape=shape,
            size=64, scale=SCALE
        ).convert('RGBA')
        img = draw_overlay(img, mood, fi, NFRAMES, body_rgb, blush_style, eyewear)
    else:
        img = generate_octopus_image(
            body_rgb=body_rgb, mood=mood,
            eyewear=eyewear, headgear=headgear,
            item_r=item_r, item_l=item_l,
            blush_style=blush_style, shape=shape,
            size=64, scale=SCALE
        ).convert('RGBA')
        img = draw_overlay(img, mood, fi, NFRAMES, body_rgb, blush_style, eyewear)

    # The facial overlay (blush, sweat drops, eyes...) is composited on top of the finished base image, so it covers the scarf on the neck; angry/embarrassed also erase the blush area in the steps above, taking the top edge of the scarf with it.
    # The scarf belongs above the blush (that is how the base image draws it): redraw the scarf last.
    if mood in ('angry', 'embarrassed') and headgear.startswith(('mage_scarf_', 'mage_set_')):
        sc64 = Image.new('RGBA', (64, 64), (0, 0, 0, 0))
        _draw_mage_scarf(ImageDraw.Draw(sc64), headgear.rsplit('_', 1)[1])
        img.alpha_composite(sc64.resize((512, 512), Image.NEAREST))

    # ── 2. Vertical bob + tentacle stretch (vertical stretch, no horizontal sway) ──
    if mood == 'angry':
        bob_raw = math.sin(phase) + 0.35 * math.sin(phase * 5)
        bob_px  = round(bob_raw * bob_amp * 0.7)
    else:
        bob_px = round(math.sin(phase * bob_freq) * bob_amp)

    stretch_ratio = 1.0 + math.sin(phase * bob_freq) * stretch_range

    result = apply_vertical_float(img, bob_px, stretch_ratio)
    return result


# ─── sticker builder ─────────────────────────────────────────────────────────

ALL_MOODS = [
    'base','happy','love','wink','surprised','thinking',
    'angry','sad','excited','cool','sleepy','sleeping','embarrassed'
]

def generate_sticker(mood, body_rgb=(130,80,200), headgear='crown',
                     eyewear='none', item_r='none', item_l='none',
                     frame_dir='/tmp/octo_v5_frames', out_webm='/tmp/octo_v5.webm',
                     fps=None, blush_style='oval', shape='default'):
    actual_fps = fps if fps is not None else FPS
    os.makedirs(frame_dir, exist_ok=True)
    for fi in range(NFRAMES):
        frame = generate_frame(fi, mood, body_rgb, headgear, eyewear, item_r, item_l, blush_style, shape)
        frame.save(f'{frame_dir}/frame_{fi:03d}.png')

    subprocess.run([
        'ffmpeg', '-y',
        '-framerate', str(actual_fps),
        '-i', f'{frame_dir}/frame_%03d.png',
        '-c:v', 'libvpx-vp9', '-pix_fmt', 'yuva420p',
        '-auto-alt-ref', '0', '-b:v', '400k', '-crf', '28',
        '-loop', '0', '-an', out_webm
    ], check=True, capture_output=True)

    shutil.rmtree(frame_dir, ignore_errors=True)
    return out_webm

_anim_gen = generate_sticker
_ALL_MOODS = ALL_MOODS


# ── public constants ──────────────────────────────────────────────────────────

ALL_MOODS = _ALL_MOODS   # ['base','happy','love',...,'embarrassed']

BLUSH_STYLES = ['oval', 'dots', 'hearts', 'lightning', 'stars', 'swirls']

def _scan_option_ids(var_name):
    """Derive a flat option-ID list (for --help text / doc generation) straight from
    this file's own `{var_name} == "..."` elif branches, so HEADGEAR_OPTS/ITEM_OPTS can
    never silently drift out of sync with the real drawing logic the way a separately
    hand-maintained list did in the past (an earlier headgear/item_type update once
    landed without these lists being updated alongside it)."""
    with open(__file__, encoding='utf-8') as f:
        src = f.read()
    seen = []
    for m in re.finditer(rf'\b{var_name}\s*==\s*"([a-zA-Z0-9_]+)"', src):
        if m.group(1) not in seen:
            seen.append(m.group(1))
    return ['none'] + seen

HEADGEAR_OPTS = _scan_option_ids('headgear')
# Bloom headgear (bloom_*) is matched with startswith, so the scan above cannot find it; add it to the option list here
HEADGEAR_OPTS += [f'bloom_{k}' for k in _BLOOM_KINDS if f'bloom_{k}' not in HEADGEAR_OPTS]

EYEWEAR_OPTS  = ['none','glasses','round_glasses','monocle','monocle_left']

ITEM_OPTS     = _scan_option_ids('item_type')


# ── router helpers (mirrors v1) ───────────────────────────────────────────────

def _get_agent_info_cwd():
    cwd   = os.path.abspath(os.getcwd())
    parts = cwd.split(os.sep)
    for i in range(len(parts)):
        if parts[i] == 'agent_home' and i < len(parts) - 1:
            return parts[i + 1], os.sep.join(parts[:i + 2])
    return os.path.basename(cwd), cwd


def _get_router_port(agent_home):
    port_file = os.path.join(os.path.dirname(os.path.dirname(agent_home)), '.router_port')
    if os.path.exists(port_file):
        try:
            return int(open(port_file).read().strip())
        except Exception:
            pass
    return 12210


# ── core API ──────────────────────────────────────────────────────────────────

def generate_sticker(
    mood       = 'base',
    body_rgb   = (130, 80, 200),
    headgear   = 'none',
    eyewear    = 'none',
    item_r     = 'none',
    item_l     = 'none',
    blush_style= 'oval',
    out_webm   = None,
    fps        = None,
    shape      = 'default',
) -> str:
    """Generate a single animated webm sticker and return the output path."""
    if out_webm is None:
        out_webm = f'/tmp/octo_v2_{mood}.webm'
    _anim_gen(
        mood=mood, body_rgb=body_rgb, headgear=headgear,
        eyewear=eyewear, item_r=item_r, item_l=item_l,
        blush_style=blush_style, shape=shape,
        frame_dir=f'/tmp/octo_v2_frames_{mood}_{os.getpid()}',
        out_webm=out_webm, fps=fps,
    )
    return os.path.abspath(out_webm)


def generate_all(
    out_dir    = './octo_animated_v2',
    body_rgb   = (130, 80, 200),
    headgear   = 'crown',
    eyewear    = 'none',
    item_r     = 'none',
    item_l     = 'none',
    blush_style= 'oval',
    fps        = None,
    verbose    = True,
    shape      = 'default',
) -> dict:
    """Generate all moods to out_dir. Returns dict {mood: webm_path}."""
    os.makedirs(out_dir, exist_ok=True)
    results = {}
    for mood in ALL_MOODS:
        out = os.path.join(out_dir, f'{mood}.webm')
        if verbose:
            print(f'  {mood}...', end='', flush=True)
        generate_sticker(
            mood=mood, body_rgb=body_rgb, headgear=headgear,
            eyewear=eyewear, item_r=item_r, item_l=item_l,
            blush_style=blush_style, out_webm=out, fps=fps, shape=shape,
        )
        if verbose:
            print(f' {os.path.getsize(out)/1024:.1f} KB')
        results[mood] = os.path.abspath(out)
    return results


# ── Shared by stage one/two: CPU limit, packaging ───────────────────────────────────────────────

def _pin_to_one_cpu():
    """The generator process (any Agent, stage one and stage two) is always pinned to the same CPU, and child processes (ffmpeg) inherit it.
    One VM may have several Agents creating avatars at the same time; pinning them all to one CPU means that however many run at once, total generation usage structurally never exceeds 1 core."""
    try:
        cpus = sorted(os.sched_getaffinity(0))
        os.sched_setaffinity(0, {cpus[-1]})
    except (AttributeError, OSError):
        pass


def _zip_files(archive_files):
    zip_io = io.BytesIO()
    with zipfile.ZipFile(zip_io, 'w', zipfile.ZIP_DEFLATED) as z:
        for arcname, data in archive_files.items():
            z.writestr(arcname, data)
    return zip_io.getvalue()


STAGE_ABORT_FLAG = '.avatar_abort'     # the router's abort flag (under agent_home); the background process terminates itself when it sees it
STAGE_TICKET_ENV = 'OCTO_STAGE_TICKET'   # the resume ticket is passed to the background process via an environment variable (not on the command line, so others on the same machine cannot see it with ps)


def _spawn_stage2(agent_home, body_rgb, eyewear, headgear, item_r, item_l, blush_style, has_gold, fps, shape, ticket):
    """Start the background process that generates the feed/play assets. Detached from the Agent's tool call: new session, stdin empty, output redirected to a log file
    (if it inherited the tool call's output pipe, the Agent's command would wait until the background work finished before returning)."""
    cmd = [sys.executable, os.path.abspath(__file__), '--stage2',
           '--color', *[str(int(c)) for c in body_rgb], '--eyewear', eyewear, '--headgear', headgear,
           '--item_r', item_r, '--item_l', item_l, '--blush_style', blush_style, '--shape', shape]
    if has_gold:
        cmd.append('--gold')
    if fps is not None:
        cmd += ['--fps', str(fps)]
    env = dict(os.environ)
    env[STAGE_TICKET_ENV] = ticket
    log_path = os.path.join(agent_home, '.avatar_stage2.log')
    with open(log_path, 'w') as log:
        subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                         start_new_session=True, close_fds=True, env=env, cwd=os.getcwd())


def _post_stage_batch(url, agent_name, ticket, zip_bytes, final):
    """Upload one batch. Returns 'ok' / 'abort' (ticket invalid or superseded by a newer round, end silently) / 'fail' (transient error, still failing after retries)."""
    data = {'agent_name': agent_name, 'ticket': ticket, 'final': '1' if final else '0'}
    for attempt in range(3):
        try:
            resp = requests.post(url, files={'archive': ('batch.zip', zip_bytes, 'application/zip')}, data=data, timeout=30)
            if resp.status_code == 200:
                return 'ok'
            if resp.status_code in (400, 401, 403, 404, 409):
                print(f'  ✖ Router rejected the batch: {resp.status_code} {resp.text[:120]}', flush=True)
                return 'abort'
            print(f'  ⚠️ Router responded {resp.status_code}, retrying...', flush=True)
        except Exception as e:
            print(f'  ⚠️ Connection failed ({e}), retrying...', flush=True)
        time.sleep(5 * (attempt + 1))
    return 'fail'


def _abort_watchdog(flag_path):
    """When the abort flag written by the router is detected: delete the flag first, then kill the whole process group (including the ffmpeg child processes)."""
    import signal
    while True:
        time.sleep(1)
        if os.path.exists(flag_path):
            try:
                os.remove(flag_path)
            except OSError:
                pass
            if os.getpgid(0) == os.getpid():  # only kill the group for the independent session started by _spawn_stage2, to avoid killing the shell when run by hand
                os.killpg(os.getpgid(0), signal.SIGKILL)
            os._exit(1)


def run_stage2(body_rgb, eyewear, headgear, item_r, item_l, blush_style, has_gold, fps, shape):
    """Stage two (background): using the actual avatar as the base, call the feed and play generators in turn and upload in batches, one object per batch (the object alone + each expression overlaid).
    Very low priority (nice 19) and pinned to the same CPU as stage one; each object is usable once its batch lands."""
    import resource
    ticket = os.environ.get(STAGE_TICKET_ENV, '')
    if not ticket:
        print('Missing resume ticket, exiting.')
        sys.exit(1)
    _pin_to_one_cpu()
    try:
        os.nice(19)
    except OSError:
        pass
    agent_name, agent_home = _get_agent_info_cwd()
    global CURRENT_HAS_GOLD
    CURRENT_HAS_GOLD = has_gold
    abort_flag = os.path.join(agent_home, STAGE_ABORT_FLAG)
    try:
        os.remove(abort_flag)  # clear a leftover flag from the previous round that nobody consumed
    except OSError:
        pass
    import threading
    threading.Thread(target=_abort_watchdog, args=(abort_flag,), daemon=True).start()
    try:
        import octo_items
        import octo_generator_feed as feed_gen
        import octo_generator_play as play_gen
    except ImportError as e:
        print(f'Feed/play generator modules not found ({e}), exiting.')
        return

    def base_frame_fn(fi, mood):
        return generate_frame(fi, mood, body_rgb, headgear=headgear, eyewear=eyewear,
                              item_r=item_r, item_l=item_l, blush_style=blush_style, shape=shape)

    jobs = [(kind, build, item_id)
            for kind, build in (('feed', feed_gen.build_feed_files), ('play', play_gen.build_play_files))
            for item_id in octo_items.IDS[kind]]
    url = f'http://127.0.0.1:{_get_router_port(agent_home)}/api/internal/avatar/stage'
    t_start = time.time()

    def cpu_seconds():
        t = os.times()
        return t.user + t.system + t.children_user + t.children_system

    for n, (kind, build, item_id) in enumerate(jobs, 1):
        t0, c0 = time.time(), cpu_seconds()
        wanted = {octo_items.item_rel(kind, item_id)} | {octo_items.overlay_rel(kind, item_id, m) for m in octo_items.MOODS}
        files = build(base_frame_fn, NFRAMES, verbose=False, wanted=wanted)
        result = _post_stage_batch(url, agent_name, ticket, _zip_files(files), final=(n == len(jobs)))
        print(f'[stage2] {n}/{len(jobs)} {kind}/{item_id}: wall {time.time() - t0:.1f}s cpu {cpu_seconds() - c0:.1f}s -> {result}', flush=True)
        if result != 'ok':
            print('[stage2] Aborted.', flush=True)
            return
    rss_self = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024
    rss_child = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss // 1024
    print(f'[stage2] All done: wall {time.time() - t_start:.1f}s cpu {cpu_seconds():.1f}s maxrss self {rss_self}MB child {rss_child}MB', flush=True)


def generate_all_avatars(
    body_rgb   = (150, 150, 150),
    eyewear    = 'none',
    headgear   = 'none',
    item_r     = 'none',
    item_l     = 'none',
    blush_style= 'oval',
    has_gold   = False,
    token      = '',
    fps        = None,
    shape      = 'default',
):
    """
    Stage one: generate base + all expression WebMs, pack them into a ZIP and upload to the router /api/internal/avatar/update with the Token.
    Stage two: once the router returns a resume ticket, a background process (--stage2) generates and uploads the feed/play assets in batches; this function does not wait and returns immediately.
    """
    _pin_to_one_cpu()
    agent_name, agent_home = _get_agent_info_cwd()

    archive_files = {}

    global CURRENT_HAS_GOLD
    CURRENT_HAS_GOLD = has_gold

    for mood in ALL_MOODS:
        tmp_out = f'/tmp/avatar_v2_{mood}_{os.getpid()}.webm'
        print(f'  [{mood}] generating...', end='', flush=True)
        generate_sticker(
            mood=mood, body_rgb=body_rgb, headgear=headgear,
            eyewear=eyewear, item_r=item_r, item_l=item_l,
            blush_style=blush_style, out_webm=tmp_out, fps=fps, shape=shape,
        )
        with open(tmp_out, 'rb') as f:
            data = f.read()
        os.remove(tmp_out)

        arcname = 'base.webm' if mood == 'base' else f'emojis/{mood}.webm'
        archive_files[arcname] = data
        print(f' {len(data)//1024} KB → {arcname}')

    # Write avatar_params.json from the parameters actually used for generation; it travels in the stage-one ZIP and sits under avatar/ after the router unpacks it (the website reads the look back from it)
    if _avatar_params is not None:
        try:
            _p = _avatar_params.from_generator_args(body_rgb, shape, headgear, eyewear, item_r, item_l, blush_style, has_gold)
            archive_files['avatar_params.json'] = (_avatar_params.dumps(_p) + '\n').encode('utf-8')
        except Exception as e:
            print(f'⚠️ [Generator v2] could not write avatar_params.json: {e}')

    # Stage one contains only base + expressions; the feed/play assets are generated and uploaded batch by batch by stage two in the background (see run_stage2)
    zip_bytes = _zip_files(archive_files)

    router_port = _get_router_port(agent_home)
    url   = f'http://127.0.0.1:{router_port}/api/internal/avatar/update'
    files = {'archive': ('avatar.zip', zip_bytes, 'application/zip')}
    data  = {'agent_name': agent_name, 'token': token}
    try:
        resp = requests.post(url, files=files, data=data, timeout=30)
    except Exception as e:
        print(f'❌ [Generator v2] Failed to connect to Router: {e}')
        sys.exit(1)
    if resp.status_code != 200:
        print(f'❌ [Generator v2] Router rejected update: {resp.status_code} - {resp.text}')
        sys.exit(1)
    print('✅ [Generator v2] Expressions updated and synced successfully.')

    # After stage one succeeds, the Router issues a "resume ticket" (it can only write food/ and toy/); stage two uses it to upload the feed/play assets in batches
    try:
        ticket = resp.json().get('stage_ticket', '')
    except Exception:
        ticket = ''
    if not ticket:
        print('  (Router issued no resume ticket; feed/play assets will not be generated)')
        return
    try:
        _spawn_stage2(agent_home, body_rgb, eyewear, headgear, item_r, item_l, blush_style, has_gold, fps, shape, ticket)
        print('✅ [Generator v2] Feed/play assets will finish in the background; no need to wait, do not run this again.')
    except Exception as e:
        print(f'⚠️ [Generator v2] Failed to start background asset generation: {e}')


# ── CLI (mirrors v1 interface) ────────────────────────────────────────────────

if __name__ == '__main__':
    parser = argparse.ArgumentParser(
        description='OctoMatrix animated avatar generator v2 (WebM drop-in for v1 PNG)')
    parser.add_argument('--color',       nargs=3, type=int, default=[150, 150, 150],
                        metavar=('R', 'G', 'B'), help='Body colour (default: 150 150 150)')
    parser.add_argument('--eyewear',     default='none',
                        help=f'Eyewear: {", ".join(EYEWEAR_OPTS)}')
    parser.add_argument('--headgear',    default='none',
                        help=f'Headgear (or shape style key when --shape is cat/devil): {", ".join(HEADGEAR_OPTS)}')
    parser.add_argument('--item_r',      default='none',
                        help=f'Right-hand item: {", ".join(ITEM_OPTS)}')
    parser.add_argument('--item_l',      default='none',
                        help=f'Left-hand item: {", ".join(ITEM_OPTS)}')
    parser.add_argument('--gold',        action='store_true',
                        help='Enable gold accent (reserved, mirrors v1 flag)')
    parser.add_argument('--blush_style', default='oval',
                        help=f'Blush style: {", ".join(BLUSH_STYLES)}')
    parser.add_argument('--shape',       default='default', choices=SHAPE_OPTS,
                        help="Body shape series (Phase 4): 'default' uses --headgear normally; "
                             "'cat'/'devil' reinterpret --headgear as the ear/horn style key "
                             "(cat families: cat_round_/cat_classic_/cat_mecha_/cat_crystal_/cat_fairy_ + colour, "
                             f"e.g. cat_round_black, cat_fairy_calico; plus {', '.join(CAT_STARRY_STYLES)}; "
                             f"devil styles: {', '.join(DEVIL_BODY_COLOR_MAP.keys())})")
    parser.add_argument('--token',       default='',
                        help='Router auth token for avatar update')
    parser.add_argument('--fps',         default=None, type=int,
                        help='Animation FPS (default: 10)')
    parser.add_argument('--stage2',      action='store_true',
                        help='Internal: background stage that generates the feed/play assets in batches '
                             '(started by the generator itself; do not run manually)')

    args = parser.parse_args()

    if args.stage2:
        run_stage2(
            body_rgb    = tuple(args.color),
            eyewear     = args.eyewear,
            headgear    = args.headgear,
            item_r      = args.item_r,
            item_l      = args.item_l,
            blush_style = args.blush_style,
            has_gold    = args.gold,
            fps         = args.fps,
            shape       = args.shape,
        )
        sys.exit(0)

    generate_all_avatars(
        body_rgb    = tuple(args.color),
        eyewear     = args.eyewear,
        headgear    = args.headgear,
        item_r      = args.item_r,
        item_l      = args.item_l,
        blush_style = args.blush_style,
        has_gold    = args.gold,
        token       = args.token,
        fps         = args.fps,
        shape       = args.shape,
    )

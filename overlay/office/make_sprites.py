"""Build office-sprites.png, the kanban office's one image, from Pixel Agents' art.

    git clone https://github.com/pixel-agents-hq/pixel-agents && git -C pixel-agents checkout COMMIT
    uv run --with pillow==11.3.0 python overlay/office/make_sprites.py pixel-agents

Run by hand when the cast or the furniture changes; the output is committed, so
the overlay and the release need neither Pillow nor the network. The art is
Pixel Agents' (MIT), its characters drawn after JIK-A-4's MetroCity pack ("use
it as you wish"); see NOTICE next to this file.

Pixel Agents dresses a character at runtime from grey layers it tints. Here the
cast is fixed: each character is its layers tinted with the wardrobe's own
palette values (tintPixels in webview-ui/src/characters/color.ts) and stacked
in its draw order (LAYERS in slots.ts). A character sheet is 128x96: rows down,
up, right; each 8 frames of 16x32: walk1-3, type1-2, read1-2, seated.

The atlas layout is mirrored by OFFICE_ATLAS in mindmap/office.js; test_office.py
checks the two agree.
"""
import colorsys
import json
import subprocess
import sys
from pathlib import Path

from PIL import Image

COMMIT = "4dd14d6"  # v1.6.0
HERE = Path(__file__).resolve().parent
OUT = HERE / "office-sprites.png"

# (skin, [(layer, part, square label)]), bottom layer first. Squares are the
# wardrobe palette's labels; skin is a body palette name, or None as drawn.
CAST = [
    (None, [("pants", "jeans", "Navy"), ("top", "tshirt", "Teal"), ("shoes", "sneakers", "White"),
            ("hair", "short", "Spiky")]),
    ("Pale", [("pants", "skirt", "Black"), ("top", "turtleneck", "Red"), ("shoes", "boots", "Black"),
              ("hair", "long_waves", "Long waves")]),
    ("Tan", [("pants", "low_cut_jeans", "Low-cut Jeans"), ("top", "long_sleeved_shirt", "White"),
             ("shoes", "sneakers", "Red"), ("hair", "mop", "Black")]),
    ("Dark", [("pants", "jeans", "Black"), ("top", "tshirt", "Orange"), ("shoes", "sneakers", "White"),
              ("hair", "bowl_cut", "Black")]),
    ("Pale", [("pants", "shorts", "Shorts"), ("top", "tank_long", "Lime"), ("shoes", "sneakers", "Navy"),
              ("hair", "high_ponytail", "Yellow")]),
    (None, [("pants", "jeans", "Indigo"), ("top", "long_sleeved_shirt", "White"),
            ("jacket", "blazer", "Blazer"), ("shoes", "boots", "Black"), ("hair", "parted", "Side-swept")]),
    ("Tan", [("pants", "long_skirt", "Purple"), ("top", "turtleneck", "Turtleneck"),
             ("shoes", "boots", "Black"), ("hair", "bob", "Short")]),
    ("Dark", [("pants", "jeans", "Navy"), ("top", "tshirt", "Pink"), ("shoes", "sneakers", "White"),
              ("hair", "spiky", "Teal")]),
]
DRAW_ORDER = ["pants", "top", "jacket", "shoes", "hair"]  # after body and eyes (slots.ts LAYERS)
SHEET = (128, 96)
# Furniture, left to right on one strip under the cast: (file, x).
FURNITURE = [
    ("DESK/DESK_FRONT.png", 0),
    ("PC/PC_FRONT_OFF.png", 48), ("PC/PC_FRONT_ON_1.png", 64), ("PC/PC_FRONT_ON_2.png", 80),
    ("PC/PC_FRONT_ON_3.png", 96), ("WOODEN_CHAIR/WOODEN_CHAIR_BACK.png", 112),
    ("SOFA/SOFA_FRONT.png", 128), ("PLANT/PLANT.png", 160), ("COFFEE_TABLE/COFFEE_TABLE.png", 176),
    ("WHITEBOARD/WHITEBOARD.png", 208), ("BOOKSHELF/BOOKSHELF.png", 240), ("CLOCK/CLOCK.png", 272),
]
STRIP_H = 32
WIDTH = 288


def luminance(r, g, b):
    return (0.299 * r + 0.587 * g + 0.114 * b) / 255


def tint(img: Image.Image, cv: dict, swaps: dict | None) -> Image.Image:
    """tintPixels: a palette swap, then colorize (hue and saturation from the value,
    lightness from the pixel) or shift, then contrast and brightness."""
    swap = {k.lower(): v for k, v in (swaps or {}).get(cv.get("palette"), {}).items()}
    shifts = cv.get("colorize") or cv["h"] or cv["s"] or cv["b"] or cv["c"]
    factor = (100 + cv["c"]) / 100
    out = img.copy()
    px = out.load()
    for y in range(img.height):
        for x in range(img.width):
            r, g, b, a = px[x, y]
            if a < 2:
                continue
            hit = swap.get(f"#{r:02x}{g:02x}{b:02x}")
            if hit:
                r, g, b = (int(hit[i:i + 2], 16) for i in (1, 3, 5))
            if shifts:
                if cv.get("colorize"):
                    h, s, l = cv["h"] / 360, cv["s"] / 100, luminance(r, g, b)
                else:
                    oh, ol, os_ = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)
                    h, s, l = (oh + cv["h"] / 360) % 1, min(max(os_ + cv["s"] / 100, 0), 1), ol
                if cv["c"]:
                    l = 0.5 + (l - 0.5) * factor
                l = min(max(l + cv["b"] / 200, 0), 1)
                r, g, b = (round(v * 255) for v in colorsys.hls_to_rgb(h, l, s))
            px[x, y] = (r, g, b, a)
    return out


def value_of(wardrobe: dict, layer: str, part: str, square: str) -> dict:
    palette = wardrobe["palettes"][layer]
    labels = [s["label"] for s in palette["squares"]]
    return palette["values"][part][labels.index(square)]


def swaps_of(wardrobe: dict, layer: str, part: str) -> dict | None:
    return next((p.get("swaps") for p in wardrobe["parts"].get(layer, []) if p["id"] == part), None)


def character(art: Path, wardrobe: dict, skin, pieces) -> Image.Image:
    sheet = Image.new("RGBA", SHEET)
    body = Image.open(art / "body" / "flat.png").convert("RGBA")
    skin_cv = {"h": 0, "s": 0, "b": 0, "c": 0, "palette": skin}
    sheet.alpha_composite(tint(body, skin_cv, swaps_of(wardrobe, "body", "flat")) if skin else body)
    for eye in ("whites", "iris.both", "lashes"):
        sheet.alpha_composite(Image.open(art / "eyes" / "plain" / f"{eye}.png").convert("RGBA"))
    ordered = sorted(pieces, key=lambda p: DRAW_ORDER.index(p[0]))
    for layer, part, square in ordered:
        img = Image.open(art / layer / f"{part}.png").convert("RGBA")
        sheet.alpha_composite(tint(img, value_of(wardrobe, layer, part, square), swaps_of(wardrobe, layer, part)))
    return sheet


def main() -> int:
    src = Path(sys.argv[1]).resolve()
    head = subprocess.run(["git", "-C", str(src), "rev-parse", "--short=7", "HEAD"],
                          capture_output=True, text=True, check=True).stdout.strip()
    if head != COMMIT:
        sys.exit(f"{src} is at {head}, not {COMMIT}")
    art = src / "webview-ui" / "src" / "characters" / "art"
    furniture = src / "webview-ui" / "public" / "assets" / "furniture"
    wardrobe = json.loads((art / "wardrobe.json").read_text(encoding="utf-8"))
    atlas = Image.new("RGBA", (WIDTH, SHEET[1] * len(CAST) // 2 + STRIP_H))
    # Two sheets a row: 256 wide, four rows of cast, then the furniture strip.
    for i, (skin, pieces) in enumerate(CAST):
        atlas.alpha_composite(character(art, wardrobe, skin, pieces), ((i % 2) * SHEET[0], (i // 2) * SHEET[1]))
    strip = SHEET[1] * len(CAST) // 2
    for name, x in FURNITURE:
        img = Image.open(furniture / name).convert("RGBA")
        atlas.alpha_composite(img, (x, strip + STRIP_H - img.height))
    atlas.save(OUT, optimize=True)
    print(f"wrote {OUT} ({OUT.stat().st_size} bytes, {atlas.width}x{atlas.height})")
    return 0


if __name__ == "__main__":
    sys.exit(main())

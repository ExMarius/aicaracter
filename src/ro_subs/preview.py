"""Previzualizare offline a pipeline-ului, pe o captura de ecran.

Nu are nevoie de Windows: ruleaza OCR pe imaginea data si traduce textul,
apoi scrie:
  - un JSON cu rezultatul (detectare + traducere)
  - o imagine PNG cu traducerea desenata peste dialog, ca sa vezi cum va arata.

Utilizare:
    python -m ro_subs.preview --image captura.png --out out/
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .glossary import postprocess, protect_terms, restore_terms
from .pipeline import build_groups, build_screen_groups
from .textutil import is_noise


def _font(size: int) -> ImageFont.FreeTypeFont:
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "C:/Windows/Fonts/segoeuib.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    ]
    for c in candidates:
        if Path(c).exists():
            return ImageFont.truetype(c, size)
    return ImageFont.load_default()


def wrap(draw: ImageDraw.ImageDraw, text: str, font, max_width: int) -> list[str]:
    words = text.split()
    lines: list[str] = []
    cur = ""
    for w in words:
        trial = (cur + " " + w).strip()
        if draw.textlength(trial, font=font) <= max_width or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


# Traduceri de referinta pentru capturile demo (modul --offline, fara internet).
SAMPLE_RO = {
    "The Pyro Gnosis...": "Gnosisul Pyro...",
    "Archon Quest": "Misiunea Arhonului",
    "Domain": "Domeniu",
    "It is the only one of the seven Gnoses whose whereabouts are unknown. And reportedly, you were the last to see it.":
        "Este singurul dintre cei șapte Gnozi despre care nu se știe unde se află. Și se spune că tu ai fost ultimul care l-a văzut.",
    "I... um...": "Eu... ăă...",
}


def run(
    image_path: str,
    out_dir: str,
    translate: bool = True,
    offline: bool = False,
    whole_screen: bool = False,
) -> dict:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    img_rgb = Image.open(image_path).convert("RGB")
    img_bgr = np.array(img_rgb)[:, :, ::-1].copy()

    from .ocr import OcrEngine

    engine = OcrEngine()
    lines = engine.read(img_bgr)
    groups = (
        build_screen_groups(lines, img_rgb.height)
        if whole_screen
        else build_groups(lines, img_rgb.height)
    )

    results = []
    if translate and offline:
        for g in groups:
            key = SAMPLE_RO.get(g.text)
            if key is None:
                for k, v in SAMPLE_RO.items():
                    if k.split(".")[0] in g.text:
                        key = v
            results.append(
                {
                    "speaker": g.speaker,
                    "original": g.text,
                    "translation": key or g.text,
                    "choice": g.choice,
                    "bbox": g.bbox,
                }
            )
    elif translate:
        from .translator import Translator

        tr = Translator(cache_path=out / "subs_cache.sqlite")
        with tr:
            for g in groups:
                protected, mapping = protect_terms(g.text)
                try:
                    translated = tr.translate(protected)
                except Exception as exc:  # noqa: BLE001
                    translated = f"<traducere indisponibila: {exc}>"
                translated = postprocess(restore_terms(translated, mapping))
                results.append(
                    {
                        "speaker": g.speaker,
                        "original": g.text,
                        "translation": translated,
                        "choice": g.choice,
                        "bbox": g.bbox,
                    }
                )
    else:
        results = [
            {"speaker": g.speaker, "original": g.text, "translation": "", "choice": g.choice, "bbox": g.bbox}
            for g in groups
        ]

    data = {
        "image": str(image_path),
        "size": [img_rgb.width, img_rgb.height],
        "ocr_lines": [
            {"text": l.text, "score": round(l.score, 3), "y1": l.y1, "y2": l.y2}
            for l in lines
            if not is_noise(l.text)
        ],
        "groups": results,
    }
    (out / "preview.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    # ---- desenam overlay-ul peste captura
    canvas = img_rgb.copy()
    draw = ImageDraw.Draw(canvas, "RGBA")
    scale = img_rgb.width / 1440.0
    f_ro = _font(max(16, int(24 * scale)))
    f_sp = _font(max(14, int(19 * scale)))
    f_en = _font(max(11, int(14 * scale)))

    # panou jos, centrat, ca in aplicatia reala
    panel_w = int(img_rgb.width * 0.74)
    x0 = (img_rgb.width - panel_w) // 2
    pad = int(16 * scale)
    content_blocks = [r for r in results if r["translation"]]
    heights = []
    for b in content_blocks:
        h = 0
        if b["speaker"]:
            h += int(24 * scale)
        ro_lines = wrap(draw, b["translation"], f_ro, panel_w - 2 * pad)
        h += len(ro_lines) * int(30 * scale)
        h += int(20 * scale)  # linia originala
        heights.append(h)
    panel_h = sum(heights) + 2 * pad + int(8 * scale) * max(0, len(heights) - 1)

    y_panel = img_rgb.height - panel_h - int(90 * scale)
    draw.rounded_rectangle(
        [x0, y_panel, x0 + panel_w, y_panel + panel_h], radius=int(10 * scale),
        fill=(13, 13, 18, 225),
    )
    y = y_panel + pad
    for b, h in zip(content_blocks, heights):
        if b["speaker"]:
            draw.text((x0 + pad, y), b["speaker"], font=f_sp, fill=(255, 210, 87, 255))
            y += int(24 * scale)
        ro_lines = wrap(draw, b["translation"], f_ro, panel_w - 2 * pad)
        for line in ro_lines:
            draw.text((x0 + pad, y), line, font=f_ro, fill=(255, 255, 255, 255))
            y += int(30 * scale)
        orig = b["original"]
        if len(orig) > 110:
            orig = orig[:107] + "..."
        draw.text((x0 + pad, y), orig, font=f_en, fill=(154, 160, 170, 255))
        y += int(20 * scale) + int(8 * scale)

    canvas.save(out / "overlay_preview.png")
    return data


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Previzualizare traducere pentru o captura de ecran")
    ap.add_argument("--image", required=True, help="captura de ecran (png/jpg)")
    ap.add_argument("--out", default="preview_out", help="folderul pentru rezultate")
    ap.add_argument("--no-translate", action="store_true", help="doar OCR, fara traducere")
    ap.add_argument("--offline", action="store_true", help="fara internet: traduceri demo pentru captura de exemplu")
    ap.add_argument("--whole", action="store_true", help="traduce tot ecranul (meniuri, obiecte), nu doar dialogul")
    args = ap.parse_args(argv)
    data = run(
        args.image,
        args.out,
        translate=not args.no_translate,
        offline=args.offline,
        whole_screen=args.whole,
    )
    print(json.dumps(data["groups"], ensure_ascii=False, indent=2))
    print(f"\nImagini scrise in: {Path(args.out).resolve()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

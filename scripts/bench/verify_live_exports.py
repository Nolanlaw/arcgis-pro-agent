import json
import re
import sys
import zlib
from pathlib import Path


def inspect_png_or_jpeg(path: Path) -> dict:
    from PIL import Image
    import numpy as np

    with Image.open(path) as img:
        rgb = img.convert("RGB")
        arr = np.asarray(rgb, dtype=np.uint8)
        h, w, _ = arr.shape
        non_white = float(np.mean(np.any(arr < 248, axis=2)))
        non_black = float(np.mean(np.any(arr > 8, axis=2)))
        std_rgb = [round(float(arr[:, :, c].std()), 2) for c in range(3)]
        unique_quantized = int(len(np.unique((arr // 32).reshape(-1, 3), axis=0)))
        return {
            "path": str(path),
            "bytes": path.stat().st_size,
            "width": w,
            "height": h,
            "nonWhiteRatio": round(non_white, 4),
            "nonBlackRatio": round(non_black, 4),
            "channelStd": std_rgb,
            "quantizedColors": unique_quantized,
            "nonBlank": non_white > 0.02 and non_black > 0.02 and max(std_rgb) > 5.0,
        }


def inspect_pdf(path: Path) -> dict:
    raw = path.read_bytes()
    header = raw[:16].decode("latin1", errors="replace")
    # Decompress FlateDecode object streams (PDF 1.5+) so compressed font & GeoPDF dictionaries are inspected accurately
    blobs = [raw]
    for match in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", raw, re.S):
        try:
            blobs.append(zlib.decompress(match.group(1)))
        except Exception:
            pass
    all_bytes = b"\n".join(blobs)
    font_names = sorted(
        set(x.decode("latin1", "replace") for x in re.findall(rb"/BaseFont\s*/([^\s/<>\[\]()]+)", all_bytes))
    )
    has_font_file = any(tok in all_bytes for tok in (b"/FontFile", b"/FontFile2", b"/FontFile3"))
    has_georef = any(tok in all_bytes for tok in (b"/Measure", b"/VP", b"/GCS", b"/PROJCS", b"/GPTS", b"/LPTS"))
    has_layers = (b"/OCProperties" in all_bytes) or (b"/OCG" in all_bytes)
    page_count = None
    try:
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        page_count = len(reader.pages)
    except Exception:
        page_count = max(1, all_bytes.count(b"/Type /Page") - all_bytes.count(b"/Type /Pages"))
    return {
        "path": str(path),
        "bytes": path.stat().st_size,
        "pdfHeader": header.splitlines()[0] if header else "",
        "pageCount": page_count,
        "fontNames": font_names,
        "hasEmbeddedFonts": has_font_file,
        "hasGeoRefMetadata": has_georef,
        "hasPdfLayers": has_layers,
        "validPdf": raw.startswith(b"%PDF-") and raw.rstrip().endswith(b"%%EOF") and (page_count or 0) >= 1,
    }


def main() -> int:
    pdf_path = Path(sys.argv[1])
    png_path = Path(sys.argv[2])
    preview_path = Path(sys.argv[3])
    screenshot_path = Path(sys.argv[4]) if len(sys.argv) > 4 and sys.argv[4] else None

    result = {
        "pdf": inspect_pdf(pdf_path),
        "layoutPng": inspect_png_or_jpeg(png_path),
        "previewJpeg": inspect_png_or_jpeg(preview_path),
    }
    if screenshot_path and screenshot_path.exists():
        result["proWindowScreenshot"] = inspect_png_or_jpeg(screenshot_path)
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

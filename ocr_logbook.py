"""Local OCR for a two-photo logbook spread. No cloud API.

RapidOCR runs inside this module. The review page calls run_ocr() through
GET /api/ocr. Recognition uses the English PP-OCRv5 model when it is present.
"""

from __future__ import annotations

import json
import re
import threading
from pathlib import Path

import cv2
from rapidocr_onnxruntime import RapidOCR

ROOT = Path(__file__).resolve().parent
PAGES_DIR = ROOT / "pages"
OUTPUT_DIR = ROOT / "output"
DRAFT_PATH = OUTPUT_DIR / "ocr-draft.json"
REC_MODELS = [
    Path("/opt/ocr-models/en_PP-OCRv5_rec_mobile.onnx"),
    ROOT / "models" / "en_PP-OCRv5_rec_mobile.onnx",
]

DATE_RE = re.compile(r"^(\d{1,2})[/-](\d{1,2})$")
MODEL_IDENT_RE = re.compile(r"^([A-Z]{1,3}\d{2,4}[A-Z]?)([A-Z0-9]{4,6})?$")

_ENGINE = None
_PROGRESS_LOCK = threading.Lock()
_PROGRESS = {"running": False, "percent": 0, "step": "OCR has not run yet.", "rowsDone": 0, "rowsTotal": 0}


def set_progress(percent: int, step: str, rows_done: int = 0, rows_total: int = 0, running: bool = True) -> None:
    with _PROGRESS_LOCK:
        _PROGRESS.update(
            {
                "running": running,
                "percent": max(0, min(100, int(percent))),
                "step": step,
                "rowsDone": rows_done,
                "rowsTotal": rows_total,
            }
        )


def get_progress() -> dict:
    with _PROGRESS_LOCK:
        return dict(_PROGRESS)


def rec_model_path() -> Path | None:
    for path in REC_MODELS:
        if path.exists():
            return path
    return None


def engine() -> RapidOCR:
    global _ENGINE
    if _ENGINE is None:
        model = rec_model_path()
        _ENGINE = RapidOCR(rec_model_path=str(model)) if model else RapidOCR()
    return _ENGINE


def page_image(side: str) -> Path | None:
    for suffix in (".jpg", ".jpeg", ".png"):
        path = PAGES_DIR / f"{side}{suffix}"
        if path.exists():
            return path
    return None


def list_page_images() -> list[Path]:
    left = page_image("left")
    right = page_image("right")
    if left and right:
        return [left, right]
    images = [
        path
        for path in sorted(PAGES_DIR.iterdir())
        if path.suffix.lower() in {".jpg", ".jpeg", ".png"}
    ]
    if len(images) < 2:
        raise FileNotFoundError("Upload a left-page photo and a right-page photo.")
    return images[:2]


def ocr_image(image) -> list[dict]:
    result, _ = engine()(image)
    boxes = []
    for item in result or []:
        points, text, score = item
        xs = [point[0] for point in points]
        ys = [point[1] for point in points]
        boxes.append(
            {
                "text": str(text).strip(),
                "score": float(score),
                "x": float(sum(xs) / len(xs)),
                "y": float(sum(ys) / len(ys)),
            }
        )
    return [box for box in boxes if box["text"]]


def _order_quad(points: list[list[float]]) -> list[list[float]]:
    pts = sorted(points, key=lambda point: (point[1], point[0]))
    top = sorted(pts[:2], key=lambda point: point[0])
    bottom = sorted(pts[2:], key=lambda point: point[0])
    return [top[0], top[1], bottom[1], bottom[0]]


def _expand_quad(points: list[list[float]], pad: float = 0.012) -> list[list[float]]:
    cx = sum(point[0] for point in points) / len(points)
    cy = sum(point[1] for point in points) / len(points)
    expanded = []
    for x, y in points:
        expanded.append([
            min(1.0, max(0.0, x + (pad if x >= cx else -pad))),
            min(1.0, max(0.0, y + (pad if y >= cy else -pad))),
        ])
    if pad < 0 and (expanded[2][1] <= expanded[0][1] or expanded[1][0] <= expanded[0][0]):
        return points
    return expanded


def _warp_quad(image, points: list[list[float]]):
    import numpy as np
    height, width = image.shape[:2]
    src = np.array([[point[0] * width, point[1] * height] for point in _order_quad(points)], dtype="float32")
    box_w = int(max(np.linalg.norm(src[1] - src[0]), np.linalg.norm(src[2] - src[3]), 8))
    box_h = int(max(np.linalg.norm(src[3] - src[0]), np.linalg.norm(src[2] - src[1]), 8))
    dst = np.array([[0, 0], [box_w - 1, 0], [box_w - 1, box_h - 1], [0, box_h - 1]], dtype="float32")
    matrix = cv2.getPerspectiveTransform(src, dst)
    return cv2.warpPerspective(image, matrix, (box_w, box_h))


def _ocr_padded(crop, scale: float, clahe: bool, detect: bool) -> tuple[str, float]:
    image = crop
    if clahe:
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        gray = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(4, 4)).apply(gray)
        image = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)
    big = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    padded = cv2.copyMakeBorder(big, 24, 24, 24, 24, cv2.BORDER_CONSTANT, value=(255, 255, 255))
    result, _ = engine()(padded, use_det=detect, use_cls=False, use_rec=True)
    if not result:
        return "", 0.0
    if detect:
        ordered = sorted(result, key=lambda item: (round(min(point[1] for point in item[0]) / 18), min(point[0] for point in item[0])))
        text = " ".join(str(item[1]).strip() for item in ordered if str(item[1]).strip())
        score = sum(float(item[2]) for item in ordered) / len(ordered)
        return text, score
    return str(result[0][0]).strip(), float(result[0][1])


def _field_score(text: str, field: str) -> tuple[int, int]:
    cleaned = _clean_region_text(text, field)
    if field == "date":
        return (2 if re.fullmatch(r"\d{2}-\d{2}", cleaned) else 0, len(cleaned))
    if field in {"from", "to"}:
        return (2 if re.fullmatch(r"[A-Z0-9]{3,4}", cleaned) else 0, len(cleaned))
    if field in {"total", "dual", "pic", "night", "solo", "xc", "actualInstrument", "simulatedInstrument"}:
        separate = len(re.findall(r"\d+", text)) >= 2
        return (3 if separate and re.fullmatch(r"\d\.\d", cleaned) else 2 if re.fullmatch(r"\d\.\d", cleaned) else 0, len(cleaned))
    if field in {"landings", "nightLandings"}:
        return (2 if re.fullmatch(r"\d{1,2}", cleaned) else 0, len(cleaned))
    if field == "aircraftId":
        return (2 if re.fullmatch(r"N\d{4,5}", cleaned) else 0, len(cleaned))
    if field == "remarks":
        return (1 if cleaned else 0, len(cleaned))
    return (1 if cleaned else 0, len(cleaned))


def _read_crop(crop, field: str = "") -> tuple[str, float]:
    if crop.size == 0:
        return "", 0.0
    candidates = [
        _ocr_padded(crop, 3.5, False, True),
        _ocr_padded(crop, 4.0, False, True),
        _ocr_padded(crop, 5.0, True, True),
        _ocr_padded(crop, 4.0, True, False),
        _ocr_padded(crop, 3.5, False, False),
    ]
    if field == "remarks":
        best = max(candidates, key=lambda item: (item[1], len(item[0])))
    else:
        best = max(candidates, key=lambda item: (*_field_score(item[0], field), item[1], len(item[0])))
    return best


def _clean_region_text(text: str, field: str) -> str:
    raw = " ".join(text.split())
    if field in {"total", "dual", "pic", "night", "solo", "xc", "actualInstrument", "simulatedInstrument"}:
        parts = re.findall(r"\d+", raw)
        if len(parts) >= 2:
            return f"{int(parts[0])}.{parts[1][0]}"
        if len(parts) == 1 and len(parts[0]) == 2 and "." not in raw:
            return f"{parts[0][0]}.{parts[0][1]}"
        if parts:
            return raw.replace(" ", "")
    if field in {"landings", "nightLandings"}:
        digits = _hour_half_digits(raw)
        return digits or raw
    if field in {"from", "to", "route"}:
        return re.sub(r"[^A-Za-z0-9 ]", "", raw).upper()
    if field == "aircraftId":
        runs = re.findall(r"\d{4,5}", raw)
        if runs:
            return f"N{runs[-1]}"
        digits = re.sub(r"\D", "", raw)
        return f"N{digits}" if digits else raw
    if field == "date":
        return _normalize_date_reading(raw) or raw
    return raw


def _normalize_hours_reading(text: str) -> str:
    raw = " ".join(text.split())
    if re.fullmatch(r"\d{1,2}\.\d", raw):
        whole, tenth = raw.split(".")
        return f"{int(whole)}.{tenth}"
    if re.fullmatch(r"\.\d", raw):
        return f"0.{raw[1]}"
    if re.fullmatch(r"\d{1,2}", raw):
        if len(raw) == 2:
            return f"{raw[0]}.{raw[1]}"
        return f"{int(raw)}.0"
    parts = re.findall(r"\d+", raw)
    if len(parts) >= 2:
        return f"{int(parts[0])}.{parts[1][0]}"
    if len(parts) == 1:
        return _normalize_hours_reading(parts[0])
    return ""


def _normalize_date_reading(text: str) -> str:
    mapped = (
        text.upper()
        .replace("O", "0")
        .replace("I", "1")
        .replace("L", "1")
        .replace("|", "1")
        .replace("S", "5")
        .replace("B", "8")
    )
    return parse_date(mapped) or parse_date(mapped.replace(" ", "/")) or parse_date(mapped.replace(".", "/"))


def _hour_half_digits(text: str) -> str:
    mapped = text.upper().replace("O", "0").replace("U", "1").replace("I", "1").replace("L", "1").replace("|", "1")
    return re.sub(r"\D", "", mapped)


def _read_hour_half(crop) -> tuple[str, float]:
    text, score = _ocr_padded(crop, 5.0, False, False)
    digits = _hour_half_digits(text)
    if len(digits) == 1 and score >= 0.7:
        return digits, score
    text, score = _read_crop(crop, "landings")
    digits = _hour_half_digits(text)
    if digits:
        return digits, score
    text, score = _ocr_padded(crop, 6.0, True, False)
    digits = _hour_half_digits(text)
    if digits:
        return digits, score
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    inset = max(4, crop.shape[1] // 8)
    inner = gray[:, inset:max(inset + 1, crop.shape[1] - inset)]
    ink = inner < 150
    cols = [index for index, value in enumerate(ink.mean(axis=0)) if value > 0.12]
    if cols and cols[-1] - cols[0] <= 16 and ink.mean() > 0.01:
        return "1", 0.4
    return "", score


def _ocr_region_lines(crop, crop_x0: int, crop_y0: int, width: int, height: int) -> list[dict]:
    if crop.size == 0:
        return []
    scale = 3.5
    big = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    padded = cv2.copyMakeBorder(big, 24, 24, 24, 24, cv2.BORDER_CONSTANT, value=(255, 255, 255))
    result, _ = engine()(padded, use_det=True, use_cls=False, use_rec=True)
    lines = []
    for item in result or []:
        xs = [(point[0] - 24) / scale + crop_x0 for point in item[0]]
        ys = [(point[1] - 24) / scale + crop_y0 for point in item[0]]
        text = str(item[1]).strip()
        if not text:
            continue
        lines.append({
            "text": text,
            "score": float(item[2]),
            "x": (min(xs) + max(xs)) / 2 / width,
            "y": (min(ys) + max(ys)) / 2 / height,
            "x0": min(xs) / width,
            "y0": min(ys) / height,
            "x1": max(xs) / width,
            "y1": max(ys) / height,
        })
    lines.sort(key=lambda line: (line["y"], line["x"]))
    return lines


def ocr_drawn_region(side: str, points: list[list[float]], field: str = "", lines: bool = False) -> dict:
    path = page_image(side)
    if path is None:
        raise FileNotFoundError(f"Upload the {side} page photo first.")
    if len(points) < 4:
        raise ValueError("Draw a box with four corners.")
    image = read_image(path)
    height, width = image.shape[:2]
    hour_field = field in {"total", "dual", "pic", "night", "solo", "xc", "actualInstrument", "simulatedInstrument"}
    if hour_field:
        ordered = _order_quad(points[:4])
        ordered = [
            [min(1.0, max(0.0, point[0] + (-0.008 if index in (0, 3) else 0.008))),
             min(1.0, max(0.0, point[1] + (-0.002 if index in (0, 1) else 0.002)))]
            for index, point in enumerate(ordered)
        ]
    else:
        pad_frac = -0.004 if field == "remarks" else 0.006
        ordered = _order_quad(_expand_quad(points[:4], pad=pad_frac))
    xs = [point[0] * width for point in ordered]
    ys = [point[1] * height for point in ordered]
    pad = 2 if hour_field else 8
    crop_y0 = max(0, int(min(ys)) - pad)
    crop_x0 = max(0, int(min(xs)) - pad)
    crop = image[crop_y0:min(height, int(max(ys)) + pad), crop_x0:min(width, int(max(xs)) + pad)]
    if lines:
        found = _ocr_region_lines(crop, crop_x0, crop_y0, width, height)
        return {"text": " ".join(line["text"] for line in found), "lines": found, "side": side, "field": field}
    if hour_field and crop.size:
        trim = max(1, crop.shape[0] // 10)
        crop = crop[trim:crop.shape[0] - trim, :]
    if field in {"total", "dual", "pic", "night", "solo", "xc", "actualInstrument", "simulatedInstrument"} and crop.size:
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        darkness = (gray < 140).mean(axis=0)
        mid = len(darkness) // 2
        window = darkness[max(0, mid - 18):min(len(darkness), mid + 18)]
        split = max(0, mid - 18) + int(window.argmax()) if len(window) else mid
        left_text, left_score = _read_hour_half(crop[:, :max(8, split - 2)])
        right_text, right_score = _read_hour_half(crop[:, min(crop.shape[1] - 8, split + 2):])
        if len(left_text) > 1:
            left_text = left_text[-1]
        if len(right_text) > 1:
            right_text = right_text[-1]
        text = hours_from_pair(left_text, right_text)
        raw = f"{left_text} | {right_text}"
        if field in {"total", "dual", "actualInstrument", "simulatedInstrument"}:
            parsed = _normalize_hours_reading(text)
            if parsed:
                return {"text": parsed, "raw": raw, "score": (left_score + right_score) / 2, "side": side, "format": "0.0"}
            return {
                "text": "",
                "raw": raw,
                "score": (left_score + right_score) / 2,
                "side": side,
                "format": "0.0",
                "suggestion": "Use hours with one decimal, for example 0.6.",
            }
        if text:
            return {"text": text, "raw": raw, "score": (left_score + right_score) / 2, "side": side}
    text, score = _read_crop(crop, field)
    cleaned = _clean_region_text(text, field)
    if field in {"total", "dual", "actualInstrument", "simulatedInstrument"}:
        parsed = _normalize_hours_reading(cleaned) or _normalize_hours_reading(text)
        if parsed:
            return {"text": parsed, "raw": text, "score": score, "side": side, "format": "0.0"}
        return {
            "text": "",
            "raw": text,
            "score": score,
            "side": side,
            "format": "0.0",
            "suggestion": "Use hours with one decimal, for example 0.6.",
        }
    if field == "date":
        parsed = _normalize_date_reading(cleaned) or _normalize_date_reading(text)
        if parsed:
            return {"text": parsed, "raw": text, "score": score, "side": side, "format": "MM-DD"}
        return {
            "text": "",
            "raw": text,
            "score": score,
            "side": side,
            "format": "MM-DD",
            "suggestion": "Use MM-DD, for example 04-02.",
        }
    return {"text": cleaned, "raw": text, "score": score, "side": side}


def read_image(path: Path):
    image = cv2.imread(str(path))
    if image is None:
        raise FileNotFoundError(path)
    return image


def ocr_cell(image, x0: int, x1: int, y0: int, y1: int, scale: float = 3.5) -> tuple[str, float]:
    height, width = image.shape[:2]
    x0, x1 = max(0, int(x0)), min(width, int(x1))
    y0, y1 = max(0, int(y0)), min(height, int(y1))
    crop = image[y0:y1, x0:x1]
    if crop.size == 0:
        return "", 0.0
    big = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    padded = cv2.copyMakeBorder(big, 18, 18, 18, 18, cv2.BORDER_CONSTANT, value=(255, 255, 255))
    result, _ = engine()(padded, use_det=True, use_cls=False, use_rec=True)
    if not result:
        result, _ = engine()(padded, use_det=False, use_cls=False, use_rec=True)
        if not result:
            return "", 0.0
        return str(result[0][0]).strip(), float(result[0][1])
    text = " ".join(str(item[1]).strip() for item in result if str(item[1]).strip())
    score = sum(float(item[2]) for item in result) / len(result)
    return text, score


def ocr_cell_contrast(image, x0: int, x1: int, y0: int, y1: int, scale: float = 4.0) -> tuple[str, float]:
    height, width = image.shape[:2]
    x0, x1 = max(0, int(x0)), min(width, int(x1))
    y0, y1 = max(0, int(y0)), min(height, int(y1))
    crop = image[y0:y1, x0:x1]
    if crop.size == 0:
        return "", 0.0
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    gray = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(4, 4)).apply(gray)
    big = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    padded = cv2.copyMakeBorder(cv2.cvtColor(big, cv2.COLOR_GRAY2BGR), 18, 18, 18, 18, cv2.BORDER_CONSTANT, value=(255, 255, 255))
    result, _ = engine()(padded, use_det=True, use_cls=False, use_rec=True)
    if not result:
        return "", 0.0
    text = " ".join(str(item[1]).strip() for item in result if str(item[1]).strip())
    score = sum(float(item[2]) for item in result) / len(result)
    return text, score


def _peaks(projection, min_gap: int, threshold: float) -> list[int]:
    found: list[int] = []
    for index in range(2, len(projection) - 2):
        if projection[index] >= threshold and projection[index] >= projection[index - 1] and projection[index] >= projection[index + 1]:
            if not found or index - found[-1] > min_gap:
                found.append(index)
            elif projection[index] > projection[found[-1]]:
                found[-1] = index
    return found


def _horizontal_rules(gray, x: int, y0: int, y1: int, half: int = 10, frac: float = 0.32) -> list[int]:
    height, width = gray.shape[:2]
    xa, xb = max(0, x - half), min(width, x + half)
    y0, y1 = max(0, y0), min(height, y1)
    strip = gray[y0:y1, xa:xb]
    if strip.size == 0:
        return []
    binary = cv2.adaptiveThreshold(strip, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 21, 6)
    projection = (binary > 0).sum(axis=1)
    return [peak + y0 for peak in _peaks(projection, 28, max(4, strip.shape[1] * frac))]


def _route_columns(gray) -> list[int]:
    height, width = gray.shape[:2]
    x0, x1 = int(width * 0.25), int(width * 0.48)
    y0, y1 = int(height * 0.18), int(height * 0.80)
    crop = gray[y0:y1, x0:x1]
    if crop.size == 0:
        return []
    binary = cv2.adaptiveThreshold(crop, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 31, 8)
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (1, 25))
    vertical = cv2.morphologyEx(binary, cv2.MORPH_OPEN, kernel)
    projection = (vertical > 0).sum(axis=0)
    lines = [peak + x0 for peak in _peaks(projection, 16, max(8, crop.shape[0] * 0.35))]
    if len(lines) < 3:
        return []
    best = None
    best_score = None
    for index in range(len(lines) - 2):
        left, mid, right = lines[index : index + 3]
        gap_a, gap_b = mid - left, right - mid
        if gap_a < width * 0.03 or gap_b < width * 0.03:
            continue
        score = abs(gap_a - gap_b)
        if best_score is None or score < best_score:
            best = [left, mid, right]
            best_score = score
    return best or lines[:3]


def _nearest_rule(lines: list[int], target: int, limit: int = 36) -> int:
    best = target
    best_delta = limit
    for line in lines:
        delta = abs(line - target)
        if delta < best_delta:
            best = line
            best_delta = delta
    return best


def _norm_poly(points: list[tuple[int, int]], width: int, height: int) -> list[list[float]]:
    return [[round(x / width, 5), round(y / height, 5)] for x, y in points]


def _vertical_rules(gray, x0: int, x1: int, y0: int, y1: int, frac: float = 0.18) -> list[int]:
    height, width = gray.shape[:2]
    x0, x1 = max(0, x0), min(width, x1)
    y0, y1 = max(0, y0), min(height, y1)
    crop = gray[y0:y1, x0:x1]
    if crop.size == 0:
        return []
    binary = cv2.adaptiveThreshold(crop, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 31, 8)
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (1, 25))
    vertical = cv2.morphologyEx(binary, cv2.MORPH_OPEN, kernel)
    projection = (vertical > 0).sum(axis=0)
    return [peak + x0 for peak in _peaks(projection, 14, max(8, crop.shape[0] * frac))]


def _snap_column(lines: list[int], expected: float, limit: float) -> int:
    best = int(expected)
    best_delta = limit
    for line in lines:
        delta = abs(line - expected)
        if delta < best_delta:
            best = line
            best_delta = delta
    return best


def _column_edges(gray, fractions: list[float], x0f: float, x1f: float) -> list[int]:
    height, width = gray.shape[:2]
    lines = _vertical_rules(gray, int(width * x0f), int(width * x1f), int(height * 0.18), int(height * 0.80))
    return [_snap_column(lines, width * fraction, width * 0.03) for fraction in fractions]


def _flight_edges(lines: list[int], height: int) -> list[int]:
    edges: list[int] = []
    for line in lines:
        if line <= height * 0.18:
            continue
        if not edges:
            edges.append(line)
            continue
        gap = line - edges[-1]
        if gap < 70:
            continue
        edges.append(line)
        if len(edges) == 11:
            break
    return edges if len(edges) == 11 else []


def _row_edges(gray, columns: list[int], guide_x: int) -> dict[int, list[int]]:
    height = gray.shape[0]
    y0, y1 = int(height * 0.12), int(height * 0.88)
    guide = _horizontal_rules(gray, guide_x, y0, y1, frac=0.28)
    mid_edges = _flight_edges(guide, height)
    if not mid_edges:
        return {}
    edges = {}
    for column in columns:
        found = _horizontal_rules(gray, column, y0, y1, frac=0.22)
        edges[column] = [_nearest_rule(found, line) for line in mid_edges]
    edges[guide_x] = mid_edges
    return edges


def _cell_poly(edges: dict[int, list[int]], x_left: int, x_right: int, index: int, width: int, height: int) -> list[list[float]]:
    return _norm_poly(
        [
            (x_left, edges[x_left][index]),
            (x_right, edges[x_right][index]),
            (x_right, edges[x_right][index + 1]),
            (x_left, edges[x_left][index + 1]),
        ],
        width,
        height,
    )


def left_layout(image) -> dict:
    height, width = image.shape[:2]
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    columns = _column_edges(
        gray,
        [0.128, 0.171, 0.219, 0.289, 0.3515, 0.413, 0.477, 0.619, 0.6855, 0.7528, 0.931, 0.968, 0.995],
        0.10,
        0.995,
    )
    route = _route_columns(gray)
    if len(route) == 3:
        columns[3], columns[4], columns[5] = route
    edges = _row_edges(gray, columns, columns[4])
    if not edges:
        return {"width": width, "height": height, "rows": []}
    fields = {
        "date": (columns[0], columns[1]),
        "aircraftId": (columns[1], columns[3]),
        "from": (columns[3], columns[4]),
        "to": (columns[4], columns[5]),
        "total": (columns[5], columns[6]),
        "actualInstrument": (columns[7], columns[8]),
        "simulatedInstrument": (columns[8], columns[9]),
        "landings": (columns[10], columns[11]),
        "nightLandings": (columns[11], columns[12]),
    }
    rows = []
    for index in range(10):
        rows.append({field: _cell_poly(edges, left, right, index, width, height) for field, (left, right) in fields.items()})
    return {"width": width, "height": height, "rows": rows}


def right_layout(image) -> dict:
    height, width = image.shape[:2]
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    columns = _column_edges(
        gray,
        [0.040, 0.0845, 0.148, 0.234, 0.280, 0.342, 0.403, 0.464, 0.523, 0.893],
        0.02,
        0.95,
    )
    day_night_split = _snap_column(
        _vertical_rules(gray, int(width * 0.02), int(width * 0.95), int(height * 0.18), int(height * 0.80)),
        width * 0.112,
        width * 0.03,
    )
    edges = _row_edges(gray, columns + [day_night_split], columns[5])
    if not edges:
        return {"width": width, "height": height, "rows": []}
    fields = {
        "landings": (columns[1], day_night_split),
        "nightLandings": (day_night_split, columns[2]),
        "dual": (columns[3], columns[4]),
        "xc": (columns[4], columns[5]),
        "night": (columns[5], columns[6]),
        "solo": (columns[6], columns[7]),
        "pic": (columns[7], columns[8]),
        "remarks": (columns[8], columns[9]),
    }
    rows = []
    for index in range(10):
        rows.append({field: _cell_poly(edges, left, right, index, width, height) for field, (left, right) in fields.items()})
    return {"width": width, "height": height, "rows": rows}


def airport_layout(image) -> dict:
    return left_layout(image)


def page_layout() -> dict:
    left = page_image("left")
    right = page_image("right")
    layout = {
        "left": {"width": 0, "height": 0, "rows": []},
        "right": {"width": 0, "height": 0, "rows": []},
    }
    if left is not None:
        layout["left"] = left_layout(read_image(left))
    if right is not None:
        layout["right"] = right_layout(read_image(right))
    return layout


def row_lines(image, x0: int, x1: int, y0: int, y1: int, frac: float = 0.22) -> list[int]:
    height, width = image.shape[:2]
    x0, x1 = max(0, int(x0)), min(width, int(x1))
    y0, y1 = max(0, int(y0)), min(height, int(y1))
    gray = cv2.cvtColor(image[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
    if gray.size == 0:
        return []
    binary = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 31, 9)
    projection = (binary > 0).sum(axis=1)
    threshold = max(8, binary.shape[1] * frac)
    peaks = []
    for y in range(2, len(projection) - 2):
        if projection[y] >= threshold and projection[y] >= projection[y - 1] and projection[y] >= projection[y + 1]:
            if not peaks or y - peaks[-1] > 28:
                peaks.append(y)
            elif projection[y] > projection[peaks[-1]]:
                peaks[-1] = y
    return [peak + y0 for peak in peaks]


def flight_bands(lines: list[int]) -> tuple[list[tuple[int, int]], tuple[int, int] | None]:
    cleaned = []
    for line in sorted(lines):
        if not cleaned or line - cleaned[-1] > 24:
            cleaned.append(line)
        else:
            cleaned[-1] = (cleaned[-1] + line) // 2
    pairs = [
        (cleaned[index], cleaned[index + 1])
        for index in range(len(cleaned) - 1)
        if 75 <= cleaned[index + 1] - cleaned[index] <= 150
    ]
    if len(pairs) > 11:
        pairs = pairs[1:]
    bands = pairs[:10]
    total = pairs[10] if len(pairs) > 10 else None
    if total is None and bands and cleaned:
        last = bands[-1][1]
        later = [line for line in cleaned if line > last + 40]
        if later:
            total = (last, later[-1] if later[-1] - last <= 160 else later[0])
    return bands, total


def digit_reading(text: str) -> str:
    compact = text.strip().upper().replace(" ", "")
    if compact in {"|", "I", "L", "/"}:
        return "1"
    if compact in {"II", "LL", "11"}:
        return "11"
    digits = re.sub(r"\D", "", compact)
    if re.fullmatch(r"\d{1,2}", digits):
        return digits
    return ""


def ocr_region(image, x0: int, x1: int, y0: int, y1: int, scale: float = 2.5) -> list[dict]:
    height, width = image.shape[:2]
    x0, x1 = max(0, x0), min(width, x1)
    y0, y1 = max(0, y0), min(height, y1)
    crop = image[y0:y1, x0:x1]
    if crop.size == 0:
        return []
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    gray = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(gray)
    big = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    boxes = ocr_image(cv2.cvtColor(big, cv2.COLOR_GRAY2BGR))
    for box in boxes:
        box["x"] = box["x"] / scale + x0
        box["y"] = box["y"] / scale + y0
    return boxes


def merge_boxes(*groups: list[dict]) -> list[dict]:
    merged = []
    for group in groups:
        for box in group:
            duplicate = False
            for existing in merged:
                if abs(existing["x"] - box["x"]) < 18 and abs(existing["y"] - box["y"]) < 16:
                    if box["score"] > existing["score"]:
                        existing.update(box)
                    duplicate = True
                    break
            if not duplicate:
                merged.append(dict(box))
    return merged


def cluster_rows(boxes: list[dict], gap: float = 42) -> list[list[dict]]:
    if not boxes:
        return []
    ordered = sorted(boxes, key=lambda box: box["y"])
    rows = [[ordered[0]]]
    for box in ordered[1:]:
        if abs(box["y"] - rows[-1][-1]["y"]) <= gap:
            rows[-1].append(box)
        else:
            rows.append([box])
    return [sorted(row, key=lambda box: box["x"]) for row in rows]


def row_text(row: list[dict]) -> str:
    return " ".join(box["text"] for box in row if box["text"])


def header_x(boxes: list[dict], labels: tuple[str, ...], default: float) -> float:
    for box in boxes:
        text = re.sub(r"[^A-Z]", "", box["text"].upper())
        if any((text == label) if len(label) <= 3 else (label in text) for label in labels):
            return box["x"]
    return default


def header_x_between(boxes: list[dict], labels: tuple[str, ...], default: float, x_min: float, x_max: float) -> float:
    for box in boxes:
        if not (x_min <= box["x"] <= x_max):
            continue
        text = re.sub(r"[^A-Z]", "", box["text"].upper())
        if any((text == label) if len(label) <= 3 else (label in text) for label in labels):
            return box["x"]
    return default


def clean_code(text: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", text.upper())


def nearby(boxes: list[dict], y: float, limit: float = 42) -> list[dict]:
    return [box for box in boxes if abs(box["y"] - y) <= limit]


def parse_date(text: str) -> str:
    compact = re.sub(r"\s+", "", text)
    match = DATE_RE.fullmatch(compact)
    if not match:
        digits = re.sub(r"\D", "", compact)
        if re.fullmatch(r"\d{3,4}", digits) and ("/" in compact or "-" in compact or len(digits) == 4):
            match_text = f"{int(digits[:-2])}/{digits[-2:]}"
            match = DATE_RE.fullmatch(match_text)
        if not match:
            return ""
    month, day = int(match.group(1)), int(match.group(2))
    if month < 1 or month > 12 or day < 1 or day > 31:
        return ""
    return f"{month:02d}-{day:02d}"


def best_date(hits: list[dict]) -> tuple[str, str]:
    ordered = sorted(hits, key=lambda box: box["x"])
    candidates = []
    for box in sorted(hits, key=lambda box: -box["score"]):
        parsed = parse_date(box["text"])
        if parsed:
            candidates.append((parsed, box["score"], len(re.sub(r"\D", "", box["text"]))))
    if not candidates:
        month_boxes = [box for box in ordered if re.fullmatch(r"\d{1,2}", re.sub(r"\D", "", box["text"])) and len(re.sub(r"\D", "", box["text"])) <= 2]
        if len(month_boxes) >= 2:
            parsed = parse_date(f"{digit_text(month_boxes[0]['text'])}/{digit_text(month_boxes[-1]['text'])}")
            if parsed:
                candidates.append((parsed, 0.5, 3))
    if candidates:
        chosen = max(candidates, key=lambda item: (item[2], item[1]))[0]
        return chosen, chosen
    raw = " ".join(box["text"] for box in ordered)
    return "", raw


def split_model_ident(text: str) -> tuple[str, str]:
    compact = clean_code(text)
    match = MODEL_IDENT_RE.fullmatch(compact)
    if match and match.group(2):
        return match.group(1) or "", match.group(2) or ""
    tail = re.search(r"(\d{4,5})", compact)
    if tail:
        model = compact[: tail.start()]
        half = len(model) // 2
        if half and model[:half] == model[half:]:
            model = model[:half]
        return model, tail.group(1)
    return compact, ""


def digit_text(text: str) -> str:
    return re.sub(r"\D", "", text)


def hour_token(text: str) -> str:
    digits = digit_text(text)
    if re.fullmatch(r"\d{1,2}", digits) and not re.search(r"[A-Za-z]{2,}", text):
        return digits
    return ""


def hours_from_pair(whole: str, tenths: str) -> str:
    whole_digits = digit_text(whole)
    tenth_digits = digit_text(tenths)
    if whole_digits and len(tenth_digits) == 1:
        return f"{int(whole_digits)}.{tenth_digits}"
    if whole_digits and len(tenth_digits) > 1:
        return f"{int(whole_digits)}.{tenth_digits}"
    if whole_digits and len(whole_digits) == 2 and not tenth_digits:
        return f"{whole_digits[0]}.{whole_digits[1]}"
    if whole_digits:
        return whole_digits
    if tenth_digits:
        return f".{tenth_digits[0]}"
    return ""


def hours_near(boxes: list[dict], y: float, whole_x: float, tenth_x: float) -> str:
    hits = [box for box in nearby(boxes, y, 40) if hour_token(box["text"])]
    whole = [box for box in hits if abs(box["x"] - whole_x) <= 55]
    tenths = [box for box in hits if abs(box["x"] - tenth_x) <= 55]
    whole_text = min(whole, key=lambda box: abs(box["y"] - y))["text"] if whole else ""
    tenth_text = min(tenths, key=lambda box: abs(box["y"] - y))["text"] if tenths else ""
    return hours_from_pair(whole_text, tenth_text)


def hours_for_row(boxes: list[dict], flights: list[dict], index: int, whole_x: float, tenth_x: float) -> str:
    y = flights[index]["y"]
    hits = []
    for box in boxes:
        if not hour_token(box["text"]):
            continue
        nearest = min(range(len(flights)), key=lambda i: abs(flights[i]["y"] - box["y"]))
        if nearest == index and abs(flights[nearest]["y"] - box["y"]) <= 65:
            hits.append(box)
    whole = [box for box in hits if abs(box["x"] - whole_x) <= 55]
    tenths = [box for box in hits if abs(box["x"] - tenth_x) <= 55]
    whole_text = min(whole, key=lambda box: abs(box["y"] - y))["text"] if whole else ""
    tenth_text = min(tenths, key=lambda box: abs(box["y"] - y))["text"] if tenths else ""
    return hours_from_pair(whole_text, tenth_text)


def choose_hours(*values: str) -> str:
    complete = [value for value in values if re.fullmatch(r"\d{1,2}\.\d", value or "")]
    if complete:
        counts = {}
        for value in complete:
            counts[value] = counts.get(value, 0) + 1
        return max(complete, key=lambda value: counts[value])
    partial = [value for value in values if value]
    return partial[0] if partial else ""


def landing_value(text: str) -> str:
    digits = digit_text(text)
    if re.fullmatch(r"\d{1,2}", digits):
        return digits
    return ""


def best_landing(*texts: str) -> str:
    values = [landing_value(text) for text in texts if landing_value(text)]
    if not values:
        return ""
    counts = {}
    for value in values:
        counts[value] = counts.get(value, 0) + 1
    return max(values, key=lambda value: (counts[value], len(value)))


def airport_code(text: str) -> str:
    return re.sub(r"[^A-Z]", "", text.upper())[:4]


def airport_codes(text: str) -> list[str]:
    return re.findall(r"[A-Z]{3,4}", text.upper())


def split_route(from_text: str, to_text: str) -> tuple[str, str, str]:
    from_codes = airport_codes(from_text)
    to_codes = airport_codes(to_text)
    route = from_codes[1:] + (to_codes[:-1] if len(to_codes) > 1 else [])
    from_code = from_codes[0] if from_codes else airport_code(from_text)
    to_code = to_codes[-1] if to_codes else airport_code(to_text)
    return from_code, " ".join(route), to_code


def parse_left(image, page_boxes: list[dict]) -> tuple[list[dict], dict, str, list[str]]:
    height, width = image.shape[:2]
    date_x = header_x(page_boxes, ("DATE",), width * 0.15)
    model_x = header_x(page_boxes, ("MODEL", "MAKE"), width * 0.20)
    ident_x = header_x(page_boxes, ("IDENT",), width * 0.26)
    from_x = header_x(page_boxes, ("FROM",), width * 0.32)
    to_x = header_x(page_boxes, ("TO",), width * 0.38)
    duration_x = header_x(page_boxes, ("DURATION",), width * 0.44)
    sel_x = header_x(page_boxes, ("SEL",), width * 0.51)
    landing_x = header_x(page_boxes, ("LANDINGS",), width * 0.92)

    y0, y1 = int(height * 0.20), int(height * 0.84)
    boxes = merge_boxes(
        page_boxes,
        ocr_region(image, int(date_x - 80), int(date_x + 100), y0, y1),
        ocr_region(image, int(model_x - 100), int(ident_x + 150), y0, y1),
        ocr_region(image, int(from_x - 90), int(to_x + 100), y0, y1),
        ocr_region(image, int(duration_x - 90), int(sel_x + 180), y0, y1),
        ocr_region(image, int(landing_x - 90), int(landing_x + 90), y0, y1),
    )

    year = ""
    for box in boxes:
        if re.fullmatch(r"20\d{2}", box["text"]):
            year = box["text"]
            break

    anchors = [
        box
        for box in boxes
        if height * 0.24 < box["y"] < height * 0.76
        and (abs(box["x"] - date_x) < 120 or abs(box["x"] - ident_x) < 160 or abs(box["x"] - model_x) < 140)
    ]
    flights = []
    for group in cluster_rows(anchors, gap=36):
        center = sum(box["y"] for box in group) / len(group)
        flights.append({"y": center, "flags": []})

    raw = []
    totals = {"hours": "", "dual": "", "landings": ""}
    for index, flight in enumerate(flights):
        hits = nearby(boxes, flight["y"], 42)
        date_hits = [box for box in hits if abs(box["x"] - date_x) < 110]
        ident_hits = [box for box in hits if model_x - 120 < box["x"] < ident_x + 160]
        from_hits = [box for box in hits if abs(box["x"] - from_x) < 110]
        to_hits = [box for box in hits if abs(box["x"] - to_x) < 110]
        landing_hits = [box for box in hits if abs(box["x"] - landing_x) < 90]

        date, raw_date = best_date(date_hits)
        model, ident = split_model_ident(row_text(sorted(ident_hits, key=lambda box: box["x"])))
        from_code, route, to_code = split_route(row_text(from_hits), row_text(to_hits))
        duration = hours_for_row(boxes, flights, index, duration_x - 30, duration_x + 90)
        sel = hours_for_row(boxes, flights, index, sel_x - 20, sel_x + 110)
        total = choose_hours(duration, sel)
        landings = best_landing(*(box["text"] for box in landing_hits))

        flags = []
        if not date:
            flags.append("date")
        if not ident:
            flags.append("aircraftId")
        if len(from_code) < 3:
            flags.append("from")
        if len(to_code) < 3:
            flags.append("to")
        if not re.fullmatch(r"\d{1,2}\.\d", total or ""):
            flags.append("total")
        if date and raw_date and len(re.sub(r"\D", "", raw_date)) < 3:
            flags.append("date")
        if not landings:
            flags.append("landings")

        raw.append(
            " | ".join(
                part
                for part in [
                    raw_date or date,
                    row_text(sorted(ident_hits, key=lambda box: box["x"])),
                    from_code,
                    to_code,
                    total,
                    landings,
                ]
                if part
            )
        )
        flight.update(
            {
                "date": date or raw_date,
                "model": model,
                "aircraftId": ident,
                "from": from_code,
                "route": route,
                "to": to_code,
                "total": total,
                "leftLandings": landings,
                "flags": flags,
            }
        )

    if flights:
        total_y = flights[-1]["y"] + 90
        totals["hours"] = choose_hours(
            hours_near(boxes, total_y, duration_x - 30, duration_x + 90),
            hours_near(boxes, total_y, sel_x - 20, sel_x + 110),
        )
        landing_totals = [
            box for box in boxes if abs(box["x"] - landing_x) < 90 and box["y"] > flights[-1]["y"] + 30
        ]
        if landing_totals:
            totals["landings"] = best_landing(*(box["text"] for box in landing_totals))
        raw.append(f"PAGE TOTAL {totals['hours']} {totals['landings']}".strip())
    return flights, totals, year, raw


def map_y(y: float, src_a: float, src_b: float, dst_a: float, dst_b: float) -> float:
    if abs(src_b - src_a) < 1:
        return y
    return dst_a + (y - src_a) * (dst_b - dst_a) / (src_b - src_a)


def nearest_row(rows: list[dict], y: float, limit: float) -> dict | None:
    best = None
    best_delta = limit
    for row in rows:
        delta = abs(row["y"] - y)
        if delta < best_delta:
            best = row
            best_delta = delta
    return best


def parse_right(image, page_boxes: list[dict], flights: list[dict]) -> tuple[dict, list[str]]:
    height, width = image.shape[:2]
    day_x = header_x(page_boxes, ("DAY",), width * 0.11)
    dual_x = header_x(page_boxes, ("FLIGHT",), width * 0.25)
    y0, y1 = int(height * 0.18), int(height * 0.86)
    boxes = merge_boxes(
        page_boxes,
        ocr_region(image, int(day_x - 80), int(day_x + 100), y0, y1),
        ocr_region(image, int(dual_x - 140), int(dual_x + 180), y0, y1),
        ocr_region(image, int(width * 0.48), int(width * 0.86), y0, int(height * 0.78), scale=2.0),
    )
    remark_boxes = [box for box in boxes if box["x"] > width * 0.48 and height * 0.20 < box["y"] < height * 0.78]
    totals = {"dual": "", "landings": ""}
    raw = []
    if not flights:
        return totals, [row_text(row) for row in cluster_rows(remark_boxes, gap=24)]

    remark_rows = cluster_rows(remark_boxes, gap=22)
    remark_ys = [sum(box["y"] for box in row) / len(row) for row in remark_rows]
    src_a = remark_ys[0] if remark_ys else flights[0]["y"]
    src_b = remark_ys[-1] if remark_ys else flights[-1]["y"]
    data_bottom = src_b + 28
    dst_a, dst_b = flights[0]["y"], flights[-1]["y"]

    def aligned(y: float) -> float:
        return map_y(y, src_a, src_b, dst_a, dst_b)

    landing_boxes = [box for box in boxes if abs(box["x"] - day_x) < 90 and digit_text(box["text"])]
    for box in landing_boxes:
        if box["y"] > data_bottom:
            totals["landings"] = best_landing(box["text"]) or totals["landings"]
            raw.append(f"landing total {box['text']}")
            continue
        row = nearest_row(flights, aligned(box["y"]), 70)
        value = landing_value(box["text"])
        if row is not None and value:
            row["landings"] = best_landing(row.get("landings", ""), value)
            raw.append(f"landing {box['text']}")

    dual_boxes = [box for box in boxes if dual_x - 140 < box["x"] < dual_x + 180]
    for row_boxes in cluster_rows(dual_boxes, gap=28):
        center = sum(box["y"] for box in row_boxes) / len(row_boxes)
        whole = [box["text"] for box in row_boxes if box["x"] < dual_x and hour_token(box["text"])]
        tenths = [box["text"] for box in row_boxes if box["x"] >= dual_x and hour_token(box["text"])]
        value = hours_from_pair(" ".join(whole), " ".join(tenths))
        if value in {"0", "0.0"}:
            value = ""
        if center > data_bottom:
            totals["dual"] = choose_hours(value, hours_from_pair(row_text(row_boxes), "")) or totals["dual"]
            raw.append(f"dual total {row_text(row_boxes)}")
            continue
        row = nearest_row(flights, aligned(center), 70)
        if row is not None and value:
            row["dual"] = choose_hours(row.get("dual", ""), value)
        raw.append(f"dual {row_text(row_boxes)}")

    for row_boxes in remark_rows:
        center = sum(box["y"] for box in row_boxes) / len(row_boxes)
        text = row_text(row_boxes)
        raw.append(text)
        row = nearest_row(flights, aligned(center), 70)
        if row is None:
            continue
        row["remarks"] = (row.get("remarks", "") + " " + text).strip()

    return totals, raw


def aircraft_from_flights(flights: list[dict]) -> list[dict]:
    seen = []
    aircraft = []
    for flight in flights:
        ident = flight.get("aircraftId") or ""
        if not ident or ident in seen:
            continue
        seen.append(ident)
        aircraft.append(
            {
                "aircraftId": ident if ident.startswith("N") else f"N{ident}",
                "typeCode": "",
                "make": "",
                "model": flight.get("model") or "",
                "gearType": "",
                "engineType": "",
                "categoryClass": "",
            }
        )
    return aircraft


def cell_hours(image, band, whole_x, tenth_x, half=58) -> str:
    y0, y1 = band
    whole, _ = ocr_cell(image, whole_x - half, whole_x + half, y0 + 2, y1 - 2)
    tenths, _ = ocr_cell(image, tenth_x - half, tenth_x + half, y0 + 2, y1 - 2)
    return hours_from_pair(digit_reading(whole) or whole, digit_reading(tenths) or tenths)


def parse_left_cells(image, page_boxes: list[dict]) -> tuple[list[dict], dict, str, list[str]]:
    height, width = image.shape[:2]
    date_x = header_x(page_boxes, ("DATE",), width * 0.15)
    ident_x = header_x(page_boxes, ("IDENT",), width * 0.26)
    from_x = header_x(page_boxes, ("FROM",), width * 0.32)
    to_x = header_x(page_boxes, ("TO",), width * 0.38)
    duration_x = header_x(page_boxes, ("DURATION",), width * 0.44)
    sel_x = header_x(page_boxes, ("SEL",), width * 0.51)
    landing_x = header_x(page_boxes, ("DAY", "LANDINGS"), width * 0.92)

    land_bands, land_total = flight_bands(row_lines(image, int(width * 0.88), int(width * 0.95), int(height * 0.20), int(height * 0.82), 0.18))
    hour_bands, hour_total = flight_bands(row_lines(image, int(duration_x - 90), int(duration_x + 140), int(height * 0.18), int(height * 0.80), 0.26))
    bands = land_bands if len(land_bands) >= 8 else hour_bands
    if hour_total is None and hour_bands:
        last = hour_bands[-1][1]
        hour_total = (last, min(height - 1, last + 95))
    total_band = land_total

    year = ""
    for box in page_boxes:
        if re.fullmatch(r"20\d{2}", box["text"]):
            year = box["text"]
            break

    flights = []
    raw = []
    totals = {"hours": "", "dual": "", "landings": ""}
    for index, band in enumerate(bands):
        y0, y1 = band
        text_band = (max(0, y0 - 8), min(height - 1, y1 + 48))
        hour_band = hour_bands[index] if index < len(hour_bands) else band
        date_text, _ = ocr_cell(image, date_x - 75, date_x + 95, text_band[0], text_band[1])
        model_text, _ = ocr_cell(image, ident_x - 230, ident_x - 40, text_band[0], text_band[1])
        ident_text, _ = ocr_cell(image, ident_x - 70, ident_x + 120, text_band[0], text_band[1])
        from_text, _ = ocr_cell(image, from_x - 80, from_x + 80, text_band[0], text_band[1])
        to_text, _ = ocr_cell(image, to_x - 80, to_x + 80, text_band[0], text_band[1])
        duration = cell_hours(image, hour_band, duration_x - 30, duration_x + 90)
        sel = cell_hours(image, hour_band, sel_x - 20, sel_x + 105)
        landing_text, _ = ocr_cell(image, landing_x - 55, landing_x + 55, y0 + 1, y1 - 1)

        date = parse_date(date_text)
        if not date:
            date = parse_date(date_text.replace(" ", "/"))
        model, ident = split_model_ident(f"{model_text} {ident_text}")
        if not ident:
            ident = re.sub(r"\D", "", ident_text)[-5:]
        from_code = airport_code(from_text)
        to_code = airport_code(to_text)
        total = choose_hours(duration, sel)
        landings = digit_reading(landing_text)
        flags = []
        if not date:
            flags.append("date")
        if not ident:
            flags.append("aircraftId")
        if len(from_code) < 3:
            flags.append("from")
        if len(to_code) < 3:
            flags.append("to")
        if not re.fullmatch(r"\d{1,2}\.\d", total or ""):
            flags.append("total")
        if not landings:
            flags.append("landings")
        raw.append(" | ".join(part for part in [date_text, model_text, ident_text, from_text, to_text, duration, sel, landing_text] if part))
        flights.append(
            {
                "y": (y0 + y1) / 2,
                "date": date or date_text,
                "model": model,
                "aircraftId": ident,
                "from": from_code,
                "route": route,
                "to": to_code,
                "total": total,
                "leftLandings": landings,
                "flags": flags,
            }
        )

    if hour_total:
        totals["hours"] = choose_hours(
            cell_hours(image, hour_total, duration_x - 30, duration_x + 90, half=62),
            cell_hours(image, hour_total, sel_x - 20, sel_x + 105, half=62),
        )
    if total_band:
        landing_text, _ = ocr_cell(image, landing_x - 60, landing_x + 60, total_band[0] + 1, total_band[1] - 1)
        totals["landings"] = digit_reading(landing_text)
    if total_band or hour_total:
        raw.append(f"PAGE TOTAL {totals['hours']} {totals['landings']}".strip())
    return flights, totals, year, raw


def parse_right_cells(image, page_boxes: list[dict], flights: list[dict]) -> tuple[dict, list[str]]:
    height, width = image.shape[:2]
    day_x = header_x(page_boxes, ("DAY",), width * 0.11)
    night_landing_x = header_x_between(page_boxes, ("NIGHT",), width * 0.128, width * 0.11, width * 0.145)
    dual_x = header_x(page_boxes, ("FLIGHT",), width * 0.25)
    bands, total_band = flight_bands(row_lines(image, int(width * 0.08), int(width * 0.34), int(height * 0.16), int(height * 0.84), 0.18))
    totals = {"dual": "", "landings": ""}
    raw = []
    count = min(len(bands), len(flights))
    for index in range(count):
        set_progress(74 + int(12 * (index + 1) / max(count, 1)), f"Reading landing, dual, and remarks for row {index + 1} of {count}", index + 1, count)
        y0, y1 = bands[index]
        landing_text, _ = ocr_cell(image, day_x - 95, day_x + 20, y0 + 1, y1 - 1)
        night_landing_text, _ = ocr_cell(image, night_landing_x - 40, night_landing_x + 40, y0 + 1, y1 - 1)
        dual = cell_hours(image, (y0, y1), dual_x - 55, dual_x + 85, half=48)
        remark_text, _ = ocr_cell(image, width * 0.50, width * 0.86, y0 + 1, y1 - 1, scale=2.4)
        landing = digit_reading(landing_text)
        night_landing = digit_reading(night_landing_text)
        if landing:
            flights[index]["landings"] = landing
        if night_landing:
            flights[index]["nightLandings"] = night_landing
        if dual:
            flights[index]["dual"] = dual
        if remark_text and len(remark_text) > len(flights[index].get("remarks") or ""):
            flights[index]["remarks"] = remark_text
        raw.append(" | ".join(part for part in [landing_text, night_landing_text, dual, remark_text] if part))
    if total_band:
        landing_text, _ = ocr_cell(image, day_x - 95, day_x + 25, total_band[0] + 1, total_band[1] - 1)
        totals["landings"] = digit_reading(landing_text)
        totals["dual"] = cell_hours(image, total_band, dual_x - 45, dual_x + 70, half=56)
        raw.append(f"PAGE TOTAL {totals['landings']} {totals['dual']}".strip())
    return totals, raw


def longer_landing(right: str, left: str) -> str:
    right = landing_value(right)
    left = landing_value(left)
    if right and left and (right.endswith(left) or left.endswith(right)):
        return right if len(right) >= len(left) else left
    return right or left


def refine_left_dates(image, page_boxes: list[dict], flights: list[dict]) -> None:
    width = image.shape[1]
    date_x = header_x(page_boxes, ("DATE",), width * 0.15)
    for index, flight in enumerate(flights):
        set_progress(48 + int(8 * (index + 1) / max(len(flights), 1)), f"Re-reading date row {index + 1} of {len(flights)}", index + 1, len(flights))
        y = flight.get("y", 0)
        text, _ = ocr_cell(image, date_x - 80, date_x + 100, y - 52, y + 36)
        parsed = parse_date(text) or parse_date(text.replace(" ", "/"))
        current = flight.get("date") or ""
        current_digits = len(re.sub(r"\D", "", current))
        if parsed and len(re.sub(r"\D", "", parsed)) >= current_digits:
            flight["date"] = parsed
            current = parsed
            current_digits = len(re.sub(r"\D", "", parsed))
        if not parse_date(current) or current_digits < 4:
            again, _ = ocr_cell_contrast(image, date_x - 80, date_x + 100, y - 52, y + 36)
            retry = parse_date(again) or parse_date(again.replace(" ", "/"))
            if retry and len(re.sub(r"\D", "", retry)) > current_digits:
                flight["date"] = retry
                current = retry
        if parse_date(flight.get("date") or ""):
            flight["flags"] = [flag for flag in flight.get("flags", []) if flag != "date"]
        else:
            flight.setdefault("flags", []).append("date")


def refine_left_hours(image, page_boxes: list[dict], flights: list[dict], totals: dict) -> None:
    height, width = image.shape[:2]
    duration_x = header_x(page_boxes, ("DURATION",), width * 0.44)
    sel_x = header_x(page_boxes, ("SEL",), width * 0.51)
    bands, _ = flight_bands(row_lines(image, int(duration_x - 90), int(duration_x + 140), int(height * 0.18), int(height * 0.80), 0.26))
    for index, flight in enumerate(flights):
        if index >= len(bands):
            break
        set_progress(58 + int(12 * (index + 1) / max(len(flights), 1)), f"Reading hour cells for row {index + 1} of {len(flights)}", index + 1, len(flights))
        band = bands[index]
        y0, y1 = band[0] + 4, band[1] - 4
        duration = hours_from_pair(
            digit_reading(ocr_cell(image, duration_x - 106, duration_x + 2, y0, y1)[0]),
            digit_reading(ocr_cell(image, duration_x + 14, duration_x + 119, y0, y1)[0]),
        )
        sel = hours_from_pair(
            digit_reading(ocr_cell(image, sel_x - 98, sel_x + 5, y0, y1)[0]),
            digit_reading(ocr_cell(image, sel_x + 17, sel_x + 122, y0, y1)[0]),
        )
        flight["duration"] = duration
        flight["sel"] = sel
        chosen = choose_hours(duration, sel, flight.get("total", ""))
        if chosen:
            flight["total"] = chosen
            if re.fullmatch(r"\d{1,2}\.\d", chosen):
                flight["flags"] = [flag for flag in flight.get("flags", []) if flag != "total"]
    if bands:
        last = bands[-1][1]
        total_band = (last + 2, min(height - 1, last + 95))
        hours = choose_hours(
            hours_from_pair(
                digit_reading(ocr_cell(image, duration_x - 106, duration_x + 2, total_band[0], total_band[1])[0]),
                digit_reading(ocr_cell(image, duration_x + 14, duration_x + 119, total_band[0], total_band[1])[0]),
            ),
            hours_from_pair(
                digit_reading(ocr_cell(image, sel_x - 98, sel_x + 5, total_band[0], total_band[1])[0]),
                digit_reading(ocr_cell(image, sel_x + 17, sel_x + 122, total_band[0], total_band[1])[0]),
            ),
            totals.get("hours", ""),
        )
        if hours:
            totals["hours"] = hours


def complete_hours(value: str) -> bool:
    return bool(re.fullmatch(r"\d{1,2}\.\d", value or ""))


def hours_consensus(*values: str) -> str:
    complete = [value for value in values if complete_hours(value)]
    counts = {}
    for value in complete:
        counts[value] = counts.get(value, 0) + 1
    agreed = [value for value, count in counts.items() if count >= 2]
    return agreed[0] if len(agreed) == 1 else ""


def flag_short_aircraft_ids(flights: list[dict]) -> None:
    idents = [re.sub(r"\D", "", flight.get("aircraftId") or "") for flight in flights]
    for flight, ident in zip(flights, idents):
        if not ident:
            continue
        if any(other != ident and (other.startswith(ident) or other.endswith(ident)) for other in idents if other):
            flight.setdefault("flags", []).append("aircraftId")
            flight["flags"] = list(dict.fromkeys(flight["flags"]))


def flag_landing_total(flights: list[dict], page_total: str) -> None:
    if not page_total or not str(page_total).isdigit():
        return
    row_sum = sum(int(flight["landings"]) for flight in flights if str(flight.get("landings") or "").isdigit())
    if row_sum == int(page_total):
        return
    for flight in flights:
        flight.setdefault("flags", []).append("landings")
        flight["flags"] = list(dict.fromkeys(flight["flags"]))


def reread_landing_cell(image, x0, x1, y0, y1) -> str:
    first = digit_reading(ocr_cell(image, x0, x1, y0, y1)[0])
    second = digit_reading(ocr_cell_contrast(image, x0, x1, y0, y1)[0])
    if first and second and first == second:
        return first
    return first or second


def reread_landings(left_image, right_image, left_boxes, right_boxes, flights, page_total: str) -> None:
    left_h, left_w = left_image.shape[:2]
    right_h, right_w = right_image.shape[:2]
    left_x = header_x(left_boxes, ("DAY", "LANDINGS"), left_w * 0.92)
    day_x = header_x(right_boxes, ("DAY",), right_w * 0.11)
    left_bands, _ = flight_bands(row_lines(left_image, int(left_w * 0.88), int(left_w * 0.95), int(left_h * 0.20), int(left_h * 0.82), 0.18))
    right_bands, _ = flight_bands(row_lines(right_image, int(right_w * 0.08), int(right_w * 0.34), int(right_h * 0.16), int(right_h * 0.84), 0.18))
    for index, flight in enumerate(flights):
        left_value = landing_value(flight.get("leftLandings", ""))
        right_value = landing_value(flight.get("landings", ""))
        if index < len(left_bands) and (not left_value or (right_value and left_value != right_value)):
            y0, y1 = left_bands[index]
            left_value = reread_landing_cell(left_image, left_x - 55, left_x + 55, y0 + 1, y1 - 1) or left_value
            flight["leftLandings"] = left_value
        if index < len(right_bands) and (not right_value or (left_value and left_value != right_value)):
            y0, y1 = right_bands[index]
            right_value = reread_landing_cell(right_image, day_x - 95, day_x + 20, y0 + 1, y1 - 1) or right_value
            flight["landings"] = right_value
    chosen = [longer_landing(flight.get("landings", ""), flight.get("leftLandings", "")) for flight in flights]
    row_sum = sum(int(value) for value in chosen if value.isdigit())
    if page_total and str(page_total).isdigit() and row_sum != int(page_total):
        for index, flight in enumerate(flights):
            if index < len(right_bands):
                y0, y1 = right_bands[index]
                again = reread_landing_cell(right_image, day_x - 95, day_x + 20, y0 + 1, y1 - 1)
                if again:
                    flight["landings"] = again
            if index < len(left_bands):
                y0, y1 = left_bands[index]
                again = reread_landing_cell(left_image, left_x - 55, left_x + 55, y0 + 1, y1 - 1)
                if again:
                    flight["leftLandings"] = again


def reread_dual_total(image, page_boxes, current: str) -> str:
    height, width = image.shape[:2]
    dual_x = header_x(page_boxes, ("FLIGHT",), width * 0.25)
    _, total_band = flight_bands(row_lines(image, int(width * 0.08), int(width * 0.34), int(height * 0.16), int(height * 0.84), 0.18))
    if not total_band:
        return current
    whole = digit_reading(ocr_cell_contrast(image, dual_x - 100, dual_x - 5, total_band[0] + 1, total_band[1] - 1)[0])
    tenths = digit_reading(ocr_cell_contrast(image, dual_x + 5, dual_x + 110, total_band[0] + 1, total_band[1] - 1)[0])
    value = hours_from_pair(whole, tenths)
    if not current and complete_hours(value):
        return value
    return current


def run_ocr() -> dict:
    set_progress(2, "Loading the page photos")
    try:
        return _run_ocr()
    except Exception:
        set_progress(0, "OCR failed.", running=False)
        raise


def _run_ocr() -> dict:
    left_path, right_path = list_page_images()
    left_image = read_image(left_path)
    right_image = read_image(right_path)
    set_progress(8, "Reading the left page")
    left_boxes = ocr_image(left_image)
    set_progress(18, "Reading the right page")
    right_boxes = ocr_image(right_image)
    set_progress(28, "Parsing left-page columns")
    flights, left_totals, year, left_raw = parse_left(left_image, left_boxes)
    set_progress(46, f"Parsed {len(flights)} left-page rows", len(flights), len(flights))
    refine_left_dates(left_image, left_boxes, flights)
    refine_left_hours(left_image, left_boxes, flights, left_totals)
    set_progress(72, "Reading right-page columns")
    right_totals, right_raw = parse_right(right_image, right_boxes, flights)
    cell_totals, cell_raw = parse_right_cells(right_image, right_boxes, flights)
    if cell_raw:
        right_raw = cell_raw
    if len(cell_totals.get("landings") or "") >= 2:
        left_totals["landings"] = cell_totals["landings"]
        right_totals["landings"] = cell_totals["landings"]
    if cell_totals.get("dual"):
        right_totals["dual"] = cell_totals["dual"]
    set_progress(90, "Checking landing cells")
    reread_landings(left_image, right_image, left_boxes, right_boxes, flights, right_totals.get("landings") or left_totals.get("landings") or "")
    if not complete_hours(right_totals.get("dual") or ""):
        right_totals["dual"] = reread_dual_total(right_image, right_boxes, right_totals.get("dual") or "")

    exported = []
    for flight in flights:
        ident = flight.get("aircraftId") or ""
        if ident and not ident.startswith("N"):
            ident = f"N{ident}"
        flags = list(flight.get("flags") or [])
        total = flight.get("total") or ""
        dual = flight.get("dual") or ""
        if not dual:
            flags.append("dual")
        if flight.get("remarks"):
            flags.append("remarks")
        landings = longer_landing(flight.get("landings", ""), flight.get("leftLandings", ""))
        right_landing = landing_value(flight.get("landings", ""))
        left_landing = landing_value(flight.get("leftLandings", ""))
        if right_landing and left_landing and right_landing != left_landing:
            flags.append("landings")
        elif landings:
            flags = [flag for flag in flags if flag != "landings"]
        else:
            flags.append("landings")
        agreed = hours_consensus(flight.get("duration", ""), flight.get("sel", ""), dual)
        if agreed:
            total = agreed
            if not dual or dual != agreed:
                dual = agreed
            flags = [flag for flag in flags if flag not in {"total", "dual"}]
        elif total or dual:
            flags.append("total")
            flags.append("dual")
        exported.append(
            {
                "date": flight.get("date") or "",
                "aircraftId": ident,
                "from": flight.get("from") or "",
                "route": flight.get("route") or "",
                "to": flight.get("to") or "",
                "total": total,
                "dual": dual,
                "landings": landings,
                "nightLandings": landing_value(flight.get("nightLandings", "")),
                "pic": "",
                "night": "",
                "solo": "",
                "xc": "",
                "actualInstrument": flight.get("actualInstrument") or "",
                "simulatedInstrument": flight.get("simulatedInstrument") or "",
                "remarks": flight.get("remarks") or "",
                "flags": list(dict.fromkeys(flags)),
                "model": flight.get("model") or "",
            }
        )

    flag_short_aircraft_ids(exported)
    flag_landing_total(exported, right_totals.get("landings") or left_totals.get("landings") or "")

    model = rec_model_path()
    draft = {
        "source": "ocr",
        "engine": "rapidocr-en-ppocrv5" if model else "rapidocr",
        "module": "ocr_logbook.py",
        "year": year,
        "pages": [left_path.name, right_path.name],
        "pageTotals": {
            "hours": left_totals.get("hours") or "",
            "dual": right_totals.get("dual") or "",
            "landings": right_totals.get("landings") or left_totals.get("landings") or "",
        },
        "aircraft": aircraft_from_flights(exported),
        "flights": exported,
        "raw": {"left": left_raw, "right": right_raw},
        "layout": page_layout(),
    }
    OUTPUT_DIR.mkdir(exist_ok=True)
    DRAFT_PATH.write_text(json.dumps(draft, indent=2), encoding="utf-8")
    set_progress(100, f"Parsed {len(exported)} flight rows", len(exported), len(exported), running=False)
    return draft


if __name__ == "__main__":
    print(json.dumps(run_ocr(), indent=2))

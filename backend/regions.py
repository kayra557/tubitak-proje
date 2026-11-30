"""İzlenen bölgeler: Türkiye geneli, 81 il ve üç tarım havzası.

Bütün Türkiye ~10 km'lik kare bir ızgaraya bölünür (0.1°). Her karenin merkezi hangi ilin
sınırları içindeyse o ile aittir. Bölgeler bu karelerin alt kümeleridir; böylece uydu verisi
Earth Engine'den yalnızca bir kez (Türkiye ızgarası için) çekilir, il ve havza sonuçları
aynı veriden hesaplanır.
"""
from __future__ import annotations

import json
import math
from functools import lru_cache

from . import analysis
from .config import BASINS, GRID_STEP, PROVINCES_FILE

COUNTRY_ID = "tr"
DEFAULT_REGION = "tr"


def _rings(geometry: dict) -> list[list]:
    """Bir Polygon/MultiPolygon'un dış halkaları (delikler ihmal edilir)."""
    if geometry["type"] == "Polygon":
        return [geometry["coordinates"][0]]
    return [poly[0] for poly in geometry["coordinates"]]


def _bbox(rings) -> list[float]:
    xs = [p[0] for r in rings for p in r]
    ys = [p[1] for r in rings for p in r]
    return [min(xs), min(ys), max(xs), max(ys)]


def _ring_area(ring) -> float:
    return abs(sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(ring, ring[1:] + ring[:1]))) / 2


def _label_point(rings, cells) -> list[float]:
    """Etiket noktası: en büyük parçanın ağırlık merkezi; dışarıda kalıyorsa ilin bir karesi."""
    ring = max(rings, key=_ring_area)
    a = cx = cy = 0.0
    for (x0, y0), (x1, y1) in zip(ring, ring[1:] + ring[:1]):
        c = x0 * y1 - x1 * y0
        a += c
        cx += (x0 + x1) * c
        cy += (y0 + y1) * c
    if a:
        cx, cy = cx / (3 * a), cy / (3 * a)
        if analysis.point_in_polygon(cx, cy, ring):
            return [round(cx, 4), round(cy, 4)]
    if cells:
        mx = sum(c["lon"] for c in cells) / len(cells)
        my = sum(c["lat"] for c in cells) / len(cells)
        best = min(cells, key=lambda c: (c["lon"] - mx) ** 2 + (c["lat"] - my) ** 2)
        return [best["lon"], best["lat"]]
    return [round((ring[0][0]), 4), round(ring[0][1], 4)]


@lru_cache(maxsize=1)
def provinces() -> list[dict]:
    fc = json.loads(PROVINCES_FILE.read_text(encoding="utf-8"))
    out = []
    for f in fc["features"]:
        rings = _rings(f["geometry"])
        out.append({**f["properties"], "rings": rings, "bbox": _bbox(rings), "geometry": f["geometry"]})
    return out


def provinces_geojson() -> dict:
    fc = json.loads(PROVINCES_FILE.read_text(encoding="utf-8"))
    return fc


def _province_at(lon: float, lat: float) -> str | None:
    for p in provinces():
        x0, y0, x1, y1 = p["bbox"]
        if x0 <= lon <= x1 and y0 <= lat <= y1 and any(
                analysis.point_in_polygon(lon, lat, r) for r in p["rings"]):
            return p["id"]
    return None


def cell_id(lon: float, lat: float) -> str:
    return f"{round(lon, 4)}_{round(lat, 4)}"


@lru_cache(maxsize=1)
def national_cells() -> tuple[dict, ...]:
    """Türkiye ızgarası: merkezi bir ilin içinde kalan bütün kareler (sıra sabittir)."""
    allb = [p["bbox"] for p in provinces()]
    i0 = math.floor(min(b[0] for b in allb) / GRID_STEP)
    i1 = math.ceil(max(b[2] for b in allb) / GRID_STEP)
    j0 = math.floor(min(b[1] for b in allb) / GRID_STEP)
    j1 = math.ceil(max(b[3] for b in allb) / GRID_STEP)
    cells = []
    for j in range(j0, j1):
        for i in range(i0, i1):
            lon, lat = round((i + 0.5) * GRID_STEP, 4), round((j + 0.5) * GRID_STEP, 4)
            il = _province_at(lon, lat)
            if il is None:
                continue
            x0, y0 = round(i * GRID_STEP, 4), round(j * GRID_STEP, 4)
            cells.append({"id": cell_id(lon, lat), "lon": lon, "lat": lat, "il": il,
                          "bbox": [x0, y0, round(x0 + GRID_STEP, 4), round(y0 + GRID_STEP, 4)]})
    return tuple(cells)


def grid_hash() -> str:
    import hashlib
    ids = ",".join(c["id"] + c["il"] for c in national_cells())
    return hashlib.sha1(f"{GRID_STEP}|{ids}".encode()).hexdigest()[:12]


def _zoom_for(bbox) -> int:
    span = max(bbox[2] - bbox[0], (bbox[3] - bbox[1]) * 1.3)
    for z, lim in ((6, 8), (7, 3.5), (8, 1.6), (9, 0.8)):
        if span > lim:
            return z
    return 10


@lru_cache(maxsize=1)
def registry() -> dict[str, dict]:
    """Bölge kimliği → {name, kind, bbox, peak_month, cells: national_cells içindeki sıra numaraları}."""
    cells = national_cells()
    regs: dict[str, dict] = {}
    allb = _bbox([r for p in provinces() for r in p["rings"]])
    regs[COUNTRY_ID] = {"id": COUNTRY_ID, "name": "Türkiye geneli", "kind": "ulke", "bbox": allb,
                        "peak_month": 5, "cells": list(range(len(cells)))}
    for rid, b in BASINS.items():
        idx = [k for k, c in enumerate(cells) if analysis.point_in_polygon(c["lon"], c["lat"], b["polygon"])]
        regs[rid] = {"id": rid, "name": b["name"], "kind": "havza", "bbox": _bbox([b["polygon"]]),
                     "peak_month": b["peak_month"], "polygon": b["polygon"], "cells": idx}
    for p in sorted(provinces(), key=lambda p: p["plate"]):
        idx = [k for k, c in enumerate(cells) if c["il"] == p["id"]]
        regs[p["id"]] = {"id": p["id"], "name": p["name"], "kind": "il", "plate": p["plate"],
                         "bbox": p["bbox"], "peak_month": 5, "cells": idx,
                         "label": _label_point(p["rings"], [cells[k] for k in idx])}
    for r in regs.values():
        r["zoom"] = _zoom_for(r["bbox"])
        r["center"] = [round((r["bbox"][1] + r["bbox"][3]) / 2, 4), round((r["bbox"][0] + r["bbox"][2]) / 2, 4)]
    return regs


def province_name(pid: str | None) -> str | None:
    r = registry().get(pid) if pid else None
    return r["name"] if r else None


def basin_at(lon: float, lat: float) -> str | None:
    for rid, b in BASINS.items():
        if analysis.point_in_polygon(lon, lat, b["polygon"]):
            return rid
    return None

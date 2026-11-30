"""Depodaki (data/store/tr.json) aylık NDVI değerlerinden çalışan veri kaynağı.

Analiz için Earth Engine'e bağlanmaz; bu yüzden hızlıdır ve internet olmadan da çalışır.
Bütün aylar için NDVI, VCI ve geçen yıla göre değişim tek seferde hesaplanıp bellekte tutulur;
Türkiye, il ve havza sonuçları bu dizilerden alınır.
"""
from __future__ import annotations

import math

from . import analysis, regions
from .config import GRID_STEP
from .sources_common import month_range
from .store import active_indices, complete_months, latest_key


class StoreSource:
    mode = "gee"
    label = "Google Earth Engine (Sentinel-2)"
    # Tıklanan nokta için kare (≈10 km) ortalaması döner, tek tarla değil
    point_scale = "cell"

    def __init__(self, st: dict | None):
        if not st:
            raise ValueError("Depoda veri yok")
        key = latest_key(st)
        if key is None:
            raise ValueError("Depoda tamamlanmış ay yok")
        self.st = st
        self.cells = st["cells"]
        self._latest = tuple(map(int, key.split("-")))
        self.keys = [f"{y}-{m:02d}" for y, m in month_range(self._latest)]
        done = set(complete_months(st))
        self.ndvi = {k: st["months"][k] for k in self.keys if k in done}
        self.active = active_indices(st)
        self.active_set = set(self.active)
        self._lattice = {(round(c["lon"] / GRID_STEP - 0.5), round(c["lat"] / GRID_STEP - 0.5)): i
                         for i, c in enumerate(self.cells)}
        self._by_id = {c["id"]: i for i, c in enumerate(self.cells)}
        self.vci = self._compute_vci()

    # ---- hazırlık -------------------------------------------------------------

    def _compute_vci(self) -> dict[str, list]:
        """Her ay ve kare için VCI: o ayın NDVI'si, aynı takvim ayının bütün yıllarıyla kıyaslanır."""
        out = {k: [None] * len(self.cells) for k in self.ndvi}
        for m in range(1, 13):
            keys = [k for k in self.ndvi if int(k[5:]) == m]
            if not keys:
                continue
            rows = [self.ndvi[k] for k in keys]
            for i in self.active:
                vals = [r[i] for r in rows]
                have = [v for v in vals if v is not None]
                if not have:
                    continue
                lo, hi = min(have), max(have)
                for k, v in zip(keys, vals):
                    if v is None:
                        continue
                    out[k][i] = 50.0 if hi - lo < 1e-6 else (v - lo) / (hi - lo) * 100
        return out

    # ---- temel erişim -----------------------------------------------------------

    def latest(self) -> tuple[int, int]:
        return self._latest

    def coverage(self) -> dict:
        have = len(self.ndvi)
        return {"months_have": have, "months_expected": len(self.keys), "complete": have >= len(self.keys)}

    def region_cells(self, region_id: str) -> list[int]:
        return [i for i in regions.registry()[region_id]["cells"] if i in self.active_set]

    def cell_at(self, lat: float, lon: float) -> int | None:
        # 1e-9: 37.6 / 0.1 = 375.999… gibi kayan nokta hatalarında sınırdaki nokta doğru kareye düşsün
        i = self._lattice.get((math.floor(lon / GRID_STEP + 1e-9), math.floor(lat / GRID_STEP + 1e-9)))
        return i if i in self.active_set else None

    def cell_by_id(self, cid: str) -> int | None:
        i = self._by_id.get(cid)
        return i if i in self.active_set else None

    def value(self, key: str, i: int) -> tuple[float | None, float | None, float | None]:
        """(NDVI, VCI, geçen yılın aynı ayına göre NDVI değişimi)"""
        row = self.ndvi.get(key)
        cur = row[i] if row else None
        v = self.vci[key][i] if row else None
        prev_row = self.ndvi.get(f"{int(key[:4]) - 1}{key[4:]}")
        prev = prev_row[i] if prev_row else None
        chg = cur - prev if cur is not None and prev is not None else None
        return cur, v, chg

    def cell_series(self, i: int) -> list[dict]:
        return [{"t": k, "ndvi": (self.ndvi[k][i] if k in self.ndvi else None)} for k in self.keys]

    # ---- veri kaynağı arayüzü ---------------------------------------------------

    def region_map(self, region_id: str, year: int, month: int) -> dict:
        key = f"{year}-{month:02d}"
        features = []
        for i in self.region_cells(region_id):
            cur, v, chg = self.value(key, i)
            cls = analysis.classify_vci(v)
            c = self.cells[i]
            cell = {"id": c["id"], "lon": c["lon"], "lat": c["lat"],
                    "bbox": [round(c["lon"] - GRID_STEP / 2, 4), round(c["lat"] - GRID_STEP / 2, 4),
                             round(c["lon"] + GRID_STEP / 2, 4), round(c["lat"] + GRID_STEP / 2, 4)]}
            features.append(analysis.cell_feature(cell, {
                "il": regions.province_name(c["il"]),
                "ndvi": round(cur, 3) if cur is not None else None,
                "vci": round(v, 1) if v is not None else None,
                "ndvi_change": round(chg, 3) if chg is not None else None,
                "crop_fraction": round(c.get("crop") or 0, 2),
                "class": cls["key"], "class_label": cls["label"], "color": cls["color"],
            }))
        return {"type": "FeatureCollection", "features": features}

    def region_monthly(self, region_id: str) -> list[dict]:
        """Bölgenin aylık ortalama NDVI'si (kareler tarım alanı oranıyla ağırlıklı)."""
        idx = self.region_cells(region_id)
        out = []
        for k in self.keys:
            row = self.ndvi.get(k)
            num = den = 0.0
            if row:
                for i in idx:
                    if row[i] is not None:
                        w = self.cells[i]["crop"]
                        num += row[i] * w
                        den += w
            out.append({"t": k, "ndvi": round(num / den, 4) if den else None})
        return out

    def region_classes(self, region_id: str, key: str) -> dict:
        """Bölgedeki karelerin o ayki VCI sınıf dağılımı ve ortalamaları."""
        feats = [{"properties": {"class": analysis.classify_vci(v)["key"], "ndvi": n, "vci": v}}
                 for n, v, _ in (self.value(key, i) for i in self.region_cells(region_id))]
        return analysis.summarize_cells(feats)

    def point_monthly(self, lat: float, lon: float) -> list[dict]:
        i = self.cell_at(lat, lon)
        return self.cell_series(i) if i is not None else []

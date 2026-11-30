"""Veri kaynağını seçer ve ham NDVI verisinden analiz sonuçları üretir."""
from __future__ import annotations

import logging
import threading
from collections import defaultdict

from . import analysis, places, regions
from .config import DATA_MODE
from .demo_source import DemoSource

log = logging.getLogger(__name__)
_source = None
_lock = threading.Lock()  # aynı anda gelen istekler veriyi birden çok kez hazırlamasın
NEAR_PLACE_KM = 25


def real_source():
    """data/store/tr.json içinde gerçek (Earth Engine) uydu verisi varsa onu döner, yoksa None."""
    from . import store
    from .store_source import StoreSource

    st = store.load_current()
    if st and st["source"] == "gee":
        try:
            return StoreSource(st)
        except ValueError as exc:
            log.warning("Kayıtlı veri kullanılamadı: %s", exc)
    return None


def source():
    """Veri kaynağı (DATA_MODE): auto → kayıtlı gerçek veri, yoksa demo; store → yalnızca gerçek; demo → yapay."""
    global _source
    if _source is not None:
        return _source
    with _lock:
        if _source is not None:
            return _source
        if DATA_MODE in ("auto", "store"):
            _source = real_source()
            if _source is None and DATA_MODE == "store":
                raise RuntimeError("data/store içinde kullanılabilir gerçek veri yok")
        if _source is None:
            _source = DemoSource()
    return _source


def set_source(src) -> None:
    global _source
    _source = src


def status() -> dict:
    src = source()
    y, m = src.latest()
    return {"mode": src.mode, "label": src.label, "latest": {"year": y, "month": m},
            "point_scale": src.point_scale, "coverage": src.coverage()}


def region_map(region_id: str, year: int, month: int) -> dict:
    data = source().region_map(region_id, year, month)
    return {**data, "summary": analysis.summarize_cells(data["features"]),
            "region": region_id, "year": year, "month": month}


def drought_history(region_id: str) -> dict[int, list[dict]]:
    """Her takvim ayı için yıllara göre kurak (VCI < 35) tarım alanı oranı."""
    src = source()
    out: dict[int, list[dict]] = {}
    for m in range(1, 13):
        rows = []
        for key in src.keys:
            if int(key[5:]) != m:
                continue
            s = src.region_classes(region_id, key)
            rows.append({"year": int(key[:4]), "drought_percent": s["drought_percent"],
                         "mean_vci": s["mean_vci"], "mean_ndvi": s["mean_ndvi"]})
        out[m] = rows
    return out


def _analyze_series(series: list[dict], peak_month: int) -> dict:
    """Aylık NDVI serisinden yıllık büyüme mevsimi ortalaması, eğilim ve klimatoloji."""
    from .sources_common import season_months

    by_month = defaultdict(list)
    by_year = defaultdict(dict)
    for row in series:
        y, m = map(int, row["t"].split("-"))
        by_year[y][m] = row["ndvi"]
        if row["ndvi"] is not None:
            by_month[m].append(row["ndvi"])
    clim = [round(sum(v) / len(v), 4) if v else None for v in (by_month[m] for m in range(1, 13))]
    pheno = analysis.phenology(clim)
    peak = pheno["peak_month"] if pheno else peak_month
    smonths = season_months(peak)

    yearly = []
    for y in sorted(by_year):
        vals = [by_year[y].get(m) for m in smonths]
        # Zirve Ocak/Aralık'a denk gelirse mevsim yıl sınırını aşabilir; basitlik için aynı yıl alınır
        if all(v is not None for v in vals):
            yearly.append({"year": y, "season_ndvi": round(sum(vals) / len(vals), 4)})
    trend = analysis.linear_trend([r["year"] for r in yearly], [r["season_ndvi"] for r in yearly])
    if trend:
        trend = {k: round(v, 5) for k, v in trend.items()}
    return {"monthly": series, "climatology": clim, "phenology": pheno,
            "season_months": smonths, "yearly": yearly, "trend": trend}


def region_timeseries(region_id: str) -> dict:
    reg = regions.registry()[region_id]
    return {"region": region_id, **_analyze_series(source().region_monthly(region_id), reg["peak_month"])}


def point_report(lat: float, lon: float) -> dict:
    """Tıklanan noktayı içeren karenin (≈10 km) 2017'den bugüne raporu."""
    src = source()
    i = src.cell_at(lat, lon)
    series = src.cell_series(i) if i is not None else []
    basin = regions.basin_at(lon, lat)
    peak = regions.registry()[basin]["peak_month"] if basin else 5
    res = _analyze_series(series, peak)
    # Son ayın VCI'si: aynı ayın tüm yıllarıyla kıyas
    last = next((r for r in reversed(series) if r["ndvi"] is not None), None)
    current = None
    if last:
        y, m = map(int, last["t"].split("-"))
        same_month = [r["ndvi"] for r in series if int(r["t"][5:]) == m]
        v = analysis.vci(last["ndvi"], same_month)
        cls = analysis.classify_vci(v)
        prev = next((r["ndvi"] for r in series if r["t"] == f"{y - 1}-{m:02d}"), None)
        current = {"t": last["t"], "ndvi": last["ndvi"], "vci": round(v, 1) if v is not None else None,
                   "class": cls["key"], "class_label": cls["label"], "color": cls["color"],
                   "ndvi_change": round(last["ndvi"] - prev, 3) if prev is not None else None}
        res["advice"] = analysis.farmer_advice(v, res["trend"], res["phenology"], m)
    cell = src.cells[i] if i is not None else None
    il_id = cell["il"] if cell else regions._province_at(lon, lat)
    near = places.nearest(lat, lon)
    return {"lat": lat, "lon": lon, "cell": cell["id"] if cell else None, "region": basin,
            "il": regions.province_name(il_id), "il_id": il_id,
            "near": near if near["distance_km"] <= NEAR_PLACE_KM else None,
            "current": current, **res}

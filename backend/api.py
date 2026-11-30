"""Sitenin okuduğu veri dosyaları (api/...json).

Aynı içerik hem statik sitede dosya olarak (scripts/build_site.py) hem de yerel Flask
sunucusunda (backend/app.py) aynı adreslerden sunulur; ön yüz ikisinde de aynı kodla çalışır.

Veri Türkiye ızgarasının tarım karelerine göre sıkıştırılmıştır:
    api/cells.json            karelerin kimliği, konumu, ili, tarım oranı (sıra sabit)
    api/grid/YYYY-MM.json     o ay her kare için NDVI, VCI, geçen yıla göre değişim (aynı sırayla)
    api/regions.json          Türkiye, 3 havza ve 81 il; her birinin kare sıra numaraları
    api/timeseries/<id>.json  bölgenin aylık NDVI serisi, eğilim, bitki takvimi
    api/drought-history/<id>.json   her ay için yıllara göre kurak alan oranı
    api/cell/<kare>.json      tek karenin 2017'den bugüne raporu ve öneriler
"""
from __future__ import annotations

from . import places, regions, service


def _r(v, n):
    return None if v is None else (round(v) if n == 0 else round(v, n))


def cells() -> dict:
    src = service.source()
    return {"step": regions.GRID_STEP,
            "cells": [[c["id"], c["lon"], c["lat"], c["il"], round(c["crop"], 2)]
                      for c in (src.cells[i] for i in src.active)]}


def grid(key: str) -> dict:
    src = service.source()
    nd, vc, ch = [], [], []
    for i in src.active:
        n, v, c = src.value(key, i)
        nd.append(_r(n, 3))
        vc.append(_r(v, 0))
        ch.append(_r(c, 3))
    return {"t": key, "ndvi": nd, "vci": vc, "chg": ch}


def regions_list() -> list[dict]:
    src = service.source()
    pos = {i: k for k, i in enumerate(src.active)}
    out = []
    reg = regions.registry()
    order = ([reg[regions.COUNTRY_ID]] + [r for r in reg.values() if r["kind"] == "havza"]
             + sorted((r for r in reg.values() if r["kind"] == "il"), key=lambda r: r["name"].replace("İ", "I")))
    for r in order:
        item = {k: r[k] for k in ("id", "name", "kind", "bbox", "center", "zoom", "peak_month") if k in r}
        for k in ("plate", "label", "polygon"):
            if k in r:
                item[k] = r[k]
        item["cells"] = [pos[i] for i in r["cells"] if i in pos]
        out.append(item)
    return out


def timeseries(rid: str) -> dict:
    return service.region_timeseries(rid)


def drought_history(rid: str) -> dict:
    return {str(m): rows for m, rows in service.drought_history(rid).items()}


def cell_report(cid: str) -> dict | None:
    src = service.source()
    i = src.cell_by_id(cid)
    if i is None:
        return None
    c = src.cells[i]
    return service.point_report(c["lat"], c["lon"])


def place_labels() -> list[dict]:
    """İlçe etiketleri (il adları sınır dosyasından çizilir)."""
    return [p for p in places.as_json() if p["type"] == "ilce"]


def month_keys() -> list[str]:
    return list(service.source().keys)


def resolve(path: str):
    """'api/...' adresinin içeriği; bilinmeyen adres için KeyError."""
    p = path.removeprefix("api/")
    if p == "cells.json":
        return cells()
    if p == "regions.json":
        return regions_list()
    if p == "places.json":
        return place_labels()
    if p == "provinces.geojson":
        return regions.provinces_geojson()
    name, _, rest = p.partition("/")
    rest = rest.removesuffix(".json")
    if name == "grid" and rest in service.source().keys:
        return grid(rest)
    if name in ("timeseries", "drought-history") and rest in regions.registry():
        return timeseries(rest) if name == "timeseries" else drought_history(rest)
    if name == "cell":
        rep = cell_report(rest)
        if rep is not None:
            return rep
    raise KeyError(path)

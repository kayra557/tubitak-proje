"""Statik siteyi üretir (GitHub Pages gibi sunucusuz yerlerde 7/24 yayın için).

Tüm haritalar, grafikler ve kare raporları önceden hesaplanıp JSON dosyası olarak yazılır
(içerik: backend/api.py); site açılırken hiçbir hesaplama veya Earth Engine sorgusu yapılmaz.

    python -m scripts.build_site               # data/store'daki gerçek veriyle (yoksa demo)
    python -m scripts.build_site --demo        # yapay veriyle
    python -m scripts.build_site --require-real   # gerçek veri yoksa siteyi üretmez (çıkış kodu 3)
"""
import argparse
import datetime as dt
import json
import logging
import os
import shutil
from pathlib import Path

import sys

from backend import api, regions, service, store
from backend.config import BASINS, GEE_KEY_FILE, ROOT
from backend.demo_source import DemoSource

log = logging.getLogger("build_site")


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


class NoRealData(Exception):
    pass


def pick_source(force_demo: bool, require_real: bool = False):
    if not force_demo:
        src = service.real_source()
        if src is not None:
            return src
        if require_real:
            raise NoRealData("data/store/tr.json içinde gerçek uydu verisi yok")
        log.warning("data/store'da gerçek uydu verisi yok; demo veriyle üretiliyor.")
    return DemoSource()


def copy_frontend(out: Path) -> None:
    shutil.copytree(ROOT / "frontend" / "static", out / "static", dirs_exist_ok=True)
    html = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
    html = html.replace('<script src="static/app.js"></script>',
                        '<script>window.KG_STATIC = true;</script>\n<script src="static/app.js"></script>')
    if "KG_STATIC" not in html:
        raise RuntimeError("index.html içinde app.js etiketi bulunamadı")
    (out / "index.html").write_text(html, encoding="utf-8")
    (out / ".nojekyll").write_text("", encoding="utf-8")


def build_rasters(src, api: Path) -> dict:
    """Son ayın 10 m'den üretilmiş NDVI/VCI görüntüleri (yalnızca GEE anahtarı varsa)."""
    if src.mode != "gee" or not GEE_KEY_FILE:
        return {}
    try:
        from backend.gee_source import GEESource
        gee = GEESource()
    except Exception as exc:
        log.warning("Raster görüntüleri atlandı (GEE bağlanamadı): %s", exc)
        return {}
    y, m = src.latest()
    out = {}
    for rid in BASINS:  # 10 m görüntü yalnızca öne çıkan havzalar için
        try:
            t = gee.raster_thumbs(rid, y, m)
        except Exception as exc:
            log.warning("[%s] raster görüntüsü alınamadı: %s", rid, exc)
            continue
        for name in ("ndvi", "vci"):
            (api / "raster").mkdir(parents=True, exist_ok=True)
            (api / "raster" / f"{rid}-{name}.png").write_bytes(t[name])
        out[rid] = {"period": f"{y}-{m:02d}", "bounds": t["bounds"],
                    "ndvi": f"api/raster/{rid}-ndvi.png", "vci": f"api/raster/{rid}-vci.png"}
    return out


def build(out: Path, force_demo: bool = False, with_raster: bool = True, require_real: bool = False) -> dict:
    src = pick_source(force_demo, require_real)
    service.set_source(src)
    if out.exists():
        shutil.rmtree(out)
    copy_frontend(out)

    def put(path: str, obj=None):
        write_json(out / path, api.resolve(path) if obj is None else obj)

    put("api/cells.json")
    put("api/regions.json")
    put("api/places.json")
    put("api/provinces.geojson")
    for key in api.month_keys():
        put(f"api/grid/{key}.json")
    reg = regions.registry()
    log.info("%d bölge için grafikler…", len(reg))
    for rid in reg:
        put(f"api/timeseries/{rid}.json")
        put(f"api/drought-history/{rid}.json")
    log.info("%d kare raporu…", len(src.active))
    for i in src.active:
        cid = src.cells[i]["id"]
        put(f"api/cell/{cid}.json", api.cell_report(cid))

    alerts_state = store.STORE_DIR / "alerts_state.json"
    public = json.loads(alerts_state.read_text(encoding="utf-8"))["public"] if alerts_state.exists() else []
    put("api/alerts.json", public if src.mode == "gee" else [])

    status = service.status()
    status.update({
        "static": True,
        "built_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes"),
        "subscribe_form_url": os.environ.get("ABONE_FORM_URL") or None,
        "raster": build_rasters(src, out / "api") if with_raster else {},
    })
    put("api/status.json", status)
    stats = {"months": len(api.month_keys()), "regions": len(reg), "cells": len(src.active), "mode": src.mode}
    log.info("Site hazır: %s (%d ay, %d bölge, %d kare, mod: %s)", out, stats["months"], stats["regions"],
             stats["cells"], src.mode)
    return stats


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "_site"))
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--no-raster", action="store_true")
    ap.add_argument("--require-real", action="store_true",
                    help="gerçek uydu verisi yoksa site üretme (yayındaki site demo veriyle değişmesin)")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        build(Path(a.out), a.demo, not a.no_raster, a.require_real)
    except NoRealData as exc:
        log.warning("Site üretilmedi: %s", exc)
        sys.exit(3)


if __name__ == "__main__":
    main()

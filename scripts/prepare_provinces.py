"""81 ilin sınırlarını sadeleştirip data/provinces.geojson olarak kaydeder (bir kez çalıştırılır).

Kaynak: geoBoundaries (gbOpen, TUR ADM1, sadeleştirilmiş) – verisi OpenStreetMap katkıcılarından,
lisans CC BY-SA 2.0. Bu dosyadan türetilen data/provinces.geojson da aynı lisanstadır.

    pip install shapely
    python -m scripts.prepare_provinces geoBoundaries-TUR-ADM1_simplified.geojson

Kaynak dosya:
https://github.com/wmgeolab/geoBoundaries/tree/main/releaseData/gbOpen/TUR/ADM1
"""
import argparse
import json

from shapely.geometry import mapping, shape

from backend.config import DATA_DIR

TOLERANCE = 0.008  # derece (~800 m); haritada il sınırı çizmek ve kareleri ile atamak için yeterli


def _round(obj, n=4):
    if isinstance(obj, float):
        return round(obj, n)
    if isinstance(obj, (list, tuple)):
        return [_round(x, n) for x in obj]
    return obj


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("source")
    a = ap.parse_args()
    src = json.load(open(a.source, encoding="utf-8"))
    out = []
    for f in src["features"]:
        p = f["properties"]
        geom = shape(f["geometry"]).simplify(TOLERANCE, preserve_topology=True)
        code = int(p["shapeISO"].split("-")[1])  # TR-06 → 6 (plaka kodu)
        out.append({"type": "Feature",
                    "properties": {"id": f"il-{code:02d}", "name": p["shapeName"], "plate": code},
                    "geometry": _round(mapping(geom))})
    out.sort(key=lambda f: f["properties"]["plate"])
    fc = {"type": "FeatureCollection",
          "attribution": "İl sınırları: geoBoundaries (gbOpen TUR ADM1), © OpenStreetMap katkıcıları, CC BY-SA 2.0",
          "features": out}
    path = DATA_DIR / "provinces.geojson"
    path.write_text(json.dumps(fc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"{len(out)} il yazıldı: {path} ({path.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()

"""Google Earth Engine istemcisi: Sentinel-2 uydu verisinden NDVI çeker (gerçek veri).

Kullanılan veri setleri:
  * COPERNICUS/S2_SR_HARMONIZED – Sentinel-2 L2A yüzey yansıtımı (10 m, ~5 günde bir)
  * ESA/WorldCover/v200        – 10 m arazi örtüsü; sadece "tarım alanı" (sınıf 40) pikselleri analize girer

İşlem zinciri:
  1. Bölge + tarih aralığı için Sentinel-2 görüntüleri filtrelenir
  2. SCL (sahne sınıflandırma) bandıyla bulut, gölge, kar pikselleri maskelenir
  3. NDVI = (B8 - B4) / (B8 + B4) hesaplanır
  4. Ay içindeki tüm görüntülerin medyanı alınarak aylık kompozit üretilir
  5. Kompozit, Türkiye ızgarasının her karesindeki tarım piksellerinin ortalaması olarak kaydedilir
     (scripts/update_data.py); VCI ve diğer analizler bu kayıttan hesaplanır (backend/store_source.py)
"""
from __future__ import annotations

import json
import logging

from . import regions
from .config import FIRST_YEAR, GEE_KEY_FILE, GEE_PROJECT, GEE_SERVICE_ACCOUNT, GRID_STEP
from .sources_common import latest_month

log = logging.getLogger(__name__)

NDVI_PALETTE = ["#a50026", "#d73027", "#f46d43", "#fdae61", "#fee08b",
                "#d9ef8b", "#a6d96a", "#66bd63", "#1a9850", "#006837"]
VCI_PALETTE = ["#b2182b", "#ef8a62", "#fddb6d", "#a6d96a", "#1a9850"]


class GEESource:
    def __init__(self):
        import ee  # sadece GEE modunda gerekli

        self.ee = ee
        if GEE_KEY_FILE:
            # Servis hesabı anahtarı (JSON): e-posta ve proje kimliği dosyadan okunabilir
            key = json.loads(open(GEE_KEY_FILE, encoding="utf-8").read())
            account = GEE_SERVICE_ACCOUNT or key["client_email"]
            creds = ee.ServiceAccountCredentials(account, GEE_KEY_FILE)
            ee.Initialize(creds, project=GEE_PROJECT or key.get("project_id"))
        else:
            ee.Initialize(project=GEE_PROJECT)
        self.cropland = ee.ImageCollection("ESA/WorldCover/v200").first().select("Map").eq(40)
        # Bağlantıyı hemen doğrula
        ee.Number(1).getInfo()

    # ---- Earth Engine yapı taşları -------------------------------------------------

    def _ndvi_image(self, img):
        ee = self.ee
        scl = img.select("SCL")
        # 4 = bitki, 5 = çıplak toprak, 7 = sınıflandırılmamış; bulut/gölge/kar/su dışarıda
        clear = scl.eq(4).Or(scl.eq(5)).Or(scl.eq(7))
        return (img.normalizedDifference(["B8", "B4"]).rename("NDVI")
                .updateMask(clear).updateMask(self.cropland)
                .set("system:time_start", img.get("system:time_start")))

    def _monthly(self, geom, start):
        """`start` (ee.Date) ayının medyan NDVI kompoziti. Görüntü yoksa tamamen maskeli."""
        ee = self.ee
        col = (ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED")
               .filterBounds(geom)
               .filterDate(start, start.advance(1, "month"))
               .filter(ee.Filter.lt("CLOUDY_PIXEL_PERCENTAGE", 60))
               .map(self._ndvi_image))
        empty = ee.Image.constant(0).toFloat().rename("NDVI").updateMask(ee.Image(0))
        return ee.Image(ee.Algorithms.If(col.size().gt(0), col.median().toFloat(), empty))

    def _vci(self, geom, year: int, month: int):
        ee = self.ee
        last_y, last_m = latest_month()
        years = [y for y in range(FIRST_YEAR, last_y + 1) if (y, month) <= (last_y, last_m)]
        hist = ee.ImageCollection([self._monthly(geom, ee.Date.fromYMD(y, month, 1)) for y in years])
        cur = self._monthly(geom, ee.Date.fromYMD(year, month, 1))
        nmin, nmax = hist.min(), hist.max()
        vci = (cur.subtract(nmin).divide(nmax.subtract(nmin).max(0.01))
               .multiply(100).clamp(0, 100).rename("VCI"))
        return cur, vci

    def _region_geom(self, region_id):
        """Havza poligonu, il sınırı veya Türkiye'nin çevreleyen dikdörtgeni."""
        ee = self.ee
        reg = regions.registry()[region_id]
        if reg["kind"] == "havza":
            return ee.Geometry.Polygon([reg["polygon"]])
        if reg["kind"] == "il":
            p = next(p for p in regions.provinces() if p["id"] == region_id)
            return ee.Geometry(p["geometry"])
        return ee.Geometry.Rectangle(reg["bbox"])

    # ---- Depo (data/store) için toplu sorgular ---------------------------------------

    @staticmethod
    def _cell_bbox(c):
        h = GRID_STEP / 2
        return [c["lon"] - h, c["lat"] - h, c["lon"] + h, c["lat"] + h]

    def _cells_fc(self, cells):
        ee = self.ee
        return ee.FeatureCollection([ee.Feature(ee.Geometry.Rectangle(self._cell_bbox(c)), {"id": c["id"]})
                                     for c in cells])

    def _reduce_cells(self, img, cells, name, scale):
        stats = img.reduceRegions(collection=self._cells_fc(cells),
                                  reducer=self.ee.Reducer.mean().setOutputs([name]),
                                  scale=scale, tileScale=4)
        rows = stats.select(["id", name], None, False).getInfo()["features"]
        by_id = {r["properties"]["id"]: r["properties"].get(name) for r in rows}
        return [_r(by_id.get(c["id"]), 4) for c in cells]

    def crop_fractions(self, cells):
        """Her karede tarım alanı (ESA WorldCover sınıf 40) oranı."""
        return self._reduce_cells(self.cropland.toFloat(), cells, "crop", 100)

    def grid_month(self, year, month, cells):
        """Bir ayın medyan NDVI kompozitinin her karedeki ortalaması (sadece tarım pikselleri)."""
        boxes = [self._cell_bbox(c) for c in cells]
        geom = self.ee.Geometry.Rectangle([min(b[0] for b in boxes), min(b[1] for b in boxes),
                                           max(b[2] for b in boxes), max(b[3] for b in boxes)])
        img = self._monthly(geom, self.ee.Date.fromYMD(year, month, 1))
        return self._reduce_cells(img, cells, "NDVI", 200)

    def raster_thumbs(self, region_id, year, month, size=1400):
        """Son ayın NDVI ve VCI görüntülerini PNG olarak indirir (statik site için)."""
        import urllib.request

        geom = self._region_geom(region_id)
        cur, vci = self._vci(geom, year, month)
        base = {"region": geom, "dimensions": size, "format": "png", "crs": "EPSG:3857"}
        out = {}
        for name, img, vis in (("ndvi", cur, {"min": 0, "max": 0.8, "palette": NDVI_PALETTE}),
                               ("vci", vci, {"min": 0, "max": 100, "palette": VCI_PALETTE})):
            url = img.clip(geom).getThumbURL({**base, **vis})
            with urllib.request.urlopen(url, timeout=600) as resp:
                out[name] = resp.read()
        x0, y0, x1, y1 = regions.registry()[region_id]["bbox"]
        out["bounds"] = [[y0, x0], [y1, x1]]
        return out

    def export_geotiff(self, region_id: str, year: int, month: int, folder="TUBITAK_Kuraklik"):
        """NDVI + VCI rasterını QGIS'te açmak üzere Google Drive'a GeoTIFF olarak gönderir."""
        geom = self._region_geom(region_id)
        cur, vci = self._vci(geom, year, month)
        task = self.ee.batch.Export.image.toDrive(
            image=cur.addBands(vci).clip(geom), description=f"{region_id}_{year}_{month:02d}_ndvi_vci",
            folder=folder, region=geom, scale=30, crs="EPSG:4326", maxPixels=1e11)
        task.start()
        return task.id


def _r(v, n):
    return round(v, n) if isinstance(v, (int, float)) else None

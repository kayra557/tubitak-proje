"""Uydu verisi deposu: Türkiye ızgarasının her karesi için aylık NDVI değerleri.

`data/store/tr.json` dosyasında tutulur ve repoya kaydedilir. Böylece Google Earth Engine'e
her ay yalnızca yeni ay için sorgu gider; site ve bütün analizler bu dosyadan üretilir.

Dosya yapısı:
    {
      "region": "tr",
      "source": "gee" | "demo",
      "grid_step": 0.1,
      "grid_hash": "...",           # ızgara/il sınırları değişirse depo yeniden kurulur
      "cells": [{"id", "lon", "lat", "il", "crop"}],   # crop = tarım alanı oranı (0..1) veya null
      "months": {"2017-01": [kare sırasıyla NDVI veya null], ...},
      "partial": {"2017-01": [tamamlanan parça numaraları]},   # henüz bitmemiş aylar
      "updated_at": "..."
    }

Earth Engine sorguları kareleri `CHUNK` büyüklüğünde parçalara bölerek yapılır; bir ayın bütün
parçaları gelmeden o ay "tamamlanmış" sayılmaz.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from .config import DATA_DIR, GRID_STEP

STORE_DIR = DATA_DIR / "store"
STORE_ID = "tr"
# Tarım alanı oranı bunun altındaki kareler analize girmez
MIN_CROP = 0.05
# Bir Earth Engine sorgusundaki kare sayısı
CHUNK = 600


def path() -> Path:
    return STORE_DIR / f"{STORE_ID}.json"


def load() -> dict | None:
    p = path()
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def load_current() -> dict | None:
    """Izgarası güncel olan depo (yoksa None)."""
    from . import regions

    st = load()
    if st and st.get("grid_step") == GRID_STEP and st.get("grid_hash") == regions.grid_hash():
        return st
    return None


def new_store(source: str) -> dict:
    from . import regions

    cells = [{"id": c["id"], "lon": c["lon"], "lat": c["lat"], "il": c["il"], "crop": None}
             for c in regions.national_cells()]
    return {"region": STORE_ID, "source": source, "grid_step": GRID_STEP, "grid_hash": regions.grid_hash(),
            "cells": cells, "months": {}, "partial": {}, "updated_at": None}


def active_indices(st: dict) -> list[int]:
    return [i for i, c in enumerate(st["cells"]) if (c.get("crop") or 0) >= MIN_CROP]


def chunks(st: dict) -> list[list[int]]:
    act = active_indices(st)
    return [act[k:k + CHUNK] for k in range(0, len(act), CHUNK)]


def is_complete(st: dict, key: str) -> bool:
    return key in st["months"] and key not in st.get("partial", {})


def complete_months(st: dict) -> list[str]:
    return sorted(k for k in st["months"] if is_complete(st, k))


def set_chunk(st: dict, key: str, chunk_no: int, n_chunks: int, idx: list[int], values: list) -> None:
    """Bir ayın bir parçasının değerlerini yazar; bütün parçalar gelince ay tamamlanır.

    Tamamlanmış bir ay yeniden çekiliyorsa (geç gelen görüntüler) değerler güncellenir, ay tamam kalır.
    """
    was_complete = is_complete(st, key)
    row = st["months"].setdefault(key, [None] * len(st["cells"]))
    for i, v in zip(idx, values):
        row[i] = round(v, 4) if isinstance(v, (int, float)) else None
    if was_complete:
        return
    done = set(st.setdefault("partial", {}).get(key, [])) | {chunk_no}
    if len(done) >= n_chunks:
        st["partial"].pop(key, None)
    else:
        st["partial"][key] = sorted(done)


def set_month(st: dict, key: str, values: list) -> None:
    st["months"][key] = [round(v, 4) if isinstance(v, (int, float)) else None for v in values]
    st.setdefault("partial", {}).pop(key, None)


def save(st: dict) -> None:
    STORE_DIR.mkdir(parents=True, exist_ok=True)
    st["months"] = dict(sorted(st["months"].items()))
    st["updated_at"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    tmp = path().with_suffix(".tmp")
    # Okunabilir ama küçük: her ay bir satır
    lines = [f'{json.dumps(k)}: {json.dumps(v, separators=(",", ":"))}' for k, v in st["months"].items()]
    head = {k: v for k, v in st.items() if k != "months"}
    text = json.dumps(head, ensure_ascii=False, separators=(",", ":"))[:-1]
    text += ',\n"months": {\n' + ",\n".join(lines) + "\n}}\n"
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path())


def latest_key(st: dict) -> str | None:
    """Verisi tamamlanmış en son ay (YYYY-MM)."""
    keys = [k for k in complete_months(st) if any(x is not None for x in st["months"][k])]
    return max(keys) if keys else None

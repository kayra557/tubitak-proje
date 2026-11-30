"""Google Earth Engine'den Türkiye ızgarasının eksik aylarını çekip data/store/tr.json'a yazar.

İlk çalıştırmada 2017'den bugüne tüm aylar çekilir (uzun sürer, birkaç çalıştırmaya bölünebilir;
kaldığı yerden devam eder). Sonraki çalıştırmalarda yalnızca yeni ay ve geç gelen görüntüler
için son birkaç ay yenilenir.

    python -m scripts.update_data                    # varsayılan: en fazla 300 dakika
    python -m scripts.update_data --max-minutes 60
"""
import argparse
import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from backend import store
from backend.sources_common import latest_month, month_range

log = logging.getLogger("update_data")
SAVE_EVERY = 10  # bu kadar parça bittikçe dosyaya yaz (iş yarıda kesilse de emek kaybolmaz)


def _with_retry(fn, *args, tries=3):
    for attempt in range(1, tries + 1):
        try:
            return fn(*args)
        except Exception as exc:  # GEE zaman aşımı / kota hataları geçici olabilir
            if attempt == tries:
                raise
            wait = 30 * attempt
            log.warning("Hata, %d sn sonra tekrar denenecek: %s", wait, exc)
            time.sleep(wait)


def prepare_store(src) -> dict:
    """Depoyu açar; yoksa (veya ızgara değiştiyse) kurar ve karelerin tarım oranını hesaplar."""
    st = store.load_current()
    if not (st and st["source"] == "gee"):
        log.info("Yeni Türkiye deposu oluşturuluyor…")
        st = store.new_store("gee")
    missing = [i for i, c in enumerate(st["cells"]) if c.get("crop") is None]
    if missing:
        log.info("%d karenin tarım alanı oranı hesaplanıyor…", len(missing))
        for k in range(0, len(missing), store.CHUNK):
            part = missing[k:k + store.CHUNK]
            fr = _with_retry(src.crop_fractions, [st["cells"][i] for i in part])
            for i, f in zip(part, fr):
                st["cells"][i]["crop"] = f or 0.0
            store.save(st)
        log.info("Tarım karesi sayısı: %d / %d", len(store.active_indices(st)), len(st["cells"]))
    return st


def plan_tasks(st: dict, refresh: int) -> list[tuple[str, int]]:
    """Çekilecek (ay, parça) listesi: eksikler en yeni aydan eskiye, sonra yenilenecek son aylar."""
    wanted = [f"{y}-{m:02d}" for y, m in month_range(latest_month())]
    done = [k for k in store.complete_months(st) if k in wanted]
    again = set(done[-refresh:]) if refresh else set()
    n = len(store.chunks(st))
    tasks = []
    for key in reversed(wanted):
        if store.is_complete(st, key) and key not in again:
            continue
        have = set() if key in again else set(st.get("partial", {}).get(key, []))
        tasks += [(key, c) for c in range(n) if c not in have]
    return tasks


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-minutes", type=float, default=300)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--refresh", type=int, default=2, help="geç gelen görüntüler için yenilenecek son ay sayısı")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")

    from backend.gee_source import GEESource

    src = GEESource()
    deadline = time.monotonic() + a.max_minutes * 60
    st = prepare_store(src)
    chunks = store.chunks(st)
    tasks = plan_tasks(st, a.refresh)
    log.info("%d tarım karesi, %d parça; %d (ay, parça) çekilecek", len(store.active_indices(st)),
             len(chunks), len(tasks))
    done = skipped = since_save = 0

    def fetch(key, c):
        if time.monotonic() > deadline:
            return None
        y, m = map(int, key.split("-"))
        return _with_retry(src.grid_month, y, m, [st["cells"][i] for i in chunks[c]])

    try:
        with ThreadPoolExecutor(max_workers=a.workers) as ex:
            futures = {ex.submit(fetch, key, c): (key, c) for key, c in tasks}
            for fut in as_completed(futures):
                key, c = futures[fut]
                try:
                    values = fut.result()
                except Exception as exc:
                    log.error("%s parça %d alınamadı, sonraki çalıştırmada tekrar denenecek: %s", key, c, exc)
                    skipped += 1
                    continue
                if values is None:
                    skipped += 1  # süre doldu
                    continue
                store.set_chunk(st, key, c, len(chunks), chunks[c], values)
                done += 1
                since_save += 1
                if store.is_complete(st, key):
                    log.info("%s tamam", key)
                if since_save >= SAVE_EVERY:
                    store.save(st)
                    since_save = 0
    finally:
        store.save(st)
    log.info("Bitti: %d parça kaydedildi, %d parça sonraya kaldı. Tamamlanan ay: %d",
             done, skipped, len(store.complete_months(st)))


if __name__ == "__main__":
    main()

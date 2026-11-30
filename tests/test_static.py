import json

import pytest

from backend import analysis, service, store
from backend.demo_source import DemoSource
from backend.sheets import parse_rows
from backend.store_source import StoreSource


@pytest.fixture()
def tmp_store(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "STORE_DIR", tmp_path / "store")
    return tmp_path / "store"


@pytest.fixture()
def demo():
    src = DemoSource()
    service.set_source(src)
    yield src
    service.set_source(None)


def test_regions_cover_turkey():
    from backend import regions

    cells = regions.national_cells()
    reg = regions.registry()
    ils = [r for r in reg.values() if r["kind"] == "il"]
    assert len(ils) == 81 and sorted(r["plate"] for r in ils) == list(range(1, 82))
    # Her kare tam olarak bir ile aittir
    assert sum(len(r["cells"]) for r in ils) == len(cells) == len(reg["tr"]["cells"])
    assert reg["il-42"]["name"] == "Konya" and len(reg["konya"]["cells"]) > 400
    ankara = next(c for c in cells if c["il"] == "il-06")
    assert regions.province_name(ankara["il"]) == "Ankara"


def test_store_roundtrip(tmp_store):
    st = store.new_store("gee")
    for i, c in enumerate(st["cells"]):
        c["crop"] = 0.6 if i % 50 == 0 else 0.0
    chunks = store.chunks(st)
    assert len(chunks) == 1 and len(chunks[0]) == len(store.active_indices(st))
    store.set_chunk(st, "2020-05", 0, 2, chunks[0][:3], [0.123456, None, 0.5])
    assert not store.is_complete(st, "2020-05") and store.latest_key(st) is None
    store.set_chunk(st, "2020-05", 1, 2, chunks[0][3:5], [0.2, 0.3])
    assert store.is_complete(st, "2020-05")
    store.save(st)
    back = store.load_current()
    assert back["months"]["2020-05"][chunks[0][0]] == 0.1235
    assert store.latest_key(back) == "2020-05"
    # Tamamlanmış ay yeniden çekilirken tamam kalır, değerler güncellenir
    store.set_chunk(back, "2020-05", 0, 2, chunks[0][:1], [0.9])
    assert store.is_complete(back, "2020-05") and back["months"]["2020-05"][chunks[0][0]] == 0.9


def test_store_source_basics(demo):
    m = demo.region_map("il-42", 2021, 5)
    vcis = [f["properties"]["vci"] for f in m["features"] if f["properties"]["vci"] is not None]
    assert vcis and all(0 <= v <= 100 for v in vcis)
    assert {f["properties"]["il"] for f in m["features"]} == {"Konya"}
    assert demo.coverage()["complete"]
    assert demo.point_monthly(40.0, 25.0) == []  # Ege Denizi: izlenen alan dışında
    series = demo.region_monthly("menderes")
    assert series[-1]["t"] == "%d-%02d" % demo.latest() and series[-1]["ndvi"] is not None
    # Türkiye özeti illerin toplamıdır
    key = "2021-05"
    tr = demo.region_classes("tr", key)["cell_count"]
    assert tr == sum(demo.region_classes(r, key)["cell_count"] for r in
                     __import__("backend.regions", fromlist=["x"]).registry() if r.startswith("il-"))


def test_store_source_needs_complete_month(tmp_store):
    st = store.new_store("gee")
    with pytest.raises(ValueError):
        StoreSource(st)


def test_api_payloads_are_aligned(demo):
    from backend import api

    cells = api.cells()["cells"]
    key = api.month_keys()[-1]
    g = api.grid(key)
    assert len(g["ndvi"]) == len(cells)
    regs = api.regions_list()
    assert regs[0]["id"] == "tr" and len(regs[0]["cells"]) == len(cells)
    konya = next(r for r in regs if r["id"] == "il-42")
    assert {cells[k][3] for k in konya["cells"]} == {"il-42"}
    with pytest.raises(KeyError):
        api.resolve("api/yok.json")


def test_build_site_demo(tmp_path, demo):
    from scripts.build_site import build

    out = tmp_path / "site"
    res = build(out, force_demo=True, with_raster=False)
    assert res["mode"] == "demo" and res["months"] > 100 and res["regions"] == 85
    status = json.loads((out / "api/status.json").read_text(encoding="utf-8"))
    assert status["static"] and status["point_scale"] == "cell"
    assert "window.KG_STATIC = true" in (out / "index.html").read_text(encoding="utf-8")
    key = "%d-%02d" % (status["latest"]["year"], status["latest"]["month"])
    cells = json.loads((out / "api/cells.json").read_text(encoding="utf-8"))["cells"]
    g = json.loads((out / f"api/grid/{key}.json").read_text(encoding="utf-8"))
    k = next(i for i, v in enumerate(g["vci"]) if v is not None)
    cell = json.loads((out / f"api/cell/{cells[k][0]}.json").read_text(encoding="utf-8"))
    assert round(cell["current"]["vci"]) == g["vci"][k]
    for f in ("static/app.js", "api/timeseries/il-42.json", "api/drought-history/tr.json", "api/provinces.geojson"):
        assert (out / f).exists(), f
    # Demo yayında uyarı listesi boş olmalı (gerçek uyarılar karışmasın)
    assert json.loads((out / "api/alerts.json").read_text(encoding="utf-8")) == []


def test_build_site_require_real(tmp_path, tmp_store):
    from scripts.build_site import NoRealData, build

    with pytest.raises(NoRealData):
        build(tmp_path / "site", require_real=True, with_raster=False)
    assert not (tmp_path / "site").exists()


def test_parse_form_rows():
    rows = [
        ["Zaman damgası", "Ad Soyad", "E-posta adresi", "Tarla adı", "Enlem", "Boylam", "Uyarı eşiği", "KVKK onayı"],
        ["1", "Ayşe Kaya", "a@x.com", "Ova", "37,85", "32.6", "35 – orta ve üzeri", "Evet"],
        ["2", "Onaysız", "b@x.com", "", "37.8", "32.6", "", ""],          # onay yok → atlanır
        ["3", "Yanlış", "c@x.com", "", "52.1", "13.4", "20", "Evet"],      # Türkiye dışı → atlanır
        ["4", "Eşiksiz", "", "", "38.5", "28.1", "", "Evet"],
    ]
    subs = parse_rows(rows)
    assert [s["name"] for s in subs] == ["Ayşe Kaya", "Eşiksiz"]
    assert subs[0]["lat"] == 37.85 and subs[0]["threshold"] == 35 and subs[0]["field_name"] == "Ova"
    assert subs[1]["email"] is None and subs[1]["threshold"] == 35.0


def test_send_alerts_once_per_period(demo, monkeypatch):
    from backend import analysis
    from scripts.send_alerts import process

    monkeypatch.setattr(analysis, "in_season", lambda m, p: True)  # mevsim içiymiş gibi
    sub = {"name": "Test", "email": "t@example.com", "lat": 37.6, "lon": 32.8, "field_name": None, "threshold": 99}
    sent = []
    state = {"sent": {}, "public": []}
    new = process([sub], state, send=lambda to, subj, body: sent.append(subj) or True)
    assert len(new) == 1
    assert sent[0].endswith("aboneliğiniz alındı") and sent[1].startswith("Kuraklık uyarısı")
    assert "t@example.com" not in json.dumps(state) and "Test" not in json.dumps(state["public"])
    sent.clear()
    assert process([sub], state, send=lambda *a: sent.append(a) or True) == []  # aynı dönem: tekrar gönderilmez
    assert sent == []  # hoş geldin de tekrar gitmez

    def boom(*a):
        raise OSError("smtp kapalı")
    state2 = {"sent": {}, "public": []}
    assert process([sub], state2, send=boom) == []
    assert state2["sent"] == {} and state2["welcomed"] == []  # hata → sonra tekrar denenir
    state3 = {"sent": {}, "public": []}
    process([sub], state3, send=lambda *a: False)  # SMTP ayarı yok
    assert state3["welcomed"] == []


def test_no_drought_alert_outside_growing_season(demo, monkeypatch):
    from backend import analysis
    from scripts.send_alerts import process

    monkeypatch.setattr(analysis, "in_season", lambda m, p: False)  # hasat sonrası
    sub = {"name": "Test", "email": "t@example.com", "lat": 37.6, "lon": 32.8, "field_name": "Ova", "threshold": 99}
    bodies = []
    state = {"sent": {}, "public": []}
    assert process([sub], state, send=lambda to, subj, body: bodies.append(body) or True) == []
    assert len(bodies) == 1 and "aboneliğiniz alındı" in bodies[0] and "Ova" in bodies[0]


def test_in_season():
    from backend.analysis import in_season, season_label

    assert [m for m in range(1, 13) if in_season(m, 5)] == [3, 4, 5, 6]
    assert [m for m in range(1, 13) if in_season(m, 1)] == [1, 2, 11, 12]
    assert season_label(5) == "Mart–Haziran"


class FakeGEE:
    """Sahte Earth Engine: her 40. karede tarım var; istenen (ay, ilk kare) çağrısı hata verir."""
    fail = None
    calls: list = []

    def crop_fractions(self, cells):
        return [0.6 if c["id"].endswith("5") and hash(c["id"]) % 40 == 0 else 0.0 for c in cells]

    def grid_month(self, y, m, cells):
        FakeGEE.calls.append((y, m))
        if (y, m) == FakeGEE.fail:
            raise RuntimeError("Computation timed out")
        return [0.2 + m / 100] * len(cells)


def _fake_gee(monkeypatch):
    import backend.gee_source as gs
    from scripts import update_data

    FakeGEE.calls = []
    monkeypatch.setattr(gs, "GEESource", FakeGEE)
    monkeypatch.setattr(update_data, "_with_retry", lambda fn, *a, **k: fn(*a))
    monkeypatch.setattr(store, "CHUNK", 100000)  # testte tek parça
    return update_data


def test_update_data_with_fake_gee(tmp_store, monkeypatch):
    """Sahte bir Earth Engine ile aylık güncelleme döngüsü: eksik aylar çekilir, hata veren ay sonraya kalır."""
    update_data = _fake_gee(monkeypatch)
    FakeGEE.fail = (2019, 7)
    monkeypatch.setattr("sys.argv", ["update_data", "--workers", "2"])
    update_data.main()
    st = store.load_current()
    assert store.active_indices(st)
    assert not store.is_complete(st, "2019-07") and store.is_complete(st, "2019-06")
    n = len(store.complete_months(st))
    # İkinci çalıştırma: sadece eksik ay + son 2 ay yenilenir
    FakeGEE.calls = []
    FakeGEE.fail = None
    update_data.main()
    assert len(FakeGEE.calls) == 3 and (2019, 7) in FakeGEE.calls
    assert len(store.complete_months(store.load_current())) == n + 1


def test_update_data_time_limit_fetches_newest_first(tmp_store, monkeypatch):
    """Süre erken biterse en güncel aylar hazır olmalı (site eski veriyle kalmasın)."""
    import itertools

    from backend.sources_common import latest_month

    update_data = _fake_gee(monkeypatch)
    FakeGEE.fail = None
    clock = itertools.count(0, 60)  # her çağrıda 1 dakika geçmiş gibi
    monkeypatch.setattr(update_data.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr("sys.argv", ["update_data", "--max-minutes", "5", "--workers", "1"])
    update_data.main()
    st = store.load_current()
    done = store.complete_months(st)
    assert "%d-%02d" % latest_month() in done and len(done) <= 5

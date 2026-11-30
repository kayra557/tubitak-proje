import os

import pytest

os.environ["DATA_MODE"] = "demo"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    from backend import config, service
    from backend.demo_source import DemoSource
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "test.db")
    # Repoda gerçek veri (data/store) olsa bile testler yapay veriyle çalışsın
    service.set_source(DemoSource())
    from backend.app import app
    yield app.test_client()
    service.set_source(None)


def test_status_and_regions(client):
    st = client.get("/api/status.json").json
    assert st["mode"] == "demo" and st["static"] is False
    regs = client.get("/api/regions.json").json
    kinds = {}
    for r in regs:
        kinds.setdefault(r["kind"], []).append(r["id"])
    assert kinds["ulke"] == ["tr"] and len(kinds["il"]) == 81
    assert set(kinds["havza"]) == {"konya", "gediz", "menderes"}


def test_grid_and_cell(client):
    st = client.get("/api/status.json").json
    key = "%d-%02d" % (st["latest"]["year"], st["latest"]["month"])
    cells = client.get("/api/cells.json").json["cells"]
    g = client.get(f"/api/grid/{key}.json").json
    assert len(g["vci"]) == len(g["ndvi"]) == len(cells)
    rep = client.get(f"/api/cell/{cells[0][0]}.json").json
    assert rep["cell"] == cells[0][0] and rep["il"] and rep["monthly"]
    assert client.get("/api/grid/2099-01.json").status_code == 404
    assert client.get("/api/cell/yok.json").status_code == 404
    assert client.get("/api/timeseries/il-42.json").json["region"] == "il-42"
    dh = client.get("/api/drought-history/tr.json").json
    assert set(dh) == {str(m) for m in range(1, 13)}


def test_subscription_and_alert_flow(client, monkeypatch):
    from backend import analysis
    monkeypatch.setattr(analysis, "in_season", lambda m, p: True)
    r = client.post("/api/subscriptions", json={"name": "Test Çiftçi", "email": "t@example.com",
                                                "lat": 37.6, "lon": 32.8, "threshold": 80})
    assert r.status_code == 201
    assert client.get("/api/subscriptions").json[0]["email"].startswith("t***@")
    first = client.post("/api/alerts/check").json
    assert len(first["new_alerts"]) == 1
    # Aynı dönem için ikinci kez uyarı üretilmez
    assert client.post("/api/alerts/check").json["new_alerts"] == []
    assert client.get("/api/alerts.json").json[0]["delivered"] == "site"
    sid = r.json["id"]
    assert client.delete(f"/api/subscriptions/{sid}").json["deleted"]
    assert client.post("/api/subscriptions", json={"name": "", "lat": 37, "lon": 32}).status_code == 400

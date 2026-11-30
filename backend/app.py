"""Flask web sunucusu: API + statik site.

Çalıştırma:  python -m backend.app   →  http://localhost:5000
"""
from __future__ import annotations

import json
import logging
import os

from flask import Flask, Response, jsonify, request, send_from_directory

from . import alerts, api, service
from .config import ROOT

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
app = Flask(__name__, static_folder=str(ROOT / "frontend" / "static"), static_url_path="/static")
_cache: dict[str, object] = {}


class BadRequest(Exception):
    pass


@app.errorhandler(BadRequest)
def _bad_request(exc):
    return jsonify({"error": str(exc)}), 400


def _latlon(src):
    try:
        lat, lon = float(src.get("lat")), float(src.get("lon"))
    except (TypeError, ValueError):
        raise BadRequest("Geçerli enlem/boylam gerekli")
    # Türkiye ve yakın çevresi
    if not (35 <= lat <= 43 and 25 <= lon <= 45):
        raise BadRequest("Konum Türkiye sınırları dışında")
    return round(lat, 5), round(lon, 5)


@app.get("/")
def index():
    return send_from_directory(ROOT / "frontend", "index.html")


@app.get("/api/status.json")
def api_status():
    # Yerel sunucuda abonelik formu yerine sitedeki form ve SQLite kullanılır
    return jsonify({**service.status(), "static": False, "subscribe_form_url": None, "raster": {}})


@app.get("/api/alerts.json")
def api_alerts():
    return jsonify(alerts.list_alerts())


@app.get("/api/<path:path>")
def api_data(path):
    """Statik sitedeki api/... dosyalarının aynısı (bkz. backend/api.py)."""
    key = "api/" + path
    if key not in _cache:
        try:
            _cache[key] = api.resolve(key)
        except KeyError:
            return jsonify({"error": "Bulunamadı"}), 404
    data = _cache[key]
    mimetype = "application/geo+json" if path.endswith(".geojson") else "application/json"
    return Response(json.dumps(data, ensure_ascii=False, separators=(",", ":")), mimetype=mimetype)


@app.get("/api/subscriptions")
def api_subscriptions():
    subs = alerts.list_subscriptions()
    # Kişisel veriyi herkese açık listede maskele
    for s in subs:
        if s.get("email"):
            user, _, dom = s["email"].partition("@")
            s["email"] = (user[:2] + "***@" + dom) if dom else "***"
    return jsonify(subs)


@app.post("/api/subscriptions")
def api_subscribe():
    body = request.get_json(silent=True) or {}
    name = (body.get("name") or "").strip()
    email = (body.get("email") or "").strip() or None
    if not name or len(name) > 80:
        raise BadRequest("Ad Soyad gerekli")
    if email and ("@" not in email or len(email) > 120):
        raise BadRequest("Geçerli bir e-posta girin")
    lat, lon = _latlon(body)
    try:
        threshold = float(body.get("threshold", 35))
    except (TypeError, ValueError):
        raise BadRequest("Eşik sayı olmalı")
    threshold = max(5.0, min(80.0, threshold))
    field = (body.get("field_name") or "").strip()[:80] or None
    return jsonify(alerts.add_subscription(name, email, lat, lon, field, threshold)), 201


@app.delete("/api/subscriptions/<int:sid>")
def api_unsubscribe(sid):
    return jsonify({"deleted": alerts.delete_subscription(sid)})


@app.post("/api/alerts/check")
def api_check_alerts():
    return jsonify(alerts.check_all())


def main():
    logging.getLogger(__name__).info("Uydu verisi hazırlanıyor…")
    src = service.source()  # ilk ziyaretçi beklemesin
    logging.getLogger(__name__).info("Hazır: %s, son ay %d-%02d", src.label, *src.latest())
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=os.environ.get("FLASK_DEBUG") == "1")


if __name__ == "__main__":
    main()

"""Google Formu ile abone olan çiftçilere kuraklık uyarısı gönderir (aylık, GitHub Actions'ta).

Gerekenler (ortam değişkenleri):
    ABONE_SHEET_ID  – form yanıt tablosunun kimliği (docs.google.com/spreadsheets/d/<KİMLİK>/...)
    GEE_KEY_FILE    – servis hesabı anahtarı (tabloyu okumak için de kullanılır)
    SMTP_*          – e-posta ayarları (yoksa e-posta gönderilmez, sadece sitedeki listeye yazılır)

Kişisel veri repoya yazılmaz: kime gönderildiği yalnızca tek yönlü özet (hash) olarak saklanır,
sitede gösterilen uyarı listesinde isim/e-posta yoktur.
"""
import datetime as dt
import hashlib
import json
import logging
import os

from backend import alerts, service, store
from backend.config import GEE_KEY_FILE
from backend.sheets import read_subscribers

log = logging.getLogger("send_alerts")
STATE = store.STORE_DIR / "alerts_state.json"


def _place(report: dict) -> str:
    """Kişisel bilgi içermeyen konum adı: "Çumra (Konya) yakını" veya "Sivas ili"."""
    near = report.get("near")
    if near:
        return f"{near['name']} ({near['province']}) yakını"
    return f"{report['il']} ili" if report.get("il") else "Türkiye"


def _key(sub: dict) -> str:
    raw = f"{(sub.get('email') or '').lower()}|{sub['lat']:.4f}|{sub['lon']:.4f}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def load_state() -> dict:
    if STATE.exists():
        return json.loads(STATE.read_text(encoding="utf-8"))
    return {"sent": {}, "public": [], "welcomed": []}


def process(subs: list[dict], state: dict, send=alerts.send_email) -> list[dict]:
    """Yeni abonelere hoş geldin e-postası; büyüme mevsiminde eşik altına düşenlere (dönem başına
    bir kez) kuraklık uyarısı gönderir. Yeni uyarıları döner."""
    new = []
    welcomed = state.setdefault("welcomed", [])
    for sub in subs:
        report = service.point_report(sub["lat"], sub["lon"])
        cur = report.get("current")
        k = _key(sub)
        if k not in welcomed:
            subject, message = alerts.welcome_message(sub, report)
            try:
                if send(sub.get("email"), subject, message):
                    welcomed.append(k)
                    log.info("Hoş geldin e-postası gönderildi (%s).", _place(report))
                else:
                    log.warning("Hoş geldin e-postası gönderilmedi: e-posta adresi veya SMTP ayarı eksik.")
            except Exception as exc:
                log.warning("Hoş geldin e-postası gönderilemedi (sonra tekrar denenecek): %s", exc)
        if not alerts.needs_alert(sub, cur, report):
            continue
        if state["sent"].get(k) == cur["t"]:
            continue  # bu dönem için zaten gönderildi
        subject, message = alerts.alert_message(sub, cur, report)
        try:
            delivered = "e-posta" if send(sub.get("email"), subject, message) else "site"
        except Exception as exc:
            log.warning("E-posta gönderilemedi: %s", exc)
            continue  # gönderilmediyse kaydetme; sonraki çalıştırmada tekrar denenir
        state["sent"][k] = cur["t"]
        entry = {"period": cur["t"], "place": _place(report),
                 "class": cur["class"], "class_label": cur["class_label"], "vci": cur["vci"],
                 "delivered": delivered, "date": dt.date.today().isoformat()}
        state["public"].insert(0, entry)
        new.append(entry)
    state["public"] = state["public"][:100]
    return new


def main():
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    sheet_id = os.environ.get("ABONE_SHEET_ID")
    if not sheet_id or not GEE_KEY_FILE:
        log.info("ABONE_SHEET_ID veya GEE anahtarı yok; uyarı kontrolü atlandı.")
        return
    src = service.real_source()
    if src is None:
        log.info("Depoda uydu verisi yok; uyarı kontrolü atlandı.")
        return
    service.set_source(src)
    subs = read_subscribers(sheet_id, GEE_KEY_FILE)
    state = load_state()
    new = process(subs, state)
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    log.info("%d abone kontrol edildi, %d yeni uyarı.", len(subs), len(new))


if __name__ == "__main__":
    main()

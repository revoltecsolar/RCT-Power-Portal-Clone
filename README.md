# RCT Power Portal Clone

Community-Ersatz für das eingestellte RCT Power Portal (RCT Power ist insolvent,
das Online-Portal ist seit Dezember 2026 offline). Dieses Projekt stellt ein
selbst gehostetes Portal bereit:

- **Kunden-Login**: Konten mit E-Mail/Passwort, jeder Kunde sieht nur die mit
  seinem Konto verknüpften Anlagen.
- **Live-Dashboard**: PV-Leistung, Netz (Einspeisung/Bezug), Batterie (SOC,
  Laden/Entladen), Hausverbrauch – automatisch alle 10 s aktualisiert.
- **Tagesverlauf**: 15-Minuten-Mittelwerte als Diagramm plus Tagesbilanz
  (Ertrag, Verbrauch, Einspeisung, Netzbezug) für jeden Tag.
- **Anlagen-Verknüpfung**: Der Installer legt die Anlage an und erhält einen
  **Anlagen-Code**; der Kunde löst diesen Code ein und sieht seine Anlage.
- **Verwaltungsbereich** für Admins: Anlagen anlegen (mit Wechselrichter-IP),
  Benutzer anlegen, Zugriffe gewähren/entziehen.

## Wie kommen die Daten in das Portal?

Der Wechselrichter von RCT Power ist **lokal im Heimnetz** über sein eigenes
TCP-Protokoll auf Port **8899** erreichbar (dasselbe Protokoll, das die
RCT-App im lokalen Modus nutzt). Der eingebaute Collector (`rct_portal/
collector.py`) fragt zyklisch die wichtigsten Objekt-IDs ab:

| Wert | RCT-Objekt |
| --- | --- |
| PV-Leistung (je MPP-Tracker) | `dc_conv.dc_conv_struct[0/1].p_dc` |
| Netzleistung | `g_sync.p_ac_grid_sum_lp` |
| Batterieleistung | `power_mng.battery_power` |
| Batterie-SOC | `battery.soc` |
| Hausverbrauch | `g_sync.p_ac_load_sum_lp` |
| Erzeugungs-/Verbrauchs-/Netzzähler | `energy.e_dc_total_sum[0]`, `energy.e_load_total`, `energy.e_grid_feed_total`, `energy.e_grid_load_total` |

Vorzeichenkonvention wie beim Original: Netzleistung **+** = Einspeisung,
**−** = Netzbezug; Batterieleistung **+** = Laden, **−** = Entladen.

Der Server muss dazu das Heimnetz (oder per VPN) den Wechselrichter erreichen.
Es gibt keinen Cloud-Zwang: Alle Daten bleiben in Ihrer eigenen Datenbank.

## Schnellstart (Docker)

```bash
cp .env.example .env        # Werte anpassen, insbesondere RCT_SECRET_KEY!
docker compose up -d --build
# Portal: http://localhost:8000
```

Beim ersten Start wird der Administrator aus `RCT_ADMIN_EMAIL` /
`RCT_ADMIN_PASSWORD` angelegt. Anschließend:

1. Als Admin anmelden → **Verwaltung** → Anlage anlegen
   (Name, Seriennummer, IP des Wechselrichters, PV-kWp, Speicher-kWh).
2. Den **Anlagen-Code** an den Kunden geben.
3. Kunde registriert sich und löst den Code unter **Anlage hinzufügen** ein.

Für Tests ohne Wechselrichter: Anlage mit Modus **Demo** anlegen oder
`RCT_CREATE_DEMO_SYSTEM=true` setzen – dann werden realistische simulierte
Daten erzeugt.

## Schnellstart (lokal, ohne Docker)

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env  # optional, Umgebungsvariablen genügen
python -m uvicorn rct_portal.main:app --host 0.0.0.0 --port 8000
```

## Tests

```bash
pip install -r requirements.txt
pytest tests -q
```

Die Tests decken Login, Registrierung, Anlagen-Code-Einlösung,
Zugriffskontrolle (Kunde sieht fremde Anlagen nicht) und den Demo-Collector
ab. Der RCT-Protokoll-Client (`rct_portal/rct_client.py`) wurde zusätzlich
gegen den Protokoll-Simulator der Bibliothek [`rctclient`](https://rctclient.readthedocs.io/)
getestet (das Aushandeln der Frames, CRC-Prüfung und Dekodierung funktionieren
identisch zum echten Gerät).

## Konfiguration

Alle Einstellungen über Umgebungsvariablen, siehe `.env.example`
(Datenbank, Session-Dauer, Intervall des Collectors, Zeitzone,
Selbstregistrierung an/aus).

## Architektur

```
rct_portal/
├── main.py          FastAPI-App, Start-Seed, Collector-Thread
├── config.py        Umgebungsvariablen
├── database.py      SQLAlchemy-Engine/Session
├── models.py        User, System (Anlage), Measurement (Messwerte)
├── security hashes  PBKDF2-Passwort-Hashes (models.py)
├── rct_client.py    RCT-TCP-Protokoll-Client (Port 8899, Frames + CRC)
├── collector.py     Poll-Loop: liest Wechselrichter oder Demo-Daten
├── routers/         auth (Login/Registrierung), dashboard (+ JSON-API), admin
├── templates/       Jinja2-UI (deutsch), Chart.js
└── static/          Stylesheet
```

API (mit Session-Cookie): `GET /api/systems`,
`GET /api/systems/{id}/live`, `GET /api/systems/{id}/history?day=YYYY-MM-DD`.

## Grenzen / nächste Schritte

- Der Datensammler liest nur die gelisteten Kernwerte; weitere Objekt-IDs
  (Temperaturen, Modulspannungen, Fehlerlog) lassen sich leicht ergänzen.
- Kein Push-Empfang der RCT-Cloud: Das ursprüngliche Portal-Protokoll, mit dem
  der Wechselrichter aktiv zum Portal überträgt, ist nicht öffentlich
  dokumentiert. Wenn das Gateway im Heimnetz mit angeschlossen werden soll,
  wäre das der nächste Schritt.
- Kein HTTPS im Container – bitte hinter einen Reverse Proxy (z. B. Traefik,
  nginx mit Let's Encrypt) stellen.
- Historische Daten aus der RCT-App lassen sich derzeit nicht importieren.

## Hinweis

Dieses Projekt steht in keiner Verbindung zur RCT Power GmbH. Es nutzt das
lokale, in der Community dokumentierte Protokoll der Wechselrichter
(Grundlage u. a. [`rctclient`](https://github.com/svalouch/rctclient) und die
Home-Assistant-Integration von @weltenwort).

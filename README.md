# EufyLife (C20) – Fork der Home-Assistant-Integration `eufylife_ble`

Custom Component, die die eingebaute EufyLife-Integration **ersetzt** (gleiche Domain
`eufylife_ble`) und die **eufy Smart Scale C20 (T9130)** vollständig unterstützt:

| Sensor | Quelle (Advertisement, Byte 10 = Flags) |
|---|---|
| Gewicht (live) | Flag `0x01`, Bytes 12–13 LE × 10 g |
| Gewicht (final, bleibt nach Neustart) | Flag `0x04` |
| Puls | Flag `0x80`, Byte 15 (bpm) |
| Impedanz | Flag `0x40`, oder `0x25` bei abgeschalteter Pulsmessung; Bytes 17–18 LE × 0,1 Ω |

Alle anderen Modelle (A1, Smart Scale, C1, P1, P2, P2 Pro, P3) verhalten sich wie im Original.

## Personen und Körperwerte

Gehören nicht in diese Integration, sondern in
[Smart Scale Enhanced](https://github.com/iDomi94/smart-scale-enhanced): Sie liest die
Sensoren dieser Waage, ordnet Messungen Personen zu und berechnet Körperwerte.

Gewicht (final), Impedanz und Puls schreiben ihren Zustand **nur, wenn die Waage einen neuen
Wert dafür sendet**. Ihr `last_reported` ist damit der Messzeitpunkt, und Gewicht und Impedanz
einer Wägung lassen sich über die Zeit zusammenführen.

Wer von 2026.12.2/2026.12.3 kommt: die Personen-Geräte werden beim Start entfernt.

## Upstream

- Bibliotheks-Fix (geteilte Callbacks): bichlesi/eufylife-ble-client#4
- C20-Auswertung in der Bibliothek: bdr99/eufylife-ble-client#9
- Shelly-Fix für die Core-Integration: in Vorbereitung

## Herkunft

- Integration: `homeassistant/components/eufylife_ble` aus home-assistant/core (Apache-2.0),
  auf ältere HA-Versionen kompatibel gehalten (voluptuous, `async_unload_platforms`).
- Client-Bibliothek: `eufylife_ble_client` 0.1.13 aus dem Fork
  [bichlesi/eufylife-ble-client](https://github.com/bichlesi/eufylife-ble-client) (MIT),
  Basis [bdr99/eufylife-ble-client](https://github.com/bdr99/eufylife-ble-client),
  **eingebettet** unter `custom_components/eufylife_ble/eufylife_ble_client/`.
  Keine pip-Abhängigkeit, kein Konflikt mit der von HA installierten 0.1.10.

### Änderungen gegenüber dem experimentellen Zip aus bdr99/eufylife-ble-client#5

- Bibliothek eingebettet statt `git+…@main` (ungepinnt).
- `strings.json` repariert (fehlendes Komma, Datei war kein gültiges JSON).
- Bug in der Bibliothek: `_callbacks` und `_state` waren Klassenattribute, d. h. von
  allen Waagen-Instanzen geteilt. Jetzt pro Instanz.
- `state_class: measurement` (Langzeitstatistik), Gerätedaten (Hersteller/Modell),
  Icons, deutsche Übersetzung.
- Konfigurationsdialog fordert aktiven Scan an (falls die HA-Version das kann).
- **Nicht verbindbare Proxys (Shelly):** HA verwirft standardmäßig Advertisements mit
  `connectable: false`, wenn ein Callback-Matcher nichts angibt – auch die Core-Integration.
  Für reine Advertisement-Waagen jetzt `CONNECTABLE: False` im Matcher, in der
  Verfügbarkeitsprüfung und im Manifest (T9130, T9150).

## Installation

**Über HACS:** HACS → drei Punkte → Benutzerdefinierte Repositories →
`https://github.com/iDomi94/eufylife-ble-client`, Typ *Integration*. Der Standard-Branch
`ha-integration` enthält die Integration; `main` ist die Client-Bibliothek von upstream.

**Von Hand:**

1. Ordner `custom_components/eufylife_ble` nach `/config/custom_components/eufylife_ble`
   kopieren (Samba/SSH/File-Editor), oder das Repo als benutzerdefiniertes HACS-Repository
   hinzufügen.
2. Home Assistant neu starten. Im Log steht danach eine Warnung „overriding built-in
   integration eufylife_ble“ – das ist gewollt.
3. **Shelly-Proxy auf aktives Scannen stellen:** Einstellungen → Geräte & Dienste → Shelly →
   Gerät → Konfigurieren → Bluetooth-Scanning „Aktiv“. Der Name `eufy T9130` kommt in der
   Scan-Antwort, ohne den wird die Waage nicht erkannt.
4. Auf die Waage stellen → sie erscheint unter „Entdeckt“ als *Smart Scale C20*.
5. Für Impedanz die Waage einmal in der eufy-App eingerichtet haben (sonst misst sie keine).

Rückbau: Ordner löschen, neu starten – die eingebaute Integration übernimmt den Eintrag wieder
(dann nur Gewicht).

## Hinweise

- Nach einem HA-Neustart wird das erste Advertisement nur gemerkt, nicht ausgewertet
  (es kann ein alter Wert aus dem Bluetooth-Cache sein).
- Die Waage sendet keine Person – dafür Smart Scale Enhanced.

## Tests

- `tests/`: Advertisement-Auswertung – ohne
  Home Assistant (bleak wird durch Stubs ersetzt, falls nicht installiert).
- `tests_ha/`: Ende-zu-Ende gegen einen echten Home-Assistant-Core: nicht verbindbare
  Advertisements (wie vom Shelly) → Waagensensoren, Schreibverhalten, Aufräumen alter Personen-Geräte.

```bash
python3.14 -m venv .venv
.venv/bin/pip install pytest-homeassistant-custom-component cryptography
# Abhängigkeiten der HA-Bluetooth-Integration (bluetooth, usb, bluetooth_adapters):
.venv/bin/pip install habluetooth bluetooth-adapters bluetooth-auto-recovery aiousbwatcher serialx
.venv/bin/python -m pytest -q tests tests_ha
```

`custom_components/__init__.py` gibt es nur für die Tests; nach `/config` kommt nur der Ordner
`custom_components/eufylife_ble`.

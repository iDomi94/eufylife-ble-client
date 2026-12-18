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

Die Waage weiß nicht, wer draufsteht. Die Integration ordnet jede Messung einer Person zu
und berechnet daraus Körperwerte.

**Personen anlegen:** Geräte & Dienste → EufyLife → Konfigurieren → *Person hinzufügen*
(Name, Größe, Geburtsdatum, Geschlecht, aktuelles Gewicht). Dort auch bearbeiten, entfernen
und die Toleranz einstellen (Standard ±3 kg).

**Zuordnung:** Eine Messung geht an die Person, deren *letztes* Gewicht am nächsten liegt,
höchstens die Toleranz entfernt. Das letzte Gewicht lernt mit (gespeichert in
`.storage/eufylife_ble.<entry_id>`, übersteht Neustarts). Liegen zwei Personen fast gleich nah
(< 0,5 kg Unterschied im Abstand) oder passt niemand, wird die Messung **nicht** zugeordnet.
Ändert man im Dialog das aktuelle Gewicht einer Person, beginnt das Lernen dort neu.

**Eine Messung** = alle finalen Pakete einer Wägung zusammen (Gewicht, Impedanz, Puls). Sie ist
fertig nach 5 s ohne neues finales Paket, sobald wieder ein Live-Gewicht kommt (nächste
Person) oder ein anderes Endgewicht.

**Sensoren je Person** (eigenes Gerät, über die Waage verknüpft): Gewicht, Impedanz, Puls, BMI,
Grundumsatz, Viszeralfett, Körperfett, Körperwasser, fettfreie Masse, Muskelmasse,
Knochenmasse, letzte Messung. Werte, die die Impedanz brauchen, bleiben stehen, wenn eine
Messung keine Impedanz hatte (z. B. mit Socken).

**Formeln:** die veröffentlichten Zepp-Life-/Xiaomi-Formeln aus
[dckiller51/bodymiscale](https://github.com/dckiller51/bodymiscale) (Apache-2.0), Standardmodus.
eufys eigene Formeln sind nicht öffentlich – die Werte weichen von der eufy-App ab und
taugen vor allem für den Verlauf.

**Ereignis `eufylife_ble_measurement`** bei jeder Messung, zugeordnet oder nicht:

```yaml
address: AA:BB:CC:DD:EE:FF
assignment: matched        # matched | no_match | ambiguous | no_persons
person: Ben                # None, wenn nicht zugeordnet
person_id: 3f2a…
candidates: []             # bei ambiguous: die infrage kommenden Namen
weight: 77.95
impedance: 666.7
heart_rate: null
timestamp: "2026-12-18T07:00:00+00:00"
# nur bei matched: bmi, bmr, visceral_fat, lean_body_mass_kg, body_fat_pct,
# water_pct, bone_mass_kg, muscle_mass_kg
```

Beispiel: bei nicht zugeordneter Messung nachfragen

```yaml
automation:
  - alias: Waage – unbekannte Messung
    triggers:
      - trigger: event
        event_type: eufylife_ble_measurement
    conditions:
      - condition: template
        value_template: "{{ trigger.event.data.assignment != 'matched' }}"
    actions:
      - action: notify.notify
        data:
          message: >
            Messung {{ trigger.event.data.weight }} kg nicht zugeordnet
            ({{ trigger.event.data.assignment }} {{ trigger.event.data.candidates | join(', ') }}).
```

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
- Die Waage sendet keine Person. Bei mehreren Nutzern per Template/Automation nach
  Gewichtsbereich zuordnen.

## Tests

- `tests/`: Advertisement-Auswertung, Sammeln der Messung, Zuordnung, Körperwerte – ohne
  Home Assistant (bleak wird durch Stubs ersetzt, falls nicht installiert).
- `tests_ha/`: Ende-zu-Ende gegen einen echten Home-Assistant-Core: nicht verbindbare
  Advertisements (wie vom Shelly) → Waagen- und Personensensoren, Ereignis, Options-Dialog.

```bash
python3.14 -m venv .venv
.venv/bin/pip install pytest-homeassistant-custom-component cryptography
# Abhängigkeiten der HA-Bluetooth-Integration (bluetooth, usb, bluetooth_adapters):
.venv/bin/pip install habluetooth bluetooth-adapters bluetooth-auto-recovery aiousbwatcher serialx
.venv/bin/python -m pytest -q tests tests_ha
```

`custom_components/__init__.py` gibt es nur für die Tests; nach `/config` kommt nur der Ordner
`custom_components/eufylife_ble`.

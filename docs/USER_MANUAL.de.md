# Benutzerhandbuch — Custom Firmware (`OP314057A`)

Dieses Handbuch erklärt die Bedienung aller neuen Funktionen der modifizierten Firmware **`OP314057A`** (RX63N Näh- und Stickplattform, Hardware-Variante **A**, erstellt mit [`tools/build_smooth_jump_rehome_mod.py`](../tools/build_smooth_jump_rehome_mod.py)) inklusive echter Bildschirmfotos aus dem Emulator.

> [!IMPORTANT]
> **Sicherheit zuerst:** Halte während jeder automatischen Bewegung die Finger von Nadelstange und Stickarm-Schienen fern. *Re-Home & Resume*, *Auto-Rewind*, *Micro-Nudge* und *Corner-Pause* prüfen vor jeder Bewegung, ob die **Nadel ganz oben (TDC)** steht, und sperren Stickbewegungen, solange das Homing nicht abgeschlossen ist. Nutze **Parkposition** niemals, solange `Start/Move locked.` aktiv ist — führe zuerst **Re-Home (`Set` → `alt.`)** durch.

---

## Tastenübersicht (Schnellreferenz)

| Taste am Bedienfeld | Tastencode | Funktion in der modifizierten Firmware |
|---|---|---|
| **`Set`** | `K19` (`0x13`) | Öffnet **Stick-Einstellungen** (`scr=0x01`), auch bei aktiver Homing-Sperre; bricht Abfragen ab, macht im Micro-Nudge Verschiebungen rückgängig (`SET=Undo`), beendet Corner-Pause (`SET=Exit`) oder schließt das Diagnose-Menü (`SET=Exit`). |
| **`alt.`** | `K18` (`0x12`) | **In `Set` (Sticken):** startet **Re-Home & Resume**. |
| **`♥→` (Memory)** | `K23` (`0x17`) | **In `Set` (Sticken):** startet **Corner-Pause** (`TL -> TR -> BR -> BL -> Mitte -> Zurück`). **In `Set` (Nähen, ohne Stickaggregat):** öffnet **Eigene USB-Nähmuster** (`SEWMOD.BIN`). |
| **`i` (Info)** | `K17` (`0x11`) | **In `Set` (Sticken ODER Nähen, auch ohne Stickaggregat):** öffnet das **3-seitige Diagnose-Display**. |
| **`−` / `+` (Stichbreite)** | `K13` / `K14` | **Auf `RE-HOME COMPLETE!`:** stellt den **Auto-Rewind** (`0..10` Stiche, Standard `08`) ein. |
| **Pfeiltasten `◀ ▲ ▼ ▶`** | `K28`–`K31` | **Im Micro-Nudge:** verschiebt das Motiv in `0,1 mm`-Schritten (`X L/R`, `Y U/D`, bis `±5,0 mm` bzw. Rahmengrenze). **In der Diagnose:** blättert durch die Seiten. |
| **`OK`** | `K32` (`0x20`) | Bestätigt Hinweise, fährt zum nächsten Corner-Pause-Punkt, blättert Diagnose-Seiten weiter und übernimmt die Micro-Nudge-Position. |
| **`▶■` (Start/Stopp)** | `K42` (`0x2A`) | Setzt das Sticken nach Freigabe fort und aktiviert automatisch wieder die **Anstich-Geschwindigkeitsbegrenzung** (`N` Stiche). |
| **`↩` (Rückwärts)** | `K41` (`0x29`) | Standardmäßig `7` Matrix-Scans Entprellung (`~13,1 ms`); optional `--reverse-debounce fast_reverse` (`~5,6 ms` nur für Rückwärts). |

![Stick-Einstellungen (Set -> scr=0x01)](images/01_emb_settings.png)
*Stick-Einstellungen (`Set`): Drücke **`alt.`** für Re-Home & Resume, **`♥→`** für Corner-Pause oder **`i`** für das Diagnose-Menü.*

---

## 1. Sanfte Sprungrampen / Smooth-Jump (Automatisch immer aktiv)

Lange Sprungstiche (`> 4,5 mm`) und lange Stiche nutzen eine sanftere Beschleunigungs- und Bremskurve (`p = 1,25`) statt der abrupten Standardrampe (`950 -> 4077 Hz`). Sowohl der Anfahrtschritt (`T0 -> T1`) als auch der asymmetrische Bremsschritt der Original-ISR (`T2 -> T0`) bleiben unter den Werkslimits, während die Hauptmotor-Geschwindigkeitsstufen (`0xFFE49A2F..3A`) passend zum Nadelhub skaliert sind.

| Profil (`--preset`) | Schrittrate | Echte ISR `10 mm`-Sprung | `T0->T1` Start | `T2->T0` Bremsen | Empfohlen für |
|---|---|---|---|---|---|
| Original `OP314057A` | `950 -> 4077 Hz` | `107,00 ms` | `+240,2 Hz` | `572,0k/s²` | Dünne Baumwolle + festes Stickvlies |
| **`default` (`2965`)** | `820 -> 2965 Hz` | `144,63 ms` (`+37,63 ms`) | `+180,7 Hz` | `391,2k/s²` | Alltag / Universal (bestes Verhältnis aus Tempo & Kraft) |
| **`conservative` (`2600`)** | `820 -> 2600 Hz` | `163,68 ms` (`+56,67 ms`) | `+138,6 Hz` | `293,3k/s²` | Schweres Canvas, Denim, dickes Frottee oder Fleece |

---

## 2. Automatische Anstich-Begrenzung (`--tiein-stitches 8`)

Begrenzt bei Beginn oder Wiederaufnahme einer Naht automatisch die ersten **`8` Stiche** (einstellbar `5..10` über `--tiein-tier 8`, mit `--tiein-stitches 0` komplett abschaltbar):

- **Aktiviert sich bei:** Motivstart, Farbwechsel, Ende eines langen Sprungs (`-0x80 0x01`), Rückkehr aus **Re-Home & Resume** sowie beim Fortsetzen mit **`▶■` (Start/Stopp)** (auch nach dem automatischen Fadenabschneiden bei Stich 7–10).
- **Respektierte Grenzen:**
  - Überschreibt niemals einen langsamer eingestellten **Geschwindigkeitsregler** an der Front.
  - Beschleunigt niemals langsame Langstiche (Stufen `<= 8`, z. B. `4`, `5` oder `7`, bleiben unverändert).
  - Gibt bei Stich `N + 1` automatisch wieder das normale Sticktempo frei.

---

## 3. Re-Home & Resume + Auto-Rewind + `0,1 mm` Micro-Nudge

Nutze diese Funktion, wenn ein Fadenhänger oder schwerer Stoff Schrittverluste verursacht hat und das Motiv verschoben wurde. **Lasse den Stoff unbedingt eingespannt**, damit beim erneuten Einsetzen des Rahmens die Position erhalten bleibt.

### Schritt-für-Schritt-Anleitung

1. **Sticken anhalten (`▶■`)** und **`Set` (`K19`)** drücken (Stick-Einstellungen).
2. **`alt.` (`K18`)** drücken, um **`RE-HOME & RESUME`** zu öffnen:
   - **Abbrechen ohne Homing:** **`Set`** drücken (`SET=Cancel`). Motiv und Stichzähler bleiben unverändert.
   - **Referenzfahrt starten:** Stickrahmen abnehmen (**Stoff im Rahmen lassen!**), sicherstellen, dass Nadel und Nähfuß oben sind, und **`OK`** drücken.

![Re-Home & Resume Bestätigung](images/02_rehome_confirm.png)

3. **Optisches Homing:** Während `HOMING CARRIAGE... Please wait...` werden die Motor-Freigaben gesperrt (`apply_lockout()`). Dein Motiv, Position, Drehung/Skalierung und Stichnummer bleiben im Speicher erhalten.
   - *Falls das Homing fehlschlägt* (Blockade oder Rahmensensor): Statt eines Neustarts erscheint eine Meldung wie **`FRAME SENSOR ERROR`**. Beseitige das Hindernis und drücke **`OK`** zum Wiederholen oder **`Set`** zum sicheren Abbrechen. Alle Bewegungstasten (`Start/Stopp`, Pedal, Pfeile, Stich `+/-`, Farbe `+/-`, Trace, Mitte, Ursprung, Heften, Schneiden) bleiben gesperrt, während **`Set` → `alt.`** weiterhin erreichbar bleibt. *(In diesem Zustand nicht „Parkposition“ auslösen.)*

![Nicht-zurücksetzender Frame Sensor Error](images/05_rehome_frame_error.png)

4. **Rahmen einsetzen & Auto-Rewind wählen (`RE-HOME COMPLETE!`):**
   - Stickrahmen wieder fest am Stickarm einrasten.
   - Mit **`−` / `+` (`K13` / `K14`)** die Anzahl der zurückzugehenden Stiche (**`00`** bis **`10`**, Standard `08`) einstellen. Der Rücklauf stoppt automatisch am Anfang des aktiven Farbblocks (`0x11DA0 == 0` / `0x11DC2 <= 1`).
   - Prüfen, dass die **Nadel ganz oben (TDC)** steht (bei Nadel unten piept die Maschine zur Warnung und bleibt auf diesem Bildschirm).
   - **`OK`** drücken. Der Stickarm fährt zurück zur Pausen-Koordinate und spult `N` Stiche zurück (sowohl bei internen Motiven als auch bei USB-`.vp3`-Dateien).

![Re-Home Abgeschlossen und Auto-Rewind](images/03_rehome_complete.png)

5. **Optionales `0,1 mm` Micro-Nudge (`MICRO-NUDGE (0.1mm)`):**
   - Steht die Nadel minimal neben dem letzten Einstichloch, kannst du mit **`◀` / `▶` / `▲` / `▼`** in exakten **`0,1 mm`-Schritten** nachjustieren.
   - Das Display zeigt klare Richtungswerte (`X L/R`, `Y U/D`, z. B. `X R0.3  Y U0.2`, oder `0.0` bei Null).
   - Sicherheitsprüfungen blockieren jeden Schritt (Fehlerton, keine Bewegung), wenn die Nadel nicht oben steht, `±5,0 mm` erreicht sind oder der Rahmenrand überschritten würde.
   - Drücke **`OK`** (`OK=Resume`), um den Versatz zu übernehmen und die 8-Stich-Anstichbegrenzung zu aktivieren, oder **`Set`** (`SET=Undo`), um *nur* den Micro-Nudge zurückzusetzen (der Stich-Rewind bleibt erhalten).

![Micro-Nudge 0,1 mm Feinausrichtung](images/04_rehome_nudge.png)

6. **`▶■` (Start/Stopp)** drücken, um weiterzusticken.

---

## 4. Punkt-für-Punkt Corner-Pause (`Set` → `♥→`)

Im Gegensatz zum durchlaufenden Standard-Trace fährt **Corner-Pause** einzeln jeden Eckpunkt und die Motivmitte an und wartet auf **`OK`**:

1. Im Pausenzustand (Motiv geladen, Maschine referenziert, Motor im Leerlauf, Nadel oben) **`Set` (`K19`)** öffnen und **`♥→` (`K23`)** drücken.
2. Der Stickarm fährt im Uhrzeigersinn alle **5 Punkte** nacheinander an:
   1. **`1/5: TOP-LEFT`** (Oben-Links)
   2. **`2/5: TOP-RIGHT`** (Oben-Rechts)
   3. **`3/5: BOT-RIGHT`** (Unten-Rechts)
   4. **`4/5: BOT-LEFT`** (Unten-Links)
   5. **`5/5: CENTER`** *(Motiv-Mitte über `0xFFEB302A`)*
3. Bei **`5/5: CENTER`** fährt **`OK`** sauber zurück zum pausierten Stich (`Return`). Mit **`Set`** kannst du an jedem Punkt direkt zum pausierten Stich zurückkehren.
4. **Nadel-Oben-Schutz:** Einstieg, jedes **`OK`** und **`Set`** prüfen vorab die **Nadelposition (TDC oben)**. Ist die Nadel unten, piept die Maschine und bleibt stehen.

- Ecke 1/5 Oben-Links: ![Corner-Pause 1/5 Top-Left](images/06_corner_pause_tl.png)
- Mitte 5/5: ![Corner-Pause 5/5 Center](images/07_corner_pause_center.png)

---

## 5. 3-seitiges Diagnose-Display (`Set` → `i`)

Zeigt Live-Sensoren, Motor-PWM/Encoder-Werte und die **genaue Firmware-Aufrufadresse (`PC`)** hinter Sammel-Meldungen wie *„Maschine benötigt Ruhepause“* (`0x19`), *„Oberfaden prüfen“* (`0x07`) oder *„Fadenstau entfernen“* (`0x0F`). Funktioniert **sowohl beim Sticken als auch im reinen Nähbetrieb** (ohne angeschlossenes Stickaggregat!).

- **Öffnen:** **`Set` (`K19`)** → **`i` (`K17`)**.
- **Seiten wechseln:** **`OK`** oder **Pfeiltasten**.
- **Beenden:** **`Set` (`K19`)** (kehrt sauber ins Einstellungsmenü zurück).

![Näh-Einstellungen Mode 4 (ohne Stickaggregat)](images/11_sew_settings.png)
*Näh-Einstellungen (`Set`): Drücke **`i`** für Live-Diagnose oder **`♥→`**, um eigene Nähstiche per USB (`0:/SEWMOD.BIN`) ohne Stickaggregat zu laden.*

- Seite 1 Live-Sensoren: ![Diagnose Seite 1 — Live-Sensoren](images/08_diag_page1_live.png)
- Seite 2 Geschützter kritischer Fehler: ![Diagnose Seite 2 — Kritischer Fehler](images/09_diag_page2_crit.png)
- Seite 3 Letztes Popup: ![Diagnose Seite 3 — Letztes Popup](images/10_diag_page3_popup.png)

### Seite 1 (`DIAG 1/3 LIVE`) — Automatisch aktualisierte Live-Werte

Seite 1 aktualisiert sich automatisch ohne Tastendruck, sobald sich ein Sensor-, ADC-, PWM- oder Homing-Wert ändert:

| Anzeige | Quelle | Bedeutung |
|---|---|---|
| `C:XX` | `PORTC_PIDR` (`0x0008C04C`) | Bit `0` (`0x01`): Oberfadenwächter; Bit `1` (`0x02`): Nähfuß-Schalter (`1` = unten). |
| `7:XX` | `PORT7_PIDR` (`0x0008C047`) | Port-7-Eingänge (Rahmen-/Aggregate-Sensoren). |
| `3:XX` | `PORT3_PIDR` (`0x0008C043`) | Bit `5` (`0x20`): Fadenabschneider-Grundstellung. |
| `D:XX` | `PORTD_PIDR` (`0x0008C04D`) | **Bit `6` (`0x40`): Nadel-Oben-Sensor (TDC)** (`1` = Nadel oben, z. B. `FF`/`40`; `0` = Nadel unten, z. B. `BF`). |
| `8:XX` | `PORT8_PIDR` (`0x0008C048`) | Port-8-Eingänge. |
| `A0:XX` / `A1:XX` | `0x00000952` / `0x00000954` | Geglättete 8-Bit-ADC-Kanäle: `A0` = **Geschwindigkeitsregler**, `A1` = **Fußanlasser**. |
| `P:XXXX` | `TPU0_TGRB` (`0x0008811A`) | Aktiver 16-Bit-PWM-Vergleichswert des Hauptmotors. |
| `E:XX` | `DAT_00000933` (`0x00000933`) | Encoder-Flanken pro PID-Fenster (`< 3` löst Niedrigdrehzahl-Stall aus). |
| `T:XX/XX` | `0x00000940` / `0x00000941` | Soll-Stufe / Ist-Stufe des Hauptmotors (`0x00`–`0x28`, dezimal `0`–`40`). |
| `H:AA/BB/CC` | `0x12B66` / `0x12B67` / `0x12B68` | Homing-Status: Aktiv / Fertig (`07` = alle Achsen) / Fehler (`01`=XY, `02`=Grenzen, `04`=Rahmen). |

### Seite 2 (`DIAG 2/3 CRIT FAULT`) & Seite 3 (`DIAG 3/3 LAST POPUP`)

- **Geschützter Fehlerspeicher (Seite 2):** Speichert nur kritische Meldungen (`CD:19`, `CD:07`, `CD:0F`) im Bereich `0x0001E810`. Nachfolgende normale Hinweise (`CD:1B` Nähfuß senken, `CD:21` Nadel hoch) überschreiben nur **Seite 3 (`0x0001E828`)**, damit die eigentliche Fehlerursache erhalten bleibt.
- **Kaltstart-Sicherheit:** Uninitialisierter RAM wird anhand der Magic-Kennung erkannt und zeigt sauber **`NO CRIT FAULT`** / **`NO POPUP LATCHED`**.
- **Aufschlüsselung von `PC:XXXXXXXX` bei Code `CD:19` (*„Maschine benötigt Ruhepause“*):**

| Erfasster `PC:`-Bereich | Auslösende Routine | Tatsächliche Ursache hinter `0x19` |
|---|---|---|
| `FFE7271E .. FFE727FF` | `sew_hw_ffe7271e` | Motortreiber-Überhitzung / Hardware-Schutzschaltung. |
| `FFE7318C .. FFE732FF` | `sew_hw_ffe7318c` | PID-Sättigung (`param == 999`, `0x0969 == 0`). |
| `FFE733DA .. FFE7343C` | `sew_hw_ffe733da` | Encoder-Timeout (`G >= 0x01F5`, keine Impulse — Riemen/Encoderscheibe/Blockade prüfen). |
| `FFE7343D .. FFE7355F` | `sew_hw_ffe7343d` | Langsamfahrt-Blockade (`E < 3` Flanken, wie im Bild `PC:FFE73452 E:02`) oder Brems-Timeout (`0x0946 == 0`). |

---

## 6. Sanftere Fußanlasser-Kurve & Rückwärts-Entprellung

- **Fußanlasser / Schieberegler (`--pedal-lut soft`, Standard):** Formt die 64-Byte-Tabelle bei `0xFFE38E3C..0xFFE38E7B` (`p = 1,45`) mit sicherem **Stufe-2-Minimum** (`idx[0]=2, idx[16]=8, idx[32]=17, idx[48]=29, idx[63]=40`) für feineres Anfahren ohne Fehlauslösung von `0x19`-Blockaden bei Stufe 1.
- **Rückwärtstaste (`--reverse-debounce`):**
  - **`stock` *(Standard)*:** `7` Matrix-Scans (`~13,1 ms`), keine Änderungen am Originalcode.
  - **`fast_reverse` *(optional)*:** `6`-Byte-Hook bei `0xFFE6A12B` verkürzt **nur `↩` (`K41`)** auf `3` Scans (`~5,6 ms`), alle anderen 47 Tasten bleiben bei `7` Scans.
  - **`global3` *(optional)*:** Setzt `0xFFE8864D` global von `7` auf `3` (Risiko von Tastenprellen bei gealterten Folientastern).

---

## 7. Eigene Stiche entwerfen & per USB laden (`tools/sew_pattern_designer/` + `Set` → `♥→`)

> [!WARNING]
> **Neu in `v0.2.0` (noch nicht auf echter Hardware getestet):** Der USB-Nähmuster-Loader und der Pattern Designer haben alle RX63N-Emulator-Tests bestanden, wurden **aber noch nicht an einer echten Maschine getestet**. Teste eigene Muster zuerst langsam auf Probestoff oder nutze `--no-usb-sew-patterns` für den auf Hardware getesteten `v0.1.0`-Funktionsumfang.

Mit dem lokalen **Pattern Designer** zeichnest du eigene Zier-, Satin- oder Nutzstiche direkt auf dem echten Schrittmotor-Raster der Maschine und lädst sie per USB sauber in den Arbeitsspeicher — ohne Flash-ROM oder DataFlash anzutasten.

### Schritt 1: Stiche im Browser entwerfen
Öffne **`tools/sew_pattern_designer/index.html`** direkt per Doppelklick im Browser (läuft offline über `file://`) oder starte einen lokalen Webserver:

```bash
python3 -m http.server 8000 --directory tools/sew_pattern_designer
# Im Browser öffnen: http://127.0.0.1:8000/
```

![Interaktiver USB Sewing Pattern Designer](images/13_stitch_designer.png)

- **Musterbank (links oben):** Verwalte **`1–16` Muster** in einer `SEWMOD.BIN`-Datei (`+ New`, `Duplicate`, `Samples` zum Zurücksetzen, `Delete`). Die Anzeige oben rechts überwacht live das **`6.032 B`** große RAM-Budget.
- **Mustereinstellungen (links unten):**
  - Vergib einen **Namen** (`11` ASCII-Zeichen für das LCD), **Start Bight** (`-28..+28` Schritte) und **Anchor Mode** (`Center`, `Left`, `Right`).
  - Definiere Standard- und Verstellbereiche für Breite (**`W_min / W_def / W_max`**, `0..28`, `28 = 7,0 mm`), Länge (**`L_min / L_def / L_max`**, `0..50`, `50 = 5,0 mm`) und **Fadenspannung**.
  - **Single-Motif Auto-Stop** stoppt die Maschine nach genau 1 Motivdurchlauf statt endlos zu wiederholen.
- **Editor-Raster (Mitte):**
  - **Klick** ins Raster setzt einen neuen Einstich (eingerastet auf echte `0,125 mm` Breite × `0,1 mm` Transport); **Ziehen** verschiebt Punkte; **Doppelklick** markiert einen Punkt zur exakten Zahlenbearbeitung in der rechten Tabelle (`dB` / `dF`).
  - Werkzeuge: **`Undo` / `Redo`**, **`Mirror L/R`**, **`Mirror Fwd/Rev`**, **`Scale 80% W`** und **`Auto-Close Repeat`** (schließt das Ende eines fortlaufenden Rapports sauber zurück zum `Start Bight`).
  - Wähle oben die **Stichplatte / Nadel** (`Standard 7.0 mm`, `Twin Needle 1.6–6.0 mm`, `Straight-Stitch Plate`), um die sicheren Nadelgrenzen live anzuzeigen.
- **Sicherheit, Vorschau & Export (rechts & oben):**
  - **Hardware Safety & Slew Analysis** warnt in Echtzeit vor Stichplatten-Kollisionen, starkem Rückwärts-Versatz, Stichanhäufungen (`< 0,5 mm`) und automatischen Sprung-Geschwindigkeitsbegrenzungen.
  - Prüfe die **Tiled Fabric Strip Preview** für einen mehrfachen Rapport und klicke auf **`Export SEWMOD.BIN`** (oder **`Import SEWMOD.BIN`**, um bestehende Dateien weiterzubearbeiten).
- **Optionale CLI-Prüfung:**
  ```bash
  python3 tools/verify_sewmod.py SEWMOD.BIN
  ```

### Schritt 2: Auf der Maschine laden & nähen (`Set` → `♥→`)

![USB-Nähmuster-Auswahl auf dem Maschinen-Display](images/12_usb_sew_patterns.png)

1. Kopiere `SEWMOD.BIN` ins Hauptverzeichnis eines FAT32-USB-Sticks (`0:/SEWMOD.BIN`) und stecke ihn in die Maschine.
2. Voraussetzung ist eine Build-Variante mit aktiviertem USB-Muster-Loader (`2965.lof` oder `2600.lof`, nicht `NoCodeHooks`).
3. Im **Nähmodus** bei **stehendem Motor** und **Nadel OBEN**: drücke **`Set` (`K19`) → `♥→` (`K23`)**.
4. Wähle mit **`▲` / `▼` (`−` / `+`)** dein gewünschtes Muster (**`alt.`** lädt nach einem Stickwechsel neu ein, **`Set`** bricht sicher ab).
5. Drücke **`OK`**, um das Muster auf Stich **`#150`** zu legen — Breite, Länge, Spiegeln und Fadenspannung am Bedienfeld funktionieren danach ganz normal.
6. **Sicherheits- & Flüchtigkeitshinweise:**
   - Es wird nichts dauerhaft ins Flash-ROM oder DataFlash geschrieben; nach dem Ausschalten der Maschine läuft wieder Originalstich `#150`, bis `SEWMOD.BIN` erneut per USB geladen wird.
   - Zwillingsnadel- (`2,0–6,0 mm`) und Geradstichplatten-Schutz werden dynamisch gegen die bei `W_max` skalierte Breite geprüft.
   - Der Sequenzspeicher (`Abc`) speichert nur die Stichnummer `#150`, daher laufen gespeicherte Kombis nach einem Neustart wieder mit Originalstich `#150`.

---

## 8. Pre-Flash RX63N Emulator & Web-Bedienfeld (`emulator/`)

Bevor du eine selbst gebaute `.lof`-Datei auf einen USB-Stick kopierst, kannst du sie auf deinem Rechner komplett im eingebauten Ghidra-P-Code-Emulator testen (`emulator/sew_emu.sh`, benötigt JDK 21+ und Ghidra 12.x):

![Interaktives Web-Bedienfeld des RX63N-Emulators](images/14_emulator_ui.png)

### Automatische Sicherheitsprüfung (`--check`)
Startet die Firmware im Headless-Modus im Näh- bzw. Stickbetrieb:

```bash
emulator/sew_emu.sh --check build/OP314057A_SmoothJump_ReHome_2965.lof        # Test im Nähmodus
emulator/sew_emu.sh --check --emb build/OP314057A_SmoothJump_ReHome_2965.lof  # Test im Stickmodus
```

Dabei prüft der Emulator alle S-Record-Prüfsummen, den Bootloader-Schutz (`< 0xFFFDC000`), den Startverlauf `_INITSCT` → `main()` → Hauptschleife ohne CPU-Abstürze sowie den Stack-Verbrauch (`PASS`).

### Interaktives Browser-Bedienfeld
Starte den Live-Emulator und öffne **`http://127.0.0.1:8765/`** im Browser:

```bash
emulator/sew_emu.sh build/OP314057A_SmoothJump_ReHome_2965.lof        # Nähmodus starten
emulator/sew_emu.sh --emb build/OP314057A_SmoothJump_ReHome_2965.lof  # Stickmodus starten
```

- **Bedienfeld & Tastatur:** Klicke direkt auf alle Tasten der virtuellen Front (`Nadel Hoch/Tief`, `Vernähen`, `Fadenabschneider`, `Sew`/`Seq`/`Abc`/`Set`, `alt.`, `i`, `♥→`, `-`/`+`, Ziffernblock `0–9`, Steuerkreuz, `OK`, `Start/Stopp`, `Rückwärts`) oder nutze die Tastatur (`Pfeile` = Steuerkreuz, `Enter` = `OK`, `0–9`, `S` = `Set`, `I` = `i`, `-`/`=` = Breite).
- **Hardware-Regler & Telemetrie:** Steuere **Fußanlasser** und **Geschwindigkeitsregler**, schalte **Spuler** / **Nähfuß**, wechsle zwischen **Näh-**, **Stick-** und **Service-Boot**, pausiere die CPU, speichere **LCD-Screenshots als PNG** und prüfe alle 10 grünen **Pre-Flash-Sicherheitschecks** (`PASS — SAFE TO FLASH`).

---

## 9. Build-Varianten & USB-Update

| `.lof`-Datei | Max. Sprungrate | Geänderter Originalcode | Einsatzbereich |
|---|---|---|---|
| `OP314057A_SmoothJump_ReHome_2965.lof` | `2965 Hz` | `22 B` (`10 B` Tie-In + `4 B` Fehler-PC + `8 B` USB-Stich) | **Empfohlener Standard** — alle Funktionen aktiv |
| `OP314057A_SmoothJump_ReHome_2600.lof` | `2600 Hz` | `22 B` (`10 B` Tie-In + `4 B` Fehler-PC + `8 B` USB-Stich) | Schwere Stoffe / maximale Drehmomentreserve |
| `OP314057A_SmoothJump_ReHome_2965_NoCodeHooks.lof` | `2965 Hz` | **`0 B`** (nur Tabellen, Tasten-Zeiger & `0xFFF90000+` Overlay) | Variante ohne Code-Hooks (ohne Tie-In, Fehler-PC & USB-Stich) |
| `OP314057A_SmoothJump_ReHome_2600_NoCodeHooks.lof` | `2600 Hz` | **`0 B`** | Konservative Variante ohne Code-Hooks |

### USB-Flashing-Anleitung
1. Teste den USB-Update-Vorgang zuerst einmal mit deiner **unveränderten Original-`OP314057A.lof`**.
2. Kopiere deine gewählte gepatchte `.lof`-Datei auf einen FAT32-formatierten USB-Stick und benenne sie im Hauptverzeichnis in **`OP314057A.lof`** um.
3. Maschine **AUS**, Stick einstecken, **Nadel Hoch/Tief + Rückwärts (`↩`)** gedrückt halten, Maschine **EIN** schalten und warten, bis das Update abgeschlossen ist.

> [!NOTE]
> Der Patcher verändert niemals Flash-Bereiche `>= 0xFFFDC000`, sodass der USB-Bootloader immer geschützt bleibt.

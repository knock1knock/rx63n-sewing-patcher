# Bedienungsanleitung der Custom-Firmware (`OP314057A`)

Dieses Handbuch erklärt die Bedienung aller benutzerdefinierten Funktionen, die der Firmware **`OP314057A`** (RX63N-Näh- und Stickplattform, Hardware-Variante **A**, erstellt mit [`tools/build_smooth_jump_rehome_mod.py`](../tools/build_smooth_jump_rehome_mod.py)) hinzugefügt wurden, und zeigt Live-Screenshots aus dem Emulator.

> [!IMPORTANT]
> **Sicherheit geht vor.** Halte während jeder automatisierten Bewegung die Finger von der Nadelstange und den Schlittenschienen fern. Re-Home & Resume, Auto-Rewind, Micro-Nudge und Corner-Pause prüfen vor jeder Bewegung, ob die **Nadel oben im OT** steht, und sperren die Stickbewegung, bis das Homing erfolgreich abgeschlossen ist. Verwende niemals die **Parkposition**, solange `Start/Move locked.` aktiv ist, sondern führe zuerst **Re-Home (`Set` -> `alt.`)** vollständig aus.

---

## Schnellübersicht der Tastenbelegung

| Frontpanel-Taste | Keycode | Benutzerdefinierte Funktion in der gepatchten Firmware |
|---|---|---|
| **`Set`** | `K19` (`0x13`) | Öffnet die **Stickeinstellungen** (`scr=0x01`) auch während einer Homing-Sperre, bricht ab, beendet oder **macht Micro-Nudge-Offsets rückgängig** (`SET=Undo`), bricht Corner-Pause ab (`SET=Exit`) oder beendet das Diagnose-Overlay (`SET=Exit`). |
| **`alt.`** | `K18` (`0x12`) | **In `Set` (Sticken)** startet **Re-Home & Resume**. |
| **`♥→` (Speicher)** | `K23` (`0x17`) | **In `Set` (Sticken)** startet **Discrete Corner-Pause** (`TL -> TR -> BR -> BL -> Center -> Return`). |
| **`i` (Info)** | `K17` (`0x11`) | **In `Set` (Sticken ODER Nähen, kein Stickmodul erforderlich)** startet das **3-seitige Diagnose-LCD-Overlay**. |
| **`−` / `+` (Breite)** | `K13` / `K14` | **Auf `RE-HOME COMPLETE!`** stellt die **Auto-Rewind**-Stichzahl ein (`0..10` Stiche, Standard `08`). |
| **Pfeile `◀ ▲ ▼ ▶`** | `K28` bis `K31` | **Im Micro-Nudge** verschiebt die Musterplatzierung in `0,1 mm`-Schritten (`X L/R`, `Y U/D`, bis zu `±5,0 mm` beziehungsweise bis zu den Rahmengrenzen). **In der Diagnose** wechselt die Seiten. |
| **`OK`** | `K32` (`0x20`) | Bestätigt Abfragen, schaltet Corner-Pause-Wegpunkte weiter, blättert durch die Diagnoseseiten und übernimmt die Micro-Nudge-Ausrichtung. |
| **`▶■` (Start/Stopp)** | `K42` (`0x2A`) | Setzt das Sticken nach der Entsperrung fort und **schärft automatisch** die Vernäh-Geschwindigkeitsbegrenzung über `N` Stiche neu. |
| **`↩` (Rückwärts)** | `K41` (`0x29`) | Standardmäßig originale `7`-Scan-Entprellung (`~13,1 ms`), optional `--reverse-debounce fast_reverse` (`~5,6 ms` isoliert auf die Rückwärtstaste). |

![Stickeinstellungen-Menü (Set -> scr=0x01)](images/01_emb_settings.png)
*Stickeinstellungen (`Set`). Drücke **`alt.`** für Re-Home & Resume, **`♥→`** für Corner-Pause oder **`i`** für das Diagnose-Overlay.*

---

## 1. Option A Shaped Smooth-Jump (Automatisch, immer aktiv)

Lange Sticksprünge (`> 4,5 mm`) und durchgehende lange Stiche nutzen eine nach dem Potenzgesetz geformte X/Y-Beschleunigungskurve (`p = 1.25`) anstelle der abrupten `950 -> 4077 Hz`-Rampe der originalen Firmware. Sowohl der initiale Anlauf (`T0 -> T1`) als auch der asymmetrische Bremsschritt der originalen ISR (`T2 -> T0`) bleiben strikt weicher als im Original, während die Geschwindigkeitsstufen des Hauptmotors (`0xFFE49A2F..3A`) so kalibriert sind, dass der Freiraum bei angehobener Nadel erhalten bleibt.

| Profil (`--preset`) | Schrittrate | Real-ISR `10 mm`-Sprung | `T0->T1` Anlauf | `T2->T0` Bremsen | Am besten geeignet für |
|---|---|---|---|---|---|
| Stock `OP314057A` | `950 -> 4077 Hz` | `107,00 ms` | `+240,2 Hz` | `572,0k/s²` | Nur leichte Baumwolle mit festem Stickvlies |
| **`default` (`2965`)** | `820 -> 2965 Hz` | `144,63 ms` (`+37,63 ms`) | `+180,7 Hz` | `391,2k/s²` | Allgemeines alltägliches Sticken (beste Balance aus Tempo und Drehmoment) |
| **`conservative` (`2600`)** | `820 -> 2600 Hz` | `163,68 ms` (`+56,67 ms`) | `+138,6 Hz` | `293,3k/s²` | Schweres Canvas, Denim, dicke Handtücher oder mehrlagiges Fleece |

---

## 2. Automatische Vernäh-Geschwindigkeitsbegrenzung (`--tiein-stitches 8`)

Begrenzt die Motorgeschwindigkeit automatisch während der ersten **`8` Stiche** (konfigurierbar von `5..10`, begrenzt auf `--tiein-tier 8`, oder `--tiein-stitches 0` zum vollständigen Deaktivieren), wann immer eine Stichsequenz gestartet oder fortgesetzt wird.

- **Auslöser** sind Musterstart, Farbwechsel, Abschluss eines langen Sprungs (`-0x80 0x01`), Rückkehr aus **Re-Home & Resume** sowie das Drücken von **`▶■` (Start/Stopp)** zum Fortsetzen (einschließlich des Fortsetzens nach dem Auto-Stopp zum Fadenabschneiden bei Stich 7/10).
- **Berücksichtigte Grenzen.**
  - Überschreibt niemals eine langsamere manuelle Einstellung am **Geschwindigkeitsregler** des Frontpanels (`sew_periodic_housekeeping` behält stets den niedrigeren Wert bei).
  - Beschleunigt niemals langsame lange Stiche (Stufen `<= 8` wie `4`, `5` oder `7` werden unverändert durchgereicht).
  - Stellt ab Stich `N + 1` automatisch wieder die volle reguläre Geschwindigkeit her (ignoriert normale Lookahead-Aufrufe bei Stich 10).

---

## 3. Re-Home & Resume + Auto-Rewind + `0,1 mm` Micro-Nudge

Verwende diesen Ablauf immer dann, wenn ein Fadenriss, starker Stoffwiderstand oder ein Stoß dazu führt, dass der Stickschlitten Schritte verliert und die Ausrichtung nicht mehr stimmt. **Lasse den Stoff im Rahmen eingespannt**, damit beim Wiedereinsetzen des Rahmens die Positionierung erhalten bleibt.

### Schritt-für-Schritt-Bedienung

1. **Stoppe das Sticken (`▶■`)** und drücke **`Set` (`K19`)**, um die **Stickeinstellungen** zu öffnen.
2. Drücke **`alt.` (`K18`)**, um **`RE-HOME & RESUME`** zu öffnen.
  - **Zum Abbrechen ohne Homing** drücke **`Set`** (`SET=Cancel`). Dein Muster und die Stichnummer bleiben unverändert.
  - **Zum Referenzieren** nimm den Rahmen ab (**Stoff bleibt im Rahmen eingespannt!**), stelle sicher, dass Nadel und Nähfuß angehoben sind, und drücke **`OK`**.

![Bestätigungsbildschirm für Re-Home & Resume](images/02_rehome_confirm.png)

3. **Optisches Homing.** Die Bewegungssteuerungen werden vorübergehend gesperrt (`apply_lockout()`), während der X/Y-Schlitten neu referenziert (`HOMING CARRIAGE... Please wait...`). Dein Muster, alle Transformationen, Platzierungs-Offsets und der Stichzähler bleiben im Speicher erhalten.
  - *Falls das Homing fehlschlägt* (blockierte Schiene, Rahmenkollision oder blockierter Rahmensensor), erscheint ein Fehlerbildschirm ohne Neustart (wie **`FRAME SENSOR ERROR`** unten) anstelle eines Maschinen-Resets. Bei `FRAME SENSOR ERROR` beseitige das Hindernis und drücke **`OK`** für einen neuen Versuch oder **`Set`** zum sicheren Abbrechen. Alle Bewegungstasten (`Start/Stop`, Pedal, Steuerkreuz, Stich `+/-`, Farbe `+/-`, Trace, Zentrum, Ursprung, Heften, Fadenabschneider) bleiben gesperrt, während **`Set` -> `alt.`** erreichbar bleibt, damit du das Problem beheben und es erneut versuchen kannst. *(Löse während der Sperre nicht die Parkposition aus.)*

![Fehlerbildschirm für Rahmensensor ohne Reset](images/05_rehome_frame_error.png)

4. **Rahmen wieder einsetzen & Auto-Rewind wählen (`RE-HOME COMPLETE!`).**
  - Raste den Rahmen wieder fest am Schlittenarm ein.
  - Verwende **`−` / `+` (`K13` / `K14`)**, um **Auto-Rewind** zwischen **`00`** und **`10`** Stichen einzustellen (Standard `08`). Das Zurückspulen stoppt automatisch am Anfang des aktiven Farbblocks (`0x11DA0 == 0` / `0x11DC2 <= 1`), sodass es niemals in eine vorherige Farbe zurückspringt.
  - Stelle sicher, dass die **Nadel oben im OT** steht (`PORTD.6 == 1`, denn das Drücken von `OK` bei abgesenkter Nadel erzeugt einen Fehlerpiepton und bleibt auf diesem Bildschirm).
  - Drücke **`OK`**. Der Schlitten fährt sanft zur pausierten Koordinate zurück und spult `N` Stiche zurück (sowohl bei internen Mustern als auch bei USB-`.vp3`-Streams).

![Re-Home abgeschlossen und Auto-Rewind-Auswahl](images/03_rehome_complete.png)

5. **Optionales `0,1 mm` Micro-Nudge (`MICRO-NUDGE (0.1mm)`).**
  - Falls die Nadel nach dem Homing noch minimal neben dem gewünschten Einstichloch steht, tippe auf **`◀` / `▶` / `▲` / `▼`**, um die Musterplatzierung in exakten **`0,1 mm`-Schritten** feinzujustieren.
  - Der Bildschirm zeigt eindeutige Richtungswerte an (`X L/R`, `Y U/D`, zum Beispiel `X R0.3  Y U0.2`, oder `0.0` bei Null).
  - Sicherheitsverriegelungen blockieren jede Bewegung (Fehlerpiepton, null Bewegung), wenn die Nadel nicht oben im OT steht, wenn der akkumulierte Versatz `±5,0 mm` erreicht oder wenn das verschobene Muster die physischen Rahmengrenzen überschreiten würde.
  - Drücke **`OK`**, um den neuen Versatz zu übernehmen und die 8-Stich-Vernähbegrenzung zu schärfen, oder drücke **`Set`** (`SET=Undo`), um *nur* den Micro-Nudge-Versatz rückgängig zu machen und dabei das Stich-Zurückspulen beizubehalten.

![Micro-Nudge 0,1 mm Ausrichtungsbildschirm](images/04_rehome_nudge.png)

6. **Drücke `▶■` (Start/Stopp)**, um das Sticken sanft fortzusetzen.

---

## 4. Discrete Corner-Pause Positioning (`Set` -> `♥→`)

Im Gegensatz zur originalen kontinuierlichen Konturabfahrt (Trace) fährt **Discrete Corner-Pause** jeweils einen Begrenzungspunkt nach dem anderen an und wartet, bis du Stofflage und Rahmenfreiheit geprüft hast und mit **`OK`** weiterschaltest.

1. Öffne im pausierten Zustand mit einem geladenen, gültig referenzierten Muster (Motor im Leerlauf, Nadel oben im OT) **`Set` (`K19`)** und drücke **`♥→` (`K23`)**.
2. Der Schlitten fährt im Uhrzeigersinn der Reihe nach alle **5 Prüfpunkte** an.
  1. **`1/5: TOP-LEFT`**
  2. **`2/5: TOP-RIGHT`**
  3. **`3/5: BOT-RIGHT`**
  4. **`4/5: BOT-LEFT`**
  5. **`5/5: CENTER`** *(Musterzentrum über `0xFFEB302A` mit `DAT_0001300b |= 1`)*
3. Bei **`5/5: CENTER`** bringt ein Druck auf **`OK`** den Schlitten sanft zurück zum pausierten Stich (`Return`). Drücke an einem beliebigen Wegpunkt **`Set`**, um abzubrechen und direkt zum pausierten Stich zurückzukehren.
4. **Nadel-unten-Sicherheitssperre.** Das Starten von Corner-Pause, das Weiterschalten mit **`OK`** und das Abbrechen mit **`Set`** erfordern alle **Nadel oben im OT** (`Needle UP -> step`). Ist die Nadel abgesenkt, piept die Maschine und bleibt am aktuellen Wegpunkt stehen.

- Ecke 1/5 oben links ![Corner-Pause 1/5 oben links](images/06_corner_pause_tl.png)
- Zentrum 5/5 ![Corner-Pause 5/5 Musterzentrum](images/07_corner_pause_center.png)

---

## 5. 3-seitiges Diagnose-LCD-Overlay (`Set` -> `i`)

Prüfe Live-Hardwaresensoren, Motor-PWM- und Encoder-Telemetrie sowie den **exakten Firmware-Aufrufer-PC** hinter allgemeinen Meldungen wie „Maschine muss ruhen“ (`0x19`), „Oberfaden prüfen“ (`0x07`) oder „Fadenstau entfernen“ (`0x0F`). Dies funktioniert **sowohl in den Stickeinstellungen als auch in den normalen Näheinstellungen** (selbst ohne angeschlossenes Stickmodul).

- **Zum Öffnen** drücke **`Set` (`K19`)** -> **`i` (`K17`)**.
- **Zum Wechseln der Seiten** drücke **`OK`** oder die **Pfeiltasten Oben/Unten/Links/Rechts**.
- **Zum Beenden** drücke **`Set` (`K19`)** (kehrt sauber zum Einstellungsbildschirm zurück, ohne den Einstellungsmodus zu verlassen).

![Näheinstellungen Modus 4 (kein Stickmodul erforderlich)](images/11_sew_settings.png)
*Näheinstellungen (`Set`). Drücke hier **`i`**, um Näh-Stillstand-, Faden- oder Fadenabschneider-Diagnosen ohne angeschlossenes Stickmodul zu prüfen.*

- Seite 1 Live-Sensoren ![Diagnose Seite 1 Live-Sensoren](images/08_diag_page1_live.png)
- Seite 2 Geschützter kritischer Fehler ![Diagnose Seite 2 Geschützter kritischer Fehler](images/09_diag_page2_crit.png)
- Seite 3 Letztes Popup ![Diagnose Seite 3 Letztes Popup](images/10_diag_page3_popup.png)

### Seite 1 (`DIAG 1/3 LIVE`), automatisch aktualisierte Live-Telemetrie

Seite 1 aktualisiert das LCD automatisch, sobald sich ein überwachter GPIO-Port, ADC-Wert, PWM-Tastgrad, Encoder-Messwert oder Homing-Flag ändert (kein Tastendruck erforderlich).

| LCD-Feld | Quelladresse | Bedeutung |
|---|---|---|
| `C:XX` | `PORTC_PIDR` (`0x0008C04C`) | Bit `0` (`0x01`) zeigt den Puls des optischen Oberfadenbruchsensors, Bit `1` (`0x02`) den Nähfuß-unten/oben-Schalter (`1` = unten). |
| `7:XX` | `PORT7_PIDR` (`0x0008C047`) | Digitale Eingänge von Port 7 (Rahmen- und Modulsensorschalter). |
| `3:XX` | `PORT3_PIDR` (`0x0008C043`) | Bit `5` (`0x20`) zeigt den Home-Schalter des Fadenabschneider-Messers. |
| `D:XX` | `PORTD_PIDR` (`0x0008C04D`) | **Bit `6` (`0x40`) zeigt den Optosensor für Nadel oben im OT** (`1` = Nadel sicher OBEN, etwa `FF`/`40`, `0` = Nadel UNTEN, etwa `BF`). |
| `8:XX` | `PORT8_PIDR` (`0x0008C048`) | Digitale Eingänge von Port 8. |
| `A0:XX` / `A1:XX` | `0x00000952` / `0x00000954` | Geglättete 8-Bit-ADC-Kanäle, wobei `A0` der **Geschwindigkeitsregler** am Frontpanel und `A1` das **Fußpedal** ist. |
| `P:XXXX` | `TPU0_TGRB` (`0x0008811A`) | Aktiver 16-Bit-Compare-Wert des Hauptmotor-PWM-Timers. |
| `E:XX` | `DAT_00000933` (`0x00000933`) | Gezählte Encoder-Flanken im aktuellen PID-Fenster (`< 3` kann einen Langsamlauf-Stillstand auslösen). |
| `T:XX/XX` | `0x00000940` / `0x00000941` | Ziel-Geschwindigkeitsstufe und tatsächliche gerampte Motorgeschwindigkeitsstufe (`0x00` bis `0x28`, dezimal `0` bis `40`). |
| `H:AA/BB/CC` | `0x12B66` / `0x12B67` / `0x12B68` | Stick-Homing-Bytes für Aktiv, Fertig (`07` = alle Achsen fertig) und Fehler (`01`=XY, `02`=Grenzen, `04`=Rahmen). |

### Seite 2 (`DIAG 2/3 CRIT FAULT`) & Seite 3 (`DIAG 3/3 LAST POPUP`)

- **Geschützter kritischer Speicherplatz (Seite 2).** Erfasst ausschließlich kritische Stopps (`CD:19`, `CD:07`, `CD:0F`) im mit Magic-Tag geschützten SRAM bei `0x0001E810`. Nachfolgende Routinehinweise (`CD:1B` Nähfuß absenken, `CD:21` Nadel anheben) aktualisieren *nur* **Seite 3 (`0x0001E828`)**, sodass deine eigentliche Fehlerursache niemals überschrieben wird, bevor du sie prüfen kannst.
- **Kaltstart-Sicherheit.** Uninitialisierter SRAM-Müll wird als **`NO CRIT FAULT`** beziehungsweise **`NO POPUP LATCHED`** angezeigt.
- **Dekodierung von `PC:XXXXXXXX` für Meldung `CD:19` („Maschine muss ruhen“).**

| Erfasster `PC:`-Bereich | Auslösende Routine | Ursache hinter Meldung `0x19` |
|---|---|---|
| `FFE7271E .. FFE727FF` | `sew_hw_ffe7271e` | Überhitzung des Motortreibers oder Hardware-Schutzabschaltung. |
| `FFE7318C .. FFE732FF` | `sew_hw_ffe7318c` | PID-Sättigung (`param == 999`, `0x0969 == 0`). |
| `FFE733DA .. FFE7343C` | `sew_hw_ffe733da` | Encoder-Timeout (`G >= 0x01F5`, null Encoder-Impulse, daher Encoderscheibe, Riemen oder Blockade prüfen). |
| `FFE7343D .. FFE7355F` | `sew_hw_ffe7343d` | Langsamlauf-Stillstand (`E < 3` Flanken, wie in `PC:FFE73452 E:02` gezeigt) oder Brems-Timeout (`0x0946 == 0`). |

*(Prüfe bei `CD:07` den Bereich `PC:FFE73CEA` bis `FFE73DFE` sowie `PORTC.0`, und bei `CD:0F` den Messer-Home-Schalter `PORT3.5` = `0x20`.)*

---

## 6. Weiche Fußpedal-LUT & Optionen für die Rückwärts-Entprellung

- **Weiche Fußpedal- und Geschwindigkeitsregler-Kurve (`--pedal-lut soft`, Standard).** Formt die 64-Byte-Lookup-Tabelle bei `0xFFE38E3C..0xFFE38E7B` (`p = 1.45`) mit einer verifizierten sicheren **Stufe-2-Untergrenze** (`idx[0]=2, idx[16]=8, idx[32]=17, idx[48]=29, idx[63]=40`) um. Das ermöglicht feineres Dosieren bei niedriger Geschwindigkeit, ohne bei schwerem Stoff fehlerhafte `0x19`-Stillstandsabschaltungen durch Stufe 1 zu riskieren.
- **Entprellung der Rückwärtstaste (`--reverse-debounce`).**
  - **`stock` *(Standard)*** nutzt `7` CMT0-Matrix-Scans (`~13,1 ms`) und null Hooks im originalen Code.
  - **`fast_reverse` *(optional)*** setzt einen isolierten `6`-Byte-Hook bei `0xFFE6A12B`, der **nur `↩` (`K41`)** auf `3` Scans (`~5,6 ms`) verkürzt und alle anderen 47 Tasten bei `7` Scans belässt.
  - **`global3` *(optional)*** ändert `0xFFE8864D` global von `7` auf `3` für alle 48 Tasten (Risiko von Tastenprellen bei abgenutzten Schnappscheiben).

---

## 7. Build-Varianten & USB-Flashen

| Build-`.lof`-Datei | Sprung-Spitze | Geänderte Original-Code-Bytes | Einsatzzweck |
|---|---|---|---|
| `OP314057A_SmoothJump_ReHome_2965.lof` | `2965 Hz` | `14 B` (`10 B` Tie-In + `4 B` Fault PC) | **Empfohlener Alltags-Build**, alle Funktionen aktiviert |
| `OP314057A_SmoothJump_ReHome_2600.lof` | `2600 Hz` | `14 B` (`10 B` Tie-In + `4 B` Fault PC) | Schwere Stoffe und maximale Schrittmotor-Drehmomentreserve |
| `OP314057A_SmoothJump_ReHome_2965_NoCodeHooks.lof` | `2965 Hz` | **`0 B`** (nur Tabellen, Tastenzeiger & `0xFFF90000+`-Overlay) | Fallback ohne Original-Code-Änderung (ohne Tie-In & Fault-PC-Erfassung) |
| `OP314057A_SmoothJump_ReHome_2600_NoCodeHooks.lof` | `2600 Hz` | **`0 B`** | Konservativer Build ohne Original-Code-Änderung |

### Ablauf beim USB-Flashen
1. Teste das Flashen zuerst einmal mit deiner **unveränderten originalen `OP314057A.lof`**, um sicherzustellen, dass dein USB-Stick mit dem Bootloader der Maschine funktioniert.
2. Kopiere die gewünschte gepatchte `.lof`-Datei auf einen FAT32-formatierten USB-Stick und **benenne sie im Stammverzeichnis in `OP314057A.lof` um**.
3. Schalte die Maschine **AUS**, stecke den USB-Stick ein, halte **Nadel Hoch/Tief + Rückwärts (`↩`)** gedrückt, schalte sie **EIN** und warte, bis das Update abgeschlossen ist.

> [!NOTE]
> Der Patcher verändert niemals ein Flash-Byte ab `>= 0xFFFDC000`, sodass der USB-Wiederherstellungs-Bootloader immer intakt bleibt.

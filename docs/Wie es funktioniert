```markdown
# Wie es funktioniert

Dieses Dokument erklärt die Patches und Werkzeuge in eigenen Worten. Es enthält **keinen Firmware-Code**. Die wenigen aufgeführten Adressen und Werte sind lediglich die Fakten, die der Patcher benötigt, um die richtigen Bytes in deiner eigenen Kopie von `OP314057A` (v00057) zu finden. Stimmt deine Originaldatei nicht mit dem erwarteten SHA-256-Hash überein, verweigert der Patcher die Ausführung.

> [!NOTE]
> Verifiziert sowohl in der RX63N-Emulator-Testsuite als auch **getestet auf einer echten Maschine der Variante A (`OP314057A`)** (siehe [Einschränkungen](#einschränkungen)).

---

## 1. Das `.lof`-Dateiformat

Eine `.lof`-Datei ist eine Textdatei mit folgendem Aufbau.

1. Zeile 1 enthält einen ASCII-Header mit dem Namen und der Version der Firmware.
2. Darauf folgen Motorola-**S-Records** (`S0`-Header, zahlreiche `S3`-Datensätze mit 32-Bit-Adressen sowie der `S7`-Einstiegspunkt).

Die MCU ist ein Renesas RX63N mit 2 MiB Flash-Speicher, der bei `0xFFE00000` bis `0xFFFFFFFF` eingeblendet ist. Das Skript `tools/lof_tool.py` bietet folgende Funktionen.

- `unpack` wandelt alle `S3`-Datensätze in ein flaches 2-MiB-Abbild um (ungenutzte Bytes sind `0xFF`).
- `repack` schreibt ein modifiziertes Abbild zurück in S-Records und nutzt die originale `.lof`-Datei als Vorlage.
- `verify` prüft die Prüfsummen und die Anzahl der S-Records.

**Geschützter Bereich.** Alles ab `0xFFFDC000` bis zum Ende des Flash-Speichers enthält den USB-Bootloader sowie den Option-Setting-Speicher der MCU (Endianness, ID-Code). Die Werkzeuge verweigern die Ausgabe einer Datei, sobald auch nur ein einziges Byte in diesem Bereich von der Vorlage abweicht. Dadurch verhindert das System, dass ein fehlerhafter Patch den USB-Wiederherstellungsweg sperrt.

---

## 2. Patch 1 (Option A Shaped Smooth-Jump, nur Daten)

### Hintergrund
Der X- und Y-Schlitten des Stickmoduls wird von Schrittmotoren **ohne Positionsrückmeldung** angetrieben. Verliert ein Schrittmotor Schritte (etwa durch schweren Stoff, Reibung oder eine zu steile Rampe), bemerkt die Maschine dies nicht und das Stickmuster verschiebt sich.

Für jede Bewegung wählt die Firmware einen Timer-Wert pro Schritt. Eine **Lookup-Tabelle** definiert die Geschwindigkeitsrampe, wobei die ersten Einträge langsam (lange Timer-Periode) und spätere Einträge schneller (kurze Periode) sind. Kurze Bewegungen nutzen Tabelle B, lange Bewegungen (Sprünge über etwa 4,5 mm) nutzen Tabelle A (`14` Einträge, `k = 0..13`). Tabelle A erreicht bereits nach nur 13 Schritten eine hohe Schrittrate, wobei die originale Beschleunigung von etwa 257 auf rund 954 ksteps/s² hochschnellt.

Wichtig ist zudem das Ergebnis der Disassemblierung von `isr_mtu2_embroidery_x_stepper` (`0xFFEB0B2F` / `0xFFEB0EDF`) und `isr_mtu3_embroidery_y_stepper` (`0xFFEB14E8` / `0xFFEB1958`). Diese zeigt, dass die originale Bremsphase (`uVar2 == 1`) die Schritte `[T12 .. T2]` durchläuft und `T1` direkt zu `T0` überspringt, was zu einem asymmetrischen `T2 -> T0`-Bremssprung führt.

### Was sich ändert
Tabelle A existiert einmal für X (`16-Bit`-Rampenelemente) und einmal für Y (`32-Bit`-Rampenelemente). Der Timer-Takt beträgt `PCLKA/4 = 12 MHz` mit Compare-Match-Auto-Clear (`CCLR = 001`), sodass ein Reload-Wert `T_k` die Schrittrate `f_k = 12,000,000 / (T_k + 1)` ergibt.

Mit **Option A** (`--ramp-power 1.25`) bleiben die originalen Schrittmotor-ISRs zu 100 % unangetastet, während die Frequenzkurve so geformt wird, dass sowohl der initiale Anlauf (`T0 -> T1`) als auch das asymmetrische ISR-Bremsen (`T2 -> T0`) strikt unter den originalen Grenzwerten bleiben.

```text
f_k   = sqrt(f_start^2 + (f_max^2 - f_start^2) * (k / 13)^1.25)    for k = 0..13
T_k   = round(12_000_000 / f_k) - 1
hold  = T_0
start = 2 * (T_0 + 1) - 1
```

Realer ISR-Trace für eine 10-mm-Bewegung (`1 start + 14 accel[0..13] + 373 cruise + 12 decel[T12..T2, T0] + 1 hold = 400 steps`).

| Preset | `f_0` → `f_13` | `df_0` (`T0->T1`) | `T2->T0` Bremsen | `a_max` | 10 mm Real-ISR |
|---|---|---|---|---|---|
| Stock | 950 → 4077 Hz | +240,2 Hz (257,2k) | −480,4 Hz (572,0k) | 954,2k/s² | 107,00 ms |
| `--preset default` (`p=1.25`) | 820 → 2965 Hz | +180,7 Hz (164,5k) | −386,1 Hz (391,2k) | 387,3k/s² | 144,63 ms |
| `--preset conservative` (`p=1.25`) | 820 → 2600 Hz | +138,6 Hz (123,3k) | −302,0 Hz (293,3k) | 290,4k/s² | 163,68 ms |

### Nichtlineare Hauptmotor-Geschwindigkeitsstufen & `idx[0]`-Prüfung
Da Sprünge der Tabelle A und durchgehende lange Stiche (`4,5 bis 12,7 mm`) dieselbe Tabelle A nutzen, während der Hauptnadelmotor gleichzeitig läuft, besteht beim Verlangsamen von Tabelle A ohne Anpassung der Hauptmotor-Geschwindigkeitsstufen das Risiko, dass die Nadel zu früh einsticht. Die 12-Byte-Tabelle für die Stickgeschwindigkeitsstufen (`0xFFE49A2F..0xFFE49A3A`) wird daher anhand der exakten PID-Tabellen der Firmware skaliert (`tier < 8` Perioden-PID bei `0xFFE02580`, `tier >= 8` Puls-PID bei `0xFFE0254F`).

- `--preset default` (`2965 Hz`) nutzt `[4, 5, 8, 9, 11, 13, 20, 23, 25, 27, 30, 35]` (minimale PID-Reserve `1,047x`, `idx[0]=4` Bodenreserve bei 12,7 mm `1,204x`).
- `--preset conservative` (`2600 Hz`) nutzt `[3, 4, 7, 8, 10, 11, 20, 23, 25, 27, 30, 35]` (minimale PID-Reserve `1,033x`, `idx[0]=3` Bodenreserve bei 12,7 mm `1,214x`).

Eine vollständige ROM-Prüfung bestätigt, dass `sys_fs_ffe9a062` und `emb_vp3_ffe9d676` niemals `idx[0]` auswählen und Aufrufer von `sys_fs_ffe99f06` / `emb_vp3_ffea26f4` den fest kodierten Rückgabewert `5` verwerfen. Dennoch wird geprüft, dass `idx[0]` kleiner als `idx[1]` ist und innerhalb des `12,7 mm`-Nadelfensters liegt. Die Stufen für kurze Stiche der Tabelle B (`idx[6..11] = [20, 23, 25, 27, 30, 35]`) bleiben zu 100 % original, und die fest kodierten Laufzeit-Literale `{8, 11, 20}` bleiben erhalten und werden zur Build-Zeit überprüft.

---

## 3. Patch 2 (Plan A, Re-Home, Auto-Rewind & 0,1-mm-Micro-Nudge, Overlay + Tasten-Tabellen-Gates)

### Ziel
Nach einem Fadenriss oder Hängenbleiben soll der Schlitten neu referenziert werden können, **ohne** das geladene Muster, dessen Versatz, Drehung, Skalierung oder die aktuelle Stichnummer zu verlieren. Optional sollen einige Stiche zurückgespult werden, um den Faden sauber über bestehenden Stichen zu verriegeln, und die Ausrichtung soll vor dem Fortsetzen in `0,1 mm`-Schritten feinjustiert werden können. Die originale Firmware führt eine Referenzfahrt nur beim Einschalten durch (und setzt dabei den Musterzustand zurück), während fatale Startfehler-Popups einen Software-Reset der MCU auslösen.

### Wo der Code liegt
- Plan A, Plan B, Kandidat 7, Kandidat 5 und Kandidat 8 (`fast_reverse`) werden gemeinsam in einem einzigen dynamischen `RxAsm(0xFFF90000)`-Durchlauf im ungenutzten `0xFF`-Flash assembliert (`5.068` Bytes `0xFFF90000..0xFFF913CB` in der Standardkonfiguration `2965`, beziehungsweise `4.747` Bytes `0xFFF90000..0xFFF9128A` mit `--tiein-stitches 0 --no-diag-fault-hook --reverse-debounce stock`). Der Patcher prüft, ob dieser Bereich leer (`0xFF`) ist und strikt unterhalb von `0xFFFDC000` liegt.
- Insgesamt werden `35` 4-Byte-**Funktionszeiger** in den ROM-Tastenzuordnungstabellen umgeleitet (`32` für Plan A und `3` für die Kandidaten 5 und 7).
  - `0xFFE4B194` leitet in den Stickeinstellungen `alt.` (`K18`) auf das Overlay für Re-Home & Resume um.
  - `0xFFE4B1A8` leitet in den Stickeinstellungen `Mem ->` (`K23`) auf Kandidat 7 (Discrete Corner-Pause Positioning) um.
  - `0xFFE4B190` und `0xFFE0323C` leiten `i` (`K17`) in den Stickeinstellungen sowie `i` (`K17`) in den Näheinstellungen (`mode=4`) auf Kandidat 5 (3-seitiges Diagnose-LCD-Overlay) um.
  - `28` Zeiger über `scr=0x1c / 0x1d / 0x1e` verweisen auf kleine Trampoline, die `(DAT_00012b68 & 7) == 0` prüfen, sodass Stich `+/-`, Farbe `+/-`, Spiegeln `X/Y`, Steuerkreuz, Heften und Konturabfahrt `CW/CCW` während einer Homing-Fehler-Sperre keinen unreferenzierten Schlitten physisch bewegen können (`0` Stack-Overhead).
  - `3` Zeiger für `Set` (`K19` auf `scr=0x1c / 0x1d / 0x1e`) ermöglichen während der Sperre einen sicheren Einstieg in die Stickeinstellungen (`scr=0x01`), ohne den originalen Scan des `Y`-Rahmensensors auszulösen.

### Ablauf, Auto-Rewind & Micro-Nudge
```text
Set  → alt.                      (nur wenn NICHT gestickt wird, sonst Fehlerpiepton)
  screen 1: "RE-HOME & RESUME / 1.Remove hoop (keep fabric in!) / 2.Raise needle/foot"
     SET (jede Taste außer OK) → sicher abbrechen, zurück zum Stick-Hauptbildschirm
     OK                        ↓
  screen 2: "HOMING CARRIAGE... Please wait..."
     sichere Callee-Saved R6–R13 (PUSHM R6-R13 / POPM R6-R13)
     sofort apply_lockout() ausführen (DAT_00012b5c &= ~4, DAT_00013010 &= ~2, DAT_00013009 |= 2)
     die drei Homing-Status-Bytes löschen (0x12B66..68, Muster-/Stichstatus bleibt erhalten)
     1) optisches XY-Homing      → bei Fehler: kein Reset, "XY HOMING ERROR" + volle Sperre
     2) Offset / Rahmengrenzen X → bei Fehler: kein Reset, "BOUNDS HOME ERROR" + volle Sperre
     3) Y-Rahmensensor-Scan      → bei Fehler: "FRAME SENSOR ERROR" mit OK=Retry / SET=Abort (+ Sperre)
  falls kein Muster geladen (DAT_000101f0 & 1 == 0):
     zeige "No design loaded. / Press OK to exit.", halte DAT_00012b5c Bit 2 gesperrt,
     stelle Valid-Hoop-Bit wieder her (0x13010 |= 2 falls Bit 0 gesetzt), zeichne scr=0x1c neu und kehre zurück
  screen 3: "RE-HOME COMPLETE! / Re-attach hoop now. / Rewind: 08 st (-/+) / OK=Go  -/+=Rewind"
     K13 (Stich-) / K14 (Stich+) stellen Rückspulwert N in 0..10 ein (Standard --rewind-stitches 8)
     OK:
       1) erfordert Nadel oben OT (PORTD_PIDR Bit 6 == 1), sonst Fehlerpiepton & Verbleib auf screen 3
       2) stelle Valid-Hoop wieder her (0x13010 |= 2 falls erkannt), lösche Bewegungs-Flags (0x12B5C Bit 2 bleibt 0!)
       3) rufe emb_ui_ffeb2b1e(0) auf, um sanft zur pausierten Stichkoordinate zurückzukehren:
          - prüft definierten 0/1-Rückgabewert in R1; falls R1 == 0, volle Sperre erneut anwenden,
            nicht-blockierendes Popup-Flag DAT_000020b9 = 0 löschen, piepen und
            RE-HOME COMPLETE! sauber über jedes 0x21/0x22-Popup neu zeichnen ohne DAT_00012b5c zu entsperren
       4) aktiviere DAT_00012b5c |= 4, dann Schleife über emb_vp3_ffe9c823(0) bis zu N Mal
          (stoppt sofort bei DAT_000101f1 & 0x20 USB-Fehler, 0x11DA0 == 0 oder 0x11DC2 <= 1;
           funktioniert identisch für interne ROM- und USB-.vp3-Streams)
  screen 4: "MICRO-NUDGE (0.1mm) / X R0.3  Y U0.2 / Arrows=0.1mm / OK=Resume SET=Undo"
     Steuerkreuz-Schritt (originale Polarität Links dx=+1, Rechts dx=-1, Oben dy=+1, Unten dy=-1;
     LCD zeigt explizite L/R- & U/D-Beträge oder "0.0" bei Null):
       1) erfordert Nadel oben OT (PORTD_PIDR Bit 6 == 1), sonst Fehlerpiepton (keine Bewegung)
       2) begrenzt akkumuliertes accX/accY auf +-50 (+-5,0 mm)
       3) prüft physische Schlittengrenzen (-2 - max_raw .. 2 - min_raw) sowie Live-Muster-im-Rahmen-Grenzen
          über das originale emb_ui_ffeab925(0/1); setzt Offsets zurück & piept bei Überschreitung
       4) ruft sync_emb_move auf (emb_ui_ffeb0016(dx, dy, 4) + begrenztes Warten über 0x02000000 Iterationen auf
          (0x12B65 & 1)==0 und (0x12B80 & 1)==0, ca. 4,2-6,3 s bei 96 MHz ICLK, um 5,0-mm-Rückgängig-Fahrten
          sicher abzudecken; während Micro-Nudge ist DAT_00011dbc & 0x20 stets 0):
          bei Timeout -> Schrittmotoren stromlos schalten (emb_ui_ffeb1029), spekulative
          DAT_0001300c/e zurücksetzen, Fehler speichern & sauber mit voller Sperre abbrechen
     SET:
       erfordert Nadel oben OT falls accX/accY != 0, setzt dann accX/accY auf DAT_0001300c/e & Schlitten
       per sync_emb_move zurück (Stich-Rückspulung bleibt erhalten) → emb_vp3_ffe9bb48() → scr=0x1c neu zeichnen
     OK:
       übernimmt feinjustierte Offsets → emb_vp3_ffe9bb48() (schärft Plan-B-Vernähbegrenzung) → scr=0x1c neu zeichnen
```

Bei jedem abgebrochenen Homing-Schritt deaktiviert `apply_lockout()` Start/Stopp sowie das Fußpedal, löscht das Rahmen-Gültig-Bit (`0x13010`), blockiert den Fallback auf die aktuelle Position (`0x13009`), stoppt und schaltet die Schrittmotoren stromlos und erhält das geladene Muster samt Stichzähler. `Set -> alt.` bleibt sicher erreichbar, sodass die bedienende Person ein Hindernis beseitigen und das Re-Home abschließen kann.

---

## 4. Patch 3 (Plan B, Automatische Vernäh-Geschwindigkeitsbegrenzung, 2 optionale ROM-Hooks)

### Ziel & Aufbau
Der Patch sorgt für einen sauberen Anlauf nach Farbwechseln, langen Sprüngen (`-0x80 0x01`) sowie nach Re-Home oder Start/Stopp-Fortsetzung, indem die Stichmotorgeschwindigkeit für die ersten `N` (`5..10`, Standard `--tiein-stitches 8`) Stiche auf `--tiein-tier` (Standard `8`) begrenzt wird, ohne jemals langsame Langstich-Stufen oder manuelle Begrenzungen über den Geschwindigkeitsregler zu verändern. Die Option `--tiein-stitches 0` lässt Plan B vollständig weg (**0 originale Code-Bytes überschrieben**).

### Mechanismus
Da `_INITSCT` (`C$BSEC`/`C$DSEC`) BSS und DATA nur bis `0x0001D33C` initialisiert, ist der rohe SRAM bei `0x0001E800` beim Einschalten echter Hardware uninitialisiert. Plan B speichert daher einen **32-Bit-Zustand mit Magic-Tag** in `0x0001E800..03` (`0x54494501` für geschärft `"TIE\x01"`, `0x54494502` für aktiv `"TIE\x02"`, `0` für inaktiv), sodass zufällige Einschaltwerte niemals eine fehlerhafte Begrenzung auslösen.

1. **Hook 1 (`0xFFE9BB48`)** ersetzt den 6-Byte-Prolog `MOV.L #0x11DDD, R14` von `emb_vp3_ffe9bb48` durch `BRA.A tiein_arm_hook; NOP; NOP` (nachdem geprüft wurde, dass 0 ROM-Sprünge oder Zeiger auf `0xFFE9BB49..4D` verweisen).
  - `tiein_arm_hook` verwendet ausschließlich **`R14`** (`0` Stack-Bytes, `[SP]` bleibt unberührt), prüft `[SP] != 0xFFE9BDAC`, damit der normale Lookahead-Aufrufer bei Stich 10 (`0xFFE9BDA9`) niemals mitten im Block neu schärft, schreibt `0x0001E800 = 0x54494501` (`TIEIN_MAGIC_ARMED`), führt `MOV.L #0x11DDD, R14` aus und springt zurück zu `0xFFE9BB4E`.
2. **Hook 2 (`0xFFE9BC25`)** ersetzt den 4-Byte-Aufruf `BSR.A emb_ui_ffea84fa` innerhalb von `emb_vp3_ffe9bb74` durch `BSR.A tiein_clamp_hook`.
  - Dieser implementiert eine ausfallsichere **32-Bit-Magic-Zustandsmaschine** in `0x0001E800`.
    - Bei `0x54494501` (geschärft) wird `0x54494502` (`TIEIN_MAGIC_ACTIVE`) geschrieben, `DAT_00011ddd = 10 - N` vorgeladen, sodass der originale Lookahead direkt nach Stich `N` die reguläre Geschwindigkeit wiederherstellt, und `R1 = min(R1, CAP_TIER)` vor dem Sprung zu `emb_ui_ffea84fa` begrenzt.
    - Bei `0x54494502` (aktives Fenster) wird bei `DAT_00011ddd != 0` weiterhin `R1 <= CAP_TIER` begrenzt (was verhindert, dass Lookahead-Auslöser bei `DAT_00011dbd & 0x10` während der Stiche `2..N` die Geschwindigkeit über `CAP_TIER` anheben). Sobald `DAT_00011ddd == 0` erreicht ist, wird `0x0001E800 = 0` gelöscht und die wiederhergestellte reguläre Stufe unbegrenzt durchgereicht.
    - Jeder andere Wert (einschließlich `0`, `0x01`, `0x02`, `0xA5`, `0xFF`, `0x54494500`, `0x54494503`) setzt `0x0001E800 = 0` und springt direkt und unbegrenzt zu `emb_ui_ffea84fa`.
3. **Verhalten von Geschwindigkeitsregler & Start/Stopp.**
  - `sew_periodic_housekeeping` (`0xFFE739FF`) erzwingt kontinuierlich `if slider < target` dann `target = slider`, sodass die Begrenzung von `emb_ui_ffea84fa` niemals eine langsamere Einstellung am Frontregler überschreibt und `min(R1, CAP_TIER)` niemals langsamere lange Stiche (etwa Stufe `4` oder `5`) beschleunigt.
  - **Beabsichtigtes Start/Stopp- & Auto-Stopp-Verhalten.** Jede Pause und Fortsetzung durch die bedienende Person (`Start/Stop`) ruft `emb_vp3_ffe9bb48()` auf (einschließlich der Fortsetzung nach dem Auto-Stopp zum Fadenabschneiden bei Stich 7/10), was die Vernäh-Geschwindigkeitsbegrenzung über `N` Stiche als zusätzliche Sicherheit beim Wiederanlauf absichtlich neu schärft.

### Verifizierungshinweise
Alle Funktionen wurden im RX63N-Emulator über alle vier Produktions-Builds (`2965`, `2600`, `2965_NoCodeHooks`, `2600_NoCodeHooks`) sowie mit `--reverse-debounce fast_reverse` und `global3` verifiziert.

- Ungestubbte 10-mm-Bewegungen (`MTU2`/`MTU4` Compare-Match-ISR) auf X und Y bestätigten exakte Werte für `start`, `accel[0..13]`, `373` konstante Schritte, asymmetrisches `decel[T12..T2,T0]`, `hold` und die finalen Mikroschritt-Positionen sowie `emb_ui_ffea84fa` über alle 12 Geschwindigkeitsstufen (einschließlich `{8, 11, 20}`).
- Alle `31/31` ungesperrten Durchreichpfade der Tastentabelle (`SP`-Balance + `R6..R13`-Canaries), der gesperrte `K19`-Set-Abbruch, alle `15` gesperrten Bedienelemente (einschließlich Fußpedal, Fadenabschneider, Zentrum, Ursprung, Konturabfahrt, Stich/Farbe/Spiegeln/Steuerkreuz/Heften/Start/Stopp) sowie alle `9` Pfade von Re-Home, Rewind und Micro-Nudge wurden fehlerfrei bestanden. Dazu gehören die Absicherung ohne geladenes Muster, die Nadel-unten-Sperre bei `RE-HOME COMPLETE!` OK und die `0x20B9`-Bereinigung samt erneuter Sperre bei `emb_ui_ffeb2b1e(0)==0`, reales internes VP3-Zurückspulen für `N=0` und `N=8`, Farbblock-Grenzklemmung, realer virtueller USB-FatFs-Stream (`disk_status`/`disk_read`) samt 8-Byte-`-0x80 0x02`-Langsprung-Rewind und anschließendem Vorwärtsstich, Ablehnung von Steuerkreuz und `SET` bei abgesenkter Nadel, pixelgenaue `X R0.3  Y U0.2`-LCD-Darstellung, `SET`-Rückgängigmachen, 4-Wand-3-Tap-Rahmenbegrenzung (`K28`/`K30`/`K31`/`K29`) sowie weiche `±50`-Grenzen, ungestubbte Real-ISR-Schlittenbewegung (`addrEmbMove=0`), `0x02000000`-Timeout-Rollback in `sync_emb_move` und USB-Rewind-Abbruch bei `0x101F1 & 0x20`.
- Für Plan B wurden verifiziert das saubere Löschen und unbegrenzte Durchreichen von Kaltstart-SRAM-Zufallsmustern (`0x01`, `0x02`, `0xA5`, `0xFF`, `0x54494500`, `0x54494503`), die Begrenzung der Stiche `1..N`, die Wiederherstellung ab Stich `N+1`, das Nicht-Neuschärfen bei Stich 10 (`0xFFE9BDAC`), die Lookahead-Begrenzung mitten im Fenster bei `0x11DBD & 0x10` (`Stiche 2..N`), das Schärfen nach langen Sprüngen (`-0x80 0x01`), das unveränderte Durchreichen langsamer Langstiche (`idx[1..2] <= 8`), das funktionsübergreifende Schärfen von Plan B durch Plan-A-Re-Home sowie null Änderungen an originalen Instruktionen bei `--tiein-stitches 0 --no-diag-fault-hook --reverse-debounce stock`.
- **Kandidat 7 (`TestCornerPause`)** bestand alle 5 Sicherheitsprüfungen vor dem Einstieg (`DAT_00012b68`, `0x13010`, `0x101F0`, `0x11DBC`, `PORTD.6`), die vollständige 6-Wegpunkte-Tour im Uhrzeigersinn (`TL -> TR -> BR -> BL -> Design Center (0xFFEB302A) -> Return`), die Nadel-unten-Prüfung mitten in der Sequenz, das sichere Pausieren bei `emb_ui_ffeb2b1e(0)==0` samt `DAT_000020b9`-Popup-Bereinigung sowie den `SET`-Abbruch mitten in der Sequenz mit `DAT_00013008 & 0xF8 == 0` und ausgeglichenem `SP` / `R6..R13`.
- **Kandidat 5 (`TestDiagnosticOverlay`)** bestand die Ablehnung von Kaltstart-SRAM-Müll (`NO CRIT FAULT` / `NO POPUP LATCHED`), die gedrosselte Live-Auto-Aktualisierung auf Seite 1, den Dual-Slot-Schutz für kritische Fehler (`0x19`/`0x07`/`0x0F` bei `0x0001E810` bleiben erhalten, wenn `0x1B`/`0x21`-Popups `0x0001E828` überschreiben) sowie die Hex-Darstellung und das saubere Verlassen des LCDs im Nähmodus 4 ohne Stickmodul (`Set -> i`) unter Beibehaltung von `mode=4`.
- **Kandidat 8 (`TestPedalAndReverse`)** bestand die Monotonie der 64-Byte-Soft-LUT (`idx[0]=2, idx[16]=8, idx[32]=17, idx[48]=29, idx[63]=40`, sicherer Tier-2-Boden) in `sew_periodic_housekeeping`, den `stock`-Standard mit 7 Scans (`~13,1 ms`), das isolierte `fast_reverse` (`K41 = 3` Scans `~5,6 ms`, während `K28/K32/K19 = 7` Scans behalten und 2-Scan-Prellen abgelehnt wird) sowie `global3` mit exakt 1 Byte Änderung (`0xFFE8864D` von `7` auf `3`).

---

## 5. Zusätzliche Module (Kandidaten 7, 5 und 8)

- **Kandidat 7 (Discrete Corner-Pause, `K23` `Mem ->` bei `0xFFE4B1A8`)** fährt im Uhrzeigersinn schrittweise die 4 Ecken des Stickmusters (`0xFFEB3412/35CA/36A6/34EE`) und das **Musterzentrum** (`0xFFEB302A` mit `DAT_0001300b |= 1`) an, bevor `emb_ui_ffeb2b1e(0)` zur Rückkehr aufgerufen wird. Jeder Schritt prüft Nadel oben OT (`PORTD.6`), löscht `DAT_000020b9 = 0` beim modalen Neuzeichnen und prüft `emb_ui_ffeb2b1e(0)` auf `R1 != 0`.
- **Kandidat 5 (Diagnose-LCD-Overlay, `K17` `i` bei `0xFFE4B190` Sticken / `0xFFE0323C` Nähen)** lässt sich sowohl in den Stickeinstellungen als auch in den Näheinstellungen (`mode=4`) öffnen. **Seite 1** aktualisiert Live-GPIO-Ports, ADC-Ringe, TPU-PWM, Encoder-Flanken/Abstand und Homing-Flags automatisch, sobald `sew_hw_ffe6a086() == 0` eine Änderung feststellt. **Seite 2** (`0x0001E810`) speichert den letzten kritischen Fehler (`0x19`, `0x07`, `0x0F`) samt exaktem `[SP]`-Aufrufer-PC. **Seite 3** (`0x0001E828`) speichert das letzte Popup. Beide Speicherbereiche sind durch den Magic-Wert `0x44494147` geschützt.
- **Kandidat 8 (Fußpedal-LUT & Rückwärts-Entprellung).** `--pedal-lut soft` (`p=1.45` bei `0xFFE38E3C..7B`) verwendet Stufe 2 als Untergrenze, da Stufe 1 bei `0xFFE02580[1]` im Schnitt nur `2,79` Encoder-Flanken pro Fenster liefert und damit unter der Stillstandsschwelle von `3` (`sew_hw_ffe7343d`) liegt. `--reverse-debounce` steht standardmäßig auf `stock` (`7` Scans bei `~1,867 ms` pro CMT0-Scan), mit den optionalen Modi `fast_reverse` (`0xFFE6A12B`, nur `K41` auf `3` Scans) oder `global3` (`0xFFE8864D` von `7` auf `3`).

---

## 6. Der Emulator (Prüfung vor dem Flashen)

`emulator/SewingEmulator.java` führt die Firmware auf dem P-Code-Emulations-Framework von Ghidra (RX-Prozessormodul) aus. Es handelt sich **nicht** um ein taktgenaues Modell, sondern es stellt genau so viel Hardware bereit, wie zum Booten nötig ist.

- LCD-Framebuffer-Erfassung (128×64, 1 bpp) und ein Web-Frontpanel mit Tastenmatrix
- Timer-Tick und ADC-Werte (Fußpedal, Geschwindigkeitsregler)
- Ein virtuelles Data-Flash-EEPROM, damit das Speichern von Einstellungen nicht den Hardwarefehler-Halt der Firmware auslöst
- Stickmodul-Stubs, bei denen Sensoren „angeschlossen“ melden und Homing sowie Schlittenbewegungen standardmäßig schnell abschließen
- Native Abkürzungen für langsame Bildverarbeitungs-Hilfsfunktionen, damit Mustervorschauen in wenigen Sekunden erscheinen

Der Prüfmodus (`--check`) bootet über eine feste Anzahl von Schritten und meldet Prüfsummen, unangetasteten Bootloader, plausiblen Reset-Vektor, Erreichen von `main`, laufende Hauptschleife, keine CPU-Ausnahme oder fatalen Halt sowie einen Stack innerhalb der Grenzen. Ein bestandener Test beweist **nicht**, dass die Mechanik der Maschine einwandfrei arbeitet.

---

## 7. Eigenes Reverse Engineering

Dieses Repository liefert bewusst keine Analysedatenbank mit. Um deine eigene Firmware zu untersuchen, gehe wie folgt vor.

1. Führe `python3 tools/lof_tool.py unpack firmware/OP314057A.lof work/stock.bin` aus.
2. Importiere `work/stock.bin` in Ghidra mit der Sprache *Renesas RX* (Little Endian, RXv1/v2) und der Basisadresse `0xFFE00000`.
3. Blende den RAM bei `0x00000000` (128 KiB), Peripherie bei `0x00080000` und Data-Flash bei `0x00100000` ein.
4. Arbeite dich von außen nach innen vor, beginnend beim Reset-Vektor an `0xFFFDBFFC`, weiter zu `main`, dann zu den auf dem LCD angezeigten Zeichenketten und schließlich zu den Timer-Interrupt-Handlern, in denen die Schrittmotor-Rampen ausgelesen werden.

Behalte dein Ghidra-Projekt und die Decompiler-Ausgaben **lokal** (sie sind über `.gitignore` ausgeschlossen).

---

## Einschränkungen

- Getestet auf einer echten Maschine der Variante A (`OP314057A`). Beginne nach dem Flashen eines neuen Custom-Builds oder einer eigenen Geschwindigkeitstabelle dennoch immer auf Probestoff bei niedriger Geschwindigkeit und beobachte die ersten Bewegungen.
- Es wird ausschließlich die Firmware `OP314057A` v00057 (Hardware-Variante A) unterstützt, da die Patch-Adressen spezifisch für diese Version sind.
- Langsamere Tabelle-A-Profile verlängern die Sprungdauer bei großen Mustern (`+37,63 ms` bei 2965 Hz oder `+56,67 ms` bei 2600 Hz pro 10-mm-Sprung im realen asymmetrischen ISR-Trace).
- **Hinweis zur Parkposition.** Die originale Parkposition (`emb_ui_ffead04f`) prüft nur, ob aktiv gestickt wird, nicht aber auf Homing-Fehler in `DAT_00012b68`. Schließe erst ein Re-Home ab, bevor du die Parkposition aufrufst, falls ein früherer Homing-Versuch abgebrochen wurde.
- Re-Home & Resume setzt voraus, dass der Stoff eingespannt bleibt und der Rahmen exakt wieder in derselben Position einrastet.

```

# Technische Funktionsweise (*How it works*)

Dieses Dokument erklärt die Patches und Werkzeuge in eigenen Worten. Es enthält **keinen Hersteller-Firmwarecode**; die wenigen genannten Adressen und Werte sind ausschließlich die Parameter, die der Patcher benötigt, um die passenden Stellen in deiner eigenen Kopie von `OP314057A` (v00057) zu finden. Stimmt die SHA-256-Prüfsumme deiner Originaldatei nicht überein, bricht der Patcher ab.

> [!NOTE]
> Der `v0.1.0`-Funktionsumfang wurde in der RX63N-Emulator-Testsuite und **an einer echten Maschine der Variante A (`OP314057A`)** getestet. Der neue **`v0.2.0` USB-Nähmuster-Loader** inklusive Pattern Designer ist im Emulator verifiziert, aber **noch nicht auf echter Hardware getestet** (siehe [Einschränkungen](#einschränkungen)).

---

## 1. Das `.lof`-Dateiformat

Eine `.lof`-Datei ist eine reine Textdatei:

1. Zeile 1: Ein ASCII-Header mit Firmware-Name und -Version.
2. Motorola **S-Records** (`S0`-Header, viele `S3`-Datensätze mit 32-Bit-Adressen, `S7`-Einsprungadresse).

Der Mikrocontroller ist ein Renesas RX63N mit 2 MiB Flash-Speicher unter `0xFFE00000–0xFFFFFFFF`. `tools/lof_tool.py`:

- `unpack`: Wandelt alle `S3`-Datensätze in ein flaches 2-MiB-Abbild um (unbenutzte Bytes sind `0xFF`).
- `repack`: Schreibt ein geändertes Abbild anhand der Original-`.lof`-Vorlage zurück in S-Records.
- `verify`: Prüft alle S-Record-Prüfsummen und Zähler.

**Geschützter Bereich:** Alles ab `0xFFFDC000` bis zum Flash-Ende enthält den USB-Bootloader und die MCU-Option-Bytes (Endianness, ID-Code). Die Werkzeuge verweigern die Ausgabe, wenn sich dort auch nur ein Byte von der Vorlage unterscheidet. Dadurch bleibt der USB-Recovery-Pfad jederzeit geschützt.

---

## 2. Sanfte Sprungrampen / Smooth-Jump (nur Daten-Tabellen, Original-ISRs unangetastet)

### Hintergrund
Der X- und Y-Schlitten des Stickaggregats wird von Schrittmotoren **ohne Positionsrückmeldung** angetrieben. Verliert ein Schrittmotor Schritte (schwerer Stoff, Zug, zu steile Rampe), bemerkt die Maschine das nicht und das Motiv verschiebt sich.

Für jede Bewegung wählt die Firmware einen Timer-Wert pro Schritt. Eine **Lookup-Tabelle** bestimmt die Rampe: die ersten Einträge sind langsam (lange Timer-Periode), spätere schneller. Kurze Bewegungen nutzen Tabelle B, lange Bewegungen (Sprünge, grob `> 4,5 mm`) nutzen Tabelle A (`14` Einträge, `k = 0..13`). In der Original-Firmware steigt die Beschleunigung dort von ~257 auf ~954 ksteps/s².

Die Disassemblierung von `isr_mtu2_embroidery_x_stepper` (`0xFFEB0B2F` / `0xFFEB0EDF`) und `isr_mtu3_embroidery_y_stepper` (`0xFFEB14E8` / `0xFFEB1958`) zeigt zudem, dass die Bremsphase (`uVar2 == 1`) `[T12 .. T2]` durchläuft und **`T1` überspringt**, also direkt von `T2` auf `T0` bremst.

### Was geändert wird
Tabelle A existiert einmal für X (`16-Bit`-Elemente) und einmal für Y (`32-Bit`-Elemente). Der Timertakt beträgt `PCLKA/4 = 12 MHz` mit Auto-Clear (`CCLR = 001`), sodass ein Reload-Wert `T_k` der Rate `f_k = 12.000.000 / (T_k + 1)` entspricht.

Mit einer **geformten Potenzkurve** (`--ramp-power 1.25`) bleiben die Original-Stepper-ISRs zu 100 % unangetastet, während sowohl der Startsprung (`T0 -> T1`) als auch das asymmetrische Abbremsen (`T2 -> T0`) strikt unter den Werkslimits bleiben:

```text
f_k   = sqrt(f_start^2 + (f_max^2 - f_start^2) * (k / 13)^1.25)    für k = 0..13
T_k   = round(12_000_000 / f_k) - 1
hold  = T_0
start = 2 * (T_0 + 1) - 1
```

| Profil | `f_0` → `f_13` | `df_0` (`T0->T1`) | `T2->T0` Bremsen | `a_max` | 10 mm reale ISR |
|---|---|---|---|---|---|
| Original | 950 → 4077 Hz | +240,2 Hz (257,2k) | −480,4 Hz (572,0k) | 954,2k/s² | 107,00 ms |
| `--preset default` (`p=1.25`) | 820 → 2965 Hz | +180,7 Hz (164,5k) | −386,1 Hz (391,2k) | 387,3k/s² | 144,63 ms |
| `--preset conservative` (`p=1.25`) | 820 → 2600 Hz | +138,6 Hz (123,3k) | −302,0 Hz (293,3k) | 290,4k/s² | 163,68 ms |

### Nichtlineare Hauptmotor-Stufen & `idx[0]`-Prüfung
Da Tabelle-A-Sprünge und kontinuierliche Langstiche (`4,5–12,7 mm`) dieselbe Tabelle nutzen, werden die 12 Geschwindigkeitsstufen (`0xFFE49A2F..0xFFE49A3A`) über die exakten PID-Tabellen (`0xFFE02580` für `tier < 8`, `0xFFE0254F` für `tier >= 8`) mitabgesenkt:

- `--preset default` (`2965 Hz`): `[4, 5, 8, 9, 11, 13, 20, 23, 25, 27, 30, 35]` (min. PID-Reserve `1,047x`; `idx[0]=4` @12,7 mm `1,204x`)
- `--preset conservative` (`2600 Hz`): `[3, 4, 7, 8, 10, 11, 20, 23, 25, 27, 30, 35]` (min. PID-Reserve `1,033x`; `idx[0]=3` @12,7 mm `1,214x`)

Die Kurzstich-Stufen (`idx[6..11] = [20, 23, 25, 27, 30, 35]`) sowie die im Code fest verdrahteten Literale `{8, 11, 20}` bleiben vollständig erhalten.

---

## 3. Re-Home & Resume, Auto-Rewind & `0,1 mm` Micro-Nudge (Overlay + Tasten-Gates)

### Speicherort
- Alle Erweiterungen (Re-Home & Resume, Anstich-Begrenzung, Corner-Pause, Diagnose-Overlay, USB-Nähmuster und optionale Rückwärts-Entprellung) werden gemeinsam in einem einzigen `RxAsm(0xFFF90000)`-Lauf in leerem `0xFF`-Flash assembliert (`8.472` Bytes `0xFFF90000..0xFFF92117` im Standard-Build; `4.750` Bytes `0xFFF90000..0xFFF9128D` mit `--tiein-stitches 0 --no-diag-fault-hook --reverse-debounce stock --no-usb-sew-patterns`).
- `36` 4-Byte-**Funktionszeiger** in den Tasten-Dispatch-Tabellen werden umgeleitet:
  - `0xFFE4B194`: Stick-Einstellungen `alt.` (`K18`) → Re-Home & Resume.
  - `0xFFE4B1A8`: Stick-Einstellungen `Mem ->` (`K23`) → Punkt-für-Punkt Corner-Pause.
  - `0xFFE4B190` & `0xFFE0323C`: `i` (`K17`) in Stick- & Näh-Einstellungen (`mode=4`) → 3-seitiges Diagnose-Overlay.
  - `0xFFE03254`: Näh-Einstellungen (`mode=4`) `Mem ->` (`K23`) → USB-Nähmuster-Loader (`0:/SEWMOD.BIN`).
  - `28` Zeiger auf `scr=0x1c / 0x1d / 0x1e` → Trampoline mit `(DAT_00012b68 & 7) == 0`-Prüfung sperren jede unreferenzierte Bewegung bei Fehler (`0` Stack-Overhead).
  - `3` Zeiger für `Set` (`K19` auf `scr=0x1c / 0x1d / 0x1e`) → öffnen `scr=0x01` sicher ohne erneuten Y-Rahmensensor-Scan.

### Ablauf & Absicherung
- Sichert/restauriert `R6–R13` sauber über `PUSHM R6-R13` / `POPM R6-R13`.
- Sperrt zu Homing-Beginn per `apply_lockout()` Start/Stopp, Pedal, gültigen Rahmen und Fallback-Fahrt (`0x12B5C`, `0x13010`, `0x13009`).
- Alle 3 Homing-Fehler zeigen nicht-zurücksetzende Dialoge statt MCU-Reset (`0x1E`), bewahren Motiv/Stichzähler und halten `Set -> alt.` erreichbar.
- Nach erfolgreichem Homing: prüft `PORTD.6 == 1` (Nadel TDC oben), ruft `emb_ui_ffeb2b1e(0)` auf und prüft `R1 != 0` (bei `R1 == 0` wird `apply_lockout()` wiederhergestellt, `DAT_000020b9 = 0` bereinigt und `RE-HOME COMPLETE!` sauber neu gezeichnet).
- Danach läuft die begrenzte Rückspulschleife (`emb_vp3_ffe9c823(0)` bis `N` Stiche, stoppt sofort bei `0x11DA0 == 0`, `0x11DC2 <= 1` oder USB-/FatFs-Fehler `DAT_000101f1 & 0x20`), gefolgt vom `0,1 mm`-Micro-Nudge mit `±5,0 mm`-Limit, physischer & `emb_ui_ffeab925`-Rahmenprüfung sowie `sync_emb_move` (`0x02000000` Timeout-Schutz für `5,0 mm` Undo-Fahrten).

---

## 4. Automatische Anstich-Begrenzung (2 optionale ROM-Hooks)

Da `_INITSCT` nur bis `0x0001D33C` initialisiert, liegt der Zustand als **32-Bit-Magic-Wort** unter `0x0001E800..03` (`0x54494501` = armed `"TIE\x01"`, `0x54494502` = active `"TIE\x02"`, `0` = idle). Uninitialisierter SRAM-Müll beim Kaltstart wird verworfen und auf `0` zurückgesetzt.

1. **Hook 1 (`0xFFE9BB48`)**: Leitet den 6-Byte-Prolog von `emb_vp3_ffe9bb48` auf `tiein_arm_hook` um (`R14`-only, `0` Stack, prüft `[SP] != 0xFFE9BDAC`, damit normaler Stich-10-Lookahead nicht neu scharf schaltet).
2. **Hook 2 (`0xFFE9BC25`)**: Leitet `BSR.A emb_ui_ffea84fa` in `emb_vp3_ffe9bb74` auf `tiein_clamp_hook` um, lädt `DAT_00011ddd = 10 - N` vor und begrenzt `R1 = min(R1, CAP_TIER)` für Stiche `1..N`, ohne langsamere Langstiche oder den Front-Geschwindigkeitsregler zu übersteuern.

---

## 5. Zusätzliche Module (Corner-Pause, Diagnose-Overlay, Pedal/Rückwärts)

- **Corner-Pause (`K23` @ `0xFFE4B1A8`)**: Fährt im Uhrzeigersinn die 4 Ecken (`0xFFEB3412/35CA/36A6/34EE`) und die **Motiv-Mitte** (`0xFFEB302A` mit `DAT_0001300b |= 1`) an und kehrt via `emb_ui_ffeb2b1e(0)` zurück. Jeder Schritt prüft `PORTD.6` und bereinigt `DAT_000020b9`.
- **Diagnose-Overlay (`K17` @ `0xFFE4B190` Emb / `0xFFE0323C` Sew)**: Seite 1 aktualisiert Live-Ports, ADC, PWM, Encoder und Homing automatisch bei Wertänderung (`sew_hw_ffe6a086() == 0`). Seite 2 (`0x0001E810`) schützt kritische Fehler (`0x19`, `0x07`, `0x0F`) vor Überschreiben durch Routine-Popups auf Seite 3 (`0x0001E828`), jeweils per Magic `0x44494147` über den 4-Byte-Hook an `0xFFE8BCC6`. Beim `SET`-Exit in Nähmodus `4` werden die 5 reinen LCD-Redraw-Aufrufe genutzt.
- **Fußanlasser-LUT & Rückwärts-Entprellung**: `--pedal-lut soft` (`0xFFE38E3C..7B`, `p=1.45`) nutzt ein sicheres **Tier-2-Minimum** (Tier 1 an `0xFFE02580[1]` liefert `2,79 < 3` Encoder-Impulse und würde `0x19` fehlauslösen). `--reverse-debounce` belässt `stock` (`7` CMT0-Scans à `~1,867 ms`) als Standard; `fast_reverse` (`0xFFE6A12B`, nur `K41` -> `3` Scans) und `global3` (`0xFFE8864D: 7 -> 3`) sind opt-in.

---

## 6. Eigene USB-Nähmuster im RAM & Stitch Designer (`--usb-sew-patterns`)

### Pattern-Designer-Pipeline (`tools/sew_pattern_designer/`)
Die lokale Web-App (`tools/sew_pattern_designer/index.html`, ohne Internetverbindung oder Abhängigkeiten nutzbar) stützt sich direkt auf verifizierte Hardware-Konstanten aus dem ROM, sodass kein gezeichnetes Muster mechanische Nadel- oder Transportgrenzen überschreiten kann:

![USB Sewing Pattern Designer](images/13_stitch_designer.png)

- **Einheitliche Hardware-Spezifikation (`tools/generate_sew_designer_assets.py`)**: Exportiert die Zwillingsnadel-Tabelle (`0xFFE62F60`), `0,1 mm`-Transport-LUT (`0xFFE62F66`) und Fadenspannungs-LUT (`0xFFE037B8`) gleichzeitig in `tools/sew_pattern_designer/machine_limits.json` sowie als Inline-Fallback in `index.html`.
- **Raster-Editor & Container (`sewmod_codec.js`, `app.js`)**: Quantisiert jeden Stich auf `0,125 mm` Breite (`[-28, +28]`) × `0,1 mm` Transport (`[-50, +50]`), prüft live `W_max`-skalierte Stichplatten-Grenzen (`7,0 mm` Standard, `1,6–6,0 mm` Zwillingsnadel, Geradstichplatte) sowie Wrap-Around-Sprunglimits und verpackt `1..16` Muster (je max. `250` Stiche, max. `6.032 B` gesamt) mit CRC32 in `SEWMOD.BIN`.
- **CLI-Prüfung (`tools/verify_sewmod.py`)**: Prüft jede `SEWMOD.BIN`-Datei vor dem Kopieren auf den USB-Stick vollständig auf CRC32 und alle Hardware-Grenzen.

### Firmware-Speicherlayout ohne Flash-/DataFlash-Schreibzugriffe
![USB-Nähmuster-Auswahl auf dem Maschinen-Display](images/12_usb_sew_patterns.png)

- **Hoher SRAM statt Flash**: Eigene Zier-/Nutzstiche landen ausschließlich im freien hohen SRAM **`0x0001E840..0x0001FFFF`** (`6.032 B` Bank ab `0x0001E870` + `48 B` Steuerblock bei `0x0001E840`), sauber getrennt oberhalb der Anstich-Begrenzung (`0x0001E800`) und des Diagnose-Speichers (`0x0001E810..3F`). Nach Kaltstart schlägt die Magic-Prüfung (`0x53455731`, `"SEW1"`) fehl, sodass Original-Stich **`#150`** (`ID 182`, `0xFFE071B9`) unverändert läuft.
- **Einstieg & USB-Mount (`Mode 4 K23` @ `0xFFE03254`)**: Nur bei stehendem Motor und **Nadel TDC OBEN** (`PORTD.6 == 1`). Pumpt USB-Mount-Ereignisse, erzwingt einen sauberen FatFs-Unmount/Remount gegen veraltete Sektor-Caches bei USB-Stick-Wechsel, liest maximal `6.032 B` + `1 B` EOF-Probe in den im Nähmenü freien Puffer `0x00003000..0x00004790` und aktiviert die Magic-Kennung erst nach vollständig bestandener CRC32- und Grenzwertprüfung. War bereits ein Custom-Muster auf `#150` aktiv, wird zuerst sauber auf Original-Stich `#1` (`svc_ffe764b1(1, 0)`) zurückgesetzt.
- **2 native `4 B`-Hooks (`0xFFE764B1` & `0xFFE7C71C -> 0xFFE7C7C5`)**: Erzwingen stichbreitenabhängige **Zwillingsnadel- (`2,0–6,0 mm`)** und **Geradstichplatten-Grenzen** bei `W_max` sowie die volle **Wrap-Around-Anstiegsprüfung** (`|df_0 - df_{N-1}|`, `|db_0 - db_{N-1}|`) mit Slew-Begrenzung (`<= 56` / `<= 100`). `0x80`-Kontrollopcodes sind gesperrt (Einzelmotiv-Stopp nutzt Header-Bit `da9 Bit 0`). Mit `--no-usb-sew-patterns` bleiben auch diese `8 B` im Originalcode unangetastet.
- **Hinweis**: Da die Bank rein flüchtig im RAM liegt, kehrt Slot `#150` nach Aus-/Einschalten zum Originalstich zurück (`Abc`-Sequenzspeicher speichert nur Stichnummern).

---

## 7. Der Emulator (Pre-Flash-Prüfung & Web-Bedienfeld)

`emulator/SewingEmulator.java` (mit `emulator/ui.html` und Startskript `emulator/sew_emu.sh`) führt Firmware-`.lof`- oder `.bin`-Dateien direkt auf Ghidras RX-P-Code-CPU aus (kein zyklusgenaues Hardware-Modell, aber mit realistischer Peripherie zum sicheren Vortesten):

![Interaktives Web-Bedienfeld des RX63N-Emulators](images/14_emulator_ui.png)

- **128×64-LCD & interaktives Bedienfeld (`http://127.0.0.1:8765/`)**: Zeigt live den Bildschirm, ordnet alle Bedientasten (`K1`–`K48`) und Tastaturkürzel zu, bietet Regler für **Fußanlasser** und **Geschwindigkeit**, Schalter für **Spuler** / **Nähfuß**, CPU-Pause, Reset (Normal / Sticken / Service) und PNG-Download.
- **Automatisierte Vorab-Prüfung (`--check` / `--check --emb`)**: Prüft S-Record-Prüfsummen, Bootloader-Schutz (`< 0xFFFDC000`), Reset-Vektor, Durchlauf von `_INITSCT` bis `main()` und Hauptschleife, CPU-Exceptions sowie Stackgrenzen (`PASS — SAFE TO FLASH`).
- **Virtuelle Hardware**: Simuliert DataFlash-EEPROM, CMT0/MTU-Timer, Stickaggregat-Sensoren sowie ein virtuelles FAT32-USB-Laufwerk (`disk_status`/`disk_read`) zum Testen eigener `.vp3`- und `SEWMOD.BIN`-Muster.

---

## 8. Eigene Analyse durchführen

1. `python3 tools/lof_tool.py unpack firmware/OP314057A.lof work/stock.bin`
2. `work/stock.bin` in Ghidra importieren (*Renesas RX*, Little Endian, Basisadresse `0xFFE00000`).
3. RAM (`0x00000000`, 128 KiB), Peripherie (`0x00080000`) und DataFlash (`0x00100000`) anlegen.
4. Reset-Vektor (`0xFFFDBFFC`), `main`, LCD-Texte und Timer-ISRs untersuchen (Ghidra-Projekt und Decompilate bleiben lokal und git-ignoriert).

---

## Einschränkungen

- `v0.1.0`-Funktionen wurden an einer echten Maschine der Variante A (`OP314057A`) getestet; das neue **`v0.2.0` USB-Nähmuster-Feature (`--usb-sew-patterns`)** ist bisher nur im Emulator verifiziert und **noch nicht auf echter Hardware getestet** — nach dem Flashen zuerst langsam auf Probestoff testen (oder mit `--no-usb-sew-patterns` deaktivieren).
- Nur Firmware `OP314057A` v00057 (Hardware-Variante A) wird unterstützt.
- Langsamere Tabelle-A-Profile verlängern reine Sprungbewegungen (`+37,63 ms` bei 2965 Hz bzw. `+56,67 ms` bei 2600 Hz pro 10-mm-Sprung).
- **Parkposition-Hinweis**: Original-Parkposition (`emb_ui_ffead04f`) prüft nicht auf `DAT_00012b68`-Homing-Fehler — nach einem abgebrochenen Re-Home zuerst Re-Home abschließen.
- Re-Home & Resume setzt voraus, dass der Stoff im Stickrahmen eingespannt bleibt.

# KeyBoardLight – plán práce

Stav k 2026-11-30.

## Hotovo
- [x] Yenkee Odyssey: protokol podsvícení (efekty, jas, rychlost, směr, duha, barva) – `docs/odyssey-protocol.md`
- [x] Odyssey: barvy jednotlivých kláves (efekt 19), čtení i zápis
- [x] Odyssey: mapa kláves – čtení výchozí (0x07) i aktivní (0x08), zápis (0x09), ověřeno (CapsLock → X)
- [x] Pomocné nástroje v `tools/` (snapshoty, kamera, odposlech usbmon, dekódování pcap, ovládání X11 oken)
- [x] Aplikace v0.1 (PyQt6): podsvícení, barvy kláves, přemapování kláves – `./keyboardlight.sh`
- [x] Makra Odyssey: formát zjištěn z `YENKEE ODYSSEY.exe` a ověřen; stránka Makra (nahrávání, text, kliky myši, prodlevy), přiřazení makra klávese s režimy

- [x] Profily (Den/Noc…): uložení podsvícení, volitelně barev kláves a mapy kláves s makry; přepínání v okně i `keyboardlight.sh --profile NÁZEV`

- [x] Překlad CZ/EN, převod textu maker pro libovolné rozložení klávesnice (libxkbcommon)
- [x] Zobrazují se jen volby platné pro zvolený efekt; jeden posuvník jasu (celá klávesnice / vybrané klávesy, 0–100 %)
- [x] Veřejný repozitář https://github.com/brbla/keyboardlight + PKGBUILD pro CachyOS/Arch

## Rozpracováno / další kroky
1. [ ] Makra: ověřit režimy 1–3 a 0x71 (N×) na klávesnici; typy událostí 3/4/5 (kolečko, pohyb myši).
2. [ ] Knoflík: otáčení je ve firmwaru napevno (hlasitost) – nabídnout přemapování v systému (udev hwdb:
       `evdev:input:b0003v320Fp5055*` → KEYBOARD_KEY_c00e9/c00ea = brightnessup/down).
3. [ ] Odyssey: zámek Win klávesy, frekvence hlášení USB (pravděpodobně bajty v konfiguračním bloku 0x10–0x3F).
4. [ ] **Aula 60HE** – připojit, zjistit VID:PID, rozebrat webový ovladač (hero.aulastar.com, magnet.aulastar.com),
       přidat ovladač do aplikace (citlivost/aktuace, rapid trigger, podsvícení, mapa kláves).
5. [ ] Publikovat balíček do AUR.
6. [ ] **Reaktivní efekty nad vlastními barvami** (nápad uživatele): firmware umí reakci/vlnky jen s jednou barvou
       nebo duhou, kombinaci s efektem 19 ne. Varianta: efekt počítá aplikace a posílá barvy živě. Příkaz 0x0b
       zapisuje do flash → nevhodné pro animaci. Najít „živý“ kanál, kterým výrobce streamuje režimy
       Stín/Hudba (29/30): kandidáti HidD_SetOutputReport ve fn 0x487500, report ID 5 (32 B), příkazy 0x1c/0xaa.
       Pak démon v pozadí čte stisky (hidraw) a kreslí vlnu.
7. [ ] Aplikace: ikona, přepínání mezi více klávesnicemi, export/import profilu (JSON).


## Keychron K10 HE (2026-11-30) – větev `keychron-k10he`
Firmware: fork https://github.com/brbla/keychron-qmk-keyboardlight (větev `keyboardlight`, lokálně
`~/Dokumenty/git/keychron-qmk`, build `make keychron/k10_he/ansi:keychron ALLOW_WARNINGS=yes` s `.venv/bin` v PATH).
Nahrávání: `tools/keychron_flash.py FIRMWARE.bin` (záloha HID + celé flash, sektor EEPROM se přeskočí,
s firmwarem KeyBoardLight se klávesnice do DFU přepne sama – Esc/bootmagic jen u továrního FW: maže mapu kláves, makra, nastavení KBL a podsvícení; kalibrace i HE profily
přežijí – ověřeno 2026-12-06).
Zálohy: `~/.local/share/keyboardlight/backups/keychron/`, sestavené firmwary `~/.local/share/keyboardlight/firmware/`.

Hotovo:
- [x] Firmware: Win/Mac a Caps/Num LED vypínatelné, podbarvení Caps/Num, režimy Den/Noc/Učení (Ctrl + ☀),
      barvy prstů podle českého prstokladu, jas jednotlivých kláves, dočasné zvýraznění (barva/blikání po klávesách,
      ztlumení zbytku na 20 % jen v RAM), bezpečný skok do DFU, rychlé čtení hloubky stisku po řadách
- [x] Aplikace: oddíly vlevo (Osvětlení, Magnetické spínače, Klávesy, Makra, Záloha a firmware), zobrazuje jen to,
      co klávesnice/firmware umí; výběr obdélníkem a barevné zóny pro všechny klávesnice
- [x] Spínače: 3 profily, bod sepnutí / rapid trigger globálně i po klávesách, Toggle, SOCD, herní ovladač zap/vyp,
      test stisku (zaplňování kláves + ukazatel), kalibrace
- [x] Klávesy (4 vrstvy, výběr funkce), makra (sdílený editor s Odyssey, formát VIA)
- [x] Hlídač otázek v terminálu (`keyboardlight --watch -- CMD`, `--install-shell`) – ověřeno na klávesnici
- [x] 2026-12-06 (0.3.0): úplná obnova ze zálohy (vše kromě kalibrace: HE profily přes setterové příkazy, aktivní
      profil, zóny, kontrolky, režimy a tabulky barev KBL – protokol KBL 2 `0xB0 0x11/0x12`, jazyk, uspávání);
      záloha před obnovou + návrat při chybě; ověřeno na klávesnici (změna 7 oblastí → obnova → záloha shodná).
- [x] 2026-12-06 (0.3.1): demo režim Keychronu bez klávesnice; makra píšou i Ě Ó Ď… (mrtvé klávesy, ověřeno na
      klávesnici v KDE, prodleva jednou na znak); obaly v shellu bez aplikace spustí obyčejný příkaz; nabídka opravy
      přístupu (udev) a doinstalování dfu-util; instalátor předem řekne, co udělá.
- [x] 2026-12-06 firmware: oprava překryvu EEPROM (číslo profilu na bajtu 1 = začátek kalibrace) – vlastní bajt na
      konci kb datablocku, verze dat 0x34340104, jednorázová migrace (opraví bajt kalibrace z externí EEPROM).
      Ověřeno: profil 2 + poškozený bajt Esc → po nahrání profil 2 a kalibrace beze změny. Upstream PR zatím ne.
- [x] 2026-12-06 firmware: kontrolky Win/Mac režim „bliknou na 3 s“ (po zapnutí a po přepnutí) – ověřeno.

Další kroky:
1. [x] Hlídač otázek ověřen na klávesnici ([Y/n], [A/n], [a/N], (yes/no)); doplněno (ano/ne).
2. [ ] Ověřit Test stisku při mačkání (animace, mm) – zatím neověřeno vizuálně.
3. [x] 2,4GHz přijímač (Keychron Link 3434:d030) – 2026-12-01: tovární firmware konfiguraci bezdrátově nepředává
       (2 chyby Keychronu ve `wireless.c`: překlep WILRESS + neexistující via_raw_hid_receive). Opraveno ve forku
       (commit ac44c50; PR https://github.com/Keychron/qmk_firmware/pull/549, větev `fix-wireless-raw-hid`), náš
       firmware to má zapnuté. Navíc 6dd5f75: tester kláves přes přijímač ukazuje i klávesy v režimu DKS/herní
       ovladač (bez něj jen běžné klávesy) – do PR nezahrnuto, stav před opravou neověřen. Příkazy 0xB0 přijímač zahazuje → tunel 0xA7 0xB0. Ověřeno: čtení/zápis vše, test stisku,
       baterie (0xB0 0x0E). Při psaní se ~0,3 % odpovědí ztratí → aplikace opakuje.
       Bluetooth: konfigurační rozhraní chybí úplně (jen klávesy/média/myš). Baterie přes BT (BlueZ) – v aplikaci.
       Hlídač otázek přes BT: kontrolky Kana (otázka) + Compose (ano = A), firmware sám rozsvítí ano/N/Enter;
       pozice „y“ uložená v EEPROM (hlavička KBL, bajt 3). Ověřeno 2026-12-01 kabelem i přes BT (Y i A).
       Pozor: firmware sestavený jiný den resetuje mapu kláves a makra (VIA magic = datum) → po nahrání se obnovují
       ze zálohy automaticky.
4. [x] DKS editor (záložka DKS), herní ovladač (osy/tlačítka, XInput, psaní, křivka), uspávání bez kabelu
       (Osvětlení → Podsvícení). Zápisy ověřeny čtením zpět na neaktivním profilu; v praxi zatím nevyzkoušeno.
   [x] Anglický překlad oddílů Keychron.
5. [x] 2026-12-06 ověřeno: Esc/bootmagic kalibraci NEMAŽE (načte se z externí EEPROM; 125/126 kláves shodných,
       u jedné jen dopočtené měřítko) a HE profily ani RGB také zůstaly; smazala se mapa kláves, nastavení a režimy
       KBL, tabulka barev Keychronu, uspávání. Obnova ze zálohy vrátila vše (nová záloha shodná). Texty sjednoceny.
6. [ ] Popisný soubor pro usevia.app (VIA custom channel 0), docs/keychron-protocol.md, další modely Keychron
      (kompilace všech, netestované označit), Windows/macOS (hidapi).
7. [x] Rozložení Czech Dvorak (cz dvorak-ucw, zkratka „dv“) v kxkbrc – po restartu KDE nabízí 3 rozložení (záloha ~/.local/share/keyboardlight/backups/kxkbrc.before_dvorak).

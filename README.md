# RoSubs — traducere live EN ➜ RO (Genshin Impact și orice alt joc pe PC)

Citește tot ce apare pe ecran și **scrie traducerea în română peste textul englez**,
în același loc — ca și cum jocul ar fi tradus. Jocul rămâne nemodificat:
aplicația doar „privește” ecranul.

![Traducerea acoperă originalul și îl înlocuiește cu text negru în română](docs/overlay_in_place_preview.png)

## Pornire fără nicio instalare (recomandat)

1. Intră la **[Releases ➜ `latest` ➜ `RoSubs.exe`](https://github.com/ExMarius/aicaracter/releases/latest)** și descarcă fișierul (~120 MB).
2. Pune-l oriunde (ex. pe Desktop) și **dublu-click**. Gata.
   - Windows poate afișa „Windows protected your PC” la primul start (SmartScreen, pentru că fișierul nu e semnat): **More info ➜ Run anyway**.
3. În fereastra RoSubs alegi **ce traduc** din listă:
   - **Monitor 1 / Monitor 2 …** → traduce tot ce apare pe monitorul respectiv;
   - **🪟 Genshin Impact** → traduce doar fereastra jocului și o urmărește dacă o muți pe alt monitor;
   - **Zona aleasă** → doar dreptunghiul trasat cu **F7** (bun pentru caseta de dialog).
4. `↻` reîmprospătează lista de aplicații dacă pornești jocul după RoSubs.

> Funcționează și cu alte jocuri / aplicații: orice fereastră din listă sau orice monitor.

### Taste

| Tastă | Ce face |
|---|---|
| **F7** | tragi dreptunghiul zonei de tradus (Enter = tot monitorul, Esc = anulează) |
| **F6** | arată/ascunde panoul de traducere |
| **F8** | pauză / reluare |
| **Ctrl + Esc** | ieșire |

### Dacă apare o eroare la pornire

În `%APPDATA%\RoSubsGenshin\` găsești `rosubs.log` (ce s-a întâmplat) și,
după rularea `RoSubs.exe --selftest`, `selftest-report.txt` — spune exact ce
componentă lipsește. Rulează `RoSubs.exe --list` și vezi ce monitoare/aplicații
detectează.

### Dacă nu vezi traducerea

0. Privește primul rând de status din fereastra RoSubs: scrie dacă traducerea
   (Google) răspunde sau nu. Aplicația testează asta automat la pornire.
1. Apasă **«Test traducere»** — apare o cutie cu „TEST RoSubs” pe monitorul ales.
   Dacă apare, desenarea funcționează.
2. Apasă **«Preview 5s»** — face o captură acum, traduce ce găsește și afișează 10 secunde.
   Așa vezi imediat dacă OCR-ul prinde textul jocului.
3. Verifică jocul: **Fereastră completă (borderless)**, nu Fullscreen.
   Panoul de traducere e transparent pe pixeli: se văd doar cutiile peste text.
4. Dacă textul apare oglindit, lasă bifa `mirror_fix` activă în config (implicit) —
   corectează capturile „DXGI flip” pe care le dau unele jocuri.

### Setări utile (fereastra RoSubs)

- **Urmează jocul automat** — dacă pornești Genshin după aplicație, o alege singură.
- **Traduc doar când rândul e complet** (implicit pornit) — jocul scrie dialogul
  literă cu literă; dacă traducem din prima, româna se „umple” treptat și pâlpâie.
  Cu bifa pornită, traducerea apare **dintr-o dată, întreagă**, după ce rândul s-a terminat.
  (Etichetele fixe, fără punct la sfârșit, apar după 2,5 secunde.)
- În modul implicit **înlocuire directă**, caseta crem opacă acoperă engleza, iar româna apare cu litere negre în același loc. Pe Windows 10 2004+ propriul overlay e exclus din captura folosită de OCR, care poate urmări replica originală de sub casetă; pe sisteme mai vechi se folosește masca de siguranță. Nu retraduce propria traducere și nu rămân două texte suprapuse.
- **Tot ecranul** — revii de la o zonă la monitorul întreg.
- **font_size** și **panel_bg** se pot ajusta în `%APPDATA%\RoSubsGenshin\config.json`. Setările vechi sunt migrate automat la modul de înlocuire. Textul deja tradus e ținut în `subs_cache.sqlite` → a doua oară apare instant.

## Sfaturi pentru Genshin

- **Setări ➜ Grafică ➜ Mod afișare: Fereastră completă (borderless)**, nu „Fullscreen” —
  altfel Windows ascunde panoul sub joc.
  Alternativ, o scurtătură către `GenshinImpact.exe` cu `-popupwindow -screen-fullscreen 0`.
- Pentru conversații, alege cu **F7** doar banda de dialog: OCR-ul e mai rapid și
  traducerea mai curată. Pentru meniuri/inventar, alege tot monitorul.
- Numerele de pe ecran, UID-ul și iconițele sunt ignorate automat.
- **Textul care se scrie literă cu literă**: jocul nu are setare de „text instant”.
  Poți sări peste animație apăsând **spațiu / click / F** (prima apăsare afișează tot
  rândul, a doua trece la următorul). Ca să nu te grăbească, ține **Auto** oprit.
- Numele proprii (Anastasya, Snezhnaya, Gnosis, Statuia celor Șapte…) nu sunt
  „stricate” de traducere — sunt protejate cu un dicționar în `src/ro_subs/glossary.py`.

## Dacă vrei din sursă (dezvoltare)

```bash
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt     # Windows
.venv/bin/pip install -r requirements.txt         # Linux/macOS

cd src && python -m ro_subs.app --list            # ce monitoare / aplicații vede
python -m ro_subs.app --quick                     # pornire fără fereastra de configurare
python -m pytest tests -q                         # teste
```

Corpusul de regresie include 100 de contexte punctuate pentru nume proprii,
plus verificări pentru expresii Genshin, ghilimele, apostrofuri posesive,
elipse, liniuțe, mai multe propoziții, ore/date, numere, monede și procente.
Folosește răspunsuri simulate, deci testele nu depind de internet.

Probă fără joc, pe o captură de ecran (scrie JSON + imaginea cu traducerea):

```bash
python -m ro_subs.preview --image tests/fixtures/genshin_dialog.png --out out/preview --offline
python -m ro_subs.preview --image captura.png --out out/x --whole      # tot ecranul
```

### Structura

```
src/ro_subs/
  app.py         fereastra de control + firele de captura/OCR (surse: monitor / fereastra / zona)
  capture.py     captura de ecran (mss, DXGI pe Windows)
  ocr.py         OCR RapidOCR (PP-OCRv6, local, fara internet)
  pipeline.py    grupare randuri -> dialoguri + traducere asincrona, cu cache
  layout.py      lipirea randurilor in blocuri
  translator.py  Google Translate + cache SQLite
  glossary.py    termeni Genshin EN->RO (nume proprii protejate)
  overlay.py     panoul de traducere + selectarea zonei (tkinter, click-through)
  win_util.py    monitoare, liste de ferestre, hotkeys globale, focus
  preview.py     test offline pe o captura (JSON + PNG)
tests/           teste unitare + captura demo
.github/workflows/build-exe.yml   construieste RoSubs.exe la fiecare push
```

## Limitări

- Traducerea online (Google Translate) are nevoie de internet; fără net vezi
  ultimele traduceri din cache.
- Pe texte foarte mici (sub ~14px reali) crește rata de erori OCR — mărește
  `process_scale` la `1.0` în config sau alege o zonă mai mică.
- Panoul acoperă partea de jos; mărește/scade `overlay_bottom_margin`,
  `overlay_width_ratio`, `font_size` în config.
- macOS/Linux: merge preview-ul și pipeline-ul; click-through și urmărirea
  ferestrei sunt doar pe Windows.

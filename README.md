# aicaracter -> RoSubs

Traducere live **engleză ➜ română** pentru jocuri pe PC. Gândit pentru **Genshin Impact**,
dar merge cu orice joc în care textul apare pe ecran și nu poate fi copiat.

![previzualizare](docs/overlay_preview.png)

Ce face:

1. **citește ecranul** ~o dată pe secundă (OCR cu PP-OCRv6, rulat local, offline);
2. **găsește dialogurile** — lipește rândurile unui text, detectează numele vorbitorului
   și variantele de răspuns (`The Pyro Gnosis...`);
3. **traduce în română** prin Google Translate, cu un dicționar care păstrează numele
   proprii (`Anastasya`, `Snezhnaya`, `Gnosis`...);
4. **afișează subtitrarea** într-un panou semi-transparent peste joc, fără să închizi jocul.

---

## Instalare (Windows, o singură dată)

Ai nevoie de **Python 3.10+** ([python.org](https://www.python.org/downloads/windows/) —
la instalare bifează *„Add python.exe to PATH”*).

1. Dublu-click pe **`install.bat`** → creează `.venv` și instalează pachetele (2–5 min).
2. Pornește **Genshin Impact**.
3. Dublu-click pe **`start.bat`** → apare o fereastră mică „RoSubs” și panoul de subtitrări.

Prima rulare durează puțin mai mult (se încarcă modelul OCR, ~30 MB, inclus în pachet).

## Cum îl folosești

| Acțiune | Cum |
|---|---|
| Panou de subtitrări | apare automat jos, când există dialog |
| Să alegi zona dialogului (recomandat prima dată) | **F7**, apoi tragi dreptunghi peste caseta de text; **Enter** = tot ecranul |
| Panou de subtitrări manual on/off | **F6** |
| Pauză / reluare | **F8** |
| Ieșire | **Ctrl+Esc** sau butonul *Ieșire* |

Setările se salvează în `%APPDATA%\RoSubsGenshin\config.json` (poți edita mărimea
fontului, intervalul de captură etc.). Traducerile deja făcute se păstrează în
`subs_cache.sqlite`, deci repetarea aceluiași text e instant.

## Sfaturi pentru Genshin

- **Setări ➜ Grafică ➜ Mod afișare: Fereastră completă (borderless)**, nu „Fullscreen”.
  Așa panoul rămâne deasupra jocului. Alternativ, creează o scurtătură către
  `GenshinImpact.exe` cu argumentele `-popupwindow -screen-fullscreen 0`.
- Dacă vrei text **cât mai mare** și fără suprapunere: **F7** și selectează doar
  banda cu dialogul (cea de jos).
- Jocul rămâne 100% nemodificat — nu ești banabil pentru asta; aplicația doar
  „privește” ecranul, ca un program de captură video.
- În meniuri, unde textul e împrăștiat, OCR-ul prinde mai ales zona aleasă cu **F7**.

## Structura proiectului

```
src/ro_subs/
  app.py         aplicatia (fereastra de control + fire de executie)
  capture.py     captura de ecran (mss)
  ocr.py         OCR RapidOCR (PP-OCRv6 local)
  layout.py      grupare randuri -> dialoguri
  pipeline.py    OCR -> grupuri -> traducere asincrona
  translator.py  Google Translate + cache SQLite
  glossary.py    dictionar termeni Genshin (nume proprii, meniuri)
  overlay.py     panoul de subtitrari + selectarea zonei (tkinter)
  win_util.py    fereastra jocului, hotkeys globale (Windows)
  preview.py     test offline pe o captura: scrie JSON + imagine
tests/           teste unitare + captura demo
```

### Rulare din sursă (developeri)

```bash
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt      # Windows
.venv/bin/pip install -r requirements.txt          # Linux/macOS

python -m ro_subs.app            # din folderul src/
python -m pytest tests -q        # teste
```

Pe Linux/macOS merge totul în afară de click-through și urmărirea ferestrei jocului
(overlay-ul apare, dar fără click-through). Pentru o probă rapidă fără joc:

```bash
python -m ro_subs.preview --image tests/fixtures/genshin_dialog.png --out out/preview --offline
```

Scrie `out/preview/preview.json` (text recunoscut + traducere) și
`out/preview/overlay_preview.png` (cum arată subtitrarea peste joc).

## Limitări cunoscute

- Google Translate poate fi instabil fără internet stabil sau pe IP-uri partajate;
  aplicația reîncearcă de 3 ori și păstrează ultima subtitrare bună în cache.
- OCR-ul are nevoie de text clar; la rezoluții mici sub 900p crește rata de erori
  (crește `process_scale` la `1.0` în config).
- Panoul acoperă partea de jos a ecranului; dacă îți acoperă ceva important, mută-l
  schimbând `overlay_bottom_margin` / `overlay_width_ratio` în config.

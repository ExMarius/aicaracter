# Investigație: latență și comportamentul dialogului Genshin

**Verificată la 14 decembrie 2026.** Scopul este traducerea textului nou, necache-uit, cât mai repede, păstrând româna, înlocuirea directă cu text negru și protecția OCR-ului față de propriul overlay.

## Ce s-a putut verifica din gameplay

Am găsit și deschis paginile pentru două playthrough-uri fără comentariu:

- [Ayaka Quest — japoneză cu subtitrări englezești](https://www.youtube.com/watch?v=JdtSFiYiwpc), Kyrios Yuudai, 1:29:08; descrierea indică începutul poveștii la 00:27.
- [Linnea Story Quest — walkthrough complet, PS5 Pro](https://www.youtube.com/watch?v=U4B2qs730WA), Rubhen925, 2:09:35.

Instrumentul de vizualizare a expus metadatele, miniaturile și transcrierile, **nu fluxul video, cadre cu timestamp sau controale de redare**. Transcrierile sunt ASR zgomotoase, mai ales cea japoneză, și nu dovedesc ritmul de afișare. Prin urmare, nu pretind că am măsurat din aceste clipuri efectul de mașină de scris, durata dintre replici sau timpul până la apariția indicatorului de continuare. Analiza vizuală de mai jos se bazează pe capturi statice reale de gameplay, nu pe cadre pretins extrase din acele două clipuri. Validarea cadru-cu-cadru în Genshin rămâne de făcut.

### Observații confirmate din capturi statice

- Captura de test existentă [`tests/fixtures/genshin_dialog.png`](../tests/fixtures/genshin_dialog.png), 1920×1080, arată un cadru de dialog/cutscene: numele **Anastasya** este pe un rând auriu separat, replica albă este centrată jos și se înfășoară pe două rânduri, iar opțiunile jucătorului apar separat în dreapta. Fundalul jocului rămâne vizibil în spatele textului; nu există un dreptunghi opac fix în joc.

![Cadru static de dialog Genshin folosit de testele OCR](../tests/fixtures/genshin_dialog.png)
- OCR-ul local al capturii a grupat numele cu corpul replicii și a păstrat dreptunghiul-sursă doar pentru textul englez: `speaker=Anastasya`, sursa `(361, 864, 1553, 931)`. Opțiunea `The Pyro Gnosis...` a rămas un bloc separat în dreapta. Asta confirmă geometria fixture-ului, nu acuratețea pe toate scenele.
- Captura demo din proiectul [Genshin-Subtitles](https://github.com/qew21/Genshin-Subtitles) prezintă de asemenea numele și textul dialogului jos, cu opțiuni/UI în alte zone. Este un screenshot static, nu o măsurătoare de latență.
- Consecință practică pentru selectarea regiunii: banda strânsă din jurul replicii este potrivită pentru traducerea dialogului; dacă se dorește traducerea și a opțiunilor, dreptunghiul selectat trebuie să le includă și pe cele din dreapta.

## Ce merită preluat din alte proiecte

- [Overlayr](https://github.com/CoriumCake/Overlayr) descrie ciclul **Change → Follow → Detect**: compară schimbarea relevantă, reutilizează textul deja urmărit când doar se mută/restilizează și rulează OCR pe text nou; fiecare traducere se poate desena imediat ce sosește. Este cea mai apropiată idee de publicarea incrementală deja adăugată aici. Afirmațiile de performanță din README nu au fost verificate independent.
- [Real-Time Screen Translator](https://github.com/Daniel-S-Carneiro/RealTime-Screen-Translator) documentează un test de gameplay propriu în *Doki Doki Literature Club*: linie care se scrie literă cu literă, pauze la virgule și o săgeată care pulsează. Autorul raportează, pentru configurația lui și Azure, mediane de 3,9–4,1 s după modificări; aproximativ 3 s proveneau din răspunsul Azure, iar OCR-ul era încetinit de OBS. Sunt rezultate auto-raportate pentru alt joc/PC/serviciu, nu predicții pentru RoSubs sau Genshin. Lecția sigură este separarea OCR-ului de traducere și ignorarea elementelor UI care clipesc.
- [ScreenTranslator](https://github.com/Forkei/ScreenTranslator) descrie polling adaptiv și cache fuzzy; proiectul însuși raportează că miss-urile modelului local pot dura 2–3 s pe CPU. Din nou, nu este un benchmark independent și nu justifică migrarea la Rust/C++ pentru a accelera OCR-ul sau o traducere online.
- [Genshin-Subtitles](https://github.com/qew21/Genshin-Subtitles) potrivește OCR-ul cu tabele de text de joc și folosește căutare fuzzy. Asta poate evita traducerea pentru replici deja cunoscute și pentru pachete de limbă disponibile, dar nu rezolvă replicile noi/necache-uite sau acoperirea românei.
- Produsele și repo-urile de overlay recomandă frecvent captură externă, mod borderless/windowed și excluderea ferestrei overlay-ului din captură. Sunt compatibile cu arhitectura RoSubs actuală; nu este nevoie de injectare în procesul jocului.

## Schimbări și limite în codul curent

- `Pipeline.blocks_for` publică rezultatele pe măsură ce se termină, în loc să țină prima replică în așteptarea celei mai lente; `AsyncTranslator` lasă o scenă nouă să pornească în paralel cu una veche și suprimă publicarea scenelor depășite.
- O replică scurtă asociată cu un nume de vorbitor nu mai este tratată automat ca badge/etichetă: de exemplu, „I see” spus de Paimon trebuie stabilizat și tradus, nu afișat ca atare. Numele/etichetele fără vorbitor rămân instantanee.
- Overlay-ul înlocuiește originalul cu panou opac și text întunecat; excluderea Windows `WDA_EXCLUDEFROMCAPTURE` lasă captura OCR să vadă sursa de sub el, iar masca de rezervă previne OCR-ul propriei traduceri. Aceste comportamente trebuie păstrate.
- Aplicația rulează în continuare OCR la fiecare cadru procesat. Un diff pe tot ecranul nu ar fi suficient: schimbările camerei, animațiile și elementele UI pot crea false alarme. Dacă se optimizează această parte, trebuie măsurat un diff localizat în banda dialogului și verificat că nu ignoră caracterele care apar treptat.
- După regresia replicii scurte și schimbările incrementale curente, suita locală are **196 passed, 1 skipped**, inclusiv **100/100** cazuri offline de nume/punctuație. Benchmark-ul cu translator simulat a măsurat median **62 ms până la primul răspuns** și **351 ms pentru toate cele cinci răspunsuri** (răspunsuri simulate de 60/350 ms). Aceste valori nu sunt latență Google și nici măsurătoare în joc.

## Următorul test în joc

Într-o sesiune Genshin reală, borderless și fără a avansa artificial dialogul, înregistrați un clip scurt (ideal 20–30 s) cu logurile RoSubs și măsurați separat:

1. o replică nouă, necache-uită, care se scrie literă cu literă;
2. o propoziție de două rânduri cu nume de vorbitor;
3. o replică foarte scurtă („Yes”, „I see”, „No.”) și schimbarea vorbitorului;
4. opțiuni în dreapta și indicatorul de continuare/prompturi care clipesc;
5. o replică nouă sosită cât timp cererea online precedentă încă așteaptă.

Pentru fiecare, notați momentul când apare textul-sursă complet, momentul publicării OCR, timpul translatorului și primul cadru cu overlay. Raportați mediană și p95 pentru text nou, separat de cache-hit-uri. Verificați vizual că engleza este acoperită o singură dată de text românesc negru, că numele nu este acoperit accidental și că următoarea captură OCR nu conține traducerea desenată.

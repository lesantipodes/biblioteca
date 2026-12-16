# MANUAL DE TRANSCRIPCIÓ DE TEXT ESCANEJAT

*FELÍCIA · MANUAL OPERATIU VIU · v1.0 · 16/12/2026 · Com es treu el text d'una peça escanejada de la biblioteca i quan es pot donar per bo. Recull el que es va aprendre amb l'Obra A (alemany, ≈ 2.000 pàgines) i l'Obra B (català, ≈ 200 pàgines) del 13 al 16/12/2026; el detall de les proves és al registre de la biblioteca (v3). Val per a qualsevol corpus: Pensament expandit, Odisseu, Nash i els que vinguin.*

---

## 1. REGLES

1. **El text es transcriu tal com està imprès.** No es normalitza l'ortografia, ni les formes dialectals, ni les grafies antigues, ni les tries de l'autor. Les errates de l'edició es decideixen a part i queden llistades.
2. **Cap text obtingut amb un lector per visió es dona per bo sense una lectura independent de la imatge.**
3. **Mai se sobreescriu un text:** cada pas deixa l'anterior a `text/antics/` i el text vigent s'identifica pel sha256.
4. **Tota mesura es llegeix amb el nombre de casos** que la sostenen.
5. **Les imatges de pàgina i els fragments no van al repositori.**

## 2. PER QUÈ

- Un lector per visió **reescriu la llengua que coneix bé**: posa una paraula més corrent («carreterola» → «carretera»), modernitza («größtentheils» → «größtenteils»), tradueix una cita, «corregeix» un numeral. El resultat és text correcte en aparença i no es veu llegint.
- La comparació de dos motors (lector i control) **no ho detecta**: només mostra on discrepen, i el control falla en altres llocs.
- Dues lectures comparades amb el mateix model **comparteixen errors**.
- Lletra clara sobre fons fosc, text dins de fotos i sumaris amb línies de punts **queden buits o desfets** sense cap avís.

## 3. MÈTODE PER A UNA PEÇA NOVA

1. **Imatges.** Exportar les pàgines a 300 ppp en grisos (`biblioteca_pagines_imatge_v1.py`) i tallar-les en bandes (4 bandes de 1.800 px per a pàgina densa amb notes; 3 de 1.500 px per a pàgina de text seguit).
2. **Transcripció cega.** Agents d'Opus, 5 pàgines per agent, que només veuen la imatge. Instruccions fixes: text exacte; versaletes en majúscules; mots partits a final de línia, units; crides de nota com a xifra; notes una per línia; capçalera i número de pàgina fora; `[?]` als dubtes.
3. **Segona font.** Si ja hi ha un text (OCR local, edició digital), fa de segona font. Si no n'hi ha, segona transcripció cega.
4. **Comparació per guió,** mot per mot i signe per signe, classificant les diferències: convenció, majúscules, unió o guió, xifres, text.
5. **Només es miren les diferències de text i de xifres,** contra la imatge.
6. **Retocs en un TSV** (pàgina, vell, nou, motiu), aplicats amb `biblioteca_text_retocs_v2.py`; el guió s'atura si un «vell» no surt exactament una vegada.
7. **Mesura final** sobre una mostra de pàgines a l'atzar (llavor desada), amb **control sembrat**: errors introduïts a propòsit per saber què troba el lector.
8. **Còpia de seguretat i comprovació del sha** a la còpia.

## 4. QUIN MODEL

Prova sobre 40 pàgines de l'Obra A (18.296 mots):

| Model | Errors de mot propis | Observació |
|---|---|---|
| Opus | 0 | literal fins a les errates |
| Sonnet | 2 | serveix si hi ha una segona font |
| Haiku | 9 | normalitza i modernitza; no serveix |
| Lector local (Qwen4) | 1,3‰ en català | reescriu; no serveix com a text final |

Volum: uns 25.000 tokens per pàgina.

## 5. COMPROVACIONS QUE NO ES PODEN SALTAR

- Pàgines amb molt poc text o cap: mirar-les una per una.
- Text dins d'imatges (cartes, rètols, peus).
- Numerals romans i grafies pròpies del llibre.
- Cites en una altra llengua.
- Números de nota i crides: per seqüència (`biblioteca_ocr_crides_v1.py`), no per lectura; el 3, el 6 i el 8 en cos petit es confonen igual en tots els motors.
- Mots partits entre dues pàgines.
- Alfabets barrejats dins d'un mot (lletres gregues o ciríl·liques dins de mots llatins).

## 6. PER LLENGUA

- **Català:** en unir mots partits, respectar pronoms febles i conjuncions (i, o, ni); l-l a final de línia és l·l (`biblioteca_text_uneix_v3.py --llengua ca`). Diccionari com a tercera comprovació: les formes fora del diccionari es verifiquen lletra per lletra.
- **Alemany:** k-k a final de línia és ck; els compostos d'adjectiu en -isch conserven el guió; un mot partit entre pàgines només s'uneix si la forma unida surt en un altre lloc del text. Versaletes dels cognoms: es perden amb el lector local i es recuperen amb la transcripció cega.
- **Grec dins d'un text llatí:** passada a part, amb Tesseract en grec antic com a control i revisió de retalls.

## 7. OPERATIVA

- Els guions que escriuen `text/obra.md` s'executen amb `sleep 2` entre l'un i l'altre.
- Les ordres les executa Fèlix; els fitxers de decisions es copien del Dropbox a la Felícia abans d'aplicar-los.
- Cada fitxer deixat al Dropbox es verifica per md5 a destí.
- Els fitxers amb errors no es corregeixen: se'n fa un de nou amb `_v2`.

# Biblioteca: de la pàgina escanejada al text fiable

Guions i mètode per convertir textos impresos en text digital fiable, amb models locals i amb models de visió al núvol, i per mesurar quants errors hi queden. Projecte de [les antípodes](https://lesantipodes.com), fet sobre una màquina local de memòria unificada (AMD Ryzen AI Max+ 395, 128 GB, llama.cpp/Vulkan) per preparar els corpus de *Pensament expandit* i d'altres projectes.

*Scripts and method for turning printed text into text that can be trusted, and for measuring the errors left in it. Main finding: a local vision model used as a page reader silently rewrites the language it knows well, and comparing two OCR engines does not reveal it; a blind transcription from the image by a strong vision model, compared by script with the existing text, does. Tested on a long German scholarly work with dense footnotes, small caps and quotations in several languages, and on a contemporary Catalan book with poems, illustrations and dark-background pages. Code and method are published; the texts are not.*

## Què hem après

1. **Un lector per visió reescriu.** Canvia una paraula per una de més corrent, modernitza grafies, «corregeix» numerals i fins tradueix una cita. El resultat és text correcte en aparença: no es veu llegint.
2. **Comparar dos motors (lector i control) no ho detecta.** Només mostra on discrepen, i el control falla en altres llocs. Cinc passades basades en discrepàncies van corregir milers de casos i no van trobar cap reescriptura.
3. **Dues lectures comparades amb el mateix model comparteixen errors.**
4. **La transcripció cega sí que és una font independent:** un model transcriu la pàgina veient només la imatge, i un guió compara el resultat amb el text que ja hi havia. Només es miren les diferències.
5. **El control sembrat** (errors introduïts a propòsit) diu què val una lectura abans de fiar-se'n.

## Resultats

| Mesura | Material | Resultat |
|---|---|---|
| Lector local (Qwen4-35B-A3B, pàgina sencera), errors de mot | llibre en català, lectura sencera contra la imatge | ≈ 1,3 ‰ |
| Text després de cinc passades i lectura per agents | obra en alemany, 40 pàgines a l'atzar (18.735 mots) | 0,11 ‰ (2 errors de mot) |
| Control sembrat | 50 errors introduïts | 50 trobats, 0 inventats |
| Transcripció cega, errors de mot propis del model | les mateixes 40 pàgines (18.296 mots) | Opus 0 · Sonnet 2 · Haiku 9 |
| Transcripció cega contra el text ja revisat | llibre en català sencer (53.043 mots) | 0 diferències de mot i de puntuació al text seguit |

Cada xifra s'ha de llegir amb la mida de la mostra: «0 errors en 18.296 mots» vol dir per sota del que una mostra així pot mesurar, no zero.

Prova comparativa inicial de motors locals (24 pàgines; errors per 1.000 mots contra el consens de quatre motors — una mesura que, com es va veure després, no compta les reescriptures):

| Motor | Obra en alemany | Llibre en català |
|---|---|---|
| Qwen4-35B-A3B, pàgina sencera | 2,1 | 0,4 |
| GLM-OCR, tres franges | 3,1 | 16,4 |
| PaddleOCR-VL, tres franges | 5,7 | 11,8 |
| Tesseract, models del sistema | 11,9 | 13,9 |

## Els textos de prova

Els textos no es publiquen. Es descriuen perquè qui llegeixi els resultats pugui jutjar si valen per al seu material.

**Obra A — erudició en alemany.**
- Llengua: alemany acadèmic de mitjan segle XX, frase llarga i subordinada, vocabulari especialitzat (història de les idees, teologia, filologia).
- Extensió: ≈ 2.000 pàgines; ≈ 1.000.000 mots.
- Pàgina: cos de text i, a sota, notes a peu de pàgina en cos petit, molt denses (sovint mitja pàgina), numerades per capítol, amb crides en superíndex seguides de parèntesi.
- Dificultats de lectura: cognoms d'autors en versaleta; xifres d'estil antic; cites en llatí, grec (358 mots en 70 pàgines), francès antic, alemany medieval i altres llengües, sovint en cursiva; grafies antigues dins de les cites; taules genealògiques; índexs amb milers de números de pàgina; mots partits a final de línia i entre pàgines.
- Imatge: escaneig en grisos d'edició impresa, llegit a 300 ppp.

**Obra B — català contemporani.**
- Llengua: català dels anys vint segle XXI, prosa personal i poemes; formes no normatives i tries particulars, que es conserven; alguna cita en castellà.
- Extensió: ≈ 200 pàgines; ≈ 50.000 mots.
- Pàgina: text seguit d'un sol cos, sense notes; pàgines de títol i poemes en lletra clara sobre fons fosc; il·lustracions amb text a dins; numerals romans amb grafia pròpia (IIII, VIIII); sumari en cursiva i versaleta petites.
- Imatge: PDF d'impremta amb imatges, llegit a 300 ppp.

## Mètode per a una peça nova

Descrit pas per pas al [manual de transcripció](manual/20261216_MAN_transcripcio.md): imatges a 300 ppp en bandes, transcripció cega, segona font, comparació per guió, retocs en un TSV, mesura final amb control sembrat.

## Què hi ha aquí

**[`guions/`](guions/)** — Python 3 amb PyYAML i Pillow; a més, Tesseract, poppler (`pdftoppm`), LibreOffice per als `.doc` antics i un `llama-server` amb un model de visió. Cada guió porta al capdamunt què fa i com es crida. No sobreescriuen mai un text: la versió anterior queda desada.

| Guions | Per a què |
|---|---|
| `biblioteca_inventari_v1`, `biblioteca_entra_v1` | inventari d'una carpeta, creació de les peces (originals verificats per sha256, fitxa, catàleg) |
| `biblioteca_text_v1` | extracció directa (Word, PDF amb text) |
| `biblioteca_ocr_prova_v1`, `ocr_analisi_v1` | prova comparativa de motors |
| `biblioteca_ocr_v1`, `_v2` | OCR sencer amb lector i control |
| `biblioteca_ocr_revisio_v1`, `biblioteca_ocr_segona_v1`, `biblioteca_ocr_tercera_v1`, `biblioteca_ocr_revisio_aplica_v1`, `_v2` | senyals de fallada, segona lectura, relectura per línies i aplicació |
| `biblioteca_ocr_grec_v1` | grec dins d'un text en alfabet llatí |
| `biblioteca_ocr_cinquena_v1`, `biblioteca_ocr_cinquena_aplica_v1`…`_v4`, `biblioteca_ocr_cinquena_extra_v1` | relectura de totes les discrepàncies i aplicació de decisions |
| `biblioteca_ocr_crides_v1` | números de nota i crides per seqüència, sense llegir cap imatge |
| `biblioteca_pagines_imatge_v1` | exporta pàgines a imatge |
| `biblioteca_text_uneix_v1`…`_v3` | uneix mots partits per guió (alemany i català) |
| `biblioteca_text_retocs_v1`, `_v2` | aplica retocs d'un TSV; s'atura si un retoc no encaixa exactament una vegada |

Es conserven totes les versions de cada guió: les antigues documenten errors corregits (per exemple, la primera versió de l'aplicació de la cinquena passada canviava una xifra per una altra i va espatllar números de nota bons).

**[`manual/`](manual/)** — Manual operatiu de transcripció.

Estructura d'una peça a la biblioteca: `<fons>/<any>-<títol-curt>/{fitxa.yaml, original/, text/, control/, traduccio/}`; el text vigent és `text/obra.md`, amb marques `<!-- pag N -->`, i les versions anteriors queden a `text/antics/`.

## Llicències

- **Codi i scripts**: [Apache 2.0](LICENSE).
- **Textos** (aquest README, el manual): [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/deed.ca).

## Qui

[les antípodes](https://lesantipodes.com) · contacte: hola@lesantipodes.com. El sistema es publica; els continguts, no.

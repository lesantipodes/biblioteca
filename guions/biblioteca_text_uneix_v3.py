#!/usr/bin/env python3
"""
biblioteca_text_uneix_v3.py  -  16/12/2026

v3: opcio --llengua (de, per defecte, o ca). En catala:
  - les conjuncions que no es toquen son "i", "o", "ni";
  - si la continuacio es un pronom feble (dir-/li, anar-/hi) es conserva el guio i nomes es treu el tall;
  - "l-" + "l" es torna "l·l" (destil-/lacio -> destil·lacio);
  - si la forma unida no surt al text i la forma amb guio si (tic-/tac), es conserva el guio;
  - la regla dels adjectius en -isch i la de "k-k" son nomes per a l'alemany.

v2: uneix tambe els mots partits ENTRE DUES PAGINES (forma D). L'ultima linia del cos o de les notes d'una pagina
acaba en guio i el mot continua a la pagina seguent: al cos, a la primera linia que comenca en minuscula; a les
notes, a la linia en minuscula que hi ha just abans de la primera nota numerada. Nomes s'uneix si la forma unida
surt en algun altre lloc del text. El tros de continuacio (amb la puntuacio o la crida enganxada) passa a la pagina
on comenca el mot. Els casos que no es poden unir amb seguretat queden al registre amb la nota "sense unir".

Uneix els mots que el text vigent (text/obra.md) te partits per un guio de final de linia del llibre.
S'executa DESPRES de biblioteca_ocr_cinquena_aplica i de biblioteca_ocr_crides (que refan el text des de la base).

Tres formes:
  A  "Hebräi- schen"    guio + espai + continuacio en minuscula, dins d'una linia
  B  "Hebräi-" / "schen" guio a final de linia + continuacio en minuscula a la linia seguent (dins de la mateixa pagina)
  C  "Mög-lichkeit"     guio sense espai i continuacio en minuscula

Regles:
  - No es toca si la continuacio es una conjuncio ("Sprachen- und Völkertrennung", "vor- oder nach-").
  - A i B: s'uneix sempre (en alemany un guio seguit d'espai i minuscula que no es conjuncio es un tall de linia).
    Si la forma unida no surt enlloc mes del text, s'uneix igualment i el cas queda marcat "no vista" al registre.
    "k-k" es torna "ck" si la forma amb "ck" surt al text i la forma amb "kk" no (beglük-kend -> beglückend).
    Si la forma unida no surt al text i la primera part es un adjectiu en -isch que si que hi surt, es un compost
    d'adjectius tallat pel guio propi ("lateinisch-" / "klerikalen"): es conserva el guio i es treu nomes el tall.
  - C: nomes s'uneix si la forma unida surt al text i la forma amb guio no hi surt mes vegades que la unida
    (aixi "chinesisch-japanischen" es queda com esta).
  - Majuscules (versaletes: "GUT- SCHMIDS"): s'uneix nomes si la forma unida surt al text.
  - B uneix les dues linies en una. No uneix res que passi d'una pagina a la seguent.

Escriu: text/obra.md nou, l'anterior a text/antics/, i control/unions/unions_<marca>.tsv amb cada canvi.

Us:
  python3 biblioteca_text_uneix_v3.py --peca ID --prova
  python3 biblioteca_text_uneix_v3.py --peca ID
"""
import sys, os, re, argparse, datetime, hashlib, collections

VERSIO = "biblioteca_text_uneix_v3 (16/12/2026)"
CONJ_CA = {"i", "o", "ni"}
FEBLES = {"me", "te", "se", "lo", "la", "los", "les", "li", "ho", "hi", "ne", "nos", "vos", "us", "m", "t", "s", "n", "l", "ls", "en", "el", "els", "em", "et", "es"}
RE_NOTA = re.compile(r"\s*[\d\u2070\u00b9\u00b2\u00b3\u2074-\u2079]{1,3}[\u1d43\u1d47a-c]?\)")
RE_FI = re.compile(r"([^\W\d_]{2,})-\s*$")
RE_INI = re.compile(r"(\s*)([a-zäöüßàèéíòóúïç][a-zäöüßàâçéèêëîïôûùœæíòóú]+)(\S*)( ?)")
CONJ = {"und", "oder", "bzw", "als", "wie", "sowie", "noch", "bis", "resp", "aber", "sondern", "et", "and", "u", "or", "ou", "e", "o", "y"}
W = r"[^\W\d_]"
RE_AB = re.compile(r"(%s{2,})-( |\n)([a-zäöüßàâçéèêëîïôûùœæíòóú]%s*)" % (W, W))
RE_C = re.compile(r"(?<![\w-])(%s{2,})-([a-zäöüß]%s{2,})(?![\w-])" % (W, W))
RE_MAJ = re.compile(r"\b([A-ZÄÖÜ]{2,})-( |\n)([A-ZÄÖÜ]{2,})\b")

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--peca", required=True); ap.add_argument("--prova", action="store_true")
    ap.add_argument("--biblioteca", default="/dades/biblioteca"); ap.add_argument("--llengua", default="de", choices=["de", "ca"])
    a = ap.parse_args()
    global CONJ
    ca = a.llengua == "ca"
    if ca:
        CONJ = CONJ_CA
    dp = os.path.join(a.biblioteca, a.peca); obra = os.path.join(dp, "text", "obra.md")
    t = open(obra, encoding="utf-8").read()
    voc = collections.Counter(re.findall(r"%s+" % W, t))
    guio = collections.Counter(m.group(0) for m in re.finditer(r"%s+-%s+" % (W, W), t))
    parts = re.split(r"(<!-- pag \d+ -->)", t)
    reg = []; st = collections.Counter(); pag = 0

    def vist(w):
        return voc[w] > 0 or voc[w[0].lower() + w[1:]] > 0 or voc[w[0].upper() + w[1:]] > 0

    def fes_ab(m):
        x, sep, y = m.group(1), m.group(2), m.group(3)
        if y in CONJ:
            st["conjuncio: no es toca"] += 1; return m.group(0)
        j = x + y; nota = ""
        forma0 = "A" if sep == " " else "B"
        if ca:
            if x.endswith("l") and y.startswith("l") and not vist(j):
                j = x + "\u00b7" + y; st[forma0 + ": l-l -> l.l"] += 1; reg.append((pag, forma0, m.group(0).replace("\n", " / "), j, "ela geminada")); return j
            if (y in FEBLES and not vist(j)) or (not vist(j) and guio[x + "-" + y] > 0):
                j = x + "-" + y; st[forma0 + ": es conserva el guio"] += 1; reg.append((pag, forma0, m.group(0).replace("\n", " / "), j, "guio")); return j
            if not vist(j):
                nota = "no vista"
            st[forma0 + (": " + nota if nota else "")] += 1
            reg.append((pag, forma0, m.group(0).replace("\n", " / "), j, nota)); return j
        if not vist(j):
            if x.endswith("k") and y.startswith("k") and vist(x[:-1] + "c" + y):
                j = x[:-1] + "c" + y; nota = "k-k -> ck"
            elif x.lower().endswith("isch") and voc[x] + voc[x.lower()] > 0:
                st["compost d'adjectius: es conserva el guio"] += 1
                reg.append((pag, "A" if sep == " " else "B", m.group(0).replace("\n", " / "), x + "-" + y, "compost")); return x + "-" + y
            else:
                nota = "no vista"
        elif x.endswith("k") and y.startswith("k") and vist(x[:-1] + "c" + y) and voc[x[:-1] + "c" + y] > voc[j]:
            j = x[:-1] + "c" + y; nota = "k-k -> ck"
        forma = "A" if sep == " " else "B"
        st[forma + (": " + nota if nota else "")] += 1
        reg.append((pag, forma, m.group(0).replace("\n", " / "), j, nota)); return j

    def fes_c(m):
        x, y = m.group(1), m.group(2); j = x + y
        if y in CONJ or not vist(j) or guio[m.group(0)] > voc[j] + voc[j[0].lower() + j[1:]] + voc[j[0].upper() + j[1:]]:
            st["C: no es toca"] += 1; return m.group(0)
        st["C"] += 1; reg.append((pag, "C", m.group(0), j, "")); return j

    def fes_maj(m):
        j = m.group(1) + m.group(3)
        if voc[j] > 0:
            st["majuscules"] += 1; reg.append((pag, "MAJ", m.group(0).replace("\n", " / "), j, "")); return j
        if guio[m.group(1) + "-" + m.group(3)] > 0:
            st["majuscules: compost amb guio"] += 1; reg.append((pag, "MAJ", m.group(0).replace("\n", " / "), m.group(1) + "-" + m.group(3), "compost")); return m.group(1) + "-" + m.group(3)
        st["majuscules: no es toca"] += 1; return m.group(0)

    for i, p in enumerate(parts):
        m = re.fullmatch(r"<!-- pag (\d+) -->", p)
        if m:
            pag = int(m.group(1)); continue
        p = RE_AB.sub(fes_ab, p); p = RE_MAJ.sub(fes_maj, p); p = RE_C.sub(fes_c, p)
        parts[i] = p
    # forma D: entre dues pagines
    idx = [i for i, p in enumerate(parts) if re.fullmatch(r"<!-- pag \d+ -->", p)]
    for a_, b_ in zip(idx, idx[1:]):
        pag = int(re.fullmatch(r"<!-- pag (\d+) -->", parts[a_]).group(1))
        L1 = parts[a_ + 1].split("\n"); L2 = parts[b_ + 1].split("\n")
        n1 = next((j for j, l in enumerate(L1) if RE_NOTA.match(l)), len(L1))
        n2 = next((j for j, l in enumerate(L2) if RE_NOTA.match(l)), len(L2))
        canvi = False
        for j, l in enumerate(L1):
            m = RE_FI.search(l)
            if not m:
                continue
            seg = [k for k in range(j + 1, len(L1)) if L1[k].strip()]
            es_cos = j < n1
            if es_cos and any(k < n1 for k in seg):
                continue            # no es l'ultima linia del cos
            if not es_cos and seg:
                continue            # no es l'ultima linia de la pagina
            x = m.group(1)
            if es_cos:
                cands = [k for k in range(0, n2) if RE_INI.match(L2[k])][:1]
            else:
                cands = [k for k in range(max(0, n2 - 3), n2) if RE_INI.match(L2[k])][::-1]
            fet = False
            for k in cands:
                mi = RE_INI.match(L2[k]); y = mi.group(2)
                if y in CONJ:
                    continue
                j2 = x + y
                if not vist(j2) and x.endswith("k") and y.startswith("k") and vist(x[:-1] + "c" + y):
                    j2 = x[:-1] + "c" + y
                if not vist(j2):
                    continue
                L1[j] = l[:m.start()] + j2 + mi.group(3)
                L2[k] = mi.group(1) + L2[k][mi.end():]
                st["D"] += 1; reg.append((pag, "D", x + "- // " + y + mi.group(3), j2 + mi.group(3), "cos" if es_cos else "notes")); fet = canvi = True
                break
            if not fet:
                st["D: sense unir"] += 1
                reg.append((pag, "D", x + "- // " + (RE_INI.match(L2[cands[0]]).group(2) if cands else "?"), "", "sense unir"))
        if canvi:
            parts[a_ + 1] = "\n".join(L1); parts[b_ + 1] = "\n".join(L2)
    nou = "".join(parts)
    print("%s | %s" % (VERSIO, a.peca))
    for k, v in sorted(st.items()):
        print("  %6d  %s" % (v, k))
    fetes = [r for r in reg if r[4] != "sense unir"]
    print("Unions: %d en %d pagines" % (len(fetes), len({r[0] for r in fetes})))
    if a.prova:
        import random
        random.seed(3)
        for r in random.sample(reg, min(40, len(reg))):
            print("  p%d %s  %s -> %s  %s" % r)
        print("PROVA: no s'ha escrit res."); return
    if nou == t:
        print("Res a unir: no s'ha escrit res."); return
    marca = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    dant = os.path.join(dp, "text", "antics"); os.makedirs(dant, exist_ok=True)
    base = "obra_%s" % datetime.datetime.fromtimestamp(os.path.getmtime(obra)).strftime("%Y%m%d_%H%M%S")
    desti = os.path.join(dant, base + ".md"); k = 1
    while os.path.exists(desti):
        k += 1; desti = os.path.join(dant, "%s_%d.md" % (base, k))
    du = os.path.join(dp, "control", "unions"); os.makedirs(du, exist_ok=True)
    with open(os.path.join(du, "unions_%s.tsv" % marca), "x", encoding="utf-8") as fo:
        fo.write("pagina\tforma\tabans\tdespres\tnota\n")
        for r in reg:
            fo.write("%d\t%s\t%s\t%s\t%s\n" % r)
    os.rename(obra, desti)
    with open(obra, "x", encoding="utf-8") as fo:
        fo.write(nou)
    print("Text nou escrit: %d unions. Anterior: %s" % (len(fetes), desti))
    print("Registre: %s | sha256 %s" % (os.path.join(du, "unions_%s.tsv" % marca), hashlib.sha256(nou.encode("utf-8")).hexdigest()[:16]))

if __name__ == "__main__":
    main()

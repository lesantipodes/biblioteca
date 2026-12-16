#!/usr/bin/env python3
"""
biblioteca_text_uneix_v1.py  -  16/12/2026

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
  python3 biblioteca_text_uneix_v1.py --peca ID --prova
  python3 biblioteca_text_uneix_v1.py --peca ID
"""
import sys, os, re, argparse, datetime, hashlib, collections

VERSIO = "biblioteca_text_uneix_v1 (16/12/2026)"
CONJ = {"und", "oder", "bzw", "als", "wie", "sowie", "noch", "bis", "resp", "aber", "sondern", "et", "and", "u", "or", "ou", "e", "o", "y"}
W = r"[^\W\d_]"
RE_AB = re.compile(r"(%s{2,})-( |\n)([a-zäöüßàâçéèêëîïôûùœæ]%s+)" % (W, W))
RE_C = re.compile(r"(?<![\w-])(%s{2,})-([a-zäöüß]%s{2,})(?![\w-])" % (W, W))
RE_MAJ = re.compile(r"\b([A-ZÄÖÜ]{2,})-( |\n)([A-ZÄÖÜ]{2,})\b")

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--peca", required=True); ap.add_argument("--prova", action="store_true")
    ap.add_argument("--biblioteca", default="/dades/biblioteca")
    a = ap.parse_args()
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
    nou = "".join(parts)
    print("%s | %s" % (VERSIO, a.peca))
    for k, v in sorted(st.items()):
        print("  %6d  %s" % (v, k))
    print("Unions: %d en %d pagines" % (len(reg), len({r[0] for r in reg})))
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
    print("Text nou escrit: %d unions. Anterior: %s" % (len(reg), desti))
    print("Registre: %s | sha256 %s" % (os.path.join(du, "unions_%s.tsv" % marca), hashlib.sha256(nou.encode("utf-8")).hexdigest()[:16]))

if __name__ == "__main__":
    main()

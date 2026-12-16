#!/usr/bin/env python3
"""
biblioteca_text_retocs_v2.py  -  16/12/2026

v2: si 'vell' es "@FI", el text 'nou' s'afegeix al final de la pagina (per a pagines on la transcripcio no te un
text que si que hi ha imprès: titols de seccio, poemes sobre fons fosc, text de dins d'una imatge).

Aplica al text vigent (text/obra.md) una llista de retocs fets a ma mirant la imatge de la pagina.
S'executa DESPRES de biblioteca_ocr_cinquena_aplica i de biblioteca_ocr_crides, i ABANS de biblioteca_text_uneix.

Fitxer de retocs (TSV amb capcalera): pagina, vell, nou, motiu.  "\\n" dins de vell/nou vol dir salt de linia.
Cada 'vell' ha de sortir EXACTAMENT una vegada dins de la pagina indicada; si no, el guio s'atura sense escriure res.
Si 'vell' no hi surt pero 'nou' si (retoc ja aplicat), es compta com a fet i no es toca.

Us:
  python3 biblioteca_text_retocs_v2.py --peca ID --retocs fitxer.tsv --prova
  python3 biblioteca_text_retocs_v2.py --peca ID --retocs fitxer.tsv
"""
import sys, os, re, argparse, datetime, hashlib

VERSIO = "biblioteca_text_retocs_v2 (16/12/2026)"

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--peca", required=True); ap.add_argument("--retocs", required=True); ap.add_argument("--prova", action="store_true")
    ap.add_argument("--biblioteca", default="/dades/biblioteca")
    a = ap.parse_args()
    dp = os.path.join(a.biblioteca, a.peca); obra = os.path.join(dp, "text", "obra.md")
    t = open(obra, encoding="utf-8").read()
    parts = re.split(r"(<!-- pag \d+ -->)", t)
    on = {int(re.fullmatch(r"<!-- pag (\d+) -->", p).group(1)): i + 1 for i, p in enumerate(parts) if re.fullmatch(r"<!-- pag \d+ -->", p)}
    fets = ja = 0; errors = []
    for k, l in enumerate(open(a.retocs, encoding="utf-8").read().split("\n")):
        c = l.split("\t")
        if k == 0 or len(c) < 3 or not c[0].strip():
            continue
        n = int(c[0]); vell = c[1].replace("\\n", "\n"); nou = c[2].replace("\\n", "\n")
        x = parts[on[n]]
        if vell == "@FI":
            if nou in x:
                ja += 1
            else:
                parts[on[n]] = x.rstrip("\n") + ("\n\n" if x.strip() else "\n\n") + nou + "\n\n"; fets += 1
            continue
        v = x.count(vell)
        if v == 1:
            parts[on[n]] = x.replace(vell, nou); fets += 1
        elif v == 0 and nou in x:
            ja += 1
        else:
            errors.append("p%d: '%s' surt %d vegades" % (n, c[1], v))
    print("%s | %s | retocs aplicats %d | ja hi eren %d | errors %d" % (VERSIO, a.peca, fets, ja, len(errors)))
    for e in errors:
        print("  ERROR " + e)
    if errors:
        sys.exit("ATURAT: no s'ha escrit res.")
    nou_t = "".join(parts)
    if a.prova:
        print("PROVA: no s'ha escrit res."); return
    if nou_t == t:
        print("Res a canviar: no s'ha escrit res."); return
    dant = os.path.join(dp, "text", "antics"); os.makedirs(dant, exist_ok=True)
    base = "obra_%s" % datetime.datetime.fromtimestamp(os.path.getmtime(obra)).strftime("%Y%m%d_%H%M%S")
    desti = os.path.join(dant, base + ".md"); k = 1
    while os.path.exists(desti):
        k += 1; desti = os.path.join(dant, "%s_%d.md" % (base, k))
    os.rename(obra, desti)
    with open(obra, "x", encoding="utf-8") as fo:
        fo.write(nou_t)
    print("Text nou escrit: %d retocs. Anterior: %s | sha256 %s" % (fets, desti, hashlib.sha256(nou_t.encode("utf-8")).hexdigest()[:16]))

if __name__ == "__main__":
    main()

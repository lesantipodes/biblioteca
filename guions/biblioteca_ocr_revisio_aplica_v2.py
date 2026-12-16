#!/usr/bin/env python3
"""
biblioteca_ocr_revisio_aplica_v2.py  -  15/12/2026

(v2: amb --origen ocr4_grec aplica tambe les decisions de la passada del grec.)

Aplica al text d'una peca les decisions de la revisio feta a ma (o per regles
afegides) dels casos que la tercera passada va deixar "per revisar", i, si es
dona una taula de substitucions (mot exacte -> mot corregit), corregeix els mots
on el lector ha posat lletres d'un altre alfabet (per exemple una "о" ciril.lica
dins de "Monboddo").

  - Llegeix un fitxer TSV de decisions: id, ..., decisio (canvia | confirma), valor.
  - Nomes toca els mots dels casos "canvia", i nomes si al text hi ha encara
    exactament el mot que hi havia quan es van preparar els candidats.
  - Escriu un text/obra.md nou; l'anterior va a text/antics/.
  - Desa a control/ocr3/ la llista de tot el que ha canviat.

Us:
  python3 biblioteca_ocr_revisio_aplica_v2.py --peca ID --decisions F.tsv [--substitucions S.tsv] --prova
  python3 biblioteca_ocr_revisio_aplica_v2.py --peca ID --decisions F.tsv [--substitucions S.tsv]
"""
import sys, os, re, csv, json, glob, hashlib, argparse, datetime, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import biblioteca_ocr_tercera_v1 as t3

VERSIO = "biblioteca_ocr_revisio_aplica_v2 (15/12/2026)"
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--peca", required=True); ap.add_argument("--decisions", required=True)
    ap.add_argument("--substitucions"); ap.add_argument("--prova", action="store_true")
    ap.add_argument("--biblioteca", default="/dades/biblioteca")
    ap.add_argument("--origen", default="ocr3", choices=["ocr3", "ocr4_grec"])
    a = ap.parse_args()
    dp = os.path.join(a.biblioteca, a.peca); d3 = os.path.join(dp, "control", a.origen)
    obra = os.path.join(dp, "text", "obra.md")
    meta = json.load(open(os.path.join(d3, "candidats.json"), encoding="utf-8"))
    byid = {c["id"]: c for c in meta.get("candidats", meta.get("casos", [])) if c.get("id")}
    orig = obra if hashlib.sha256(open(obra, "rb").read()).hexdigest() == meta["obra_md_sha256"] else None
    for f in glob.glob(os.path.join(dp, "text", "antics", "*.md")):
        if hashlib.sha256(open(f, "rb").read()).hexdigest() == meta["obra_md_sha256"]:
            orig = f
    if not orig:
        sys.exit("ATURAT: no trobo a text/antics/ el text sobre el qual es van preparar els candidats.")
    pag0, _ = t3.parteix_obra(orig)
    pag, ordre = t3.parteix_obra(obra)
    files = list(csv.DictReader(open(a.decisions, encoding="utf-8"), delimiter="\t"))
    canvis = collections.defaultdict(list); reg = []; k = collections.Counter()
    for r in files:
        k[r["decisio"]] += 1
        if r["decisio"] != "canvia":
            continue
        c = byid.get(r["id"])
        if not c:
            k["id desconegut"] += 1; continue
        n = c["pagina"]; nous = r["valor"].split()
        T0 = t3.tokens_pagina(pag0[n]); T1 = t3.tokens_pagina(pag[n])
        if len(T0) != len(T1) or len(nous) != len(c["lector"]):
            k["no aplicable"] += 1; continue
        idx = []
        for pos in c["posicions"]:
            j = [i for i, t in enumerate(T0) if list(t[1:]) == pos]
            idx += j[:1]
        if len(idx) != len(nous):
            k["no trobat"] += 1; continue
        if [T1[i][0] for i in idx] == nous:
            k["ja fet"] += 1; continue
        if [T1[i][0] for i in idx] != c["lector"]:
            k["el text ja no es el mateix"] += 1; continue
        for i, nou in zip(idx, nous):
            if T1[i][0] != nou:
                canvis[n].append((T1[i][1], T1[i][2], T1[i][3], nou))
                reg.append((r["id"], n, "revisio", T1[i][0], nou))
    for n, cs in canvis.items():
        for i, s, e, nou in sorted(cs, key=lambda x: (x[0], -x[1])):
            pag[n][i] = pag[n][i][:s] + nou + pag[n][i][e:]
    nh = 0
    if a.substitucions:
        subs = dict(l.rstrip("\n").split("\t")[:2] for l in open(a.substitucions, encoding="utf-8") if "\t" in l and not l.startswith("#"))
        for n, linies in pag.items():
            for i, lin in enumerate(linies):
                if lin.startswith("<!--"):
                    continue
                for m in reversed(list(t3.RE_TOK.finditer(lin))):
                    w = m.group(0)
                    if w in subs:
                        lin = lin[:m.start()] + subs[w] + lin[m.end():]
                        reg.append(("", n, "alfabet", w, subs[w])); nh += 1
                linies[i] = lin
    print("%s | %s" % (VERSIO, a.peca))
    print("Decisions: %s" % " | ".join("%s %d" % kv for kv in sorted(k.items())))
    print("Mots que canvien per la revisio: %d en %d pagines | mots amb lletres d'un altre alfabet normalitzats: %d"
          % (sum(len(v) for v in canvis.values()), len(canvis), nh))
    for x in reg[:12] + [r for r in reg if r[2] == "alfabet"][:40]:
        print("  p%04d %-8s %s -> %s" % (x[1], x[2], x[3], x[4]))
    if a.prova:
        print("PROVA: no s'ha escrit res."); return
    if not reg:
        print("Res a canviar."); return
    sortida = []; ii = collections.Counter()
    for tipus, v in ordre:
        if tipus == "fora":
            sortida.append(v)
        elif tipus == "pag":
            sortida.append("<!-- pag %d -->" % v)
        else:
            sortida.append(pag[v][ii[v]]); ii[v] += 1
    text = "\n".join(sortida)
    marca = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    desti = os.path.join(dp, "text", "antics", "obra_%s.md" % datetime.datetime.fromtimestamp(os.path.getmtime(obra)).strftime("%Y%m%d_%H%M%S"))
    if os.path.exists(desti):
        sys.exit("ATURAT: %s ja existeix." % desti)
    with open(os.path.join(d3, "revisio_aplicada_%s.tsv" % marca), "x", encoding="utf-8") as fo:
        fo.write("id\tpagina\ttipus\tabans\tdespres\n")
        for x in reg:
            fo.write("%s\t%d\t%s\t%s\t%s\n" % x)
    with open(os.path.join(d3, "revisio_decisions_%s.tsv" % marca), "x", encoding="utf-8") as fo:
        fo.write(open(a.decisions, encoding="utf-8").read())
    os.rename(obra, desti)
    with open(obra, "x", encoding="utf-8") as fo:
        fo.write(text)
    print("Text nou escrit. Anterior: %s" % desti)

if __name__ == "__main__":
    main()

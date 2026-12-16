#!/usr/bin/env python3
"""
biblioteca_ocr_crides_v1.py  -  16/12/2026

Corregeix els numeros de les notes a peu de pagina i de les seves crides fent servir la SEQUENCIA:
dins de cada capitol les notes van numerades d'una en una. No fa servir cap lectura d'imatge.

1) Notes (linies que comencen per numero i parentesi). Una nota, o un tram de notes, amb numero que
   trenca la sequencia entre dues notes ben encadenades a banda i banda es corregeix si el nombre de
   notes del tram es exactament el que falta. Si no quadra, el tram va a la llista per revisar.
2) Crides en superindex del cos de cada pagina. Es comparen amb les notes de la mateixa pagina (ja
   corregides): si n'hi ha tantes com notes i les notes son consecutives, cada crida pren el numero
   de la seva nota. Si no quadra, la pagina va a la llista per revisar.

Treballa sobre el text vigent (text/obra.md) i es pot repetir: si no hi ha res a corregir no escriu res.
S'ha d'executar DESPRES de cada aplicacio de la cinquena passada.

Us:
  python3 biblioteca_ocr_crides_v1.py --peca ID --prova
  python3 biblioteca_ocr_crides_v1.py --peca ID [--fins-pagina N]     (N: ultima pagina amb notes; per defecte totes)
"""
import sys, os, re, json, argparse, datetime, hashlib, collections, difflib

VERSIO = "biblioteca_ocr_crides_v1 (16/12/2026)"
SUPS = "⁰¹²³⁴⁵⁶⁷⁸⁹"; SUP = str.maketrans(SUPS, "0123456789"); ASUP = str.maketrans("0123456789", SUPS)
RE_NOTA = re.compile(r"^\s*([0-9" + SUPS + r"]{1,3})([a-zᵃᵇ]?)\s*\)\s*\S")
RE_CRIDA = re.compile(r"(?<=[^\s\d(])\s?([" + SUPS + r"]{1,3})(ᵃ|ᵇ)?\)")

def parteix_obra(cami):
    pag = {}; ordre = []; actual = None
    for lin in open(cami, encoding="utf-8").read().split("\n"):
        m = re.fullmatch(r"<!-- pag (\d+) -->", lin)
        if m:
            actual = int(m.group(1)); pag[actual] = []; ordre.append(("pag", actual)); continue
        if actual is None:
            ordre.append(("fora", lin)); continue
        pag[actual].append(lin); ordre.append(("lin", actual))
    return pag, ordre

def extreu(pag, fins):
    notes, crides = [], []
    for n in sorted(pag):
        if fins and n > fins:
            break
        for i, l in enumerate(pag[n]):
            off = 0
            m = RE_NOTA.match(l)
            if m:
                notes.append({"pag": n, "lin": i, "num": int(m.group(1).translate(SUP)), "suf": m.group(2), "s": m.start(1), "e": m.end(1), "sup": m.group(1)[0] in SUPS})
                off = m.end(1)
            for m2 in RE_CRIDA.finditer(l[off:]):
                crides.append({"pag": n, "lin": i, "num": int(m2.group(1).translate(SUP)), "suf": m2.group(2) or "", "s": off + m2.start(1), "e": off + m2.end(1), "sup": True})
    return notes, crides

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--peca", required=True); ap.add_argument("--prova", action="store_true"); ap.add_argument("--fins-pagina", type=int, default=0)
    ap.add_argument("--biblioteca", default="/dades/biblioteca")
    a = ap.parse_args()
    dp = os.path.join(a.biblioteca, a.peca); obra = os.path.join(dp, "text", "obra.md")
    dc = os.path.join(dp, "control", "crides"); os.makedirs(dc, exist_ok=True)
    pag, ordre = parteix_obra(obra)
    notes, crides = extreu(pag, a.fins_pagina)
    N = len(notes)
    # linies que semblen nota i no ho son: trenquen una sequencia que sense elles es perfecta
    for x in notes:
        x["fals"] = False; x["nou"] = None
    for i in range(1, N - 1):
        p, q, r = notes[i - 1], notes[i], notes[i + 1]
        if not (p["suf"] or q["suf"] or r["suf"]) and q["num"] != p["num"] + 1 and r["num"] == p["num"] + 1:
            q["fals"] = True
    real = [x for x in notes if not x["fals"]]; v = [x["num"] for x in real]; R = len(real)
    anc = [False] * R
    for i in range(R):
        if (i >= 2 and v[i - 2] + 2 == v[i - 1] + 1 == v[i]) or (i + 2 < R and v[i] + 2 == v[i + 1] + 1 == v[i + 2]) or (0 < i < R - 1 and v[i - 1] + 1 == v[i] == v[i + 1] - 1):
            anc[i] = True
    canvis = []; pend = []; i = 0
    while i < R:
        if anc[i]:
            i += 1; continue
        j = i
        while j < R and not anc[j]:
            j += 1
        amb_suf = any(real[k]["suf"] for k in range(max(0, i - 1), min(R, j + 1)))
        if i > 0 and j < R and not amb_suf and v[j] == v[i - 1] + (j - i) + 1:
            for k in range(i, j):
                if v[k] != v[i - 1] + (k - i) + 1:
                    real[k]["nou"] = v[i - 1] + (k - i) + 1
                    canvis.append(("nota", real[k], real[k]["nou"], "sequencia entre %d i %d" % (v[i - 1], v[j])))
        elif i > 0 and j < R and (v[j] == 1 or (j - i == 1 and v[i] == 1)) and not amb_suf:
            pass                                  # canvi de capitol
        elif not all(real[k]["suf"] or (k > 0 and real[k - 1]["suf"]) for k in range(i, j)):
            pend.append(("notes", real[i]["pag"], real[j - 1]["pag"], " ".join(str(x) for x in v[max(0, i - 3):i]),
                         " ".join("%d%s" % (v[k], real[k]["suf"]) for k in range(i, j)), " ".join(str(x) for x in v[j:j + 3])))
        i = j
    val = lambda x: x["nou"] if x["nou"] is not None else x["num"]
    perpag = collections.defaultdict(list); cpag = collections.defaultdict(list)
    for x in real:
        perpag[x["pag"]].append(x)
    for c in crides:
        cpag[c["pag"]].append(c)
    st = collections.Counter()
    for p in sorted(set(perpag) | set(cpag)):
        ns = perpag.get(p, []); primera = min((x["lin"] for x in ns), default=10 ** 9)
        cs = [c for c in cpag.get(p, []) if c["lin"] < primera and not c["suf"]]
        if not cs:
            st["pagines sense crides en superindex"] += 1; continue
        nv = [val(x) for x in ns if not x["suf"]]; cv = [c["num"] for c in cs]
        if cv == nv:
            st["pagines coherents"] += 1; continue
        cons = all(y == x + 1 for x, y in zip(nv, nv[1:]))
        if len(cv) == len(nv) and cons and sum(x != y for x, y in zip(cv, nv)) <= max(1, len(nv) // 2):
            for c, n in zip(cs, nv):
                if c["num"] != n:
                    canvis.append(("crida", c, n, "nota %d de la mateixa pagina" % n))
            st["pagines amb crides corregides"] += 1; continue
        ops = difflib.SequenceMatcher(None, cv, nv, autojunk=False).get_opcodes(); dol = False; f = 0
        for k, (op, i1, i2, j1, j2) in enumerate(ops):
            if op == "replace":
                if i2 - i1 == j2 - j1 and ((k > 0 and ops[k - 1][0] == "equal") or (k < len(ops) - 1 and ops[k + 1][0] == "equal")):
                    for c, n in zip(cs[i1:i2], nv[j1:j2]):
                        canvis.append(("crida", c, n, "nota %d de la mateixa pagina" % n)); f += 1
                else:
                    dol = True
            elif op == "delete":
                dol = True
        if dol:
            st["pagines per revisar"] += 1; pend.append(("crides", p, p, "crides: " + " ".join(map(str, cv)), "notes: " + " ".join(map(str, nv)), ""))
        elif f:
            st["pagines amb crides corregides"] += 1
        else:
            st["pagines amb notes sense crida en superindex"] += 1
    nn = sum(1 for c in canvis if c[0] == "nota"); nc = len(canvis) - nn
    print("%s | %s" % (VERSIO, a.peca))
    print("Notes: %d linies, %d que no son notes, %d corregides per sequencia" % (N, N - R, nn))
    print("Crides en superindex: %d | %s" % (len(crides), " | ".join("%s %d" % kv for kv in sorted(st.items()))))
    print("Crides corregides: %d | Per revisar: %d trams o pagines" % (nc, len(pend)))
    for t, x, n, m in canvis:
        print("  p%-4d %-5s %4d -> %-4d (%s)" % (x["pag"], t, x["num"], n, m))
    for t in pend:
        print("  REVISAR %s p%d%s: %s | %s | %s" % (t[0], t[1], ("-%d" % t[2]) if t[2] != t[1] else "", t[3], t[4], t[5]))
    if a.prova:
        print("PROVA: no s'ha escrit res."); return
    if not canvis:
        print("Res a corregir: no s'ha escrit res."); return
    per = collections.defaultdict(list)
    for t, x, n, m in canvis:
        per[x["pag"]].append((x["lin"], x["s"], x["e"], str(n).translate(ASUP) if x["sup"] else str(n)))
    for p, cs in per.items():
        for i, s, e, w in sorted(cs, key=lambda z: (z[0], -z[1])):
            pag[p][i] = pag[p][i][:s] + w + pag[p][i][e:]
    sortida = []; idx = collections.Counter()
    for tp, vv in ordre:
        if tp == "fora":
            sortida.append(vv)
        elif tp == "pag":
            sortida.append("<!-- pag %d -->" % vv)
        else:
            sortida.append(pag[vv][idx[vv]]); idx[vv] += 1
    text = "\n".join(sortida)
    marca = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    dant = os.path.join(dp, "text", "antics"); os.makedirs(dant, exist_ok=True)
    desti = os.path.join(dant, "obra_%s.md" % datetime.datetime.fromtimestamp(os.path.getmtime(obra)).strftime("%Y%m%d_%H%M%S"))
    if os.path.exists(desti):
        sys.exit("ATURAT: %s ja existeix." % desti)
    with open(os.path.join(dc, "crides_%s.tsv" % marca), "x", encoding="utf-8") as fo:
        fo.write("tipus\tpagina\tlinia\tabans\tdespres\tmotiu\n")
        for t, x, n, m in canvis:
            fo.write("%s\t%d\t%d\t%d\t%d\t%s\n" % (t, x["pag"], x["lin"], x["num"], n, m))
        for t in pend:
            fo.write("REVISAR %s\t%d\t\t%s\t%s\t%s\n" % (t[0], t[1], t[3], t[4], t[5]))
    os.rename(obra, desti)
    with open(obra, "x", encoding="utf-8") as fo:
        fo.write(text)
    print("Text nou escrit: %d numeros canviats. Anterior: %s" % (len(canvis), desti))

if __name__ == "__main__":
    main()

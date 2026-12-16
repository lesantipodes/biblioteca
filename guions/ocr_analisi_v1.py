#!/usr/bin/env python3
"""ocr_analisi_v1.py - 13/12/2026. Compara els motors de la prova d'OCR sense transcripcio de referencia.
Consens: per a cada mot, el que llegeixen igual almenys 3 de 4 motors de families diferents
(tess-best, glm-ocr sencera, paddle-vl sencera, qwen4). Cada motor es puntua contra el consens.
Els punts sense consens es llisten a part, per mirar-los a la imatge."""
import sys, os, re, json, difflib, collections
R = sys.argv[1]
VOTANTS = ["tess-best", "glm-ocr__sencera", "paddle-vl__sencera", "qwen4__sencera"]
TOTS = ["tess-best", "tess-fast", "glm-ocr__sencera", "glm-ocr__franges", "paddle-vl__sencera", "paddle-vl__franges", "qwen4__sencera"]
def toks(t):
    t = re.sub(r"\$\s*\^\s*\{?\s*([^}$]*)\}?\s*\$", r" \1 ", t)       # $^{58}$ -> 58
    t = re.sub(r"</?(sup|sub|b|i|em|strong|br|p|div|table|tr|td|th)[^>]*>", " ", t, flags=re.I)
    t = re.sub(r"[­]", "", t)
    t = re.sub(r"(\w)[-‐‑¬]\s*\n\s*(?=[a-zà-ÿ])", r"\1", t)   # mot partit a final de linia
    t = t.replace("ſ", "s")
    return re.findall(r"[^\W\d_]+|\d+", t, re.UNICODE)
def alinea(piv, altre):
    """per a cada posicio del pivot, el que hi llegeix l'altre; i les insercions entre posicions"""
    slot = [None] * len(piv); gap = collections.defaultdict(list)
    sm = difflib.SequenceMatcher(None, piv, altre, autojunk=False)
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            for k in range(i2 - i1): slot[i1 + k] = altre[j1 + k]
        elif op == "replace":
            if i2 - i1 == j2 - j1:
                for k in range(i2 - i1): slot[i1 + k] = altre[j1 + k]
            else:
                slot[i1] = " ".join(altre[j1:j2])
                for k in range(i1 + 1, i2): slot[k] = ""
        elif op == "delete":
            for k in range(i1, i2): slot[k] = ""
        elif op == "insert":
            gap[i1] += altre[j1:j2]
    return slot, gap
mostra = json.load(open(os.path.join(R, "mostra.json")))
res = collections.defaultdict(lambda: collections.Counter()); dubtes = []; detall = collections.defaultdict(list)
for m in mostra:
    T = {mo: toks(open(os.path.join(R, mo, m["clau"] + ".txt"), encoding="utf-8").read()) for mo in TOTS}
    piv = T["tess-best"]
    A = {mo: alinea(piv, T[mo]) for mo in VOTANTS}
    cons = []     # llista de (token o None si no hi ha consens)
    for i in range(len(piv) + 1):
        ins = collections.Counter(" ".join(A[mo][1].get(i, [])) for mo in VOTANTS)
        v, n = ins.most_common(1)[0]
        if v and n >= 3: cons += v.split()
        elif v and n == 2 or (not v and n < 3): cons.append(None); dubtes.append((m["clau"], "ins", i, {mo: " ".join(A[mo][1].get(i, [])) for mo in VOTANTS}, " ".join(piv[max(0,i-5):i]), " ".join(piv[i:i+5])))
        if i == len(piv): break
        vots = collections.Counter(A[mo][0][i] for mo in VOTANTS)
        v, n = vots.most_common(1)[0]
        if n >= 3:
            if v: cons += v.split()
        else:
            cons.append(None); dubtes.append((m["clau"], "mot", i, {mo: A[mo][0][i] for mo in VOTANTS}, " ".join(piv[max(0,i-5):i]), " ".join(piv[i+1:i+6])))
    cl = [c if c is not None else "¿?" for c in cons]
    peca = m["peca"].split("/")[0]
    for mo in TOTS:
        sm = difflib.SequenceMatcher(None, cl, T[mo], autojunk=False)
        for op, i1, i2, j1, j2 in sm.get_opcodes():
            if op == "equal": res[(peca, mo)]["ok"] += i2 - i1; continue
            if "¿?" in cl[i1:i2] or (i1 == i2 and ((i1 > 0 and cl[i1-1] == "¿?") or (i1 < len(cl) and cl[i1] == "¿?"))):
                res[(peca, mo)]["sense_consens"] += max(i2 - i1, 1); continue
            n = max(i2 - i1, j2 - j1)
            a, b = " ".join(cl[i1:i2]), " ".join(T[mo][j1:j2])
            if n > 12: tipus = "bloc"          # tros llarg que falta, sobra o va en un altre ordre
            elif re.sub(r"\d", "", a + b) != a + b and re.sub(r"\D", "", a) != re.sub(r"\D", "", b): tipus = "xifra"
            elif a.lower() == b.lower(): tipus = "majuscula"
            elif a.replace(" ", "") == b.replace(" ", ""): tipus = "espai"
            else: tipus = "mot"
            res[(peca, mo)][tipus] += n if tipus != "bloc" else 1
            res[(peca, mo)]["bloc_mots"] += n if tipus == "bloc" else 0
            detall[(peca, mo)].append((m["clau"], tipus, a, b))
    res[(peca, "_consens")]["mots"] += sum(1 for c in cons if c is not None); res[(peca, "_consens")]["dubtes"] += sum(1 for c in cons if c is None)
out = {"resum": {"%s|%s" % k: dict(v) for k, v in res.items()}, "dubtes": dubtes, "detall": {"%s|%s" % k: v for k, v in detall.items()}}
json.dump(out, open(sys.argv[2], "w", encoding="utf-8"), ensure_ascii=False, indent=1)
for peca in ("fons-a", "fons-b"):
    c = res[(peca, "_consens")]; print("\n%s: %d mots amb consens, %d punts sense consens" % (peca, c["mots"], c["dubtes"]))
    print("%-20s %6s %5s %6s %5s %5s %5s %10s" % ("motor", "mot", "xifra", "majusc", "espai", "blocs", "(mots)", "err/1000"))
    for mo in TOTS:
        r = res[(peca, mo)]; e = r["mot"] + r["xifra"]
        print("%-20s %6d %5d %6d %5d %5d %6d %10.1f" % (mo, r["mot"], r["xifra"], r["majuscula"], r["espai"], r["bloc"], r["bloc_mots"], 1000 * e / max(1, c["mots"])))

#!/usr/bin/env python3
"""
biblioteca_ocr_cinquena_aplica_v4.py  -  16/12/2026

v4: (a) accio manual nova 'mots': 'nou' es una llista "vell=>nou;;vell=>nou" i cada mot del cas se
substitueix al seu lloc, encara que el cas ocupi dues linies (l'accio 'canvia' nomes serveix dins d'una linia).
Accio manual nova 'linia': 'nou' es una llista "tros vell=>tros nou;;..." i cada tros se substitueix literalment a
la linia del cas on surt; ha de sortir exactament una vegada a les linies del cas, o el guio s'atura.
(b) Regla de les remissions: un "0" o una "O" sols davant de ". Anm.", ". S. <xifra>", ". Nachtrag" o
". <numero roma>, <xifra>", despres de "(" o de "; " o ", ", es la lletra "o." (oben). Es corregeix a tot el
text despres d'aplicar les decisions, i cada canvi queda escrit a control/ocr5/regles_<marca>.tsv.

v3: en una decisio manual sobre un cas on el text no te cap mot (mot que falta), el text nou s'insereix
just davant del mot seguent de la linia, amb un espai (o sense, si acaba en guio).

v2: una xifra per una altra xifra (13/18, 1938/1958) ja NO es canvia automaticament. La v1 ho feia i va
espatllar 7 numeros de nota que eren bons: el control i els dos lectors de linia confonen igual el 3, el 6 i
el 8 en cos petit. Aquests casos van a revisar; els numeros de nota els resol biblioteca_ocr_crides_v1.py.

Aplica les decisions de la cinquena passada de l'OCR (control/ocr5/ de biblioteca_ocr_cinquena_v1.py).

Cada cas es classifica en un tipus i rep dos vots (GLM-OCR i Qwen4 sobre la linia retallada):
'lector' (la linia diu el que hi ha al text), 'control' (diu el que llegeix Tesseract), 'tots dos', 'cap'.

Canvis AUTOMATICS (nomes si els dos vots son 'control'), i nomes en aquests tipus:
  mots: mateix nombre        substitucio mot per mot
  xifres: mateix nombre      nomes lletra per xifra o xifra per lletra (0/o, I/1, IO/10)
  mot partit al text         el text te un mot en dos trossos i la linia el te sencer: s'uneix

NO es toca mai automaticament:
  mot partit al control      el text te el mot sencer i la pagina el parteix a final de linia: no es error
  crides de nota             (superindex): es resolen a part, amb la sequencia de numeros
  casos on el control no te res, o el text no te res: una linia retallada no prova que sobri o falti text
  qualsevol cas amb vots diferents: va a la llista per revisar

Decisions MANUALS (opcional, --manual fitxer.tsv, columnes: id, accio, nou):
  accio 'canvia': el tros del text que ocupa el cas se substitueix per 'nou' (si el text no hi te cap
  mot, 'nou' s'insereix despres del mot anterior). accio 'confirma': no es toca. Passen per davant de les automatiques.

El text nou es fa SEMPRE a partir del text que hi havia quan es van preparar els casos (es busca per
empremta a text/obra.md i text/antics/), aplicant-hi totes les decisions alhora. Aixi es pot tornar a
executar amb mes decisions sense que les posicions es moguin.

Us:
  python3 biblioteca_ocr_cinquena_aplica_v4.py --peca ID --prova
  python3 biblioteca_ocr_cinquena_aplica_v4.py --peca ID [--manual decisions.tsv]
"""
import sys, os, re, json, glob, argparse, datetime, hashlib, collections

VERSIO = "biblioteca_ocr_cinquena_aplica_v4 (16/12/2026)"
RE_OBEN = re.compile(r"(?:(?<=\()|(?<=[;,] ))[0O](?=\. (?:Anm\.|S\. \d|Nachtrag|[IVX]+, \d))")
RE_TOK = re.compile(r"[^\W\d_]+|\d+", re.UNICODE)
SUPS = "⁰¹²³⁴⁵⁶⁷⁸⁹"; SUP = str.maketrans(SUPS, "0123456789")
RE_SUP = re.compile("[" + SUPS + "]")
AUTOMATICS = ("mots: mateix nombre", "xifres: mateix nombre", "mot partit al text")

def toks(s):
    return RE_TOK.findall((s or "").translate(SUP).replace("{", "").replace("}", "").replace("^", "").replace("$", ""))

def conte(seq, sub):
    n = len(sub)
    return n > 0 and any(seq[i:i + n] == sub for i in range(len(seq) - n + 1))

def norm(xs):
    base, cr = [], []
    for x in xs:
        if RE_SUP.search(x):
            p = RE_SUP.sub("", x)
            if p:
                base += RE_TOK.findall(p)
            cr.append("".join(RE_SUP.findall(x)).translate(SUP))
        else:
            base.append(x)
    return base, cr

def tipus(c):
    a, cra = norm(c["lector"]); b, crb = norm(c["control"])
    if cra and not crb and [x.lower() for x in a] == [x.lower() for x in b]:
        return "crida que el control no veu"
    if cra and not crb and all(x.isdigit() for x in b) and not a:
        return "crida: mateix valor, forma diferent" if "".join(cra) == "".join(b) else "crida: xifra diferent"
    if not a and not cra:
        return "el text no te res, el control si"
    if not b and not crb:
        return "el control no te res: xifres" if (all(x.isdigit() for x in a) and not cra) or (not a and cra) else "el control no te res: mots"
    ja = "".join(a).lower(); jb = "".join(b).lower()
    if not cra and ja == jb:
        return "mot partit al control (final de linia)" if len(b) > len(a) else "mot partit al text"
    if cra:
        return "amb crida i mes diferencies"
    if any(x.isdigit() for x in a + b):
        return "xifres: mateix nombre" if len(a) == len(b) else "xifres: nombre diferent"
    return "mots: mateix nombre" if len(a) == len(b) else "mots: nombre diferent"

def vot(t, c):
    a = [y for x in c["lector"] for y in RE_TOK.findall(x.translate(SUP))]
    b = [y for x in c["control"] for y in RE_TOK.findall(x.translate(SUP))]
    ab = c["abans"][-1:]; de = c["despres"][:1]
    for A, D in ((ab, de), (ab, []), ([], de), ([], [])):
        if not A and not D and (not a or not b):
            break
        l = conte(t, A + a + D); k = conte(t, A + b + D)
        if l and k:
            if len(a) != len(b):
                return "lector" if len(a) > len(b) else "control"
            return "tots dos"
        if l or k:
            return "lector" if l else "control"
    return "cap"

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

def sha(f):
    return hashlib.sha256(open(f, "rb").read()).hexdigest()

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--peca", required=True); ap.add_argument("--prova", action="store_true"); ap.add_argument("--manual")
    ap.add_argument("--biblioteca", default="/dades/biblioteca")
    a = ap.parse_args()
    dp = os.path.join(a.biblioteca, a.peca); d5 = os.path.join(dp, "control", "ocr5")
    obra = os.path.join(dp, "text", "obra.md")
    meta = json.load(open(os.path.join(d5, "candidats.json"), encoding="utf-8"))
    cands = meta["candidats"]
    base = next((f for f in [obra] + sorted(glob.glob(os.path.join(dp, "text", "antics", "obra_*.md"))) if sha(f) == meta["obra_md_sha256"]), None)
    if not base:
        sys.exit("ATURAT: no trobo el text de quan es van preparar els casos (empremta %s)." % meta["obra_md_sha256"][:12])
    lect = {}
    for k in ("glm", "qwen"):
        lect[k] = {}
        fl = os.path.join(d5, "lectures_%s.jsonl" % k)
        for l in open(fl, encoding="utf-8") if os.path.exists(fl) else []:
            try:
                x = json.loads(l)
            except Exception:
                continue
            lect[k][x["id"]] = x["text"]
    manual = {}
    if a.manual:
        for i, l in enumerate(open(a.manual, encoding="utf-8").read().split("\n")):
            c = l.split("\t")
            if i == 0 or len(c) < 2 or not c[0].strip():
                continue
            manual[c[0].strip()] = (c[1].strip(), c[2] if len(c) > 2 else "")
        desconeguts = set(manual) - {c["id"] for c in cands}
        if desconeguts:
            sys.exit("ATURAT: el fitxer manual te %d identificadors que no existeixen (%s...)." % (len(desconeguts), sorted(desconeguts)[0]))
    pag, ordre = parteix_obra(base)
    taula = collections.defaultdict(collections.Counter); files = []; canvis = collections.defaultdict(list); no_aplicables = collections.Counter()
    xx = 0
    for c in cands:
        tp = tipus(c); r = c["retall"]
        if r in lect["glm"] and r in lect["qwen"]:
            vg, vq = vot(toks(lect["glm"][r]), c), vot(toks(lect["qwen"][r]), c)
        else:
            vg = vq = "sense lectura"
        nou = None; origen = ""
        if c["id"] in manual:
            acc, txt = manual[c["id"]]; origen = "manual"
            if acc == "canvia":
                d = "canvia"; nou = ("span", txt)
            elif acc == "mots":
                d = "canvia"; nou = ("parells", [tuple(x.split("=>", 1)) for x in txt.split(";;")])
            elif acc == "linia":
                d = "canvia"; nou = ("literal", [tuple(x.split("=>", 1)) for x in txt.split(";;")])
            elif acc == "confirma":
                d = "confirma"
            else:
                sys.exit("ATURAT: accio desconeguda al fitxer manual: %s" % acc)
        elif vg == "sense lectura":
            d = "pendent de lectura"
        elif tp == "mot partit al control (final de linia)":
            d = "no es error"
        elif tp == "crida: mateix valor, forma diferent":
            d = "no es error"
        elif tp.startswith("crida") or tp == "amb crida i mes diferencies":
            d = "crides: a part"
        elif vg == vq == "lector":
            d = "confirma"
        elif vg == vq == "control" and tp == "xifres: mateix nombre" and any(p != q and p.isdigit() and q.isdigit() for p, q in zip(c["lector"], c["control"])):
            d = "revisar"; xx += 1
        elif vg == vq == "control" and tp in AUTOMATICS:
            d = "canvia"; origen = "automatic"
            nou = ("mots", c["control"]) if tp != "mot partit al text" else ("span", "".join(c["control"]) if len(c["control"]) == 1 else None)
        else:
            d = "revisar"
        if d == "canvia":
            n = c["pagina"]; pos = c["posicions"]
            if nou[0] == "literal":
                lins = sorted({p[0] for p in pos}) if pos else [c["ancora"][0]]
                for vell, w in nou[1]:
                    on = [(i, m.start()) for i in lins for m in re.finditer(re.escape(vell), pag[n][i])]
                    if len(on) != 1:
                        sys.exit("ATURAT: al cas %s el tros '%s' surt %d vegades (accio linia)." % (c["id"], vell, len(on)))
                    canvis[n].append((on[0][0], on[0][1], on[0][1] + len(vell), w))
            elif nou[0] == "parells":
                usats = set()
                for vell, w in nou[1]:
                    j = next((j for j, p in enumerate(c["lector"]) if p == vell and j not in usats), None)
                    if j is None:
                        sys.exit("ATURAT: al cas %s no hi ha el mot '%s' (accio mots)." % (c["id"], vell))
                    usats.add(j); canvis[n].append((pos[j][0], pos[j][1], pos[j][2], w))
            elif nou[0] == "mots" and len(pos) == len(nou[1]):
                for (i, s, e), w in zip(pos, nou[1]):
                    canvis[n].append((i, s, e, w))
            elif nou[0] == "span" and nou[1] is not None and pos and len({p[0] for p in pos}) == 1 and \
                    (origen == "manual" or all(re.fullmatch(r"[\s\-]*", pag[n][pos[j][0]][pos[j][2]:pos[j + 1][1]]) for j in range(len(pos) - 1))):
                canvis[n].append((pos[0][0], pos[0][1], pos[-1][2], nou[1]))
            elif nou[0] == "span" and nou[1] is not None and not pos and c.get("ancora") and origen == "manual":
                i, s, e = c["ancora"]
                m = RE_TOK.search(pag[n][i], e)
                if m:
                    canvis[n].append((i, m.start(), m.start(), nou[1] + ("" if nou[1].endswith("-") else " ")))
                else:
                    canvis[n].append((i, e, e, " " + nou[1]))
            else:
                d = "revisar"; no_aplicables[tp] += 1
        taula[tp][d] += 1
        files.append((c["id"], c["pagina"], tp, d, origen, " ".join(c["lector"]), " ".join(c["control"]), vg, vq, " ".join(c["abans"]), " ".join(c["despres"]),
                      c["retall"] + ".png", lect["glm"].get(r, "").replace("\n", " / ").replace("\t", " ")[:220], lect["qwen"].get(r, "").replace("\n", " / ").replace("\t", " ")[:220]))
    # solapaments: dos canvis sobre el mateix tros de linia
    for n, cs in canvis.items():
        cs.sort(key=lambda x: (x[0], x[1]))
        for x, y in zip(cs, cs[1:]):
            if x[0] == y[0] and y[1] < x[2]:
                sys.exit("ATURAT: dos canvis se solapen a la pagina %d, linia %d." % (n, x[0]))
    print("%s | %s | %d casos | text de partida: %s" % (VERSIO, a.peca, len(cands), os.path.relpath(base, dp)))
    cols = ["canvia", "confirma", "revisar", "no es error", "crides: a part", "pendent de lectura"]
    print("%-40s %6s | %s" % ("tipus", "total", " | ".join("%s" % x for x in cols)))
    for tp, v in sorted(taula.items(), key=lambda kv: -sum(kv[1].values())):
        print("%-40s %6d | %s" % (tp, sum(v.values()), " | ".join("%*d" % (len(x), v[x]) for x in cols)))
    tot = collections.Counter()
    for v in taula.values():
        tot.update(v)
    print("%-40s %6d | %s" % ("TOTAL", sum(tot.values()), " | ".join("%*d" % (len(x), tot[x]) for x in cols)))
    nm = sum(len(v) for v in canvis.values())
    print("Canvis que s'aplicarien: %d en %d pagines (manuals: %d)%s" % (nm, len(canvis), sum(1 for f in files if f[4] == "manual" and f[3] == "canvia"),
          (" | no aplicables, passats a revisar: %s" % dict(no_aplicables)) if no_aplicables else ""))
    print("Xifra per xifra, passats a revisar: %d" % xx)
    for n, cs in canvis.items():
        for i, s, e, w in sorted(cs, key=lambda x: (x[0], -x[1])):
            pag[n][i] = pag[n][i][:s] + w + pag[n][i][e:]
    regles = []
    for n in pag:
        for i, lin in enumerate(pag[n]):
            ms = list(RE_OBEN.finditer(lin))
            for m in ms:
                regles.append((n, i, lin[max(0, m.start() - 25):m.end() + 20]))
            if ms:
                pag[n][i] = RE_OBEN.sub("o", lin)
    print("Regla de les remissions (0./O. -> o.): %d canvis en %d pagines" % (len(regles), len({r[0] for r in regles})))
    if a.prova:
        import random
        random.seed(1)
        for f in random.sample([f for f in files if f[3] == "canvia"], min(30, tot["canvia"])):
            print("  %s p%d  %s -> %s   (%s)" % (f[0], f[1], f[5], f[6], f[2]))
        print("PROVA: no s'ha escrit res.")
        return
    sortida = []; idx = collections.Counter()
    for tp, v in ordre:
        if tp == "fora":
            sortida.append(v)
        elif tp == "pag":
            sortida.append("<!-- pag %d -->" % v)
        else:
            sortida.append(pag[v][idx[v]]); idx[v] += 1
    text = "\n".join(sortida)
    marca = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    dant = os.path.join(dp, "text", "antics"); os.makedirs(dant, exist_ok=True)
    desti = os.path.join(dant, "obra_%s.md" % datetime.datetime.fromtimestamp(os.path.getmtime(obra)).strftime("%Y%m%d_%H%M%S"))
    if os.path.exists(desti):
        sys.exit("ATURAT: %s ja existeix." % desti)
    with open(os.path.join(d5, "decisions_%s.tsv" % marca), "x", encoding="utf-8") as fo:
        fo.write("id\tpagina\ttipus\tdecisio\torigen\tlector\tcontrol\tvot_glm\tvot_qwen\tabans\tdespres\tretall\tlinia_glm\tlinia_qwen\n")
        for f in files:
            fo.write("\t".join(str(x) for x in f) + "\n")
    with open(os.path.join(d5, "regles_%s.tsv" % marca), "x", encoding="utf-8") as fo:
        fo.write("pagina\tlinia\tcontext (abans del canvi)\n")
        for r in regles:
            fo.write("%d\t%d\t%s\n" % r)
    os.rename(obra, desti)
    with open(obra, "x", encoding="utf-8") as fo:
        fo.write(text)
    with open(os.path.join(d5, "resum_%s.json" % marca), "x", encoding="utf-8") as fo:
        json.dump({"guio": VERSIO, "peca": a.peca, "data": marca, "casos": len(cands), "taula": {k: dict(v) for k, v in taula.items()},
                   "canvis_aplicats": nm, "canvis_regla_remissions": len(regles), "pagines_amb_canvis": len(canvis), "manual": os.path.basename(a.manual) if a.manual else None,
                   "text_de_partida": os.path.relpath(base, dp), "obra_md_anterior": os.path.relpath(desti, dp),
                   "obra_md_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest()}, fo, ensure_ascii=False, indent=1)
    print("Text nou escrit: %d canvis en %d pagines. Anterior: %s" % (nm, len(canvis), desti))
    print("Decisions: %s" % os.path.join(d5, "decisions_%s.tsv" % marca))

if __name__ == "__main__":
    main()

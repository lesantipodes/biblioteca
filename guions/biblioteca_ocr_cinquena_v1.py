#!/usr/bin/env python3
"""
biblioteca_ocr_cinquena_v1.py  -  15/12/2026

Cinquena passada de l'OCR: relectura de la LINIA de TOTES les discrepancies que queden entre el text
vigent (text/obra.md) i el control (Tesseract), no nomes les de mots frequents de la tercera passada.

Tres classes de cas:
  mots     mateix nombre de mots a banda i banda, nomes lletres
  nombre   nombre de mots diferent (mots partits o enganxats, mots que falten o sobren)
  xifres   hi ha alguna xifra a un costat o a l'altre (crides de nota, anys, pagines)

No entren: les diferencies nomes de majuscules, els casos ja decidits a la tercera passada
(control/ocr3/candidats.json), els que tenen lletres gregues (quarta passada) i els blocs de mes
de 6 mots (son desordres de pagina del control, no lectures).

Cada linia es retalla i es llegeix UNA vegada per lector (GLM-OCR i Qwen4), encara que tingui mes
d'un cas. Les linies es llegeixen per ordre de classe: primer les que tenen casos de mots, despres
les de nombre, despres les de xifres. Si la tirada no acaba, el que hi ha fet serveix igualment.

Passos (es poden repetir; el que ja esta fet se salta):
  prepara   alinea, classifica i retalla. No toca el text.
  llegeix   passa cada retall pels dos lectors. No toca el text.
(L'aplicacio de les decisions es fa amb un altre guio, despres de mirar els resultats.)

Tot es desa a control/ocr5/: candidats.json, retalls/, lectures_glm.jsonl, lectures_qwen.jsonl.

Us:
  python3 biblioteca_ocr_cinquena_v1.py --peca ID --llengues-tess deu+fra --check
  python3 biblioteca_ocr_cinquena_v1.py --peca ID --llengues-tess deu+fra --pas prepara [--limit N]
  python3 biblioteca_ocr_cinquena_v1.py --peca ID --llengues-tess deu+fra --pas llegeix
"""
import sys, os, re, json, glob, time, tempfile, argparse, datetime, difflib, hashlib, collections, subprocess
from concurrent.futures import ProcessPoolExecutor
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import biblioteca_ocr_prova_v1 as pr
import biblioteca_ocr_v2 as o
import biblioteca_ocr_tercera_v1 as t3

VERSIO = "biblioteca_ocr_cinquena_v1 (15/12/2026)"
RE_GREC = re.compile(r"[Ͱ-Ͽἀ-῿]")
ORDRE = {"mots": 0, "nombre": 1, "xifres": 2}
MAXIM = 6

def classe(a, b):
    if any(re.search(r"\d", x) for x in a + b):
        return "xifres"
    if len(a) != len(b):
        return "nombre"
    return "mots"

def feina_pagina(arg):
    dp, n, fitxer, p, ppi, linies, llengues, fets, dret = arg
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = None
    L = t3.tokens_pagina(linies)
    saltats = collections.Counter()
    if len(L) < 5:
        return n, [], {}, saltats
    with tempfile.TemporaryDirectory() as tmp:
        base = os.path.join(tmp, "p")
        pr.executa(["pdftoppm", "-f", str(p), "-l", str(p), "-r", str(ppi), "-gray", "-png", "-singlefile",
                    os.path.join(dp, "original", fitxer), base])
        mots = t3.tsv_pagina(base + ".png", llengues)
        if not mots:
            return n, [], {}, saltats
        C = []
        for j, w in enumerate(mots):
            for m in t3.RE_TOK.finditer(w["t"]):
                C.append((m.group(0), j))
        sm = difflib.SequenceMatcher(None, [x[0] for x in L], [x[0] for x in C], autojunk=False)
        cands, retalls = [], {}
        im = None
        for op, i1, i2, j1, j2 in sm.get_opcodes():
            if op == "equal":
                continue
            a = [x[0] for x in L[i1:i2]]; b = [x[0] for x in C[j1:j2]]
            if len(a) > MAXIM or len(b) > MAXIM:
                saltats["bloc de mes de %d mots" % MAXIM] += 1; continue
            if [x.lower() for x in a] == [x.lower() for x in b]:
                saltats["nomes majuscules"] += 1; continue
            if any(RE_GREC.search(x) for x in a + b):
                saltats["grec"] += 1; continue
            if (tuple(a), tuple(b)) in fets:
                saltats["ja decidit a la tercera passada"] += 1; continue
            # linies del control on cau el cas: les dels seus mots o, si el control no en te cap, la del mot vei
            js = list(range(j1, j2)) or [min(max(j1 - 1, 0), len(C) - 1)]
            lin = sorted({mots[C[j][1]]["linia"] for j in js})
            if len(lin) > 2:
                saltats["cau en mes de dues linies"] += 1; continue
            lw = [w for w in mots if w["linia"] in lin]
            x0 = min(w["x"] for w in lw) - 20; x1 = max(w["x"] + w["w"] for w in lw) + 20
            y0 = min(w["y"] for w in lw) - 10; y1 = max(w["y"] + w["h"] for w in lw) + 10
            clau = "_".join("%d-%d-%d" % l for l in lin)
            if clau not in retalls:
                if im is None:
                    im = Image.open(base + ".png").convert("L")
                r = im.crop((max(0, x0), max(0, y0), min(im.width, x1), min(im.height, y1)))
                k = 2.0 if ppi <= 320 else 1.0
                k = min(k, 2400 / max(r.size))
                if abs(k - 1) > 0.01:
                    r = r.resize((max(1, round(r.width * k)), max(1, round(r.height * k))), Image.LANCZOS)
                rid = "p%04d_r%03d" % (n, len(retalls) + 1)
                r.save(os.path.join(dret, rid + ".png"))
                retalls[clau] = {"id": rid, "pagina": n, "linies": len(lin), "caixa_px": [x0, y0, x1, y1], "retall_px": list(r.size),
                                 "linia_control": " ".join(w["t"] for w in lw), "classes": []}
            cl = classe(a, b)
            retalls[clau]["classes"].append(cl)
            ancora = list(L[i1 - 1][1:]) if i1 > 0 else None        # posicio del mot anterior, per als casos on el text no te cap mot
            cands.append({"id": "p%04d_%03d" % (n, len(cands) + 1), "pagina": n, "classe": cl, "retall": retalls[clau]["id"],
                          "lector": a, "control": b,
                          "abans": [x[0] for x in L[max(0, i1 - 2):i1]], "despres": [x[0] for x in L[i2:i2 + 2]],
                          "posicions": [list(x[1:]) for x in L[i1:i2]], "ancora": ancora})
    return n, cands, {v["id"]: v for v in retalls.values()}, saltats

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--peca", required=True)
    ap.add_argument("--llengues-tess", required=True)
    ap.add_argument("--pas", choices=["prepara", "llegeix"])
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--processos", type=int, default=8)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--biblioteca", default="/dades/biblioteca"); ap.add_argument("--llama-server"); ap.add_argument("--models")
    a = ap.parse_args()
    pr.LLAMA = a.llama_server or pr.LLAMA; pr.MODELS = a.models or pr.MODELS
    dp = os.path.join(a.biblioteca, a.peca)
    d5 = os.path.join(dp, "control", "ocr5"); dret = os.path.join(d5, "retalls")
    obra = os.path.join(dp, "text", "obra.md")
    fc = os.path.join(d5, "candidats.json")
    f3 = os.path.join(dp, "control", "ocr3", "candidats.json")
    if a.check:
        print(VERSIO)
        print("  obra.md      %s" % ("si" if os.path.exists(obra) else "NO"))
        print("  ocr3         %s" % ("si" if os.path.exists(f3) else "no n'hi ha (no es descarta cap cas)"))
        for k, cfg in t3.LECTORS.items():
            m, mm = pr.troba_model(cfg["patro"])
            print("  %-12s %s" % (k, m or "NO TROBAT"))
        if os.path.exists(fc):
            d = json.load(open(fc, encoding="utf-8"))
            print("  casos        %d (%s)" % (len(d["candidats"]), ", ".join("%s %d" % kv for kv in sorted(collections.Counter(c["classe"] for c in d["candidats"]).items()))))
            print("  retalls      %d" % len(d["retalls"]))
            for k in t3.LECTORS:
                fl = os.path.join(d5, "lectures_%s.jsonl" % k)
                print("  lectures %-4s %d" % (k, sum(1 for _ in open(fl, encoding="utf-8")) if os.path.exists(fl) else 0))
        return
    import yaml
    fitxa = yaml.safe_load(open(os.path.join(dp, "fitxa.yaml"), encoding="utf-8"))
    os.makedirs(dret, exist_ok=True)

    if a.pas == "prepara":
        if os.path.exists(fc):
            sys.exit("Ja preparat: %s existeix." % fc)
        pag, ordre = t3.parteix_obra(obra)
        fets = collections.defaultdict(set)
        if os.path.exists(f3):
            for c in json.load(open(f3, encoding="utf-8"))["candidats"]:
                fets[c["pagina"]].add((tuple(c["lector"]), tuple(c["control"])))
        seq = o.llista_pagines(dp, fitxa)
        ppis = {}
        for f in glob.glob(os.path.join(dp, "control", "ocr", "p*.json")):
            r = json.load(open(f, encoding="utf-8")); ppis[r["pagina"]] = r.get("ppi", 300)
        feines = [(dp, n, fitxer, p, ppis.get(n, 300), pag.get(n, []), a.llengues_tess, fets.get(n, set()), dret)
                  for n, (fitxer, p) in enumerate(seq, 1) if pag.get(n) and (not a.limit or n <= a.limit)]
        print("%s | %s | %d pagines amb text | %d processos" % (VERSIO, a.peca, len(feines), a.processos), flush=True)
        cands, retalls, saltats = [], {}, collections.Counter(); t0 = time.time()
        with ProcessPoolExecutor(a.processos) as ex:
            for k, (n, cs, rs, sl) in enumerate(ex.map(feina_pagina, feines, chunksize=4), 1):
                cands += cs; retalls.update(rs); saltats.update(sl)
                if k % 200 == 0:
                    print("  %d/%d pagines | %d casos | %d retalls | %.0f s" % (k, len(feines), len(cands), len(retalls), time.time() - t0), flush=True)
        for r in retalls.values():
            r["ordre"] = min(ORDRE[c] for c in r["classes"])
        with open(fc, "x", encoding="utf-8") as fo:
            json.dump({"guio": VERSIO, "peca": a.peca, "data": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
                       "obra_md_sha256": hashlib.sha256(open(obra, "rb").read()).hexdigest(), "llengues_tess": a.llengues_tess,
                       "limit": a.limit, "saltats": dict(saltats), "retalls": retalls, "candidats": cands}, fo, ensure_ascii=False)
        cc = collections.Counter(c["classe"] for c in cands); rr = collections.Counter(r["ordre"] for r in retalls.values())
        print("Casos: %d en %d pagines (%.0f s): %s" % (len(cands), len({c["pagina"] for c in cands}), time.time() - t0, " | ".join("%s %d" % kv for kv in sorted(cc.items()))))
        print("Retalls (linies per llegir): %d: amb casos de mots %d | nomes nombre i xifres %d | nomes xifres %d" % (len(retalls), rr[0], rr[1], rr[2]))
        print("No hi entren: %s" % " | ".join("%s %d" % kv for kv in sorted(saltats.items())))
        return

    if not os.path.exists(fc):
        sys.exit("ATURAT: primer cal --pas prepara.")
    meta = json.load(open(fc, encoding="utf-8"))
    retalls = sorted(meta["retalls"].values(), key=lambda r: (r["ordre"], r["id"]))

    if a.pas == "llegeix":
        dreg = os.path.join(a.biblioteca, "registre"); os.makedirs(dreg, exist_ok=True)
        pr.OUT = dreg
        for k, cfg in t3.LECTORS.items():
            fl = os.path.join(d5, "lectures_%s.jsonl" % k)
            fetes = set()
            if os.path.exists(fl):
                fetes = {json.loads(l)["id"] for l in open(fl, encoding="utf-8") if l.strip()}
            pend = [r for r in retalls if r["id"] not in fetes]
            print("== %s: %d fetes, %d pendents | %s" % (k, len(fetes), len(pend), datetime.datetime.now().strftime("%H:%M")), flush=True)
            if not pend:
                continue
            model, mmproj = pr.troba_model(cfg["patro"])
            p, args = pr.engega("linia5-" + k, cfg, model, mmproj)
            if not p:
                sys.exit("ATURAT: el servidor de %s no arrenca." % k)
            t0 = time.time(); errors = 0; seguits = 0
            try:
                with open(fl, "a", encoding="utf-8") as fo:
                    for i, r in enumerate(pend, 1):
                        t, m = t3.demana(cfg, os.path.join(dret, r["id"] + ".png"))
                        if t is None:
                            errors += 1; seguits += 1
                            if seguits > 20:
                                sys.exit("ATURAT: massa errors seguits de %s (%s)." % (k, m))
                            continue
                        seguits = 0
                        fo.write(json.dumps(dict(m, id=r["id"], text=t, ordre_servidor=args if i == 1 else None), ensure_ascii=False) + "\n"); fo.flush()
                        if i % 500 == 0:
                            v = (time.time() - t0) / i
                            print("  %s %d/%d | %.2f s/linia | queden %.0f min | classe %d | %s" % (k, i, len(pend), v, (len(pend) - i) * v / 60, r["ordre"],
                                  datetime.datetime.now().strftime("%H:%M")), flush=True)
            finally:
                p.terminate()
                try:
                    p.wait(60)
                except subprocess.TimeoutExpired:
                    p.kill()
            print("  %s: fet (%d errors) en %.0f min" % (k, errors, (time.time() - t0) / 60), flush=True)
        print("=== FI === %s" % datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))

if __name__ == "__main__":
    main()

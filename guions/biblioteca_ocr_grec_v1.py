#!/usr/bin/env python3
"""
biblioteca_ocr_grec_v1.py  -  15/12/2026

Verificacio del grec d'una peca passada per l'OCR. No canvia el text: troba el
grec, el compara i prepara el material per decidir.

  1 prepara   torna a llegir cada pagina amb Tesseract (alemany + grec antic,
              models tessdata_best), l'alinea amb el text vigent i classifica
              cada mot grec:
                igual      lector i Tesseract donen exactament el mateix mot
                accents    mateixes lletres, accents o esperits diferents
                diferent   lletres diferents
                nomes-lector / nomes-control   un dels dos no hi veu grec
              Dels casos que no son "igual" en retalla la linia, ampliada.
  2 llegeix   passa cada retall per Qwen4, per GLM-OCR i per Tesseract en grec.

Tot es desa a control/ocr4_grec/. El pas que aplica correccions es fa despres,
amb les decisions a la vista.

Us:
  python3 biblioteca_ocr_grec_v1.py --peca ID --pas prepara [--pagines 231 935 ...]
  python3 biblioteca_ocr_grec_v1.py --peca ID --pas llegeix
"""
import sys, os, re, json, time, tempfile, argparse, datetime, difflib, hashlib, collections, subprocess, unicodedata
from concurrent.futures import ProcessPoolExecutor
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import biblioteca_ocr_prova_v1 as pr
import biblioteca_ocr_v2 as o
import biblioteca_ocr_tercera_v1 as t3

VERSIO = "biblioteca_ocr_grec_v1 (15/12/2026)"
TESS_BEST = "/dades/eines/tessdata-best"
LLENGUES_PAGINA = os.environ.get("GREC_PROVA_LLENGUES", "deu+grc")
RE_G = re.compile(r"[Ͱ-Ͽἀ-῿]")
RE_GMIN = re.compile(r"[ά-ώἀ-ἇἐ-ἕἠ-ἧἰ-ἷὀ-ὅὐ-ὗὠ-ὧὰ-ώᾀ-ᾇᾐ-ᾗᾠ-ᾧᾰ-ᾷῂ-ῇῐ-ῗῠ-ῧῲ-ῷ]")
PROMPT = ("Transcriu exactament el text d'aquesta linia, lletra per lletra. Si hi ha mots en grec, escriu-los en "
          "alfabet grec amb tots els accents i esperits tal com son a la imatge. No tradueixis, no transliteris i "
          "no corregeixis res. Retorna nomes el text.")
LECTORS = {"qwen": {"patro": "*Qwen4-35B-A3B*", "prompt": PROMPT, "extra": ["--jinja"], "ctx": 8192, "no_pensar": True},
           "glm": {"patro": "*GLM-OCR*", "prompt": "Text Recognition:", "extra": ["--flash-attn", "off"], "ctx": 8192}}

def nfc(s):
    return unicodedata.normalize("NFC", s)

def sense_accents(s):
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn").lower().replace("ς", "σ")

def es_grec_lector(w):
    return bool(RE_G.search(w))

def es_grec_control(w):
    # Tesseract inventa grec en majuscules a partir de versaletes: nomes compta si hi ha minuscules gregues
    return len(RE_G.findall(w)) >= 2 and bool(RE_GMIN.search(w))

def tess_tsv(img, llengues, psm, env):
    with tempfile.TemporaryDirectory() as tmp:
        base = os.path.join(tmp, "t")
        pr.executa(["tesseract", img, base, "-l", llengues, "--psm", str(psm), "-c", "tessedit_create_tsv=1"], 900, env)
        return open(base + ".tsv", encoding="utf-8", errors="replace").read() if os.path.exists(base + ".tsv") else ""

def feina(arg):
    dp, n, fitxer, p, ppi, linies, dret, tess_dir = arg
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = None
    env = dict(os.environ, OMP_THREAD_LIMIT="1")
    if tess_dir:
        env["TESSDATA_PREFIX"] = tess_dir
    L = t3.tokens_pagina(linies)
    with tempfile.TemporaryDirectory() as tmp:
        base = os.path.join(tmp, "p")
        pr.executa(["pdftoppm", "-f", str(p), "-l", str(p), "-r", str(ppi), "-gray", "-png", "-singlefile",
                    os.path.join(dp, "original", fitxer), base])
        mots = []
        for lin in tess_tsv(base + ".png", LLENGUES_PAGINA, 3, env).splitlines()[1:]:
            c = lin.split("\t")
            if len(c) >= 12 and c[0] == "5" and c[11].strip():
                mots.append({"linia": (int(c[2]), int(c[3]), int(c[4])), "x": int(c[6]), "y": int(c[7]), "w": int(c[8]), "h": int(c[9]), "t": nfc(c[11])})
        C = []
        for j, w in enumerate(mots):
            for m in t3.RE_TOK.finditer(w["t"]):
                C.append((m.group(0), j))
        a = [nfc(x[0]) for x in L]; b = [x[0] for x in C]
        sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
        iguals = [w for op, i1, i2, j1, j2 in sm.get_opcodes() if op == "equal" for w in a[i1:i2] if es_grec_lector(w)]
        casos = []; im = None
        for op, i1, i2, j1, j2 in sm.get_opcodes():
            if op == "equal":
                continue
            gl = [w for w in a[i1:i2] if es_grec_lector(w)]; gc = [w for w in b[j1:j2] if es_grec_control(w)]
            if not gl and not gc:
                continue
            if gl and gc:
                classe = "accents" if [sense_accents(w) for w in a[i1:i2]] == [sense_accents(w) for w in b[j1:j2]] else "diferent"
            else:
                classe = "nomes-lector" if gl else "nomes-control"
            if not mots:
                casos.append({"pagina": n, "classe": classe, "lector": a[i1:i2], "control": b[j1:j2], "retall": None}); continue
            js = sorted({C[j][1] for j in range(j1, j2)}) or [C[min(j1, len(C) - 1)][1]]
            lin_ids = []
            for j in js:
                if mots[j]["linia"] not in lin_ids:
                    lin_ids.append(mots[j]["linia"])
            lin_ids = lin_ids[:3]
            lw = [w for w in mots if w["linia"] in lin_ids]
            x0 = min(w["x"] for w in lw) - 20; x1 = max(w["x"] + w["w"] for w in lw) + 20
            y0 = min(w["y"] for w in lw) - 12; y1 = max(w["y"] + w["h"] for w in lw) + 12
            if im is None:
                im = Image.open(base + ".png").convert("L")
            r = im.crop((max(0, x0), max(0, y0), min(im.width, x1), min(im.height, y1)))
            k = 2.0 if ppi <= 320 else 1.0
            k = min(k, 2400 / max(r.size))
            if abs(k - 1) > 0.01:
                r = r.resize((max(1, round(r.width * k)), max(1, round(r.height * k))), Image.LANCZOS)
            ident = "g%04d_%03d" % (n, len(casos) + 1)
            r.save(os.path.join(dret, ident + ".png"))
            casos.append({"id": ident, "pagina": n, "fitxer": fitxer, "pagina_del_fitxer": p, "classe": classe,
                          "lector": a[i1:i2], "control": b[j1:j2], "abans": a[max(0, i1 - 3):i1], "despres": a[i2:i2 + 3],
                          "posicions": [list(x[1:]) for x in L[i1:i2]], "despres_de": list(L[i1 - 1][1:]) if i1 > 0 else None,
                          "linies_retallades": len(lin_ids), "retall": ident + ".png",
                          "linia_control": " ".join(w["t"] for w in lw)})
    return n, len(iguals), iguals, casos, sum(1 for w in a if es_grec_lector(w))

def main():
    global TESS_BEST
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--peca", required=True); ap.add_argument("--pas", choices=["prepara", "llegeix"], required=True)
    ap.add_argument("--pagines", nargs="*", type=int); ap.add_argument("--processos", type=int, default=12)
    ap.add_argument("--biblioteca", default="/dades/biblioteca"); ap.add_argument("--llama-server"); ap.add_argument("--models")
    ap.add_argument("--tess-best")
    a = ap.parse_args()
    pr.LLAMA = a.llama_server or pr.LLAMA; pr.MODELS = a.models or pr.MODELS
    TESS_BEST = TESS_BEST if a.tess_best is None else a.tess_best
    dp = os.path.join(a.biblioteca, a.peca); d4 = os.path.join(dp, "control", "ocr4_grec"); dret = os.path.join(d4, "retalls")
    obra = os.path.join(dp, "text", "obra.md"); fc = os.path.join(d4, "candidats.json")
    os.makedirs(dret, exist_ok=True)
    if a.pas == "prepara":
        if os.path.exists(fc):
            sys.exit("Ja preparat: %s existeix." % fc)
        import yaml, glob
        fitxa = yaml.safe_load(open(os.path.join(dp, "fitxa.yaml"), encoding="utf-8"))
        pag, _ = t3.parteix_obra(obra)
        seq = o.llista_pagines(dp, fitxa)
        ppis = {}
        for f in glob.glob(os.path.join(dp, "control", "ocr", "p*.json")):
            r = json.load(open(f, encoding="utf-8")); ppis[r["pagina"]] = r.get("ppi", 300)
        feines = [(dp, n, fitxer, p, ppis.get(n, 300), pag.get(n, []), dret, TESS_BEST or None)
                  for n, (fitxer, p) in enumerate(seq, 1) if n in pag and (not a.pagines or n in a.pagines)]
        print("%s | %s | %d pagines | Tesseract %s (%s)" % (VERSIO, a.peca, len(feines), LLENGUES_PAGINA, TESS_BEST or "sistema"), flush=True)
        casos = []; iguals = 0; mots_iguals = []; total = 0; t0 = time.time()
        with ProcessPoolExecutor(a.processos) as ex:
            for k, (n, ni, ig, cs, ng) in enumerate(ex.map(feina, feines, chunksize=4), 1):
                casos += cs; iguals += ni; total += ng; mots_iguals += [(n, w) for w in ig]
                if k % 200 == 0:
                    print("  %d/%d pagines | %d mots grecs al text | %d iguals | %d casos | %.0f s" % (k, len(feines), total, iguals, len(casos), time.time() - t0), flush=True)
        cl = collections.Counter(c["classe"] for c in casos)
        with open(fc, "x", encoding="utf-8") as fo:
            json.dump({"guio": VERSIO, "peca": a.peca, "data": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
                       "obra_md_sha256": hashlib.sha256(open(obra, "rb").read()).hexdigest(), "llengues": LLENGUES_PAGINA,
                       "tessdata": TESS_BEST or "sistema", "mots_grecs_al_text": total, "mots_iguals": iguals,
                       "classes": dict(cl), "iguals": mots_iguals, "casos": casos}, fo, ensure_ascii=False, indent=1)
        print("Mots grecs al text: %d | iguals a Tesseract: %d | casos per mirar: %d %s | pagines amb casos: %d (%.0f s)"
              % (total, iguals, len(casos), dict(cl), len({c["pagina"] for c in casos}), time.time() - t0))
        for c in casos[:30]:
            print("  p%04d %-13s L: %s | C: %s" % (c["pagina"], c["classe"], " ".join(c["lector"])[:50], " ".join(c["control"])[:50]))
        return
    if not os.path.exists(fc):
        sys.exit("ATURAT: primer cal --pas prepara.")
    casos = [c for c in json.load(open(fc, encoding="utf-8"))["casos"] if c.get("retall")]
    # Tesseract en grec sobre el retall
    fl = os.path.join(d4, "lectures_tess.jsonl")
    fetes = {json.loads(l)["id"] for l in open(fl, encoding="utf-8")} if os.path.exists(fl) else set()
    env = dict(os.environ)
    if TESS_BEST:
        env["TESSDATA_PREFIX"] = TESS_BEST
    with open(fl, "a", encoding="utf-8") as fo:
        for c in casos:
            if c["id"] in fetes:
                continue
            rc, out, err = pr.executa(["tesseract", os.path.join(dret, c["retall"]), "-", "-l", "grc+deu", "--psm", "6" if c["linies_retallades"] > 1 else "7"], 300, env)
            fo.write(json.dumps({"id": c["id"], "text": nfc(out)}, ensure_ascii=False) + "\n")
    print("== tess: %d retalls llegits" % len(casos), flush=True)
    dreg = os.path.join(a.biblioteca, "registre"); os.makedirs(dreg, exist_ok=True); pr.OUT = dreg
    for k, cfg in LECTORS.items():
        fl = os.path.join(d4, "lectures_%s.jsonl" % k)
        fetes = {json.loads(l)["id"] for l in open(fl, encoding="utf-8") if l.strip()} if os.path.exists(fl) else set()
        pend = [c for c in casos if c["id"] not in fetes]
        print("== %s: %d fetes, %d pendents" % (k, len(fetes), len(pend)), flush=True)
        if not pend:
            continue
        model, mmproj = pr.troba_model(cfg["patro"])
        p, args = pr.engega("grec-" + k, cfg, model, mmproj)
        if not p:
            sys.exit("ATURAT: el servidor de %s no arrenca." % k)
        try:
            with open(fl, "a", encoding="utf-8") as fo:
                for i, c in enumerate(pend, 1):
                    t, m = t3.demana(cfg, os.path.join(dret, c["retall"]))
                    if t is None:
                        print("  error a %s: %s" % (c["id"], m)); continue
                    fo.write(json.dumps(dict(m, id=c["id"], text=nfc(t), ordre_servidor=args if i == 1 else None), ensure_ascii=False) + "\n"); fo.flush()
        finally:
            p.terminate()
            try:
                p.wait(60)
            except subprocess.TimeoutExpired:
                p.kill()
        print("  %s: fet" % k, flush=True)

if __name__ == "__main__":
    main()

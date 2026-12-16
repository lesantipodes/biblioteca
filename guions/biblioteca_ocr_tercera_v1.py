#!/usr/bin/env python3
"""
biblioteca_ocr_tercera_v1.py  -  15/12/2026

Tercera passada de l'OCR: resol les discrepancies dubtoses entre el lector
(Qwen4, pagina sencera) i el control (Tesseract) tornant a llegir nomes la
LINIA on es troben, ampliada, amb dos models: Qwen4 i GLM-OCR.

Passos (cada un es pot repetir; el que ja esta fet se salta):
  1 prepara   per a cada pagina, alinea el text vigent (text/obra.md) amb el que
              llegeix Tesseract, tria les discrepancies dubtoses i retalla la linia
  2 llegeix   passa cada retall per GLM-OCR i per Qwen4 (un servidor darrere l'altre)
  3 aplica    decideix cada cas amb quatre lectures (lector, control, i les dues de
              la linia) i escriu un text/obra.md nou; l'anterior va a text/antics/

Quines discrepancies son "dubtoses": mateix nombre de mots (1 a 3), nomes
lletres, i la lectura del control son mots que surten 3 vegades o mes a l'obra.
(La resta son, sobretot, mots que el control desfigura: no es toquen.)

Decisio de cada cas:
  canvia    les dues lectures de la linia donen el mot del control
  confirma  les dues lectures de la linia donen el mot del lector
  revisar   qualsevol altra cosa: va a la llista per mirar a ma, amb el retall

Tot es desa a control/ocr3/: candidats, retalls, lectures senceres, decisions.

Us:
  python3 biblioteca_ocr_tercera_v1.py --peca ID --llengues-tess deu+fra --check
  python3 biblioteca_ocr_tercera_v1.py --peca ID --llengues-tess deu+fra --pas prepara [--limit N]
  python3 biblioteca_ocr_tercera_v1.py --peca ID --llengues-tess deu+fra --pas llegeix
  python3 biblioteca_ocr_tercera_v1.py --peca ID --llengues-tess deu+fra --pas aplica [--prova]
"""
import sys, os, re, json, glob, time, base64, tempfile, argparse, datetime, difflib, hashlib, collections, subprocess
from concurrent.futures import ProcessPoolExecutor
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import biblioteca_ocr_prova_v1 as pr
import biblioteca_ocr_v2 as o

VERSIO = "biblioteca_ocr_tercera_v1 (15/12/2026)"
RE_TOK = re.compile(r"[^\W\d_]+|\d+", re.UNICODE)
PROMPT_LINIA = ("Transcriu exactament el text d'aquesta linia, lletra per lletra, sense corregir ni modernitzar "
                "l'ortografia i sense traduir. Retorna nomes el text.")
LECTORS = {
    "glm": {"patro": "*GLM-OCR*", "prompt": "Text Recognition:", "extra": ["--flash-attn", "off"], "ctx": 8192},
    "qwen": {"patro": "*Qwen4-35B-A3B*", "prompt": PROMPT_LINIA, "extra": ["--jinja"], "ctx": 8192, "no_pensar": True},
}

def parteix_obra(cami):
    """Retorna la llista de blocs [(tipus, valor)] de l'obra: ('marca', linia) o ('pag', n) o ('text', linia)."""
    pag = {}; ordre = []; actual = None
    for lin in open(cami, encoding="utf-8").read().split("\n"):
        m = re.fullmatch(r"<!-- pag (\d+) -->", lin)
        if m:
            actual = int(m.group(1)); pag[actual] = []; ordre.append(("pag", actual)); continue
        if actual is None:
            ordre.append(("fora", lin)); continue
        pag[actual].append(lin)
        ordre.append(("lin", actual))
    return pag, ordre

def tokens_pagina(linies):
    """Tokens del text d'una pagina amb la posicio (linia, inici, fi). Les linies de comentari no compten."""
    res = []
    for i, lin in enumerate(linies):
        if lin.startswith("<!--"):
            continue
        for m in RE_TOK.finditer(lin):
            res.append((m.group(0), i, m.start(), m.end()))
    return res

def tsv_pagina(img, llengues):
    env = dict(os.environ, OMP_THREAD_LIMIT="1")          # un fil per proces: el paral.lelisme el fa el guio
    rc, out, err = pr.executa(["tesseract", img, "-", "-l", llengues, "--psm", "3", "tsv"], 900, env)
    mots = []
    for lin in out.splitlines()[1:]:
        c = lin.split("\t")
        if len(c) >= 12 and c[0] == "5" and c[11].strip():
            mots.append({"linia": (int(c[2]), int(c[3]), int(c[4])), "x": int(c[6]), "y": int(c[7]), "w": int(c[8]), "h": int(c[9]), "t": c[11]})
    return mots

def feina_pagina(arg):
    """Proces d'una pagina (en paral.lel): retorna la llista de candidats, amb el retall ja desat."""
    dp, n, fitxer, p, ppi, linies, llengues, freq_min, dret = arg
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = None
    L = tokens_pagina(linies)
    if len(L) < 5:
        return n, []
    with tempfile.TemporaryDirectory() as tmp:
        base = os.path.join(tmp, "p")
        pr.executa(["pdftoppm", "-f", str(p), "-l", str(p), "-r", str(ppi), "-gray", "-png", "-singlefile",
                    os.path.join(dp, "original", fitxer), base])
        mots = tsv_pagina(base + ".png", llengues)
        C = []                                  # tokens del control amb l'index del mot de la pagina
        for j, w in enumerate(mots):
            for m in RE_TOK.finditer(w["t"]):
                C.append((m.group(0), j))
        sm = difflib.SequenceMatcher(None, [x[0] for x in L], [x[0] for x in C], autojunk=False)
        cands = []
        im = None
        for op, i1, i2, j1, j2 in sm.get_opcodes():
            if op != "replace" or i2 - i1 != j2 - j1 or i2 - i1 > 3:
                continue
            a = [x[0] for x in L[i1:i2]]; b = [x[0] for x in C[j1:j2]]
            if not all(x.isalpha() for x in a + b) or [x.lower() for x in a] == [x.lower() for x in b]:
                continue
            fb = min(freq_min.get(x.lower(), 0) for x in b)
            if fb < 3:
                continue                        # el control dona un mot que no surt a l'obra: no es dubte
            fa = min(freq_min.get(x.lower(), 0) for x in a)
            ws = [mots[C[j][1]] for j in range(j1, j2)]
            if len({w["linia"] for w in ws}) != 1:
                continue                        # el cas cau entre dues linies
            lw = [w for w in mots if w["linia"] == ws[0]["linia"]]
            x0 = min(w["x"] for w in lw) - 20; x1 = max(w["x"] + w["w"] for w in lw) + 20
            y0 = min(w["y"] for w in lw) - 10; y1 = max(w["y"] + w["h"] for w in lw) + 10
            if im is None:
                im = Image.open(base + ".png").convert("L")
            r = im.crop((max(0, x0), max(0, y0), min(im.width, x1), min(im.height, y1)))
            k = 2.0 if ppi <= 320 else 1.0
            k = min(k, 2400 / max(r.size))
            if abs(k - 1) > 0.01:
                r = r.resize((max(1, round(r.width * k)), max(1, round(r.height * k))), Image.LANCZOS)
            ident = "p%04d_%03d" % (n, len(cands) + 1)
            r.save(os.path.join(dret, ident + ".png"))
            cands.append({"id": ident, "pagina": n, "fitxer": fitxer, "pagina_del_fitxer": p,
                          "lector": a, "control": b, "vegades_lector": fa, "vegades_control": fb,
                          "abans": [x[0] for x in L[max(0, i1 - 2):i1]], "despres": [x[0] for x in L[i2:i2 + 2]],
                          "posicions": [list(x[1:]) for x in L[i1:i2]], "linia_control": " ".join(w["t"] for w in lw),
                          "caixa_px": [x0, y0, x1, y1], "retall_px": list(r.size)})
    return n, cands

def conte(seq, sub):
    n = len(sub)
    return any(seq[i:i + n] == sub for i in range(len(seq) - n + 1))

def vot(lectura, c):
    """Que diu una lectura de la linia sobre un cas: 'lector', 'control', 'tots dos', 'cap'."""
    t = RE_TOK.findall(lectura or "")
    l, k = conte(t, c["lector"]), conte(t, c["control"])
    if l and k:                                   # el mot surt dues vegades a la linia: es mira amb el mot d'abans
        if c["abans"]:
            l2, k2 = conte(t, c["abans"][-1:] + c["lector"]), conte(t, c["abans"][-1:] + c["control"])
            if l2 != k2:
                return "lector" if l2 else "control"
        return "tots dos"
    return "lector" if l else "control" if k else "cap"

def demana(cfg, imatge):
    b64 = base64.b64encode(open(imatge, "rb").read()).decode()
    cos = {"messages": [{"role": "user", "content": [
               {"type": "image_url", "image_url": {"url": "data:image/png;base64," + b64}},
               {"type": "text", "text": cfg["prompt"]}]}], "temperature": 0, "max_tokens": 300}
    if cfg.get("no_pensar"):
        cos["chat_template_kwargs"] = {"enable_thinking": False}
    t0 = time.time()
    try:
        r = pr.http_json("http://127.0.0.1:%d/v1/chat/completions" % pr.PORT, cos, limit=300)
    except Exception as e:
        return None, {"error": repr(e)}
    ch = r["choices"][0]
    return (ch.get("message", {}).get("content") or ""), {"segons": round(time.time() - t0, 2), "finish_reason": ch.get("finish_reason")}

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--peca", required=True)
    ap.add_argument("--llengues-tess", required=True)
    ap.add_argument("--pas", choices=["prepara", "llegeix", "aplica"])
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--processos", type=int, default=8)
    ap.add_argument("--prova", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--biblioteca", default="/dades/biblioteca"); ap.add_argument("--llama-server"); ap.add_argument("--models")
    a = ap.parse_args()
    pr.LLAMA = a.llama_server or pr.LLAMA; pr.MODELS = a.models or pr.MODELS
    dp = os.path.join(a.biblioteca, a.peca)
    d3 = os.path.join(dp, "control", "ocr3"); dret = os.path.join(d3, "retalls")
    obra = os.path.join(dp, "text", "obra.md")
    if a.check:
        print(VERSIO)
        print("  obra.md      %s" % ("si" if os.path.exists(obra) else "NO"))
        for k, cfg in LECTORS.items():
            m, mm = pr.troba_model(cfg["patro"])
            print("  %-12s %s" % (k, m or "NO TROBAT"))
        fc = os.path.join(d3, "candidats.json")
        if os.path.exists(fc):
            c = json.load(open(fc, encoding="utf-8"))["candidats"]
            print("  candidats    %d" % len(c))
            for k in LECTORS:
                fl = os.path.join(d3, "lectures_%s.jsonl" % k)
                print("  lectures %-4s %d" % (k, sum(1 for _ in open(fl, encoding="utf-8")) if os.path.exists(fl) else 0))
        return
    import yaml
    fitxa = yaml.safe_load(open(os.path.join(dp, "fitxa.yaml"), encoding="utf-8"))
    os.makedirs(dret, exist_ok=True)
    fc = os.path.join(d3, "candidats.json")

    if a.pas == "prepara":
        if os.path.exists(fc):
            sys.exit("Ja preparat: %s existeix." % fc)
        pag, ordre = parteix_obra(obra)
        freq = collections.Counter()
        for n, linies in pag.items():
            freq.update(t[0].lower() for t in tokens_pagina(linies) if t[0].isalpha())
        seq = o.llista_pagines(dp, fitxa)
        ppis = {}
        for f in glob.glob(os.path.join(dp, "control", "ocr", "p*.json")):
            r = json.load(open(f, encoding="utf-8")); ppis[r["pagina"]] = r.get("ppi", 300)
        feines = [(dp, n, fitxer, p, ppis.get(n, 300), pag.get(n, []), a.llengues_tess, dict(freq), dret)
                  for n, (fitxer, p) in enumerate(seq, 1) if pag.get(n) and (not a.limit or n <= a.limit)]
        print("%s | %s | %d pagines amb text | %d processos" % (VERSIO, a.peca, len(feines), a.processos), flush=True)
        cands = []; t0 = time.time()
        with ProcessPoolExecutor(a.processos) as ex:
            for k, (n, cs) in enumerate(ex.map(feina_pagina, feines, chunksize=4), 1):
                cands += cs
                if k % 200 == 0:
                    print("  %d/%d pagines | %d candidats | %.0f s" % (k, len(feines), len(cands), time.time() - t0), flush=True)
        with open(fc, "x", encoding="utf-8") as fo:
            json.dump({"guio": VERSIO, "peca": a.peca, "data": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
                       "obra_md_sha256": hashlib.sha256(open(obra, "rb").read()).hexdigest(), "llengues_tess": a.llengues_tess,
                       "limit": a.limit, "candidats": cands}, fo, ensure_ascii=False, indent=1)
        print("Candidats: %d en %d pagines (%.0f s). Retalls a %s" % (len(cands), len({c["pagina"] for c in cands}), time.time() - t0, dret))
        return

    if not os.path.exists(fc):
        sys.exit("ATURAT: primer cal --pas prepara.")
    meta = json.load(open(fc, encoding="utf-8")); cands = meta["candidats"]

    if a.pas == "llegeix":
        dreg = os.path.join(a.biblioteca, "registre"); os.makedirs(dreg, exist_ok=True)
        pr.OUT = dreg
        for k, cfg in LECTORS.items():
            fl = os.path.join(d3, "lectures_%s.jsonl" % k)
            fetes = set()
            if os.path.exists(fl):
                fetes = {json.loads(l)["id"] for l in open(fl, encoding="utf-8") if l.strip()}
            pend = [c for c in cands if c["id"] not in fetes]
            print("== %s: %d fetes, %d pendents" % (k, len(fetes), len(pend)), flush=True)
            if not pend:
                continue
            model, mmproj = pr.troba_model(cfg["patro"])
            p, args = pr.engega("linia-" + k, cfg, model, mmproj)
            if not p:
                sys.exit("ATURAT: el servidor de %s no arrenca." % k)
            t0 = time.time(); errors = 0
            try:
                with open(fl, "a", encoding="utf-8") as fo:
                    for i, c in enumerate(pend, 1):
                        t, m = demana(cfg, os.path.join(dret, c["id"] + ".png"))
                        if t is None:
                            errors += 1
                            if errors > 20:
                                sys.exit("ATURAT: massa errors seguits de %s (%s)." % (k, m))
                            continue
                        fo.write(json.dumps(dict(m, id=c["id"], text=t, ordre_servidor=args if i == 1 else None), ensure_ascii=False) + "\n"); fo.flush()
                        if i % 250 == 0:
                            r = (time.time() - t0) / i
                            print("  %s %d/%d | %.1f s/linia | queden %.0f min" % (k, i, len(pend), r, (len(pend) - i) * r / 60), flush=True)
            finally:
                p.terminate()
                try:
                    p.wait(60)
                except subprocess.TimeoutExpired:
                    p.kill()
            print("  %s: fet (%d errors)" % (k, errors), flush=True)
        return

    if a.pas == "aplica":
        if hashlib.sha256(open(obra, "rb").read()).hexdigest() != meta["obra_md_sha256"]:
            sys.exit("ATURAT: text/obra.md ha canviat des que es van preparar els candidats.")
        lect = {}
        for k in LECTORS:
            fl = os.path.join(d3, "lectures_%s.jsonl" % k)
            lect[k] = {json.loads(l)["id"]: json.loads(l)["text"] for l in open(fl, encoding="utf-8") if l.strip()} if os.path.exists(fl) else {}
        falten = [c["id"] for c in cands if any(c["id"] not in lect[k] for k in LECTORS)]
        if falten:
            sys.exit("ATURAT: falten lectures de %d candidats. Torna a fer --pas llegeix." % len(falten))
        pag, ordre = parteix_obra(obra)
        dec = collections.Counter(); files = []
        canvis = collections.defaultdict(list)
        for c in cands:
            vg, vq = vot(lect["glm"][c["id"]], c), vot(lect["qwen"][c["id"]], c)
            if vg == vq == "control":
                d = "canvia"
                for (i, s, e), nou in zip(c["posicions"], c["control"]):
                    canvis[c["pagina"]].append((i, s, e, nou))
            elif vg == vq == "lector":
                d = "confirma"
            else:
                d = "revisar"
            dec[d] += 1
            files.append((c["id"], c["pagina"], d, " ".join(c["lector"]), " ".join(c["control"]), vg, vq,
                          " ".join(c["abans"]), " ".join(c["despres"]), lect["glm"][c["id"]].replace("\n", " ").replace("\t", " ")[:200],
                          lect["qwen"][c["id"]].replace("\n", " ").replace("\t", " ")[:200]))
        print("%s | %s | %d casos: %s" % (VERSIO, a.peca, len(cands), " | ".join("%s %d" % kv for kv in sorted(dec.items()))))
        if a.prova:
            for f in files[:25]:
                print("  %s %-8s %s -> %s  (glm: %s, qwen: %s)" % (f[0], f[2], f[3], f[4], f[5], f[6]))
            print("PROVA: no s'ha escrit res.")
            return
        for n, cs in canvis.items():
            for i, s, e, nou in sorted(cs, key=lambda x: (x[0], -x[1])):          # de dreta a esquerra dins de cada linia
                pag[n][i] = pag[n][i][:s] + nou + pag[n][i][e:]
        sortida = []; idx = collections.Counter()
        for tipus, v in ordre:
            if tipus == "fora":
                sortida.append(v)
            elif tipus == "pag":
                sortida.append("<!-- pag %d -->" % v)
            else:
                sortida.append(pag[v][idx[v]]); idx[v] += 1
        text = "\n".join(sortida)
        marca = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        dant = os.path.join(dp, "text", "antics"); os.makedirs(dant, exist_ok=True)
        desti = os.path.join(dant, "obra_%s.md" % datetime.datetime.fromtimestamp(os.path.getmtime(obra)).strftime("%Y%m%d_%H%M%S"))
        if os.path.exists(desti):
            sys.exit("ATURAT: %s ja existeix." % desti)
        with open(os.path.join(d3, "decisions_%s.tsv" % marca), "x", encoding="utf-8") as fo:
            fo.write("id\tpagina\tdecisio\tlector\tcontrol\tvot_glm\tvot_qwen\tabans\tdespres\tlinia_glm\tlinia_qwen\n")
            for f in files:
                fo.write("\t".join(str(x) for x in f) + "\n")
        with open(os.path.join(d3, "per_revisar_%s.tsv" % marca), "x", encoding="utf-8") as fo:
            fo.write("retall\tpagina\tlector\tcontrol\tvot_glm\tvot_qwen\tabans\tdespres\tlinia_glm\tlinia_qwen\n")
            for f in files:
                if f[2] == "revisar":
                    fo.write("\t".join(str(x) for x in (f[0] + ".png", f[1]) + f[3:]) + "\n")
        os.rename(obra, desti)
        with open(obra, "x", encoding="utf-8") as fo:
            fo.write(text)
        with open(os.path.join(d3, "resum_%s.json" % marca), "x", encoding="utf-8") as fo:
            json.dump({"guio": VERSIO, "peca": a.peca, "data": marca, "casos": len(cands), "decisions": dict(dec),
                       "mots_canviats": sum(len(v) for v in canvis.values()), "pagines_amb_canvis": len(canvis),
                       "obra_md_anterior": os.path.relpath(desti, dp), "obra_md_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest()},
                      fo, ensure_ascii=False, indent=1)
        print("Mots canviats: %d en %d pagines. Text anterior: %s" % (sum(len(v) for v in canvis.values()), len(canvis), desti))
        print("Llista per revisar a ma: %s" % os.path.join(d3, "per_revisar_%s.tsv" % marca))

if __name__ == "__main__":
    main()

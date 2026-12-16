#!/usr/bin/env python3
"""
biblioteca_ocr_prova_v1.py  -  13/12/2026

Prova comparativa de motors d'OCR sobre una mostra de pagines de peces
escanejades de la biblioteca. NO escriu res a la biblioteca: tot va a la
carpeta de sortida, i s'hi desa tot el que cal per revisar la prova (imatges
de les pagines, text de cada motor, resposta sencera dels models, temps,
ordres amb que s'han engegat els servidors).

Motors:
  tess-best    Tesseract amb els models tessdata_best (/dades/eines/tessdata-best)
  tess-fast    Tesseract amb els models del sistema
  glm-ocr      GLM-OCR amb llama-server, pagina sencera i pagina en 3 franges
  paddle-vl    PaddleOCR-VL amb llama-server, pagina sencera i en 3 franges
  qwen4        Qwen4-35B-A3B amb visio (model general), pagina sencera

Us:
  python3 biblioteca_ocr_prova_v1.py --check
  python3 biblioteca_ocr_prova_v1.py --prepara      tria les pagines i en fa les imatges
  python3 biblioteca_ocr_prova_v1.py --motor tess-best tess-fast
  python3 biblioteca_ocr_prova_v1.py --motor glm-ocr paddle-vl qwen4
  python3 biblioteca_ocr_prova_v1.py --resum

Cada pas es pot repetir: el que ja esta fet se salta, no se sobreescriu.
Ha de ser a la mateixa carpeta que biblioteca_inventari_v1.py.
"""
import sys, os, re, json, glob, time, base64, shutil, subprocess, argparse, datetime, difflib
import urllib.request, urllib.error

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import biblioteca_inventari_v1 as inv

VERSIO = "biblioteca_ocr_prova_v1 (13/12/2026)"
BIB = "/dades/biblioteca"
OUT = os.path.expanduser("~/resultats/ocr_prova_20261213")
TESS_BEST = "/dades/eines/tessdata-best"
LLAMA = os.path.expanduser("~/llama.cpp/build/bin/llama-server")
MODELS = "/dades/models/hf/manual"
PORT = 8090

# peca -> cadena de llengues de Tesseract (decisions de l'informe del 29/11/2026)
PECES = {
    "fons-a/obra-a": "deu+fra",
    "fons-b/obra-b": "cat",
}
FRACCIONS = (0.12, 0.37, 0.62, 0.87)

PROMPT_QWEN = ("Transcriu tot el text d'aquesta pagina exactament com hi es, en l'ordre de lectura, "
               "incloses les notes al peu i les crides de nota. No tradueixis, no corregeixis i no "
               "afegeixis cap comentari. Retorna nomes el text.")
MOTORS_VLM = {
    "glm-ocr": {"patro": "*GLM-OCR*", "prompt": "Text Recognition:", "extra": ["--flash-attn", "off"],
                "modes": ["sencera", "franges"], "ctx": 16384},
    "paddle-vl": {"patro": "*PaddleOCR-VL*", "prompt": "OCR:", "extra": [],
                  "modes": ["sencera", "franges"], "ctx": 16384},
    "qwen4": {"patro": "*Qwen4-35B-A3B*", "prompt": PROMPT_QWEN, "extra": ["--jinja"],
              "modes": ["sencera"], "ctx": 16384, "no_pensar": True},
}

def executa(args, limit=900, env=None):
    r = subprocess.run(args, capture_output=True, timeout=limit, env=env)
    return r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")

def troba_model(patro):
    """Retorna (model, mmproj) dins MODELS, o (None, None)."""
    for d in sorted(glob.glob(os.path.join(MODELS, patro))):
        ggufs = sorted(glob.glob(os.path.join(d, "**", "*.gguf"), recursive=True))
        mm = [g for g in ggufs if "mmproj" in os.path.basename(g).lower()]
        mo = [g for g in ggufs if "mmproj" not in os.path.basename(g).lower()]
        if mm and mo:
            parts = [g for g in mo if re.search(r"-00001-of-\d+\.gguf$", g)]
            model = parts[0] if parts else max(mo, key=os.path.getsize)
            return model, mm[0]
    return None, None

def llegeix_fitxa(ident):
    import yaml
    return yaml.safe_load(open(os.path.join(BIB, ident, "fitxa.yaml"), encoding="utf-8"))

# ------------------------------------------------------------------ mostra
def pagines_pdf(cami):
    rc, o, e = executa(["pdfinfo", cami], 60)
    return int(re.search(r"^Pages:\s+(\d+)", o, re.M).group(1))

def ppi_pagina(cami, p):
    rc, o, e = executa(["pdfimages", "-list", "-f", str(p), "-l", str(p), cami], 60)
    millor = 0
    for lin in o.splitlines()[2:]:
        c = lin.split()
        if len(c) >= 14 and c[2] == "image":
            try:
                millor = max(millor, int(round(float(c[12]))))
            except ValueError:
                pass
    return min(max(millor, 150), 600) if millor else 300

def tria_mostra():
    mostra = []
    for ident in PECES:
        f = llegeix_fitxa(ident)
        noms = sorted(x["nom"] for x in f["origen"]["fitxers"] if x["nom"].lower().endswith(".pdf"))
        grups = {}
        for n in noms:
            grups.setdefault(n.split("/")[0] if "/" in n else "", []).append(n)
        fracs = FRACCIONS if len(grups) > 1 else tuple((i + 0.5) / 8 for i in range(8))
        for g, fs in grups.items():
            seq = []
            for n in fs:
                c = os.path.join(BIB, ident, "original", n)
                seq += [(n, p) for p in range(1, pagines_pdf(c) + 1)]
            for fr in fracs:
                n, p = seq[min(len(seq) - 1, int(len(seq) * fr))]
                clau = "%s__%s__p%03d" % (ident.split("/")[0], re.sub(r"[^A-Za-z0-9]+", "-", os.path.splitext(n)[0]), p)
                mostra.append({"clau": clau, "peca": ident, "fitxer": n, "pagina_del_fitxer": p,
                               "grup": g, "posicio_al_grup": seq.index((n, p)) + 1, "pagines_del_grup": len(seq),
                               "llengues_tesseract": PECES[ident]})
    return mostra

def prepara():
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = None
    dp = os.path.join(OUT, "pagines")
    os.makedirs(dp, exist_ok=True)
    fm = os.path.join(OUT, "mostra.json")
    if os.path.exists(fm):
        mostra = json.load(open(fm, encoding="utf-8"))
        print("La mostra ja existeix (%d pagines): es fa servir tal com es." % len(mostra))
    else:
        mostra = tria_mostra()
    for m in mostra:
        base = os.path.join(dp, m["clau"])
        src = os.path.join(BIB, m["peca"], "original", m["fitxer"])
        if not os.path.exists(base + ".png"):
            ppi = ppi_pagina(src, m["pagina_del_fitxer"])
            executa(["pdftoppm", "-f", str(m["pagina_del_fitxer"]), "-l", str(m["pagina_del_fitxer"]),
                     "-r", str(ppi), "-gray", "-png", "-singlefile", src, base])
            m["ppi"] = ppi
        im = Image.open(base + ".png").convert("L")
        m["mida_px"] = list(im.size)
        # versio per als models de visio: costat llarg de 2400 px com a molt
        if not os.path.exists(base + "__vlm.png"):
            k = min(1.0, 2400 / max(im.size))
            v = im.resize((round(im.width * k), round(im.height * k)), Image.LANCZOS) if k < 1 else im
            v.save(base + "__vlm.png")
        v = Image.open(base + "__vlm.png").convert("L")
        m["mida_vlm_px"] = list(v.size)
        # 3 franges horitzontals, tallades a la fila mes blanca a prop de 1/3 i 2/3
        if not os.path.exists(base + "__f1.png"):
            files = list(v.resize((1, v.height), Image.BOX).tobytes())     # mitjana de cada fila
            talls = []
            for fr in (1 / 3, 2 / 3):
                c = int(v.height * fr); marge = int(v.height * 0.06)
                talls.append(max(range(c - marge, c + marge), key=lambda y: sum(files[max(0, y - 3):y + 4])))
            vores = [0] + talls + [v.height]
            for i in range(3):
                v.crop((0, vores[i], v.width, vores[i + 1])).save(base + "__f%d.png" % (i + 1))
            m["talls_franges_px"] = talls
        print("  %s  %s  %sx%s" % (m["clau"], m.get("ppi", ""), im.width, im.height), flush=True)
    if not os.path.exists(fm):
        json.dump(mostra, open(fm, "x", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("Mostra: %d pagines a %s" % (len(mostra), dp))

# ------------------------------------------------------------------ motors
def desa(motor, clau, text, meta):
    d = os.path.join(OUT, motor)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, clau + ".txt"), "x", encoding="utf-8") as fo:
        fo.write(text)
    with open(os.path.join(d, clau + ".json"), "x", encoding="utf-8") as fo:
        json.dump(meta, fo, ensure_ascii=False, indent=1)

def fet(motor, clau):
    return os.path.exists(os.path.join(OUT, motor, clau + ".json"))

def motor_tesseract(motor, mostra):
    prefix = TESS_BEST if motor == "tess-best" else None
    env = dict(os.environ)
    if prefix:
        env["TESSDATA_PREFIX"] = prefix
    for m in mostra:
        if fet(motor, m["clau"]):
            continue
        img = os.path.join(OUT, "pagines", m["clau"] + ".png")
        tmp = os.path.join(OUT, motor + "__tmp")
        t0 = time.time()
        args = ["tesseract", img, tmp, "-l", m["llengues_tesseract"], "--psm", "3", "txt", "tsv"]
        rc, o, e = executa(args, 900, env)
        dt = time.time() - t0
        text = open(tmp + ".txt", encoding="utf-8", errors="replace").read() if os.path.exists(tmp + ".txt") else ""
        conf_n = conf_s = 0
        if os.path.exists(tmp + ".tsv"):
            for lin in open(tmp + ".tsv", encoding="utf-8", errors="replace").read().splitlines()[1:]:
                c = lin.split("\t")
                if len(c) >= 12 and c[11].strip():
                    try:
                        v = float(c[10])
                    except ValueError:
                        continue
                    if v >= 0:
                        conf_n += len(c[11]); conf_s += v * len(c[11])
        for x in (".txt", ".tsv"):
            if os.path.exists(tmp + x):
                os.remove(tmp + x)          # fitxers temporals del propi guio
        desa(motor, m["clau"], text, {"motor": motor, "ordre": args, "TESSDATA_PREFIX": prefix or "(sistema)",
                                     "rc": rc, "stderr": e[-400:], "segons": round(dt, 2),
                                     "confianca_mitjana": round(conf_s / conf_n, 1) if conf_n else None})
        print("  %-10s %s  %.1f s" % (motor, m["clau"], dt), flush=True)

def http_json(url, cos=None, limit=900):
    req = urllib.request.Request(url, data=json.dumps(cos).encode() if cos is not None else None,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=limit) as r:
        return json.loads(r.read().decode("utf-8", "replace"))

def engega(motor, cfg, model, mmproj):
    """Engega llama-server; si no arrenca amb els indicadors extra, ho torna a provar sense."""
    intents = [cfg["extra"], []] if cfg["extra"] else [[]]
    for n, extra in enumerate(intents, 1):
        args = [LLAMA, "-m", model, "--mmproj", mmproj, "-ngl", "99", "-c", str(cfg["ctx"]),
                "--host", "127.0.0.1", "--port", str(PORT), "--temp", "0"] + extra
        log = open(os.path.join(OUT, "servidor_%s_intent%d.log" % (motor, n)), "a", encoding="utf-8")
        log.write("\n### %s\n### %s\n" % (datetime.datetime.now().isoformat(), " ".join(args)))
        log.flush()
        p = subprocess.Popen(args, stdout=log, stderr=subprocess.STDOUT)
        t0 = time.time()
        while time.time() - t0 < 600:
            if p.poll() is not None:
                break
            try:
                if http_json("http://127.0.0.1:%d/health" % PORT, limit=5).get("status") == "ok":
                    print("  servidor %s en marxa (%.0f s) %s" % (motor, time.time() - t0, " ".join(extra)), flush=True)
                    return p, args
            except Exception:
                pass
            time.sleep(2)
        if p.poll() is None:
            p.terminate()
            try:
                p.wait(30)
            except subprocess.TimeoutExpired:
                p.kill()
        print("  el servidor de %s no ha arrencat amb: %s" % (motor, " ".join(extra) or "(cap indicador extra)"), flush=True)
    return None, None

def demana(cfg, imatge):
    b64 = base64.b64encode(open(imatge, "rb").read()).decode()
    cos = {"messages": [{"role": "user", "content": [
               {"type": "image_url", "image_url": {"url": "data:image/png;base64," + b64}},
               {"type": "text", "text": cfg["prompt"]}]}],
           "temperature": 0, "max_tokens": 6000}
    if cfg.get("no_pensar"):
        cos["chat_template_kwargs"] = {"enable_thinking": False}
    t0 = time.time()
    try:
        r = http_json("http://127.0.0.1:%d/v1/chat/completions" % PORT, cos)
    except urllib.error.HTTPError as e:
        return "", {"error": "HTTP %s: %s" % (e.code, e.read().decode("utf-8", "replace")[:600]), "segons": round(time.time() - t0, 2)}
    except Exception as e:
        return "", {"error": repr(e), "segons": round(time.time() - t0, 2)}
    ch = r["choices"][0]
    msg = ch.get("message", {})
    return msg.get("content") or "", {"segons": round(time.time() - t0, 2), "finish_reason": ch.get("finish_reason"),
                                       "usage": r.get("usage"), "timings": r.get("timings"),
                                       "reasoning_content": msg.get("reasoning_content"), "resposta": msg.get("content")}

def motor_vlm(motor, mostra):
    cfg = MOTORS_VLM[motor]
    pendents = [(m, mode) for m in mostra for mode in cfg["modes"] if not fet("%s__%s" % (motor, mode), m["clau"])]
    if not pendents:
        print("  %s: tot fet." % motor)
        return
    model, mmproj = troba_model(cfg["patro"])
    if not model:
        print("  %s: no trobo el model i el seu mmproj a %s (%s). Se salta." % (motor, MODELS, cfg["patro"]))
        return
    try:
        http_json("http://127.0.0.1:%d/health" % PORT, limit=3)
        sys.exit("ATURAT: ja hi ha alguna cosa escoltant al port %d." % PORT)
    except SystemExit:
        raise
    except Exception:
        pass
    p, args = engega(motor, cfg, model, mmproj)
    if not p:
        print("  %s: no s'ha pogut engegar; mira servidor_%s_intent*.log. Se salta." % (motor, motor))
        return
    try:
        for m, mode in pendents:
            base = os.path.join(OUT, "pagines", m["clau"])
            imatges = [base + "__vlm.png"] if mode == "sencera" else [base + "__f%d.png" % i for i in (1, 2, 3)]
            textos, metas = [], []
            for im in imatges:
                t, meta = demana(cfg, im)
                meta["imatge"] = os.path.basename(im)
                textos.append(t); metas.append(meta)
            desa("%s__%s" % (motor, mode), m["clau"], "\n".join(textos),
                 {"motor": motor, "mode": mode, "model": model, "mmproj": mmproj, "ordre_servidor": args,
                  "prompt": cfg["prompt"], "segons": round(sum(x.get("segons", 0) for x in metas), 2), "crides": metas})
            err = [x["error"] for x in metas if "error" in x]
            print("  %-10s %-8s %s  %.1f s  %s%s" % (motor, mode, m["clau"], sum(x.get("segons", 0) for x in metas),
                  "+".join(str(x.get("finish_reason")) for x in metas), ("  ERROR " + err[0][:80]) if err else ""), flush=True)
    finally:
        p.terminate()
        try:
            p.wait(60)
        except subprocess.TimeoutExpired:
            p.kill()
        print("  servidor %s aturat." % motor, flush=True)

# ------------------------------------------------------------------ resum
def normalitza(t):
    t = re.sub(r"<[^>]+>|[#*_|`]", " ", t)          # marques de markdown o html dels models
    return [w for w in re.findall(r"\w+", t.lower(), re.UNICODE)]

def resum():
    mostra = json.load(open(os.path.join(OUT, "mostra.json"), encoding="utf-8"))
    motors = sorted(d for d in os.listdir(OUT) if os.path.isdir(os.path.join(OUT, d)) and d != "pagines" and not d.endswith("__tmp"))
    files, sim = [], {}
    for m in mostra:
        mots = {}
        for mo in motors:
            ft = os.path.join(OUT, mo, m["clau"] + ".txt")
            if not os.path.exists(ft):
                continue
            t = open(ft, encoding="utf-8").read()
            meta = json.load(open(os.path.join(OUT, mo, m["clau"] + ".json"), encoding="utf-8"))
            ll, _ = inv.llengua(t)
            q, mes = inv.qualitat(t, ll)
            mots[mo] = normalitza(t)
            fin = "+".join(str(c.get("finish_reason")) for c in meta.get("crides", [])) if "crides" in meta else ""
            files.append({"pagina": m["clau"], "peca": m["peca"], "motor": mo, "mots": len(mots[mo]), "caracters": len(t),
                          "segons": meta.get("segons"), "confianca": meta.get("confianca_mitjana"),
                          "p_mots_funcionals": mes.get("p_mots_funcionals"), "llengua": "+".join(ll), "final": fin,
                          "errors": sum(1 for c in meta.get("crides", []) if "error" in c)})
        for a in mots:
            for b in mots:
                if a < b:
                    r = difflib.SequenceMatcher(None, mots[a], mots[b], autojunk=False).ratio()
                    sim.setdefault((m["peca"], a, b), []).append(r)
    L = ["# PROVA D'OCR: RESUM", "",
         "*%s · %s · %d pagines · motors: %s*" % (VERSIO, datetime.datetime.now().strftime("%Y-%m-%d %H:%M"), len(mostra), ", ".join(motors)), ""]
    for peca in PECES:
        L += ["## %s" % peca, "", "| Motor | Pagines | Mots (mitjana) | Segons/pagina | Confianca | Mots funcionals | Talls per longitud | Errors |",
              "|---|---|---|---|---|---|---|---|"]
        for mo in motors:
            fs = [f for f in files if f["motor"] == mo and f["peca"] == peca]
            if not fs:
                continue
            mit = lambda k: (sum(f[k] for f in fs if f[k] is not None) / max(1, sum(1 for f in fs if f[k] is not None)))
            L.append("| %s | %d | %.0f | %.1f | %s | %.3f | %d | %d |" % (
                mo, len(fs), mit("mots"), mit("segons"),
                ("%.1f" % mit("confianca")) if any(f["confianca"] is not None for f in fs) else "",
                mit("p_mots_funcionals"), sum(1 for f in fs if "length" in f["final"]), sum(f["errors"] for f in fs)))
        L += ["", "Coincidencia entre motors (proporcio de mots iguals i en el mateix ordre, mitjana de les pagines):", "",
              "| Motor A | Motor B | Coincidencia |", "|---|---|---|"]
        for (pc, a, b), rs in sorted(sim.items(), key=lambda kv: -sum(kv[1]) / len(kv[1])):
            if pc == peca:
                L.append("| %s | %s | %.3f |" % (a, b, sum(rs) / len(rs)))
        L.append("")
    marca = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    with open(os.path.join(OUT, "resum_%s.md" % marca), "x", encoding="utf-8") as fo:
        fo.write("\n".join(L) + "\n")
    with open(os.path.join(OUT, "resum_%s.json" % marca), "x", encoding="utf-8") as fo:
        json.dump({"versio": VERSIO, "files": files,
                   "coincidencia": [{"peca": k[0], "a": k[1], "b": k[2], "per_pagina": v} for k, v in sim.items()]},
                  fo, ensure_ascii=False, indent=1)
    print("\n".join(L))

def check():
    print(VERSIO)
    for e in ("pdfinfo", "pdftoppm", "pdfimages", "tesseract"):
        print("  %-12s %s" % (e, "si" if shutil.which(e) else "NO"))
    for nom in ("PIL", "yaml"):
        try:
            __import__(nom); print("  %-12s si" % nom)
        except ImportError:
            print("  %-12s NO" % nom)
    for nom, pref in (("tess-best", TESS_BEST), ("tess-fast", None)):
        env = dict(os.environ)
        if pref:
            env["TESSDATA_PREFIX"] = pref
        try:
            rc, o, e = executa(["tesseract", "--list-langs"], 30, env)
            tinc = set((o + e).split())
        except Exception:
            tinc = set()
        cal = {l for c in PECES.values() for l in c.split("+")}
        print("  %-12s %s" % (nom, "si" if cal <= tinc else "FALTEN " + " ".join(sorted(cal - tinc))))
    print("  %-12s %s" % ("llama-server", "si" if os.path.exists(LLAMA) else "NO (%s)" % LLAMA))
    for mo, cfg in MOTORS_VLM.items():
        model, mm = troba_model(cfg["patro"])
        print("  %-12s %s" % (mo, ("%s\n%15s%s" % (model, "", mm)) if model else "NO TROBAT (%s)" % cfg["patro"]))
    for ident in PECES:
        print("  peca %-45s %s" % (ident, "si" if os.path.exists(os.path.join(BIB, ident, "fitxa.yaml")) else "NO"))
    print("  sortida      %s %s" % (OUT, "(ja existeix)" if os.path.exists(OUT) else ""))

def main():
    global BIB, OUT, LLAMA, MODELS, TESS_BEST
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--prepara", action="store_true")
    ap.add_argument("--motor", nargs="*")
    ap.add_argument("--resum", action="store_true")
    ap.add_argument("--biblioteca"); ap.add_argument("--sortida"); ap.add_argument("--llama-server")
    ap.add_argument("--models"); ap.add_argument("--tess-best")
    a = ap.parse_args()
    BIB = a.biblioteca or BIB; OUT = a.sortida or OUT; LLAMA = a.llama_server or LLAMA
    MODELS = a.models or MODELS; TESS_BEST = a.tess_best or TESS_BEST
    if a.check:
        return check()
    os.makedirs(OUT, exist_ok=True)
    if a.prepara:
        prepara()
    if a.motor:
        mostra = json.load(open(os.path.join(OUT, "mostra.json"), encoding="utf-8"))
        for mo in a.motor:
            print("== %s" % mo, flush=True)
            if mo in ("tess-best", "tess-fast"):
                motor_tesseract(mo, mostra)
            elif mo in MOTORS_VLM:
                motor_vlm(mo, mostra)
            else:
                print("  motor desconegut: %s" % mo)
    if a.resum:
        resum()

if __name__ == "__main__":
    main()

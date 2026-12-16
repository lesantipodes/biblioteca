#!/usr/bin/env python3
"""
biblioteca_ocr_cinquena_extra_v1.py  -  16/12/2026

Dues lectures mes de les linies dels casos que la cinquena passada ha deixat a 'revisar', per tenir
testimonis independents de Qwen4 abans de mirar res a ma:
  paddle     PaddleOCR-VL amb llama-server, sobre el retall de la linia
  tessbest   Tesseract amb els models tessdata_best, sobre el retall de la linia

Llegeix l'ultim control/ocr5/decisions_*.tsv, tria els retalls dels casos amb decisio 'revisar' i
escriu control/ocr5/lectures_paddle.jsonl i lectures_tessbest.jsonl. No toca el text. Es pot repetir.

Us:
  python3 biblioteca_ocr_cinquena_extra_v1.py --peca ID --check
  python3 biblioteca_ocr_cinquena_extra_v1.py --peca ID [--nomes paddle|tessbest]
"""
import sys, os, re, json, glob, csv, time, argparse, datetime, subprocess
from concurrent.futures import ProcessPoolExecutor
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import biblioteca_ocr_prova_v1 as pr
import biblioteca_ocr_tercera_v1 as t3

VERSIO = "biblioteca_ocr_cinquena_extra_v1 (16/12/2026)"
PADDLE = {"patro": "*PaddleOCR-VL*", "prompt": "OCR:", "extra": [], "ctx": 8192}

def tess(arg):
    img, llengues, tessdata, linies = arg
    env = dict(os.environ, OMP_THREAD_LIMIT="1")
    args = ["tesseract", img, "-", "-l", llengues, "--psm", "7" if linies == 1 else "6"] + (["--tessdata-dir", tessdata] if tessdata else [])
    t0 = time.time()
    rc, out, err = pr.executa(args, 300, env)
    return os.path.basename(img)[:-4], rc, out, round(time.time() - t0, 2), err[-200:] if rc else ""

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--peca", required=True); ap.add_argument("--check", action="store_true"); ap.add_argument("--nomes", choices=["paddle", "tessbest"])
    ap.add_argument("--llengues-tess", default="deu+fra"); ap.add_argument("--tessdata", default="/dades/eines/tessdata-best")
    ap.add_argument("--processos", type=int, default=12)
    ap.add_argument("--biblioteca", default="/dades/biblioteca"); ap.add_argument("--llama-server"); ap.add_argument("--models")
    a = ap.parse_args()
    pr.LLAMA = a.llama_server or pr.LLAMA; pr.MODELS = a.models or pr.MODELS
    dp = os.path.join(a.biblioteca, a.peca); d5 = os.path.join(dp, "control", "ocr5"); dret = os.path.join(d5, "retalls")
    decs = sorted(glob.glob(os.path.join(d5, "decisions_*.tsv")))
    if not decs:
        sys.exit("ATURAT: no hi ha cap decisions_*.tsv a %s." % d5)
    meta = json.load(open(os.path.join(d5, "candidats.json"), encoding="utf-8"))
    nlin = {k: v.get("linies", 1) for k, v in meta["retalls"].items()}
    rets = set()
    for d in csv.DictReader(open(decs[-1], encoding="utf-8"), delimiter="\t", quoting=csv.QUOTE_NONE):
        if d["decisio"] == "revisar":
            rets.add(d["retall"][:-4])
    rets = sorted(rets)
    falten = [r for r in rets if not os.path.exists(os.path.join(dret, r + ".png"))]
    tessdata = a.tessdata if a.tessdata and a.tessdata != "cap" else None
    if a.check:
        print(VERSIO)
        print("  decisions    %s" % os.path.basename(decs[-1]))
        print("  retalls      %d per llegir, %d sense imatge" % (len(rets), len(falten)))
        m, mm = pr.troba_model(PADDLE["patro"])
        print("  paddle       %s" % (m or "NO TROBAT"))
        for l in a.llengues_tess.split("+"):
            f = os.path.join(tessdata, l + ".traineddata") if tessdata else None
            print("  tessbest %-4s %s" % (l, ("si" if os.path.exists(f) else "NO  " + f) if f else "models del sistema"))
        for k in ("paddle", "tessbest"):
            fl = os.path.join(d5, "lectures_%s.jsonl" % k)
            print("  lectures %-8s %d" % (k, sum(1 for _ in open(fl, encoding="utf-8")) if os.path.exists(fl) else 0))
        return
    if falten:
        sys.exit("ATURAT: falten %d retalls (%s...)." % (len(falten), falten[0]))
    print("%s | %s | %d retalls | %s" % (VERSIO, a.peca, len(rets), os.path.basename(decs[-1])), flush=True)
    if a.nomes in (None, "tessbest"):
        fl = os.path.join(d5, "lectures_tessbest.jsonl")
        fetes = {json.loads(l)["id"] for l in open(fl, encoding="utf-8") if l.strip()} if os.path.exists(fl) else set()
        pend = [r for r in rets if r not in fetes]
        print("== tessbest: %d fetes, %d pendents" % (len(fetes), len(pend)), flush=True)
        t0 = time.time(); err = 0
        with open(fl, "a", encoding="utf-8") as fo, ProcessPoolExecutor(a.processos) as ex:
            feines = [(os.path.join(dret, r + ".png"), a.llengues_tess, tessdata, nlin.get(r, 1)) for r in pend]
            for i, (rid, rc, out, seg, e) in enumerate(ex.map(tess, feines, chunksize=8), 1):
                if rc:
                    err += 1
                    if err <= 3:
                        print("  error tesseract a %s: %s" % (rid, e), flush=True)
                    continue
                fo.write(json.dumps({"id": rid, "text": out, "segons": seg}, ensure_ascii=False) + "\n")
        print("  tessbest: fet (%d errors) en %.0f s" % (err, time.time() - t0), flush=True)
    if a.nomes in (None, "paddle"):
        dreg = os.path.join(a.biblioteca, "registre"); os.makedirs(dreg, exist_ok=True); pr.OUT = dreg
        fl = os.path.join(d5, "lectures_paddle.jsonl")
        fetes = {json.loads(l)["id"] for l in open(fl, encoding="utf-8") if l.strip()} if os.path.exists(fl) else set()
        pend = [r for r in rets if r not in fetes]
        print("== paddle: %d fetes, %d pendents | %s" % (len(fetes), len(pend), datetime.datetime.now().strftime("%H:%M")), flush=True)
        if pend:
            model, mmproj = pr.troba_model(PADDLE["patro"])
            p, args = pr.engega("linia5-paddle", PADDLE, model, mmproj)
            if not p:
                sys.exit("ATURAT: el servidor de paddle no arrenca.")
            t0 = time.time(); errors = 0; seguits = 0
            try:
                with open(fl, "a", encoding="utf-8") as fo:
                    for i, r in enumerate(pend, 1):
                        t, m = t3.demana(PADDLE, os.path.join(dret, r + ".png"))
                        if t is None:
                            errors += 1; seguits += 1
                            if seguits > 20:
                                sys.exit("ATURAT: massa errors seguits de paddle (%s)." % m)
                            continue
                        seguits = 0
                        fo.write(json.dumps(dict(m, id=r, text=t, ordre_servidor=args if i == 1 else None), ensure_ascii=False) + "\n"); fo.flush()
                        if i % 500 == 0:
                            v = (time.time() - t0) / i
                            print("  paddle %d/%d | %.2f s/linia | queden %.0f min | %s" % (i, len(pend), v, (len(pend) - i) * v / 60, datetime.datetime.now().strftime("%H:%M")), flush=True)
            finally:
                p.terminate()
                try:
                    p.wait(60)
                except subprocess.TimeoutExpired:
                    p.kill()
            print("  paddle: fet (%d errors) en %.0f min" % (errors, (time.time() - t0) / 60), flush=True)
    print("=== FI === %s" % datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))

if __name__ == "__main__":
    main()

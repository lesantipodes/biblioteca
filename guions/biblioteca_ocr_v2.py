#!/usr/bin/env python3
"""
biblioteca_ocr_v2.py  -  13/12/2026

OCR de les peces escanejades de la biblioteca, amb dos motors:
  lector    Qwen4-35B-A3B amb visio (llama-server): el text que entra a la biblioteca
  control   Tesseract (models del sistema): no entra; serveix per marcar discrepancies

Per a cada pagina es desa a control/ocr/pNNNN.json la resposta sencera del
lector, el text del control, els temps, la coincidencia i les discrepancies.
Quan totes les pagines d'una peca son fetes, s'escriu:
  text/obra.md                    text del lector amb marques <!-- pag N -->
  control/ocr_resum.json          franja i mesures de cada pagina
  control/ocr_discrepancies.tsv   cada punt on lector i control no coincideixen
i s'actualitza la fitxa (la d'abans es desa a control/).

  - No toca original/. No sobreescriu res.
  - Es pot aturar i tornar a engegar: les pagines fetes se salten.
  - Les pagines on el control no troba text (imatges, blanques) no entren.

Franges (v2). Una coincidencia baixa no diu quin dels dos motors s'equivoca
(a les pagines amb versaletes i cursives sol ser el control), i per aixo ja
no exclou la pagina:
  verda      coincidencia 0,95 o mes
  ambre      entre 0,85 i 0,95: entra
  revisar    menys de 0,85: entra, amb una marca al text
  vermella   fallada del lector (error, resposta tallada, nombre de mots
             molt diferent del del control): no entra
La franja es torna a calcular en tancar la peca a partir del que hi ha desat
a cada pagina, de manera que canviar el criteri no obliga a repetir l'OCR.

Us:
  python3 biblioteca_ocr_v2.py --check
  python3 biblioteca_ocr_v2.py --limit 3              prova: 3 pagines per peca, sense tancar-la
  python3 biblioteca_ocr_v2.py [--peces ID ...]       tot

Ha de ser a la mateixa carpeta que biblioteca_ocr_prova_v1.py i biblioteca_inventari_v1.py.
"""
import sys, os, re, json, time, shutil, subprocess, tempfile, argparse, datetime, difflib, hashlib, base64
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import biblioteca_ocr_prova_v1 as pr
import biblioteca_inventari_v1 as inv

VERSIO = "biblioteca_ocr_v2 (13/12/2026)"
BIB = "/dades/biblioteca"
# peca -> llengues de Tesseract per al control (models del sistema)
PECES = {
    "fons-b/obra-b": "cat",
    "fons-a/obra-a": "deu+fra",
}
LECTOR = dict(pr.MOTORS_VLM["qwen4"])           # mateix model, mateixos indicadors i mateixa instruccio que a la prova
LLINDAR_VERDA, LLINDAR_AMBRE = 0.95, 0.85       # coincidencia lector-control; provisionals

def toks(t):
    t = re.sub(r"\$\s*\^\s*\{?\s*([^}$]*)\}?\s*\$", r" \1 ", t)
    t = re.sub(r"</?(sup|sub|b|i|em|strong|br|p|div|table|tr|td|th)[^>]*>", " ", t, flags=re.I)
    t = t.replace("­", "")
    t = re.sub(r"(\w)[-‐‑¬]\s*\n\s*(?=[a-zà-ÿ])", r"\1", t)
    for a, b in zip("⁰¹²³⁴⁵⁶⁷⁸⁹", "0123456789"):
        t = t.replace(a, b)
    return re.findall(r"[^\W\d_]+|\d+", t, re.UNICODE)

def compara(lector, control):
    a, b = toks(lector), toks(control)
    if not a and not b:
        return 1.0, []
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    dis = []
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op != "equal":
            dis.append({"lector": " ".join(a[i1:i2]), "control": " ".join(b[j1:j2]),
                        "abans": " ".join(a[max(0, i1 - 4):i1]), "despres": " ".join(a[i2:i2 + 4])})
    return round(sm.ratio(), 4), dis

def classifica(reg):
    """Franja i motiu d'una pagina a partir del que te desat. Retorna (franja, motiu)."""
    mots_control = reg["control"]["mots"]
    if mots_control < 5:
        return "sense-text", "el control hi troba menys de 5 mots: imatge o pagina en blanc; no s'ha passat pel lector"
    m_lector = reg.get("lector") or {}
    mots_lector = reg.get("mots_lector", 0)
    coin = reg.get("coincidencia", 0)
    curta = mots_control < 40          # portadelles, titols: amb tan pocs mots les proporcions no diuen res
    motius = []
    if "error" in m_lector:
        motius.append("error del lector")
    if m_lector.get("finish_reason") == "length":
        motius.append("resposta tallada per longitud")
    if not curta and (mots_lector < 0.7 * mots_control or mots_lector > 1.3 * mots_control):
        motius.append("el lector dona %d mots i el control %d" % (mots_lector, mots_control))
    if curta and mots_lector > 120:
        motius.append("pagina curta (%d mots al control) i el lector en dona %d" % (mots_control, mots_lector))
    if motius:
        return "vermella", "; ".join(motius)
    if coin < LLINDAR_AMBRE and not curta:
        return "revisar", "coincidencia %.2f" % coin
    if coin < LLINDAR_VERDA:
        return "ambre", "coincidencia %.2f" % coin
    return "verda", ""

def tesseract(img, llengues):
    with tempfile.TemporaryDirectory() as tmp:
        base = os.path.join(tmp, "t")
        t0 = time.time()
        rc, o, e = pr.executa(["tesseract", img, base, "-l", llengues, "--psm", "3", "txt", "tsv"], 900)
        dt = time.time() - t0
        text = open(base + ".txt", encoding="utf-8", errors="replace").read() if os.path.exists(base + ".txt") else ""
        n = s = 0
        if os.path.exists(base + ".tsv"):
            for lin in open(base + ".tsv", encoding="utf-8", errors="replace").read().splitlines()[1:]:
                c = lin.split("\t")
                if len(c) >= 12 and c[11].strip():
                    try:
                        v = float(c[10])
                    except ValueError:
                        continue
                    if v >= 0:
                        n += len(c[11]); s += v * len(c[11])
    return text, {"segons": round(dt, 2), "rc": rc, "confianca_mitjana": round(s / n, 1) if n else None, "llengues": llengues}

class Servidor:
    def __init__(self, dreg):
        self.p = None; self.args = None; self.dreg = dreg
        self.model, self.mmproj = pr.troba_model(LECTOR["patro"])
    def viu(self):
        if self.p is None or self.p.poll() is not None:
            return False
        try:
            return pr.http_json("http://127.0.0.1:%d/health" % pr.PORT, limit=5).get("status") == "ok"
        except Exception:
            return False
    def engega(self):
        if self.viu():
            return True
        self.atura()
        try:
            pr.http_json("http://127.0.0.1:%d/health" % pr.PORT, limit=3)
            sys.exit("ATURAT: ja hi ha alguna cosa escoltant al port %d." % pr.PORT)
        except SystemExit:
            raise
        except Exception:
            pass
        pr.OUT = self.dreg                       # els registres del servidor van a la carpeta de registre
        self.p, self.args = pr.engega("qwen4", LECTOR, self.model, self.mmproj)
        return self.p is not None
    def atura(self):
        if self.p is not None and self.p.poll() is None:
            self.p.terminate()
            try:
                self.p.wait(60)
            except subprocess.TimeoutExpired:
                self.p.kill()
        self.p = None

def llista_pagines(dp, fitxa):
    noms = sorted(x["nom"] for x in fitxa["origen"]["fitxers"] if x["nom"].lower().endswith(".pdf"))
    seq = []
    for n in noms:
        c = os.path.join(dp, "original", n)
        seq += [(n, p) for p in range(1, pr.pagines_pdf(c) + 1)]
    return seq

def fes_pagina(dp, n, fitxer, p, llengues, srv):
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = None
    src = os.path.join(dp, "original", fitxer)
    with tempfile.TemporaryDirectory() as tmp:
        base = os.path.join(tmp, "p")
        ppi = pr.ppi_pagina(src, p)
        pr.executa(["pdftoppm", "-f", str(p), "-l", str(p), "-r", str(ppi), "-gray", "-png", "-singlefile", src, base])
        im = Image.open(base + ".png").convert("L")
        k = min(1.0, 2400 / max(im.size))
        v = im.resize((round(im.width * k), round(im.height * k)), Image.LANCZOS) if k < 1 else im
        v.save(base + "_vlm.png")
        t_control, m_control = tesseract(base + ".png", llengues)
        mots_control = len(toks(t_control))
        reg = {"pagina": n, "fitxer": fitxer, "pagina_del_fitxer": p, "ppi": ppi, "mida_px": list(im.size),
               "mida_lector_px": list(v.size), "control": dict(m_control, text=t_control, mots=mots_control)}
        if mots_control < 5:
            reg["franja"] = "sense-text"; reg["motiu"] = "el control hi troba menys de 5 mots: imatge o pagina en blanc; no s'ha passat pel lector"
            reg["text"] = ""
            return reg
        t_lector, m_lector = "", {}
        for intent in (1, 2):
            if not srv.engega():
                m_lector = {"error": "el servidor del lector no arrenca"}
                break
            t_lector, m_lector = pr.demana(LECTOR, base + "_vlm.png")
            if "error" not in m_lector:
                break
            m_lector["intent"] = intent
            srv.atura()
    reg["lector"] = m_lector
    mots_lector = len(toks(t_lector))
    coin, dis = compara(t_lector, t_control)
    reg["coincidencia"] = coin; reg["discrepancies"] = dis; reg["mots_lector"] = mots_lector
    reg["franja"], reg["motiu"] = classifica(reg)
    reg["text"] = t_lector.strip()
    return reg

def tanca_peca(dp, fitxa, seq, srv):
    docr = os.path.join(dp, "control", "ocr")
    regs = [json.load(open(os.path.join(docr, "p%04d.json" % n), encoding="utf-8")) for n in range(1, len(seq) + 1)]
    dest = os.path.join(dp, "text", "obra.md")
    if os.path.exists(dest):
        return "ja te text/obra.md"
    cos, actual = [], None
    for r in regs:
        r["franja_en_fer_la_pagina"] = r.get("franja")
        r["franja"], r["motiu"] = classifica(r)          # criteri vigent, sobre el que hi ha desat
        if r["fitxer"] != actual:
            actual = r["fitxer"]
            cos.append("<!-- fitxer: %s -->" % actual)
        cos.append("<!-- pag %d -->" % r["pagina"])
        if r["franja"] == "vermella":
            cos.append("<!-- pagina no inclosa: franja vermella (%s) -->" % r.get("motiu", ""))
        elif r["text"]:
            if r["franja"] == "revisar":
                cos.append("<!-- pagina per revisar: %s entre lector i control -->" % r.get("motiu", ""))
            cos.append(r["text"])
    text = "\n\n".join(cos) + "\n"
    franges = {}
    for r in regs:
        franges[r["franja"]] = franges.get(r["franja"], 0) + 1
    ara = datetime.datetime.now()
    with open(dest, "x", encoding="utf-8") as fo:
        fo.write(text)
    resum = {"id": fitxa["id"], "guio": VERSIO, "data": ara.strftime("%Y-%m-%d %H:%M"),
             "lector": {"model": srv.model, "mmproj": srv.mmproj, "ordre_servidor": srv.args, "instruccio": LECTOR["prompt"]},
             "control": {"motor": "tesseract (models del sistema)", "llengues": PECES.get(fitxa["id"])},
             "llindars": {"verda": LLINDAR_VERDA, "ambre": LLINDAR_AMBRE, "nota": "provisionals; per sota d'ambre la pagina entra marcada per revisar; vermella nomes per fallada del lector"},
             "franges": franges, "pagines": len(regs),
             "mots": sum(r.get("mots_lector", 0) for r in regs if r["franja"] in ("verda", "ambre", "revisar")),
             "segons_lector": round(sum((r.get("lector") or {}).get("segons", 0) for r in regs)),
             "obra_md_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
             "per_pagina": [{k: r.get(k) for k in ("pagina", "fitxer", "pagina_del_fitxer", "franja", "motiu", "coincidencia", "mots_lector")}
                            | {"mots_control": r["control"]["mots"], "confianca_control": r["control"]["confianca_mitjana"],
                               "discrepancies": len(r.get("discrepancies", []))} for r in regs]}
    with open(os.path.join(dp, "control", "ocr_resum.json"), "x", encoding="utf-8") as fo:
        json.dump(resum, fo, ensure_ascii=False, indent=1)
    with open(os.path.join(dp, "control", "ocr_discrepancies.tsv"), "x", encoding="utf-8") as fo:
        fo.write("pagina\tfranja\tabans\tlector\tcontrol\tdespres\n")
        for r in regs:
            for d in r.get("discrepancies", []):
                fo.write("%d\t%s\t%s\t%s\t%s\t%s\n" % (r["pagina"], r["franja"], d["abans"], d["lector"], d["control"], d["despres"]))
    ff = os.path.join(dp, "fitxa.yaml")
    vell = open(ff, encoding="utf-8").read()
    a1, a2 = "  extraccio: {}\n", 'estat: "rebut"\n'
    if vell.count(a1) != 1 or vell.count(a2) != 1:
        return "text escrit, pero la fitxa no te la forma esperada i no s'ha tocat"
    nou = vell.replace(a1, '  extraccio: {metode: "ocr", lector: "Qwen4-35B-A3B (visio)", control: "tesseract %s", data: %s, guio: "biblioteca_ocr_v2", mots: %d}\n'
                       % (PECES.get(fitxa["id"]), ara.strftime("%Y-%m-%d"), resum["mots"])).replace(a2, 'estat: "text-extret"\n')
    with open(os.path.join(dp, "control", "fitxa_abans_%s.yaml" % ara.strftime("%Y%m%d_%H%M%S")), "x", encoding="utf-8") as fo:
        fo.write(vell)
    with open(ff + ".nou", "x", encoding="utf-8") as fo:
        fo.write(nou)
    os.replace(ff + ".nou", ff)
    return "tancada: %d mots | franges: %s" % (resum["mots"], " ".join("%s %d" % kv for kv in sorted(franges.items())))

def main():
    global BIB
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--peces", nargs="*")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--biblioteca"); ap.add_argument("--llama-server"); ap.add_argument("--models")
    a = ap.parse_args()
    BIB = a.biblioteca or BIB; pr.BIB = BIB
    pr.LLAMA = a.llama_server or pr.LLAMA; pr.MODELS = a.models or pr.MODELS
    forca = os.environ.get("OCR_TESS_FORCA")       # nomes per a proves
    import yaml
    if a.check:
        print(VERSIO + " | " + pr.VERSIO)
        m, mm = pr.troba_model(LECTOR["patro"])
        print("  lector       %s" % (m or "NO TROBAT"))
        print("  llama-server %s" % ("si" if os.path.exists(pr.LLAMA) else "NO"))
        rc, o, e = pr.executa(["tesseract", "--list-langs"], 30)
        tinc = set((o + e).split())
        for ident, ll in PECES.items():
            ok = os.path.exists(os.path.join(BIB, ident, "fitxa.yaml"))
            print("  %-45s peca %s | control %s %s" % (ident, "si" if ok else "NO", ll, "si" if set(ll.split("+")) <= tinc else "FALTA"))
        return
    peces = a.peces or list(PECES)
    dreg = os.path.join(BIB, "registre")
    os.makedirs(dreg, exist_ok=True)
    reg = open(os.path.join(dreg, "ocr_%s.log" % datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")), "x", encoding="utf-8")
    def diu(s):
        print(s, flush=True); reg.write(s + "\n"); reg.flush()
    srv = Servidor(dreg)
    if not srv.model:
        sys.exit("ATURAT: no trobo el model del lector.")
    diu("%s | %s | limit %d" % (VERSIO, datetime.datetime.now().strftime("%Y-%m-%d %H:%M"), a.limit))
    try:
        for ident in peces:
            dp = os.path.join(BIB, ident)
            fitxa = yaml.safe_load(open(os.path.join(dp, "fitxa.yaml"), encoding="utf-8"))
            if os.path.exists(os.path.join(dp, "text", "obra.md")):
                diu("SALTA  %s: ja te text/obra.md" % ident); continue
            seq = llista_pagines(dp, fitxa)
            docr = os.path.join(dp, "control", "ocr")
            os.makedirs(docr, exist_ok=True)
            llengues = forca or PECES[ident]
            diu("PECA   %s: %d pagines, control %s" % (ident, len(seq), llengues))
            t0 = time.time(); fetes = 0; compte = {}
            for n, (fitxer, p) in enumerate(seq, 1):
                if a.limit and n > a.limit:
                    break
                fp = os.path.join(docr, "p%04d.json" % n)
                if os.path.exists(fp):
                    continue
                r = fes_pagina(dp, n, fitxer, p, llengues, srv)
                if "error" in (r.get("lector") or {}):
                    diu("  p%04d ERROR del lector (%s): no es desa; es tornara a provar en la propera passada" % (n, r["lector"]["error"][:120]))
                    continue
                with open(fp, "x", encoding="utf-8") as fo:
                    json.dump(r, fo, ensure_ascii=False, indent=1)
                fetes += 1; compte[r["franja"]] = compte.get(r["franja"], 0) + 1
                if fetes % 10 == 0 or r["franja"] in ("vermella", "revisar"):
                    queden = len(seq) - n
                    ritme = (time.time() - t0) / fetes
                    diu("  p%04d/%d %-10s coinc %s | %.0f s/pag | queden %.1f h | %s%s" % (
                        n, len(seq), r["franja"], r.get("coincidencia", ""), ritme, queden * ritme / 3600,
                        " ".join("%s %d" % kv for kv in sorted(compte.items())),
                        ("  <- " + r.get("motiu", "")) if r["franja"] in ("vermella", "revisar") else ""))
            pendents = [n for n in range(1, len(seq) + 1) if not os.path.exists(os.path.join(docr, "p%04d.json" % n))]
            if pendents:
                diu("  %s: queden %d pagines per fer (la primera: %d). La peca no es tanca." % (ident, len(pendents), pendents[0]))
            else:
                diu("  %s: %s" % (ident, tanca_peca(dp, fitxa, seq, srv)))
    finally:
        srv.atura()
        diu("Servidor aturat. Fi: %s" % datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))
        reg.close()

if __name__ == "__main__":
    main()

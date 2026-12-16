#!/usr/bin/env python3
"""
biblioteca_text_v1.py  -  13/12/2026

Treu el text de les peces de la biblioteca que ja en porten (Word i PDF amb
text). No fa OCR: les peces escanejades les salta i ho diu.

Per a cada peca escriu:
  text/obra.md             el text, amb marques de pagina  <!-- pag N -->
  control/extraccio.json   com s'ha extret i mesures de qualitat per pagina
i actualitza la fitxa (forma.extraccio i estat). La fitxa anterior es desa
a control/fitxa_abans_<data>.yaml.

  - No toca original/.
  - No sobreescriu: si text/obra.md ja existeix, la peca se salta.

Us:
  python3 biblioteca_text_v1.py --check
  python3 biblioteca_text_v1.py --biblioteca DIR --prova
  python3 biblioteca_text_v1.py --biblioteca DIR [--nomes PREFIX ...]

Ha de ser a la mateixa carpeta que biblioteca_inventari_v1.py (en fa servir
la deteccio de llengua i les mesures de qualitat).
"""
import sys, os, re, json, zipfile, shutil, subprocess, tempfile, hashlib, argparse, datetime
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import biblioteca_inventari_v1 as inv

VERSIO = "biblioteca_text_v1 (13/12/2026)"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
FRANJA = {"bona": "verda", "dubtosa": "ambre", "dolenta": "vermella", "sense-text": "buida"}

def executa(args, limit=600):
    r = subprocess.run(args, capture_output=True, timeout=limit)
    return r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")

def versio_eina(args):
    try:
        rc, o, e = executa(args, 30)
        return (o + e).strip().splitlines()[0][:80]
    except Exception:
        return ""

# ------------------------------------------------------------------ docx
def text_paragraf(p, notes_usades):
    """Text d'un paragraf; retorna (text, salts) on salts es el nombre de salts de pagina que conte."""
    tros, salts = [], 0
    for el in p.iter():
        t = el.tag
        if t == W + "t":
            tros.append(el.text or "")
        elif t == W + "tab":
            tros.append(" ")
        elif t == W + "br":
            if el.get(W + "type") == "page":
                salts += 1
            else:
                tros.append("\n")
        elif t == W + "lastRenderedPageBreak":
            salts += 1
        elif t == W + "footnoteReference":
            i = el.get(W + "id")
            notes_usades.append(("n", i))
            tros.append("[^n%s]" % i)
        elif t == W + "endnoteReference":
            i = el.get(W + "id")
            notes_usades.append(("f", i))
            tros.append("[^f%s]" % i)
    return "".join(tros), salts

def nivell_titol(p):
    st = p.find(W + "pPr/" + W + "pStyle")
    if st is None:
        return 0
    v = (st.get(W + "val") or "").lower()
    m = re.match(r"(heading|ttol|titol|títol|ttulo|titulo|título|titre|berschrift)\s*(\d)$", v)
    if m:
        return int(m.group(2))
    return 1 if v in ("title", "ttol", "titol", "ttulo") else 0

def llegeix_notes(z, nom):
    res = {}
    if nom not in z.namelist():
        return res
    arrel = ET.fromstring(z.read(nom))
    for n in arrel:
        i = n.get(W + "id")
        if n.get(W + "type") in ("separator", "continuationSeparator", "continuationNotice"):
            continue
        res[i] = " ".join(x for x in (text_paragraf(p, [])[0].strip() for p in n.iter(W + "p")) if x)
    return res

def extreu_docx(cami):
    """Retorna (llista de (pagina, text), info). Les pagines son les de l'ultima vegada que el Word es va desar."""
    with zipfile.ZipFile(cami) as z:
        cos = ET.fromstring(z.read("word/document.xml")).find(W + "body")
        notes = {"n": llegeix_notes(z, "word/footnotes.xml"), "f": llegeix_notes(z, "word/endnotes.xml")}
    pagines, actual, npag, usades, salts_total = [], [], 1, [], 0
    def tanca():
        nonlocal actual, npag
        pagines.append((npag, "\n\n".join(x for x in actual if x.strip())))
        actual = []
        npag += 1
    for el in cos:
        if el.tag == W + "p":
            t, salts = text_paragraf(el, usades)
            salts_total += salts
            # el salt es dins del paragraf: el paragraf sencer va a la pagina on comenca
            n = nivell_titol(el)
            t = t.strip()
            if t:
                # un "titol" de mes de 200 caracters es un paragraf amb l'estil mal posat
                actual.append(("#" * n + " " + t) if (n and len(t) <= 200 and "\n" not in t) else t)
            for _ in range(salts):
                tanca()
        elif el.tag == W + "tbl":
            for fila in el.iter(W + "tr"):
                celes = []
                for c in fila.findall(W + "tc"):
                    celes.append(" ".join(text_paragraf(p, usades)[0].strip() for p in c.iter(W + "p")).strip())
                if any(celes):
                    actual.append("| " + " | ".join(celes) + " |")
    tanca()
    cua = []
    vistes = set()
    for tipus, i in usades:
        if (tipus, i) in vistes:
            continue
        vistes.add((tipus, i))
        cua.append("[^%s%s]: %s" % (tipus, i, notes[tipus].get(i, "")))
    return pagines, {"salts_de_pagina": salts_total, "notes": len(cua), "text_notes": "\n\n".join(cua)}

# ------------------------------------------------------------------ doc antic
def doc_a_docx(cami, tmp):
    for eina in ("soffice", "libreoffice"):
        if shutil.which(eina):
            rc, o, e = executa([eina, "--headless", "--convert-to", "docx", "--outdir", tmp, cami], 900)
            fs = [f for f in os.listdir(tmp) if f.lower().endswith(".docx")]
            if fs:
                return os.path.join(tmp, fs[0]), eina
    return None, None

def extreu_doc_pla(cami):
    for eina, args in (("antiword", ["antiword", "-w", "0", "-m", "UTF-8.txt", cami]), ("catdoc", ["catdoc", "-w", "-d", "utf-8", cami])):
        if shutil.which(eina):
            rc, o, e = executa(args)
            if rc == 0 and o.strip():
                return o, eina
    return None, None

# ------------------------------------------------------------------ pdf
def extreu_pdf(cami):
    rc, o, e = executa(["pdfinfo", cami], 60)
    n = int(re.search(r"^Pages:\s+(\d+)", o, re.M).group(1))
    pagines = []
    for p in range(1, n + 1):
        rc, t, e = executa(["pdftotext", "-f", str(p), "-l", str(p), cami, "-"], 120)
        t = t.replace("\f", "")
        t = re.sub(r"[ \t]+\n", "\n", t).strip()
        pagines.append((p, t))
    return pagines, {}

# ------------------------------------------------------------------ peca
def fes_peca(dp, fitxa, prova):
    ident = fitxa["id"]
    forma = fitxa.get("forma") or {}
    dest = os.path.join(dp, "text", "obra.md")
    if os.path.exists(dest):
        return "SALTA", "ja te text/obra.md"
    if not forma.get("text_natiu"):
        return "SALTA", "no porta text: cal OCR, transcripcio o descripcio"
    fs = [x["nom"] for x in (fitxa.get("origen") or {}).get("fitxers") or []]
    exts = {os.path.splitext(f)[1].lower() for f in fs}
    if not exts <= {".docx", ".doc", ".pdf"}:
        return "SALTA", "tipus de fitxer no previst: %s" % ", ".join(sorted(exts))
    if prova:
        return "FARIA", "%d fitxer(s) %s" % (len(fs), " ".join(sorted(exts)))
    blocs, parts_info, eines = [], [], set()
    for nom in sorted(fs):
        src = os.path.join(dp, "original", nom)
        ext = os.path.splitext(nom)[1].lower()
        info = {"fitxer": nom}
        if ext == ".pdf":
            pagines, extra = extreu_pdf(src)
            info["metode"] = "pdftotext, pagina per pagina"
            info["pagines_son"] = "les del PDF"
            eines.add("pdftotext")
        else:
            if ext == ".doc":
                with tempfile.TemporaryDirectory() as tmp:
                    conv, eina = doc_a_docx(src, tmp)
                    if conv:
                        pagines, extra = extreu_docx(conv)
                        info["metode"] = "conversio a docx amb %s i lectura del docx" % eina
                        eines.add(eina)
                    else:
                        pla, eina = extreu_doc_pla(src)
                        if pla is None:
                            return "ERROR", "cap eina per llegir .doc (soffice, antiword, catdoc)"
                        pagines, extra = [(1, pla.strip())], {"salts_de_pagina": 0, "notes": 0, "text_notes": ""}
                        info["metode"] = "text pla amb %s (sense titols ni notes marcades)" % eina
                        eines.add(eina)
            else:
                pagines, extra = extreu_docx(src)
                info["metode"] = "lectura directa del docx"
            info["pagines_son"] = ("les de l'ultim cop que es va desar el Word (aproximades)"
                                   if extra.get("salts_de_pagina") else "sense marques: el Word no en porta")
            info["notes_al_peu"] = extra.get("notes", 0)
        per_pag = []
        cos = []
        if len(fs) > 1:
            cos.append("<!-- fitxer: %s -->" % nom)
        for n, t in pagines:
            ll, _ = inv.llengua(t)
            q, m = inv.qualitat(t, ll)
            per_pag.append({"pagina": n, "caracters": m.get("caracters", 0), "mots": m.get("mots", 0),
                            "franja": FRANJA[q], "mesures": m})
            if len(pagines) > 1:
                cos.append("<!-- pag %d -->" % n)
            if t:
                cos.append(t)
        if extra.get("text_notes"):
            cos.append("<!-- notes -->")
            cos.append(extra["text_notes"])
        info["pagines"] = len(pagines)
        info["per_pagina"] = per_pag
        parts_info.append(info)
        blocs.append("\n\n".join(cos))
    text = "\n\n".join(blocs).strip() + "\n"
    ll, det = inv.llengua(text)
    q, m = inv.qualitat(text, ll)
    if m.get("mots", 0) < 40:
        return "ERROR", "el text extret es buit o gairebe (%d mots): no s'escriu res" % m.get("mots", 0)
    ara = datetime.datetime.now()
    with open(dest, "x", encoding="utf-8") as fo:
        fo.write(text)
    franges = {}
    for i in parts_info:
        for p in i["per_pagina"]:
            franges[p["franja"]] = franges.get(p["franja"], 0) + 1
    control = {"id": ident, "guio": VERSIO, "inventari": inv.VERSIO, "data": ara.strftime("%Y-%m-%d %H:%M"),
               "metode": "directa", "eines": {e: versio_eina([e, "-v"] if e == "pdftotext" else [e, "--version"]) for e in sorted(eines)},
               "obra_md": {"sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(), "caracters": len(text), "mots": m.get("mots", 0)},
               "llengua": ll, "llengua_detall": det, "qualitat_global": q, "mesures_globals": m,
               "franges": franges,
               "nota_franges": "Per pagina, amb les mesures de l'inventari: verda = bona, ambre = dubtosa, vermella = dolenta, buida = menys de 40 mots. Llindars provisionals.",
               "parts": parts_info}
    with open(os.path.join(dp, "control", "extraccio.json"), "x", encoding="utf-8") as fo:
        json.dump(control, fo, ensure_ascii=False, indent=1)
    # fitxa: copia de l'anterior i dues linies canviades
    ff = os.path.join(dp, "fitxa.yaml")
    vell = open(ff, encoding="utf-8").read()
    nou = vell
    a1, a2 = "  extraccio: {}\n", 'estat: "rebut"\n'
    if nou.count(a1) != 1 or nou.count(a2) != 1:
        return "AVIS", "text extret, pero la fitxa no te la forma esperada i no s'ha tocat"
    nou = nou.replace(a1, '  extraccio: {metode: "directa", data: %s, guio: "biblioteca_text_v1", mots: %d}\n'
                      % (ara.strftime("%Y-%m-%d"), m.get("mots", 0)))
    nou = nou.replace(a2, 'estat: "text-extret"\n')
    with open(os.path.join(dp, "control", "fitxa_abans_%s.yaml" % ara.strftime("%Y%m%d_%H%M%S")), "x", encoding="utf-8") as fo:
        fo.write(vell)
    tmpf = ff + ".nou"
    with open(tmpf, "x", encoding="utf-8") as fo:
        fo.write(nou)
    os.replace(tmpf, ff)
    marques = sum(i["pagines"] for i in parts_info)
    return "FET", "%s | %d mots | %s | pagines marcades: %d | franges: %s" % (
        "+".join(ll) or "?", m.get("mots", 0), q, marques if marques > len(parts_info) else 0,
        " ".join("%s %d" % kv for kv in sorted(franges.items())))

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--biblioteca")
    ap.add_argument("--nomes", nargs="*")
    ap.add_argument("--prova", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    if a.check:
        print(VERSIO + " | " + inv.VERSIO)
        for e in ("pdfinfo", "pdftotext", "soffice", "libreoffice", "antiword", "catdoc"):
            print("  %-12s %s" % (e, "si" if shutil.which(e) else "NO"))
        if not any(shutil.which(e) for e in ("soffice", "libreoffice", "antiword", "catdoc")):
            print("Avis: cap eina per als .doc antics; aquestes peces donaran ERROR i no s'escriura res.")
        try:
            import yaml
            print("  PyYAML       si")
        except ImportError:
            print("  PyYAML       NO")
        return
    if not a.biblioteca:
        ap.error("cal --biblioteca")
    import yaml
    bib = os.path.abspath(a.biblioteca)
    peces = []
    for fons in sorted(os.listdir(bib)):
        df = os.path.join(bib, fons)
        if not os.path.isdir(df) or fons in ("cataleg_antics", "registre"):
            continue
        for p in sorted(os.listdir(df)):
            ff = os.path.join(df, p, "fitxa.yaml")
            if os.path.isfile(ff):
                f = yaml.safe_load(open(ff, encoding="utf-8"))
                if not a.nomes or any(f["id"].startswith(x) for x in a.nomes):
                    peces.append((os.path.join(df, p), f))
    reg = None
    if not a.prova:
        os.makedirs(os.path.join(bib, "registre"), exist_ok=True)
        reg = open(os.path.join(bib, "registre", "text_%s.log" % datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")), "x", encoding="utf-8")
    compte = {}
    for dp, f in peces:
        try:
            estat, detall = fes_peca(dp, f, a.prova)
        except Exception as e:
            estat, detall = "ERROR", repr(e)
        compte[estat] = compte.get(estat, 0) + 1
        lin = "%-6s %-58s %s" % (estat, f["id"], detall)
        print(lin, flush=True)
        if reg:
            reg.write(lin + "\n")
    fi = "Total: " + " | ".join("%s %d" % kv for kv in sorted(compte.items()))
    print(fi)
    if reg:
        reg.write(fi + "\n"); reg.close()
        print("Per actualitzar el cataleg: biblioteca_entra_v1.py --biblioteca %s --cataleg" % bib)

if __name__ == "__main__":
    main()

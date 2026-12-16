#!/usr/bin/env python3
"""
biblioteca_inventari_v1.py  -  13/12/2026

Inventari d'una carpeta de material i proposta de peces per a la biblioteca.
NO crea la biblioteca, NO mou, NO reanomena ni esborra res: nomes llegeix
la carpeta d'entrada i escriu quatre fitxers a la carpeta de sortida.

  inventari_fitxers.csv    una linia per fitxer, amb totes les mesures
  peces_proposades.md      la llista per llegir i validar
  peces_proposades.yaml    la mateixa llista, per editar i fer servir despres
  inventari_complet.json   tot el detall (mostres de text incloses) per revisar

Us:
  python3 biblioteca_inventari_v1.py ENTRADA SORTIDA [opcions]

Opcions:
  --fons CARPETA=fons ...   nom de fons per a una carpeta d'entrada
  --codis L=llibre ...      lletra inicial del nom del fitxer -> tipus
  --mostra N                pagines que es miren de cada PDF (per defecte 8)
  --empremta                calcula el sha256 de cada fitxer (llegeix-ho tot)
  --ocr-mostra              OCR rapid de 2 pagines de cada escaneig per saber la llengua
  --check                   comprova les eines disponibles i surt

Eines: python3 (nomes biblioteca estandard) i poppler (pdfinfo, pdftotext,
pdfimages). Per als .doc antics: antiword, catdoc o soffice, si n'hi ha.
"""
import sys, os, re, csv, json, zipfile, hashlib, shutil, subprocess, tempfile
import unicodedata, argparse, datetime
from collections import defaultdict, Counter

VERSIO = "biblioteca_inventari_v1 (13/12/2026)"

# ---------------------------------------------------------------- llengues
# Mots funcionals frequents. La llengua es la que en te mes entre els mots
# del text. No es un detector fi: distingeix les llengues de la llista.
MOTS = {
 "ca": "el la els les de del dels i que en un una per amb no es al als mes com o si pero aquest aquesta aixo son hi ha seu seva tambe entre quan molt sobre fins tot ens dels perque ja he va van ser han era cap nomes aquests aquestes dues llur qual on",
 "es": "el la los las de del y que en un una por con no se al mas como o si pero este esta esto son su sus tambien entre cuando muy sobre hasta todo nos porque ya he fue ser han era lo le les sin mujeres sus ha desde donde",
 "en": "the of and to in a is that for it as was with be by on not this are or from at which but have an they their has were been its more one all would there we she her his he when who what can",
 "de": "der die das und in den von zu mit sich des auf fur ist im dem nicht ein eine als auch es an werden aus er hat dass sie nach wird bei einer um am sind noch wie einem uber so zum war haben nur oder aber vor zur bis durch man",
 "fr": "le la les de des du et que en un une pour avec ne pas se au aux plus comme ou si mais ce cette ces sont son sa ses aussi entre quand tres sur tout nous parce il elle ils est dans qui par on ete etre ont",
 "it": "il lo la i gli le di del della dei e che in un una per con non si al alla piu come o se ma questo questa sono suo sua anche tra quando molto su tutto ci perche gia ha fu essere hanno era nel nella degli delle",
 "pt": "o a os as de do da dos das e que em um uma por com nao se ao mais como ou mas este esta isso sao seu sua tambem entre quando muito sobre ate tudo nos porque ja foi ser tem era no na pelo pela",
 "la": "et in est non ad ut cum qui quae quod sed ex de per si aut a ab ac atque enim etiam esse sunt hoc quam se nec autem vel eius quo ne tamen quid pro inter sic",
}
MOTS = {k: set(v.split()) for k, v in MOTS.items()}
# mots que nomes compten per a una llengua (els compartits no decideixen)
EXCLUSIUS = {}
for _l, _s in MOTS.items():
    altres = set().union(*[v for k, v in MOTS.items() if k != _l])
    EXCLUSIUS[_l] = _s - altres

def sense_accents(s):
    return "".join(c for c in unicodedata.normalize("NFD", s)
                   if unicodedata.category(c) != "Mn")

def mots_de(text):
    return re.findall(r"[a-zA-ZÀ-ɏͰ-Ͽἀ-῿]+", text)

def llengua(text):
    """Retorna (llista de llengues ordenada, detall). Fins a 2 llengues."""
    toks = [sense_accents(t.lower()) for t in mots_de(text)]
    if len(toks) < 40:
        return [], {}
    grec = sum(1 for t in mots_de(text) if re.match(r"[Ͱ-Ͽἀ-῿]", t))
    c = Counter()
    for t in toks:
        for l, s in EXCLUSIUS.items():
            if t in s:
                c[l] += 1
    det = {l: round(n / len(toks), 4) for l, n in c.most_common()}
    if grec / len(toks) > 0.05:
        det["grc"] = round(grec / len(toks), 4)
    ordre = sorted(det, key=det.get, reverse=True)
    if not ordre or det[ordre[0]] < 0.02:
        return [], det
    res = [ordre[0]]
    if len(ordre) > 1 and det[ordre[1]] >= 0.35 * det[ordre[0]] and det[ordre[1]] >= 0.02:
        res.append(ordre[1])
    return res, det

def qualitat(text, ll):
    """Mesures simples de qualitat d'un text. Retorna (veredicte, mesures)."""
    nb = [c for c in text if not c.isspace()]
    toks = mots_de(text)
    if len(nb) < 200 or len(toks) < 40:
        return "sense-text", {"caracters": len(nb), "mots": len(toks)}
    p_lletres = sum(1 for c in nb if c.isalpha()) / len(nb)
    low = [sense_accents(t.lower()) for t in toks]
    conj = MOTS.get(ll[0], set()) if ll else set()
    p_func = (sum(1 for t in low if t in conj) / len(low)) if conj else 0.0
    p_curts = sum(1 for t in low if len(t) == 1) / len(low)
    m = {"caracters": len(nb), "mots": len(toks),
         "p_lletres": round(p_lletres, 3), "p_mots_funcionals": round(p_func, 3),
         "p_mots_una_lletra": round(p_curts, 3)}
    if ll and ll[0] == "grc":
        v = "bona" if p_lletres >= 0.85 else "dubtosa"
    elif p_lletres >= 0.80 and p_func >= 0.25 and p_curts <= 0.18:
        v = "bona"
    elif p_lletres >= 0.65 and p_func >= 0.12:
        v = "dubtosa"
    else:
        v = "dolenta"
    return v, m

# ---------------------------------------------------------------- eines
def te(ordre):
    return shutil.which(ordre) is not None

def executa(args, limit=120):
    try:
        r = subprocess.run(args, capture_output=True, timeout=limit)
        return r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        return -9, "", "temps esgotat"
    except FileNotFoundError:
        return -8, "", "eina absent"

def sha256(cami):
    h = hashlib.sha256()
    with open(cami, "rb") as f:
        for tros in iter(lambda: f.read(1 << 20), b""):
            h.update(tros)
    return h.hexdigest()

def pagines_mostra(n, k):
    if n <= k:
        return list(range(1, n + 1))
    # repartides, evitant la primera (sovint coberta) si es pot
    return sorted({max(1, min(n, round(1 + (n - 1) * (i + 0.5) / k))) for i in range(k)})

# ---------------------------------------------------------------- lectors
def llegeix_pdf(cami, k):
    d = {"suport": "pdf", "avisos": []}
    rc, out, err = executa(["pdfinfo", cami])
    if rc != 0:
        d["avisos"].append("pdfinfo ha fallat: " + err.strip()[:120])
        return d, ""
    info = {}
    for lin in out.splitlines():
        if ":" in lin:
            a, b = lin.split(":", 1)
            info[a.strip()] = b.strip()
    n = int(info.get("Pages", "0") or 0)
    d["pagines"] = n
    d["pdf_titol"] = info.get("Title", "")
    d["pdf_autor"] = info.get("Author", "")
    d["pdf_productor"] = (info.get("Creator", "") + " / " + info.get("Producer", "")).strip(" /")
    d["pdf_xifrat"] = info.get("Encrypted", "no")
    amplada_pt = 0.0
    m = re.match(r"([\d.]+) x ([\d.]+) pts", info.get("Page size", ""))
    if m:
        amplada_pt = float(m.group(1))
    mostra = pagines_mostra(n, k)
    d["pagines_mirades"] = mostra
    per_pag, textos = [], []
    for p in mostra:
        rc, t, _ = executa(["pdftotext", "-f", str(p), "-l", str(p), cami, "-"])
        car = len([c for c in t if not c.isspace()])
        rc2, li, _ = executa(["pdfimages", "-list", "-f", str(p), "-l", str(p), cami])
        imatge_pagina = False
        nimg = 0
        for lin in li.splitlines()[2:]:
            c = lin.split()
            if len(c) >= 14 and c[2] in ("image", "mask", "smask", "stencil"):
                nimg += 1
                try:
                    w, ppi = int(c[3]), float(c[12])
                    if ppi > 0 and amplada_pt > 0 and (w / ppi * 72) >= 0.7 * amplada_pt:
                        imatge_pagina = True
                except ValueError:
                    pass
        per_pag.append({"pagina": p, "caracters": car, "imatges": nimg,
                        "imatge_de_pagina": imatge_pagina})
        textos.append(t)
    d["per_pagina"] = per_pag
    np_ = len(per_pag) or 1
    p_text = sum(1 for x in per_pag if x["caracters"] >= 200) / np_
    p_img = sum(1 for x in per_pag if x["imatge_de_pagina"]) / np_
    d["p_pagines_amb_text"] = round(p_text, 2)
    d["p_pagines_imatge"] = round(p_img, 2)
    if p_img >= 0.7 and p_text < 0.3:
        d["suport"] = "escaneig"
    elif p_img >= 0.7 and p_text >= 0.7:
        d["suport"] = "escaneig-amb-capa-de-text"
    elif p_text >= 0.7:
        d["suport"] = "pdf-amb-text"
    elif p_text < 0.3:
        d["suport"] = "pdf-sense-text"
    else:
        d["suport"] = "pdf-mixt"
    return d, "\n".join(textos)

def text_xml(xml):
    xml = re.sub(r"</w:p>", "\n", xml)
    xml = re.sub(r"<w:tab/>|<w:br[^>]*/>", " ", xml)
    t = re.sub(r"<[^>]+>", "", xml)
    for a, b in (("&amp;", "&"), ("&lt;", "<"), ("&gt;", ">"), ("&quot;", '"'), ("&apos;", "'")):
        t = t.replace(a, b)
    return t

def llegeix_docx(cami):
    d = {"suport": "word", "avisos": []}
    try:
        with zipfile.ZipFile(cami) as z:
            noms = z.namelist()
            t = text_xml(z.read("word/document.xml").decode("utf-8", "replace"))
            for nom in noms:
                if re.match(r"word/(footnotes|endnotes)\.xml", nom):
                    t += "\n" + text_xml(z.read(nom).decode("utf-8", "replace"))
            d["imatges_incrustades"] = sum(1 for x in noms if x.startswith("word/media/"))
            if "docProps/core.xml" in noms:
                core = z.read("docProps/core.xml").decode("utf-8", "replace")
                for camp, clau in (("dc:title", "doc_titol"), ("dc:creator", "doc_autor")):
                    m = re.search(r"<%s>(.*?)</%s>" % (camp, camp), core, re.S)
                    if m:
                        d[clau] = m.group(1).strip()
            if "docProps/app.xml" in noms:
                app = z.read("docProps/app.xml").decode("utf-8", "replace")
                m = re.search(r"<Pages>(\d+)</Pages>", app)
                if m:
                    d["pagines_segons_word"] = int(m.group(1))   # no fiable: no es fa servir per sumar
    except Exception as e:
        d["avisos"].append("no s'ha pogut obrir com a docx: %s" % e)
        return d, ""
    return d, t

def llegeix_doc(cami):
    d = {"suport": "word-antic", "avisos": []}
    for eina in ("antiword", "catdoc"):
        if te(eina):
            rc, t, _ = executa([eina, cami])
            if rc == 0 and t.strip():
                d["convertit_amb"] = eina
                return d, t
    for eina in ("soffice", "libreoffice"):
        if te(eina):
            with tempfile.TemporaryDirectory() as tmp:
                rc, _, err = executa([eina, "--headless", "--convert-to", "txt:Text (encoded):UTF8",
                                      "--outdir", tmp, cami], limit=300)
                fs = [f for f in os.listdir(tmp) if f.endswith(".txt")]
                if fs:
                    d["convertit_amb"] = eina
                    return d, open(os.path.join(tmp, fs[0]), encoding="utf-8", errors="replace").read()
            d["avisos"].append("la conversio amb %s ha fallat" % eina)
            break
    else:
        d["avisos"].append("cap eina per llegir .doc (antiword, catdoc, soffice)")
    return d, ""

def llegeix_imatge(cami):
    d = {"suport": "imatge", "avisos": []}
    rc, out, _ = executa(["file", "-b", cami])
    m = re.search(r"(\d{2,5}) ?x ?(\d{2,5})", out)
    if m:
        d["mida_px"] = "%sx%s" % (m.group(1), m.group(2))
    return d, ""

def llegeix_av(cami, suport):
    d = {"suport": suport, "avisos": []}
    if te("ffprobe"):
        rc, out, _ = executa(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                              "-of", "csv=p=0", cami])
        try:
            d["durada_s"] = round(float(out.strip()))
        except ValueError:
            pass
    return d, ""

LLENGUES_TESS = ["cat", "spa", "eng", "deu", "fra", "ita", "por", "lat", "grc"]

def models_tesseract():
    if not te("tesseract"):
        return []
    rc, out, _ = executa(["tesseract", "--list-langs"])
    tinc = set(out.split())
    return [l for l in LLENGUES_TESS if l in tinc]

def ocr_de_mostra(cami, pagines, models):
    """OCR rapid de fins a 2 pagines, nomes per saber la llengua. No es l'OCR de l'obra."""
    if not models or not te("pdftoppm"):
        return ""
    tria = pagines[len(pagines) // 3: len(pagines) // 3 + 2] or pagines[:2]
    text = ""
    with tempfile.TemporaryDirectory() as tmp:
        for p in tria:
            base = os.path.join(tmp, "p%d" % p)
            executa(["pdftoppm", "-f", str(p), "-l", str(p), "-r", "150", "-gray", "-png", "-singlefile", cami, base])
            if os.path.exists(base + ".png"):
                rc, t, _ = executa(["tesseract", base + ".png", "-", "-l", "+".join(models)], limit=180)
                text += t + "\n"
    return text

EXT_IMATGE = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".gif", ".webp", ".bmp"}
EXT_VIDEO = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"}
EXT_AUDIO = {".mp3", ".wav", ".m4a", ".flac", ".ogg", ".opus"}
EXT_TEXT = {".txt", ".md", ".html", ".htm", ".rtf"}

def analitza(cami, rel, args):
    ext = os.path.splitext(cami)[1].lower()
    st = os.stat(cami)
    f = {"cami": rel, "nom": os.path.basename(cami), "extensio": ext,
         "bytes": st.st_size,
         "modificat": datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d")}
    text = ""
    if ext == ".pdf":
        d, text = llegeix_pdf(cami, args.mostra)
    elif ext == ".docx":
        d, text = llegeix_docx(cami)
    elif ext == ".doc":
        d, text = llegeix_doc(cami)
    elif ext in EXT_TEXT:
        d = {"suport": "text", "avisos": []}
        text = open(cami, encoding="utf-8", errors="replace").read()
        if ext in (".html", ".htm"):
            text = re.sub(r"<[^>]+>", " ", text)
    elif ext in EXT_IMATGE:
        d, text = llegeix_imatge(cami)
    elif ext in EXT_VIDEO:
        d, text = llegeix_av(cami, "video")
    elif ext in EXT_AUDIO:
        d, text = llegeix_av(cami, "audio")
    else:
        d = {"suport": "altres", "avisos": ["tipus de fitxer no previst"]}
    f.update(d)
    if args.ocr_mostra and f.get("suport") in ("escaneig", "pdf-sense-text") and f.get("pagines_mirades"):
        t_ocr = ocr_de_mostra(cami, f["pagines_mirades"], args._models)
        ll_ocr, det_ocr = llengua(t_ocr)
        f["llengua_per_ocr_de_mostra"] = ll_ocr
        f["ocr_de_mostra"] = {"models": args._models, "detall": det_ocr,
                              "text": re.sub(r"\s+", " ", t_ocr).strip()[:400]}
    ll, det = llengua(text)
    q, mq = qualitat(text, ll)
    if not ll and f.get("llengua_per_ocr_de_mostra"):
        ll = f["llengua_per_ocr_de_mostra"]
        f["llengua_origen"] = "ocr de mostra"
    f["llengues"] = ll
    f["llengua_detall"] = det
    f["qualitat_text"] = q
    f["qualitat_mesures"] = mq
    f["mots"] = mq.get("mots", 0)
    f["mots_son_de_mostra"] = (ext == ".pdf" and f.get("pagines", 0) > len(f.get("pagines_mirades", [])))
    f["mots_estimats"] = f["mots"]
    if ext == ".pdf" and f.get("pagines_mirades"):
        f["mots_estimats"] = round(f["mots"] / len(f["pagines_mirades"]) * f.get("pagines", 0))
    f["text_natiu"] = q in ("bona", "dubtosa")
    f["mostra_text"] = re.sub(r"\s+", " ", text).strip()[:600]
    if args.empremta:
        f["sha256"] = sha256(cami)
    # que cal fer
    s = f["suport"]
    if s in ("escaneig", "pdf-sense-text"):
        f["cal"] = "ocr"
    elif s == "imatge":
        f["cal"] = "ocr-o-descripcio"
    elif s in ("video", "audio"):
        f["cal"] = "transcripcio"
    elif s == "altres":
        f["cal"] = "revisar"
    elif q == "sense-text" and f.get("imatges_incrustades"):
        f["cal"] = "ocr de les imatges incrustades (%d)" % f["imatges_incrustades"]
    elif q == "sense-text":
        f["cal"] = "revisar (sense text)"
    elif s in ("escaneig-amb-capa-de-text", "pdf-mixt") or (q == "dolenta" and s.startswith("pdf")):
        f["cal"] = "comprovar-text (potser ocr)"
    elif q == "dolenta":
        f["cal"] = "comprovar-text"
    elif q == "dubtosa":
        f["cal"] = "comprovar-text"
    else:
        f["cal"] = "res (text directe)"
    return f

# ---------------------------------------------------------------- peces
def slug(s, maxim=48):
    s = sense_accents(s.lower())
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    if len(s) > maxim:
        s = s[:maxim].rsplit("-", 1)[0]
    return s or "sense-nom"

RE_ANY = re.compile(r"(?<!\d)(1[5-9]\d\d|20\d\d)(?!\d)")
RE_PART = re.compile(r"^(.*?)[ _\-.]*(\d{1,4})$")
RE_PARAULES = re.compile(r"\(\s*([\d.,]+)\s*p\s*\)")

def llegeix_nom(arrel_nom):
    """Del nom d'un fitxer (sense extensio): codi, any, titol net, classificacio."""
    nom = arrel_nom.strip()
    cls = []
    codi = ""
    m = re.match(r"^([A-Z])\s+(?=['‘’´`])", nom)
    if m:
        codi = m.group(1)
        cls.append(codi)
        nom = nom[m.end():]
    if re.search(r"\btractat\b", nom):
        cls.append("tractat")
        nom = re.sub(r"[-´ ]*\btractat\b", " ", nom)
    m = RE_PARAULES.search(nom)
    if m:
        cls.append("(%s p)" % m.group(1))
        nom = RE_PARAULES.sub(" ", nom)
    anys = RE_ANY.findall(nom)
    any_ = anys[0] if anys else "sd"
    if anys:
        nom = RE_ANY.sub(" ", nom, count=1)
    titol = re.sub(r"\s+", " ", re.sub(r"[_]+", " ", nom)).strip(" -.,")
    return codi, any_, titol, " · ".join(cls)

def proposa_peces(fitxers, args):
    # 1) agrupacio: mateixa carpeta de primer nivell + mateix nom base
    grups = defaultdict(list)
    for f in fitxers:
        cami = f["cami"]
        parts = cami.split("/")
        dalt = parts[0] if len(parts) > 1 else ""
        arrel = os.path.splitext(f["nom"])[0]
        m = RE_PART.match(arrel)
        base = arrel
        if m and len(m.group(1)) >= 4 and not RE_ANY.fullmatch(m.group(2)):
            base = m.group(1)
            f["_part"] = int(m.group(2))
        on = dalt if "_part" in f else os.path.dirname(cami)
        grups[(on, sense_accents(base.lower()).strip(" _-."))].append(f)
    # un "base" numerat amb un sol fitxer i sense germans torna al nom sencer
    peces = []
    for (dalt, base), fs in grups.items():
        numerats = [f for f in fs if "_part" in f]
        if len(numerats) == 1 and len(fs) == 1:
            fs[0].pop("_part")
        peces.append({"fitxers": sorted(fs, key=lambda x: x["cami"])})
    # 2) conjunts d'imatges: 4 o mes imatges soltes a la mateixa carpeta
    per_dir = defaultdict(list)
    for p in peces:
        if len(p["fitxers"]) == 1 and p["fitxers"][0]["suport"] == "imatge":
            per_dir[os.path.dirname(p["fitxers"][0]["cami"])].append(p)
    for d, ps in per_dir.items():
        if len(ps) >= 4:
            nova = {"fitxers": sorted([p["fitxers"][0] for p in ps], key=lambda x: x["cami"]),
                    "_conjunt_imatges": os.path.basename(d)}
            peces = [p for p in peces if p not in ps] + [nova]
    # 3) fitxa proposada
    mapa_fons = dict(x.split("=", 1) for x in (args.fons or []))
    mapa_codis = dict(x.split("=", 1) for x in (args.codis or []))
    res = []
    for p in peces:
        fs = p["fitxers"]
        dirs = [os.path.dirname(f["cami"]) for f in fs]
        comu = os.path.commonpath(dirs) if all(dirs) else ""
        fons = ""
        for tros in reversed(comu.split("/")):          # la carpeta mes propera que tingui nom de fons
            if tros in mapa_fons:
                fons = mapa_fons[tros]
                break
        if not fons:
            fons = slug(comu.split("/")[-1] if comu else "sense-fons", 24) + " ?"
        if "_conjunt_imatges" in p:
            arrel = p["_conjunt_imatges"]
        elif len(fs) > 1 and any("_part" in f for f in fs):
            arrel = RE_PART.match(os.path.splitext(fs[0]["nom"])[0]).group(1)
        else:
            arrel = os.path.splitext(fs[0]["nom"])[0]
        codi, any_, titol, cls = llegeix_nom(arrel)
        avisos = []
        exts = sorted({f["extensio"] for f in fs})
        if len(fs) > 1 and not any("_part" in f for f in fs) and "_conjunt_imatges" not in p:
            avisos.append("mateix nom en diversos formats (%s): cal triar quin és l'original" % ", ".join(exts))
        ll = Counter()
        for f in fs:
            for i, l in enumerate(f["llengues"]):
                ll[l] += 2 - i
        cal = Counter(f["cal"] for f in fs)
        pag = sum(f.get("pagines", 0) or 0 for f in fs)
        pag_ocr = sum(f.get("pagines", 0) or 0 for f in fs if f["cal"] == "ocr")
        mots = sum(f.get("mots_estimats", 0) for f in fs)
        mots_estimats = any(f["mots_son_de_mostra"] and f["mots"] for f in fs)
        if 0 < mots < 300 and not pag_ocr:
            avisos.append("text molt curt (%d mots): potser és un índex o una nota i no corpus" % mots)
        for f in fs:
            for a in f.get("avisos", []):
                avisos.append("%s: %s" % (f["nom"], a))
        res.append({
            "id_proposat": "%s/%s-%s" % (fons.replace(" ?", ""), any_, slug(titol)),
            "fons": fons, "any": any_, "titol_del_nom": titol,
            "tipus": mapa_codis.get(codi, ""), "classificacio_origen": cls,
            "llengues": [l for l, _ in ll.most_common(2)],
            "suports": sorted({f["suport"] for f in fs}),
            "fitxers": len(fs), "pagines": pag, "pagines_per_ocr": pag_ocr,
            "mots": mots, "mots_estimats": mots_estimats, "bytes": sum(f["bytes"] for f in fs),
            "cal": "; ".join("%s (%d)" % (k, v) if len(fs) > 1 else k for k, v in cal.most_common()),
            "avisos": avisos, "decisio": "?",
            "llista_fitxers": [f["cami"] for f in fs],
        })
    # 4) possibles duplicats: un PDF sol amb tantes pagines com una peca de diverses parts
    for a in res:
        if a["fitxers"] == 1 and a["pagines"] > 0:
            for b in res:
                if (b is not a and b["fitxers"] > 1 and b["pagines"] == a["pagines"] and b["fons"] == a["fons"]
                        and a["pagines"] >= 10 and "pdf" in " ".join(b["suports"] + ["pdf" if x.endswith(".pdf") else "" for x in b["llista_fitxers"]])):
                    a["avisos"].append("té les mateixes pàgines (%d) que la suma de %s: probablement el mateix contingut"
                                       % (a["pagines"], b["id_proposat"]))
    ids = Counter(r["id_proposat"] for r in res)
    for r in res:
        if ids[r["id_proposat"]] > 1:
            r["avisos"].append("identificador repetit: cal distingir-lo a mà")
    return sorted(res, key=lambda r: (r["fons"], r["any"], r["id_proposat"]))

# ---------------------------------------------------------------- sortida
def mida(b):
    return "%.1f MB" % (b / 1048576) if b >= 1048576 else "%d KB" % round(b / 1024)

def yaml_text(v):
    return '"' + str(v).replace("\\", "\\\\").replace('"', '\\"') + '"'

def escriu(sortida, fitxers, peces, args, entrada, eines):
    os.makedirs(sortida, exist_ok=True)
    for nom in ("inventari_fitxers.csv", "peces_proposades.md", "peces_proposades.yaml", "inventari_complet.json"):
        if os.path.exists(os.path.join(sortida, nom)):
            sys.exit("ATURAT: %s ja existeix a %s. No se sobreescriu: tria una altra carpeta de sortida." % (nom, sortida))
    ara = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    cols = ["cami", "extensio", "bytes", "modificat", "suport", "pagines", "p_pagines_amb_text",
            "p_pagines_imatge", "llengues", "qualitat_text", "mots", "mots_son_de_mostra", "mots_estimats", "cal", "sha256", "avisos"]
    with open(os.path.join(sortida, "inventari_fitxers.csv"), "w", newline="", encoding="utf-8") as fo:
        w = csv.writer(fo)
        w.writerow(cols)
        for f in fitxers:
            w.writerow(["+".join(f[c]) if c == "llengues" else " | ".join(f.get(c, [])) if c == "avisos"
                        else f.get(c, "") for c in cols])
    net = [{k: v for k, v in f.items() if not k.startswith("_")} for f in fitxers]
    json.dump({"versio": VERSIO, "data": ara, "entrada": entrada, "opcions": vars(args), "eines": eines,
               "fitxers": net, "peces": peces},
              open(os.path.join(sortida, "inventari_complet.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    with open(os.path.join(sortida, "peces_proposades.yaml"), "w", encoding="utf-8") as fo:
        fo.write("# Peces proposades per %s, %s\n# Entrada: %s\n" % (VERSIO, ara, entrada))
        fo.write("# decisio: entra | no-entra | ?    Es poden corregir id, fons, any, titol, tipus i llengues.\n\n")
        for p in peces:
            fo.write("- id: %s\n" % p["id_proposat"])
            fo.write("  decisio: %s\n" % yaml_text(p["decisio"]))
            fo.write("  fons: %s\n  any: %s\n" % (yaml_text(p["fons"]), yaml_text(p["any"])))
            fo.write("  titol: %s\n  tipus: %s\n" % (yaml_text(p["titol_del_nom"]), yaml_text(p["tipus"])))
            fo.write("  llengues: [%s]\n" % ", ".join(p["llengues"]))
            fo.write("  classificacio_origen: %s\n" % yaml_text(p["classificacio_origen"]))
            fo.write("  cal: %s\n" % yaml_text(p["cal"]))
            fo.write("  fitxers:\n")
            for c in p["llista_fitxers"]:
                fo.write("    - %s\n" % yaml_text(c))
            fo.write("\n")
    with open(os.path.join(sortida, "peces_proposades.md"), "w", encoding="utf-8") as fo:
        fo.write("# INVENTARI I PECES PROPOSADES\n\n")
        fo.write("*%s · %s · entrada: `%s` · %d fitxers, %s · %d peces proposades. "
                 "De cada PDF s'han mirat fins a %d pàgines repartides (els mots amb \u2248 són una estimació a partir d'aquesta mostra); "
                 "la resta de fitxers s'han llegit sencers. La llengua dels escaneigs%s*\n\n"
                 % (VERSIO, ara, entrada, len(fitxers), mida(sum(f["bytes"] for f in fitxers)), len(peces), args.mostra,
                    (" surt d'un OCR ràpid de 2 pàgines amb els models %s." % "+".join(args._models)) if args.ocr_mostra
                    else " no s'ha mirat (opció --ocr-mostra)."))
        fo.write("## RESUM\n\n| Fons | Peces | Fitxers | Mida | Pàgines | Pàgines per OCR | Mots de text directe (≈ si hi ha estimacions) |\n|---|---|---|---|---|---|---|\n")
        perf = defaultdict(list)
        for p in peces:
            perf[p["fons"]].append(p)
        for fons, ps in perf.items():
            fo.write("| %s | %d | %d | %s | %d | %d | %s |\n" % (
                fons, len(ps), sum(p["fitxers"] for p in ps), mida(sum(p["bytes"] for p in ps)),
                sum(p["pagines"] for p in ps), sum(p["pagines_per_ocr"] for p in ps),
                format(sum(p["mots"] for p in ps), ",d").replace(",", ".")))
        ocr = defaultdict(int)
        for f in fitxers:
            if f["cal"] == "ocr":
                ocr["+".join(f["llengues"]) or "no detectada"] += f.get("pagines", 0) or 0
        if ocr:
            fo.write("\nPàgines per OCR segons la llengua detectada: " +
                     "; ".join("%s: %d" % kv for kv in ocr.items()) + ".\n")
        for fons, ps in perf.items():
            fo.write("\n## FONS: %s\n\n" % fons.upper())
            fo.write("| # | Identificador proposat | Tipus | Llengua | Suport | Fitxers | Pàg. | Mots | Què cal |\n|---|---|---|---|---|---|---|---|---|\n")
            for i, p in enumerate(ps, 1):
                fo.write("| %d | `%s` | %s | %s | %s | %d | %s | %s | %s |\n" % (
                    i, p["id_proposat"], p["tipus"] or "", "+".join(p["llengues"]) or "?",
                    ", ".join(p["suports"]), p["fitxers"], p["pagines"] or "",
                    (("\u2248 " if p["mots_estimats"] else "") + format(p["mots"], ",d").replace(",", ".")) if p["mots"] else "", p["cal"]))
            fo.write("\n")
            for i, p in enumerate(ps, 1):
                fo.write("**%d. `%s`**" % (i, p["id_proposat"]))
                if p["classificacio_origen"]:
                    fo.write(" · classificació d'origen: %s" % p["classificacio_origen"])
                fo.write("\n\n")
                ll = p["llista_fitxers"]
                if len(ll) <= 6:
                    for c in ll:
                        fo.write("- `%s`\n" % c)
                else:
                    fo.write("- `%s`\n- … (%d fitxers) …\n- `%s`\n" % (ll[0], len(ll), ll[-1]))
                for a in p["avisos"]:
                    fo.write("- AVÍS: %s\n" % a)
                fo.write("\n")

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("entrada", nargs="?")
    ap.add_argument("sortida", nargs="?")
    ap.add_argument("--fons", nargs="*")
    ap.add_argument("--codis", nargs="*")
    ap.add_argument("--mostra", type=int, default=8)
    ap.add_argument("--empremta", action="store_true")
    ap.add_argument("--ocr-mostra", action="store_true",
                    help="OCR rapid de 2 pagines dels escaneigs, nomes per saber-ne la llengua")
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    eines = {e: te(e) for e in ("pdfinfo", "pdftotext", "pdfimages", "file", "antiword", "catdoc",
                                "soffice", "libreoffice", "ffprobe", "tesseract")}
    args._models = models_tesseract()
    if args.check:
        print(VERSIO)
        print("  models de Tesseract: " + (" ".join(args._models) or "cap"))
        for e, v in eines.items():
            print("  %-12s %s" % (e, "si" if v else "NO"))
        falta = [e for e in ("pdfinfo", "pdftotext", "pdfimages") if not eines[e]]
        print("FALTA (imprescindible): " + ", ".join(falta) if falta else "Imprescindibles: correcte.")
        if not any(eines[e] for e in ("antiword", "catdoc", "soffice", "libreoffice")):
            print("Avis: cap eina per als .doc antics; es marcaran com a no llegits.")
        return
    if not args.entrada or not args.sortida:
        ap.error("calen ENTRADA i SORTIDA")
    entrada = os.path.abspath(args.entrada)
    sortida = os.path.abspath(args.sortida)
    if sortida.startswith(entrada + os.sep) or sortida == entrada:
        sys.exit("ATURAT: la sortida no pot ser dins de l'entrada.")
    for e in ("pdfinfo", "pdftotext", "pdfimages"):
        if not eines[e]:
            sys.exit("ATURAT: falta %s (poppler)." % e)
    camins = []
    for arrel, dirs, noms in os.walk(entrada):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        for n in sorted(noms):
            if n.startswith(".") or n.startswith("~$"):
                continue
            camins.append(os.path.join(arrel, n))
    fitxers = []
    for i, c in enumerate(camins, 1):
        rel = os.path.relpath(c, entrada).replace(os.sep, "/")
        print("[%3d/%d] %s" % (i, len(camins), rel), flush=True)
        try:
            fitxers.append(analitza(c, rel, args))
        except Exception as e:
            fitxers.append({"cami": rel, "nom": os.path.basename(c), "extensio": os.path.splitext(c)[1].lower(),
                            "bytes": os.path.getsize(c), "suport": "error", "llengues": [], "qualitat_text": "error",
                            "mots": 0, "mots_son_de_mostra": False, "cal": "revisar",
                            "avisos": ["error en llegir-lo: %r" % e]})
    peces = proposa_peces(fitxers, args)
    escriu(sortida, fitxers, peces, args, entrada, eines)
    print("\n%d fitxers, %d peces proposades. Sortida: %s" % (len(fitxers), len(peces), sortida))

if __name__ == "__main__":
    main()

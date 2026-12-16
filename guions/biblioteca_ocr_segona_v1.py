#!/usr/bin/env python3
"""
biblioteca_ocr_segona_v1.py  -  15/12/2026

Segona lectura i tancament definitiu d'una peca passada per biblioteca_ocr_v2.

1. Torna a mirar cada pagina desada i hi busca senyals de fallada del lector:
   resposta que no es transcripcio, resposta tallada, bucle.
2. Les pagines amb senyals (i les que s'indiquin amb --tambe) es tornen a llegir
   amb el mateix model, pero en tres franges a mes resolucio i amb una instruccio
   que diu que no reprodueixi les linies de punts dels sumaris. Es desa a
   control/ocr2/pNNNN.json. La primera lectura no es toca.
3. Tria el text de cada pagina:
     primera lectura     si no te senyals de fallada
     segona lectura      si la primera en te i la segona no
     control (Tesseract) si totes dues fallen i el control hi llegeix 40 mots o mes
     cap                 si totes dues fallen i el control no hi llegeix res (imatges)
   A les pagines de --tambe es queda la lectura que coincideix mes amb el control.
4. Normalitza la s llarga a les pagines on el lector n'ha posat 5 o mes.
5. Escriu un text/obra.md nou. L'anterior es mou a text/antics/. Escriu resum i
   discrepancies nous a control/, amb la data al nom; els anteriors hi queden.

Franges finals: verda / ambre / revisar segons la coincidencia amb el control.
Una diferencia en el nombre de mots ja no exclou la pagina: la marca per revisar.

Us:
  python3 biblioteca_ocr_segona_v1.py --peca ID --llengues ca [--tambe 4 5] --prova
  python3 biblioteca_ocr_segona_v1.py --peca ID --llengues ca [--tambe 4 5]
"""
import sys, os, re, json, glob, time, tempfile, argparse, datetime, hashlib, base64, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import biblioteca_ocr_prova_v1 as pr
import biblioteca_ocr_v2 as o
import biblioteca_inventari_v1 as inv

VERSIO = "biblioteca_ocr_segona_v1 (15/12/2026)"
PROMPT2 = ("Transcriu tot el text d'aquest fragment de pagina exactament com hi es, en l'ordre de lectura, "
           "incloses les notes al peu i les crides de nota. No tradueixis, no corregeixis i no afegeixis cap "
           "comentari ni explicacio. Si hi ha linies de punts entre un titol i un numero de pagina, no les "
           "reprodueixis: escriu el titol, un espai i el numero. Si el fragment no conte text, respon nomes: "
           "[SENSE TEXT]. Retorna nomes el text.")
RE_INICI = re.compile(r"^\W*(I need|I will|I'll|I can|I cannot|I can't|I am|I'm|Here is|Here's|Here are|The image|This image|"
                      r"The page|This page|The user|Sure|Okay|Let me|To transcribe)", re.I)
RE_ANGLES = re.compile(r"\b(transcrib\w*|the (provided |given )?image|the user'?s? request|there is no text|no text can|"
                       r"photograph of|I (need to|will|cannot|can't) )", re.I)

def senyals(text, finish, esperades):
    s = []
    if finish == "length":
        s.append("tallada")
    if RE_INICI.match(text) or ("en" not in esperades and RE_ANGLES.search(text)):
        s.append("meta")
    linies = [l.strip() for l in text.splitlines() if len(l.strip()) > 8]
    if linies and collections.Counter(linies).most_common(1)[0][1] >= 6:
        s.append("bucle")
    if re.search(r"(\.\s?){120,}", text):
        s.append("bucle")
    return sorted(set(s))

def demana(imatge, prompt):
    b64 = base64.b64encode(open(imatge, "rb").read()).decode()
    cos = {"messages": [{"role": "user", "content": [
               {"type": "image_url", "image_url": {"url": "data:image/png;base64," + b64}},
               {"type": "text", "text": prompt}]}],
           "temperature": 0, "max_tokens": 3000, "chat_template_kwargs": {"enable_thinking": False}}
    t0 = time.time()
    try:
        r = pr.http_json("http://127.0.0.1:%d/v1/chat/completions" % pr.PORT, cos)
    except Exception as e:
        return "", {"error": repr(e), "segons": round(time.time() - t0, 2)}
    ch = r["choices"][0]; msg = ch.get("message", {})
    return msg.get("content") or "", {"segons": round(time.time() - t0, 2), "finish_reason": ch.get("finish_reason"),
                                       "usage": r.get("usage"), "reasoning_content": msg.get("reasoning_content"),
                                       "resposta": msg.get("content")}

def segona_lectura(dp, reg, srv):
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = None
    src = os.path.join(dp, "original", reg["fitxer"])
    with tempfile.TemporaryDirectory() as tmp:
        base = os.path.join(tmp, "p")
        pr.executa(["pdftoppm", "-f", str(reg["pagina_del_fitxer"]), "-l", str(reg["pagina_del_fitxer"]),
                    "-r", str(reg.get("ppi", 300)), "-gray", "-png", "-singlefile", src, base])
        im = Image.open(base + ".png").convert("L")
        files = list(im.resize((1, im.height), Image.BOX).tobytes())
        talls = []
        for fr in (1 / 3, 2 / 3):
            c = int(im.height * fr); marge = int(im.height * 0.06)
            talls.append(max(range(c - marge, c + marge), key=lambda y: sum(files[max(0, y - 3):y + 4])))
        vores = [0] + talls + [im.height]
        textos, crides = [], []
        for i in range(3):
            b = im.crop((0, vores[i], im.width, vores[i + 1]))
            k = min(1.0, 2400 / max(b.size))
            if k < 1:
                b = b.resize((round(b.width * k), round(b.height * k)), Image.LANCZOS)
            fb = "%s_f%d.png" % (base, i + 1)
            b.save(fb)
            if not srv.engega():
                return None
            t, m = demana(fb, PROMPT2)
            m["franja_px"] = [vores[i], vores[i + 1]]; m["mida_enviada_px"] = list(b.size)
            crides.append(m)
            textos.append("" if re.fullmatch(r"\W*SENSE TEXT\W*", t.strip(), re.I) else t.strip())
    if any("error" in c for c in crides):
        return None
    text = "\n".join(x for x in textos if x)
    fin = "length" if any(c.get("finish_reason") == "length" for c in crides) else "stop"
    coin, dis = o.compara(text, reg["control"]["text"])
    return {"pagina": reg["pagina"], "fitxer": reg["fitxer"], "pagina_del_fitxer": reg["pagina_del_fitxer"],
            "guio": VERSIO, "instruccio": PROMPT2, "talls_px": talls, "crides": crides, "text": text,
            "finish": fin, "mots_lector": len(o.toks(text)), "coincidencia": coin, "discrepancies": dis,
            "segons": round(sum(c.get("segons", 0) for c in crides), 1)}

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--peca", required=True)
    ap.add_argument("--llengues", nargs="+", required=True)
    ap.add_argument("--tambe", nargs="*", type=int, default=[])
    ap.add_argument("--prova", action="store_true")
    ap.add_argument("--biblioteca", default="/dades/biblioteca"); ap.add_argument("--llama-server"); ap.add_argument("--models")
    a = ap.parse_args()
    pr.LLAMA = a.llama_server or pr.LLAMA; pr.MODELS = a.models or pr.MODELS
    dp = os.path.join(a.biblioteca, a.peca)
    dc = os.path.join(dp, "control")
    fs = sorted(glob.glob(os.path.join(dc, "ocr", "p*.json")))
    regs = [json.load(open(f, encoding="utf-8")) for f in fs]
    if not regs or not os.path.exists(os.path.join(dp, "text", "obra.md")):
        sys.exit("ATURAT: la peca no te la primera lectura tancada.")
    # 1) senyals de la primera lectura
    cand = []
    for r in regs:
        if "lector" not in r:
            r["_s1"] = []; continue                      # sense text: no va passar pel lector
        r["_s1"] = senyals(r.get("text") or "", (r.get("lector") or {}).get("finish_reason"), a.llengues)
        if r["_s1"] or r["pagina"] in a.tambe:
            cand.append(r)
    print("%s | %s | %d pagines | per tornar a llegir: %d" % (VERSIO, a.peca, len(regs), len(cand)))
    for r in cand:
        print("  p%04d %-16s %s" % (r["pagina"], ",".join(r["_s1"]) or "(demanada)", re.sub(r"\s+", " ", r.get("text") or "")[:80]))
    if a.prova:
        print("PROVA: no s'ha fet ni escrit res.")
        return
    # 2) segona lectura
    d2 = os.path.join(dc, "ocr2")
    os.makedirs(d2, exist_ok=True)
    dreg = os.path.join(a.biblioteca, "registre"); os.makedirs(dreg, exist_ok=True)
    srv = o.Servidor(dreg)
    try:
        for r in cand:
            f2 = os.path.join(d2, "p%04d.json" % r["pagina"])
            if not os.path.exists(f2):
                s = segona_lectura(dp, r, srv)
                if s is None:
                    sys.exit("ATURAT: el lector ha fallat a la pagina %d. Res tancat; es pot tornar a engegar." % r["pagina"])
                with open(f2, "x", encoding="utf-8") as fo:
                    json.dump(s, fo, ensure_ascii=False, indent=1)
            r["_2"] = json.load(open(f2, encoding="utf-8"))
            r["_s2"] = senyals(r["_2"]["text"], r["_2"]["finish"], a.llengues)
            print("  p%04d segona lectura: %d mots, coincidencia %s, senyals: %s" % (
                r["pagina"], r["_2"]["mots_lector"], r["_2"]["coincidencia"], ",".join(r["_s2"]) or "cap"), flush=True)
    finally:
        srv.atura()
    # 3) tria i franja de cada pagina
    cos, actual, per_pag, disc = [], None, [], []
    for r in regs:
        mc = r["control"]["mots"]
        if "lector" not in r:
            text, origen, coin, dis = "", "sense text", None, []
        elif not r["_s1"] and "_2" not in r:
            text, origen, coin, dis = r.get("text") or "", "primera lectura", r.get("coincidencia"), r.get("discrepancies", [])
        elif not r["_s1"]:                                  # pagina demanada amb --tambe
            if not r["_s2"] and r["_2"]["coincidencia"] > (r.get("coincidencia") or 0):
                text, origen, coin, dis = r["_2"]["text"], "segona lectura", r["_2"]["coincidencia"], r["_2"]["discrepancies"]
            else:
                text, origen, coin, dis = r.get("text") or "", "primera lectura", r.get("coincidencia"), r.get("discrepancies", [])
        elif not r["_s2"] and (r["_2"]["mots_lector"] > 0 or mc < 40):
            text, origen, coin, dis = r["_2"]["text"], "segona lectura", r["_2"]["coincidencia"], r["_2"]["discrepancies"]
        elif mc >= 40:
            text, origen, coin, dis = r["control"]["text"].strip(), "control", None, []
        else:
            text, origen, coin, dis = "", "sense text llegible", None, []
        nota = ""
        if text.count("ſ") >= 5:
            nota = "s llarga normalitzada (%d)" % text.count("ſ")
            text = text.replace("ſ", "s")
            if origen != "control":
                coin, dis = o.compara(text, r["control"]["text"])
        ml = len(o.toks(text))
        if origen in ("sense text", "sense text llegible"):
            franja = "sense-text"
        elif origen == "control":
            franja = "control"
        elif mc >= 40 and (coin < o.LLINDAR_AMBRE or ml < 0.7 * mc or ml > 1.3 * mc):
            franja = "revisar"
        elif mc < 40 and coin < 0.5:
            franja = "revisar"
        elif coin < o.LLINDAR_VERDA:
            franja = "ambre"
        else:
            franja = "verda"
        if r["fitxer"] != actual:
            actual = r["fitxer"]; cos.append("<!-- fitxer: %s -->" % actual)
        cos.append("<!-- pag %d -->" % r["pagina"])
        if franja == "revisar":
            cos.append("<!-- pagina per revisar: lector i control no coincideixen -->")
        if franja == "control":
            cos.append("<!-- pagina llegida pel control (Tesseract): el lector hi ha fallat dues vegades -->")
        if text:
            cos.append(text.strip())
        per_pag.append({"pagina": r["pagina"], "fitxer": r["fitxer"], "pagina_del_fitxer": r["pagina_del_fitxer"], "franja": franja,
                        "origen": origen, "coincidencia": coin, "mots": ml, "mots_control": mc, "nota": nota,
                        "senyals_primera": r["_s1"], "senyals_segona": r.get("_s2"), "franja_v2": r.get("franja")})
        for d in dis:
            disc.append((r["pagina"], franja, d["abans"], d["lector"], d["control"], d["despres"]))
    text = "\n\n".join(cos) + "\n"
    ara = datetime.datetime.now(); marca = ara.strftime("%Y%m%d_%H%M%S")
    franges = collections.Counter(p["franja"] for p in per_pag)
    origens = collections.Counter(p["origen"] for p in per_pag)
    mots = sum(p["mots"] for p in per_pag)
    # 4) escriu: l'obra.md anterior es mou, no s'esborra
    dant = os.path.join(dp, "text", "antics"); os.makedirs(dant, exist_ok=True)
    vell = os.path.join(dp, "text", "obra.md")
    desti_vell = os.path.join(dant, "obra_%s.md" % datetime.datetime.fromtimestamp(os.path.getmtime(vell)).strftime("%Y%m%d_%H%M%S"))
    if os.path.exists(desti_vell):
        sys.exit("ATURAT: %s ja existeix." % desti_vell)
    os.rename(vell, desti_vell)
    with open(vell, "x", encoding="utf-8") as fo:
        fo.write(text)
    with open(os.path.join(dc, "ocr_resum_%s.json" % marca), "x", encoding="utf-8") as fo:
        json.dump({"id": a.peca, "guio": VERSIO, "sobre": o.VERSIO, "data": ara.strftime("%Y-%m-%d %H:%M"), "llengues_esperades": a.llengues,
                   "tambe": a.tambe, "franges": dict(franges), "origen_del_text": dict(origens), "pagines": len(per_pag), "mots": mots,
                   "obra_md_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(), "obra_md_anterior": os.path.relpath(desti_vell, dp),
                   "llindars": {"verda": o.LLINDAR_VERDA, "ambre": o.LLINDAR_AMBRE}, "per_pagina": per_pag}, fo, ensure_ascii=False, indent=1)
    with open(os.path.join(dc, "ocr_discrepancies_%s.tsv" % marca), "x", encoding="utf-8") as fo:
        fo.write("pagina\tfranja\tabans\tlector\tcontrol\tdespres\n")
        for d in disc:
            fo.write("%d\t%s\t%s\t%s\t%s\t%s\n" % d)
    ff = os.path.join(dp, "fitxa.yaml")
    fv = open(ff, encoding="utf-8").read()
    m = re.search(r'guio: "biblioteca_ocr_v2", mots: \d+\}', fv)
    if m:
        with open(os.path.join(dc, "fitxa_abans_%s.yaml" % marca), "x", encoding="utf-8") as fo:
            fo.write(fv)
        with open(ff + ".nou", "x", encoding="utf-8") as fo:
            fo.write(fv.replace(m.group(0), 'guio: "biblioteca_ocr_v2 + biblioteca_ocr_segona_v1", mots: %d}' % mots))
        os.replace(ff + ".nou", ff)
    print("TANCADA %s: %d mots | franges: %s | origen: %s" % (a.peca, mots, " ".join("%s %d" % kv for kv in sorted(franges.items())),
          " | ".join("%s %d" % kv for kv in sorted(origens.items()))))
    print("Text anterior: %s" % desti_vell)

if __name__ == "__main__":
    main()

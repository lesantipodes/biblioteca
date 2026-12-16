#!/usr/bin/env python3
"""
biblioteca_ocr_revisio_v1.py  -  15/12/2026

Revisio d'una peca ja passada per l'OCR (biblioteca_ocr_v2). Nomes llegeix el
que hi ha desat a control/ocr/; no torna a fer OCR ni toca el text. Escriu dos
fitxers nous a control/:

  ocr_revisio_<data>.json   pagines amb senyals de fallada del lector i recomptes
  ocr_dubtes_<data>.tsv     discrepancies on TOTES DUES lectures son mots que
                            surten mes vegades a l'obra (p. ex. verehren/verehrten):
                            son les que no es poden resoldre sense mirar la pagina

Senyals de fallada del lector que busca, pagina per pagina:
  meta       el lector respon parlant de la feina en lloc de transcriure
  llengua    la llengua de la pagina no es cap de les esperades
  s-llarga   el text porta la lletra de s llarga, que el llibre no fa servir
  bucle      una mateixa linia repetida moltes vegades o tirades llargues de punts
  tallada    resposta tallada per longitud

Us:  python3 biblioteca_ocr_revisio_v1.py --peca ID --llengues de la [--biblioteca DIR]
"""
import sys, os, re, json, glob, argparse, datetime, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import biblioteca_inventari_v1 as inv
import biblioteca_ocr_v2 as o

VERSIO = "biblioteca_ocr_revisio_v1 (15/12/2026)"
RE_META = re.compile(r"^\W*(I need|I will|I'll|I can|I cannot|I can't|I am|I'm|Here is|Here's|Here are|The image|This image|The page|This page|"
                     r"Sure|Okay|OK,|Let me|To transcribe|Transcription|Aquí|A continuaci|Transcripci|Hier ist|Das Bild)", re.I)

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--peca", required=True)
    ap.add_argument("--llengues", nargs="+", required=True, help="llengues esperades a les pagines (ca es en de fr it pt la grc)")
    ap.add_argument("--biblioteca", default="/dades/biblioteca")
    ap.add_argument("--minim", type=int, default=3, help="vegades que un mot ha de sortir a l'obra per comptar com a mot conegut")
    a = ap.parse_args()
    dc = os.path.join(a.biblioteca, a.peca, "control")
    fs = sorted(glob.glob(os.path.join(dc, "ocr", "p*.json")))
    if not fs:
        sys.exit("ATURAT: no hi ha pagines a %s" % dc)
    regs = [json.load(open(f, encoding="utf-8")) for f in fs]
    # 1) vocabulari de l'obra: mots del lector a les pagines, amb la frequencia
    freq = collections.Counter()
    for r in regs:
        freq.update(t.lower() for t in o.toks(r.get("text") or "") if not t.isdigit())
    # 2) senyals per pagina
    senyals = []
    compte = collections.Counter()
    for r in regs:
        t = r.get("text") or ""
        if r["control"]["mots"] < 5 and not t:
            continue
        s = []
        if RE_META.match(t):
            s.append("meta")
        if (r.get("lector") or {}).get("finish_reason") == "length":
            s.append("tallada")
        if "ſ" in t:
            s.append("s-llarga (%d)" % t.count("ſ"))
        linies = [l.strip() for l in t.splitlines() if len(l.strip()) > 8]
        if linies:
            rep = collections.Counter(linies).most_common(1)[0][1]
            if rep >= 6:
                s.append("bucle (linia repetida %d vegades)" % rep)
        if re.search(r"(\.\s?){120,}", t):
            s.append("bucle (tirada de punts)")
        ll, det = inv.llengua(t)
        if ll and ll[0] not in a.llengues and len(o.toks(t)) >= 80:
            s.append("llengua %s" % "+".join(ll))
        for x in s:
            compte[x.split(" ")[0]] += 1
        if s:
            senyals.append({"pagina": r["pagina"], "fitxer": r["fitxer"], "pagina_del_fitxer": r["pagina_del_fitxer"],
                            "franja_en_fer_la_pagina": r.get("franja"), "senyals": s, "mots_lector": r.get("mots_lector"),
                            "mots_control": r["control"]["mots"], "inici": re.sub(r"\s+", " ", t)[:160]})
    # 3) discrepancies amb dues lectures plausibles
    dubtes, total, classes = [], 0, collections.Counter()
    for r in regs:
        for d in r.get("discrepancies", []):
            total += 1
            A, B = d["lector"].split(), d["control"].split()
            if not A or not B:
                classes["nomes un dels dos"] += 1; continue
            if len(A) != len(B) or len(A) > 3:
                classes["nombre de mots diferent"] += 1; continue
            if any(x.isdigit() for x in A + B):
                classes["amb xifres"] += 1; continue
            if [x.lower() for x in A] == [x.lower() for x in B]:
                classes["nomes majuscules"] += 1; continue
            if all(freq[x.lower()] >= a.minim for x in A) and all(freq[x.lower()] >= a.minim for x in B):
                classes["dues lectures conegudes"] += 1
                dubtes.append((r["pagina"], r["fitxer"], r["pagina_del_fitxer"], d["abans"], d["lector"], d["control"], d["despres"],
                               min(freq[x.lower()] for x in A), min(freq[x.lower()] for x in B)))
            elif all(freq[x.lower()] >= a.minim for x in A):
                classes["el control dona un mot desconegut"] += 1
            elif all(freq[x.lower()] >= a.minim for x in B):
                classes["el lector dona un mot rar"] += 1
            else:
                classes["cap dels dos conegut"] += 1
    marca = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    res = {"guio": VERSIO, "peca": a.peca, "data": marca, "pagines": len(regs), "mots_diferents_a_l_obra": len(freq),
           "llengues_esperades": a.llengues, "senyals_recompte": dict(compte), "pagines_amb_senyals": senyals,
           "discrepancies": total, "discrepancies_per_classe": dict(classes), "minim": a.minim}
    with open(os.path.join(dc, "ocr_revisio_%s.json" % marca), "x", encoding="utf-8") as fo:
        json.dump(res, fo, ensure_ascii=False, indent=1)
    with open(os.path.join(dc, "ocr_dubtes_%s.tsv" % marca), "x", encoding="utf-8") as fo:
        fo.write("pagina\tfitxer\tpagina_del_fitxer\tabans\tlector\tcontrol\tdespres\tvegades_lector\tvegades_control\n")
        for d in dubtes:
            fo.write("\t".join(str(x) for x in d) + "\n")
    print("%s | %s | %d pagines" % (VERSIO, a.peca, len(regs)))
    print("Senyals de fallada del lector: %s" % (dict(compte) or "cap"))
    for s in senyals[:60]:
        print("  p%04d %-28s %s | %s" % (s["pagina"], "; ".join(s["senyals"])[:28], s["fitxer"][-22:], s["inici"][:70]))
    if len(senyals) > 60:
        print("  ... i %d mes (al fitxer)" % (len(senyals) - 60))
    print("Discrepancies: %d" % total)
    for k, v in classes.most_common():
        print("  %6d  %s" % (v, k))
    print("Fitxers: %s i ocr_dubtes_%s.tsv" % (os.path.join(dc, "ocr_revisio_%s.json" % marca), marca))

if __name__ == "__main__":
    main()

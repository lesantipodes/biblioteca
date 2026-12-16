#!/usr/bin/env python3
"""
biblioteca_pagines_imatge_v1.py  -  16/12/2026

Treu la imatge de les pagines indicades d'una peca de la biblioteca (JPEG en gris, 300 ppp) per
poder-les mirar fora de la Felicia. No toca res de la biblioteca: nomes llegeix original/ i escriu
a la carpeta de sortida.

  python3 biblioteca_pagines_imatge_v1.py --peca ID --llista FITXER --sortida CARPETA
  (FITXER: un numero de pagina de l'obra per linia)
"""
import sys, os, argparse, subprocess
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import biblioteca_ocr_v2 as o

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--peca", required=True); ap.add_argument("--llista", required=True); ap.add_argument("--sortida", required=True)
    ap.add_argument("--biblioteca", default="/dades/biblioteca"); ap.add_argument("--ppp", type=int, default=300)
    a = ap.parse_args()
    import yaml
    dp = os.path.join(a.biblioteca, a.peca)
    fitxa = yaml.safe_load(open(os.path.join(dp, "fitxa.yaml"), encoding="utf-8"))
    seq = o.llista_pagines(dp, fitxa)
    volgudes = sorted({int(l) for l in open(a.llista) if l.strip()})
    os.makedirs(a.sortida, exist_ok=True)
    fets = 0
    for n in volgudes:
        if not (1 <= n <= len(seq)):
            print("fora de rang:", n); continue
        fitxer, p = seq[n - 1]
        base = os.path.join(a.sortida, "p%04d" % n)
        if os.path.exists(base + ".jpg"):
            fets += 1; continue
        subprocess.run(["pdftoppm", "-f", str(p), "-l", str(p), "-r", str(a.ppp), "-gray", "-jpeg", "-jpegopt", "quality=80",
                        "-singlefile", os.path.join(dp, "original", fitxer), base], check=True)
        fets += 1
    print("pagines demanades %d | imatges a la carpeta %d | %s" % (len(volgudes), fets, a.sortida))

if __name__ == "__main__":
    main()

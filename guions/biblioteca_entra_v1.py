#!/usr/bin/env python3
"""
biblioteca_entra_v1.py  -  13/12/2026

Crea a la biblioteca les peces d'una llista validada: carpetes, copia dels
originals, empremta sha256, fitxa.yaml i cataleg.csv.

  - No toca la carpeta d'entrada: nomes hi llegeix.
  - No sobreescriu ni esborra res: una peca que ja existeix se salta.
  - Cada original es copia, se'n comprova el sha256 contra el d'origen i
    queda nomes de lectura.
  - El cataleg es torna a generar; l'anterior es desa a cataleg_antics/.

Us:
  python3 biblioteca_entra_v1.py --check
  python3 biblioteca_entra_v1.py --llista L.json --entrada DIR --biblioteca DIR --prova
  python3 biblioteca_entra_v1.py --llista L.json --entrada DIR --biblioteca DIR
  python3 biblioteca_entra_v1.py --biblioteca DIR --cataleg      (nomes regenera el cataleg)
  python3 biblioteca_entra_v1.py --biblioteca DIR --verifica     (torna a calcular les empremtes)

Opcions:
  --nomes PREFIX ...   entra nomes les peces l'id de les quals comenca aixi
  --prova              diu que faria i no escriu res
"""
import sys, os, json, csv, hashlib, shutil, argparse, datetime, unicodedata, re

VERSIO = "biblioteca_entra_v1 (13/12/2026)"
CAPES = ("original", "text", "control", "traduccio")
RE_ID = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*/(sd|\d{4})-[a-z0-9]+(-[a-z0-9]+)*$")

def nfc(s):
    return unicodedata.normalize("NFC", s)

def sha256(cami):
    h = hashlib.sha256()
    with open(cami, "rb") as f:
        for tros in iter(lambda: f.read(1 << 20), b""):
            h.update(tros)
    return h.hexdigest()

def y(v):
    """Valor YAML: text entre cometes dobles, nombres i booleans tal qual."""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    return '"' + str(v).replace("\\", "\\\\").replace('"', '\\"') + '"'

def ylist(vs):
    return "[" + ", ".join(y(v) for v in vs) + "]"

def fitxa_yaml(p, fitxers, avui):
    L = []
    L.append("id: %s" % p["id"])
    L.append("titol: %s" % y(p["titol"]))
    L.append("autors: %s" % ylist(p["autors"]))
    L.append("any: %s" % y(p["any"]))
    L.append("tipus: %s" % y(p["tipus"]))
    L.append("llengues: %s" % ylist(p["llengues"]))
    L.append("publicacio: %s" % y(p.get("publicacio", "")))
    L.append("edicio: %s" % y(p.get("edicio", "")))
    L.append("traduccio_de: %s" % y(p.get("traduccio_de", "")))
    L.append("")
    L.append("origen:")
    L.append("  procedencia: %s" % y(p.get("procedencia", "")))
    L.append("  rebut: %s" % avui)
    L.append("  fitxers:")
    for nom, mida, h in fitxers:
        L.append("    - nom: %s" % y(nom))
        L.append("      bytes: %d" % mida)
        L.append("      sha256: %s" % h)
    L.append("classificacio_origen: %s" % y(p.get("classificacio_origen", "")))
    L.append("")
    L.append("forma:")
    L.append("  suports: %s" % ylist(p.get("suports", [])))
    L.append("  text_natiu: %s" % y(bool(p.get("text_natiu"))))
    L.append("  extraccio: {}")
    L.append("")
    d = p.get("drets", {})
    L.append("drets: {estat: %s, us: %s}" % (y(d.get("estat", "desconegut")), y(d.get("us", "privat-local"))))
    L.append("estat: %s" % y("rebut"))
    L.append("notes: %s" % y(p.get("notes", "")))
    return "\n".join(L) + "\n"

def index_entrada(entrada):
    """Tots els fitxers de l'entrada, indexats pel cami relatiu normalitzat (NFC)."""
    idx = {}
    for arrel, dirs, noms in os.walk(entrada):
        for n in noms:
            c = os.path.join(arrel, n)
            idx[nfc(os.path.relpath(c, entrada).replace(os.sep, "/"))] = c
    return idx

def desti_relatiu(fitxers):
    """Treu la carpeta comuna dels fitxers d'una peca i conserva la resta del cami."""
    dirs = [os.path.dirname(f) for f in fitxers]
    comu = os.path.commonpath(dirs) if all(dirs) else ""
    return [os.path.relpath(f, comu) if comu else f for f in fitxers]

def llegeix_fitxes(bib):
    try:
        import yaml
    except ImportError:
        sys.exit("ATURAT: falta PyYAML per llegir les fitxes (sudo dnf install python3-pyyaml).")
    fitxes = []
    for fons in sorted(os.listdir(bib)):
        df = os.path.join(bib, fons)
        if not os.path.isdir(df) or fons in ("cataleg_antics", "registre"):
            continue
        for peca in sorted(os.listdir(df)):
            ff = os.path.join(df, peca, "fitxa.yaml")
            if os.path.isfile(ff):
                with open(ff, encoding="utf-8") as fo:
                    fitxes.append((os.path.join(df, peca), yaml.safe_load(fo)))
    return fitxes

def fes_cataleg(bib, prova=False):
    fitxes = llegeix_fitxes(bib)
    cols = ["id", "titol", "autors", "any", "tipus", "llengues", "publicacio", "suports",
            "text_natiu", "fitxers", "bytes", "estat", "drets"]
    files = []
    for cami, f in fitxes:
        fs = (f.get("origen") or {}).get("fitxers") or []
        files.append([f.get("id"), f.get("titol"), "; ".join(f.get("autors") or []), f.get("any"), f.get("tipus"),
                      "+".join(f.get("llengues") or []), f.get("publicacio"),
                      "+".join((f.get("forma") or {}).get("suports") or []),
                      (f.get("forma") or {}).get("text_natiu"), len(fs), sum(x.get("bytes", 0) for x in fs),
                      f.get("estat"), (f.get("drets") or {}).get("estat")])
    if prova:
        print("PROVA: el cataleg tindria %d peces." % len(files))
        return len(files)
    cat = os.path.join(bib, "cataleg.csv")
    if os.path.exists(cat):
        ant = os.path.join(bib, "cataleg_antics")
        os.makedirs(ant, exist_ok=True)
        marca = datetime.datetime.fromtimestamp(os.path.getmtime(cat)).strftime("%Y%m%d_%H%M%S")
        dest = os.path.join(ant, "cataleg_%s.csv" % marca)
        n = 1
        while os.path.exists(dest):
            n += 1
            dest = os.path.join(ant, "cataleg_%s_%d.csv" % (marca, n))
        os.rename(cat, dest)
    with open(cat, "w", newline="", encoding="utf-8") as fo:
        w = csv.writer(fo)
        w.writerow(cols)
        w.writerows(files)
    print("Cataleg: %d peces -> %s" % (len(files), cat))
    return len(files)

def verifica(bib):
    malament = total = 0
    for cami, f in llegeix_fitxes(bib):
        for x in (f.get("origen") or {}).get("fitxers") or []:
            total += 1
            c = os.path.join(cami, "original", x["nom"])
            if not os.path.isfile(c):
                c2 = [os.path.join(a, n) for a, _, ns in os.walk(os.path.join(cami, "original")) for n in ns
                      if nfc(os.path.relpath(os.path.join(a, n), os.path.join(cami, "original"))) == nfc(x["nom"])]
                c = c2[0] if c2 else c
            if not os.path.isfile(c):
                print("FALTA   %s : %s" % (f["id"], x["nom"])); malament += 1
            elif sha256(c) != x["sha256"]:
                print("CANVIAT %s : %s" % (f["id"], x["nom"])); malament += 1
    print("%d fitxers comprovats, %d amb problemes." % (total, malament))
    return malament

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--llista")
    ap.add_argument("--entrada")
    ap.add_argument("--biblioteca")
    ap.add_argument("--nomes", nargs="*")
    ap.add_argument("--prova", action="store_true")
    ap.add_argument("--cataleg", action="store_true")
    ap.add_argument("--verifica", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    if a.check:
        print(VERSIO)
        try:
            import yaml
            print("  PyYAML       si (%s)" % yaml.__version__)
        except ImportError:
            print("  PyYAML       NO  (sudo dnf install python3-pyyaml)")
        print("  python       %s" % sys.version.split()[0])
        return
    if not a.biblioteca:
        ap.error("cal --biblioteca")
    bib = os.path.abspath(a.biblioteca)
    if a.verifica:
        sys.exit(1 if verifica(bib) else 0)
    if a.cataleg:
        fes_cataleg(bib)
        return
    if not a.llista or not a.entrada:
        ap.error("calen --llista i --entrada")
    entrada = os.path.abspath(a.entrada)
    if not os.path.isdir(entrada):
        sys.exit("ATURAT: no existeix l'entrada %s" % entrada)
    if not os.path.isdir(bib):
        sys.exit("ATURAT: no existeix la biblioteca %s (es crea a ma, una sola vegada)." % bib)
    if bib.startswith(entrada + os.sep) or entrada.startswith(bib + os.sep) or bib == entrada:
        sys.exit("ATURAT: entrada i biblioteca no poden ser una dins de l'altra.")
    peces = json.load(open(a.llista, encoding="utf-8"))["peces"]
    if a.nomes:
        peces = [p for p in peces if any(p["id"].startswith(x) for x in a.nomes)]
    idx = index_entrada(entrada)
    # 1) comprovacio previa de tot, abans d'escriure res
    errors, feina = [], []
    for p in peces:
        if not RE_ID.match(p["id"]):
            errors.append("%s: identificador mal format" % p["id"])
            continue
        falten = [f for f in p["fitxers"] if nfc(f) not in idx]
        if falten:
            errors.append("%s: falten %d fitxers a l'entrada (el primer: %s)" % (p["id"], len(falten), falten[0]))
            continue
        # el nom de desti es el nom real del fitxer a l'entrada, byte per byte
        rel = desti_relatiu([os.path.relpath(idx[nfc(f)], entrada) for f in p["fitxers"]])
        if len(set(rel)) != len(rel):
            errors.append("%s: dos fitxers anirien al mateix lloc" % p["id"])
            continue
        dp = os.path.join(bib, p["id"])
        feina.append((p, dp, rel, os.path.exists(dp)))
    nous = [x for x in feina if not x[3]]
    ja = [x for x in feina if x[3]]
    mida = sum(os.path.getsize(idx[nfc(f)]) for p, _, _, e in feina if not e for f in p["fitxers"])
    lliure = shutil.disk_usage(bib).free
    print("%s\nLlista: %d peces | noves: %d | ja existents (se salten): %d | errors: %d"
          % (VERSIO, len(peces), len(nous), len(ja), len(errors)))
    print("A copiar: %d fitxers, %.1f MB | lliure a la biblioteca: %.1f GB"
          % (sum(len(p["fitxers"]) for p, _, _, e in feina if not e), mida / 1048576, lliure / 1073741824))
    for e in errors:
        print("ERROR  " + e)
    for p, dp, rel, e in ja:
        print("SALTA  %s (ja existeix)" % p["id"])
    if errors:
        sys.exit("ATURAT: hi ha errors a la llista. No s'ha escrit res.")
    if mida * 1.1 > lliure:
        sys.exit("ATURAT: no hi ha prou espai. No s'ha escrit res.")
    if not nous:
        print("Res a fer: totes les peces de la llista ja existeixen.")
        return
    if a.prova:
        for p, dp, rel, e in nous:
            print("CREARIA %s  (%d fitxers)" % (p["id"], len(rel)))
        print("PROVA: no s'ha escrit res.")
        return
    # 2) creacio
    avui = datetime.date.today().isoformat()
    ara = datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    dreg = os.path.join(bib, "registre")
    os.makedirs(dreg, exist_ok=True)
    reg = open(os.path.join(dreg, "entrada_%s.log" % ara), "x", encoding="utf-8")
    def diu(s):
        print(s, flush=True)
        reg.write(s + "\n"); reg.flush()
    diu("%s | %s | llista: %s | entrada: %s" % (VERSIO, ara, os.path.abspath(a.llista), entrada))
    fets = 0
    for p, dp, rel, e in nous:
        os.makedirs(os.path.dirname(dp), exist_ok=True)
        os.mkdir(dp)                                   # falla si existeix: no es barreja mai amb res
        for capa in CAPES:
            os.mkdir(os.path.join(dp, capa))
        registres = []
        for f, r in zip(p["fitxers"], rel):
            src = idx[nfc(f)]
            dst = os.path.join(dp, "original", r)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            if os.path.exists(dst):
                diu("ERROR  %s: %s ja existeix" % (p["id"], r)); sys.exit(1)
            shutil.copy2(src, dst)
            h1, h2 = sha256(src), sha256(dst)
            if h1 != h2:
                diu("ERROR  %s: la copia de %s no coincideix amb l'origen. Peca incompleta: sense fitxa." % (p["id"], r))
                sys.exit(1)
            os.chmod(dst, 0o444)
            registres.append((r, os.path.getsize(dst), h2))
        with open(os.path.join(dp, "fitxa.yaml"), "x", encoding="utf-8") as fo:
            fo.write(fitxa_yaml(p, registres, avui))
        fets += 1
        diu("CREADA %s  (%d fitxers, %.1f MB)" % (p["id"], len(registres), sum(x[1] for x in registres) / 1048576))
    diu("Peces creades: %d | saltades: %d" % (fets, len(ja)))
    reg.close()
    fes_cataleg(bib)

if __name__ == "__main__":
    main()

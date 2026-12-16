"""📊 Statistiky pro záložku 🛠️ Výroba: kolik času jsi strávil na kterém projektu (podle záloh DaVinci Resolve)
a kolik stály AI za AUTO EDIT a DABING – po dnech i celkem. Zapíše vyroba_statistiky.json na G: (web si ho přečte).

Čas: Resolve si během práce každých pár minut ukládá zálohu projektu (S:\\Resolve Project Backups\\<id projektu>\\
Project.db.RRRRMMDDHHMMSS). Mezery mezi zálohami do 25 min = pracoval jsi; delší mezera = pauza.
Peníze: AUTO EDIT zapisuje každý AI dotaz do S:\\EDIT\\_cache\\ai_costs.jsonl, DABING píše „Claude: $X“ do svého log.txt.
Spouští se samo na konci Auto Editu a dabingu a při běhu NÁHLED.bat (co 30 min). Nic neposílá jinam.
"""
import datetime as dt
import glob
import json
import os
import re
import sqlite3
import sys
import time

ZALOHY = r"S:\Resolve Project Backups"
JMENA = r"S:\EDIT\_cache\projekty_jmena.json"   # id projektu -> jméno (čte se z Project.db jen jednou)
AI_LOG = r"S:\EDIT\_cache\ai_costs.jsonl"
DAB_LOG = r"S:\DABING\_pro_vyvojare\log.txt"
DNI = 120          # jak daleko do minulosti
MEZERA_MIN = 25    # delší pauza mezi zálohami = nepracoval
ZACATEK_MIN = 5    # první záloha sezení = aspoň 5 min práce před ní
RX_TS = re.compile(r"\.(\d{14})$")


def _den(ts):
    return dt.datetime.fromtimestamp(ts).strftime("%Y-%m-%d")


def _jmeno(folder, cache):
    pid = os.path.basename(folder)
    if pid in cache:
        return cache[pid]
    dbs = sorted(glob.glob(os.path.join(folder, "Project.db.*")))
    name = None
    if dbs:
        try:
            con = sqlite3.connect("file:" + dbs[-1] + "?mode=ro", uri=True)
            row = con.execute('select ProjectName from "SM_Project" limit 1').fetchone()
            con.close()
            name = row[0] if row else None
        except Exception:  # noqa: BLE001
            name = None
    cache[pid] = name
    return name


def cas_prace():
    """{den: {projekt: minuty}} z časů záloh Resolve."""
    try:
        cache = json.load(open(JMENA, encoding="utf-8"))
    except Exception:  # noqa: BLE001
        cache = {}
    od = time.time() - DNI * 86400
    out = {}
    for e in os.scandir(ZALOHY) if os.path.isdir(ZALOHY) else []:
        if not e.is_dir() or e.stat().st_mtime < od:
            continue
        ts = []
        for root, _, files in os.walk(e.path):
            for f in files:
                m = RX_TS.search(f)
                if m:
                    try:
                        t = dt.datetime.strptime(m.group(1), "%Y%m%d%H%M%S").timestamp()
                    except ValueError:
                        continue
                    if t >= od:
                        ts.append(t)
        if not ts:
            continue
        name = _jmeno(e.path, cache) or os.path.basename(e.path)[:8]
        ts = sorted(set(round(t / 30) * 30 for t in ts))  # (projekt + timeline záloha ve stejnou chvíli = jedna)
        prev = None
        for t in ts:
            gap = (t - prev) / 60 if prev else None
            minut = gap if gap is not None and gap <= MEZERA_MIN else ZACATEK_MIN
            d = out.setdefault(_den(t), {})
            d[name] = round(d.get(name, 0) + minut, 1)
            prev = t
    try:
        json.dump(cache, open(JMENA, "w", encoding="utf-8"), ensure_ascii=False)
    except Exception:  # noqa: BLE001
        pass
    # přesné minuty ze sledování (vyroba_sledovani.py) mají přednost před odhadem ze záloh – po dnech
    try:
        for den, d in json.load(open(r"S:\EDIT\_cache\cas_log.json", encoding="utf-8")).items():
            if d:
                out[den] = {k: float(v) for k, v in d.items()}
    except Exception:  # noqa: BLE001
        pass
    return out


def penize():
    """[(den, 'edit'|'dabing', projekt, usd)]"""
    rows = []
    try:
        for ln in open(AI_LOG, encoding="utf-8"):
            try:
                e = json.loads(ln)
            except Exception:  # noqa: BLE001
                continue
            if e.get("base") == "TEST":
                continue
            rows.append((_den(e["ts"]), "edit", os.path.basename(e.get("base") or "") or "Auto Edit", float(e.get("usd") or 0)))
    except Exception:  # noqa: BLE001
        pass
    try:
        video = "DABING"
        for ln in open(DAB_LOG, encoding="utf-8", errors="replace"):
            m = re.search(r"=== (.+?) ===", ln)
            if m:
                video = os.path.splitext(m.group(1))[0]
            m = re.match(r"(\d{4}-\d{2}-\d{2}) .*Celkový čas: .*Claude: \$([\d.]+)", ln)
            if m:
                rows.append((m.group(1), "dabing", video, float(m.group(2))))
    except Exception:  # noqa: BLE001
        pass
    return rows


DAB_CENY = r"S:\DABING\_pro_vyvojare\historie_cen.jsonl"
DAB_KURZ_KC = 24.4  # = KURZ_KC v S:\DABING\_pro_vyvojare\dabing.py (tím DABING násobí dolary Sonioxu na soniox_kc)


def dabing_ceny():
    """{video: {"usd": Claude $, "kc": Soniox Kč}} – přesná cena dabingu každého videa (DABING ji zapisuje po dokončení).
    (16/12) pro 💵 zisk z videí na webu: log.txt má jen Claude, Soniox (přepis) se platí v Kč zvlášť."""
    out = {}
    try:
        for ln in open(DAB_CENY, encoding="utf-8"):
            try:
                e = json.loads(ln)
            except Exception:  # noqa: BLE001
                continue
            v = (e.get("video") or "").strip()
            if not v:
                continue
            o = out.setdefault(v, {"usd": 0.0, "kc": 0.0, "soniox_usd": 0.0, "den": ""})
            o["usd"] = round(o["usd"] + float(e.get("claude_usd") or 0), 4)
            o["kc"] = round(o["kc"] + float(e.get("soniox_kc") or 0), 2)
            # Soniox se platí v dolarech – DABING ho do Kč převádí pevným kurzem KURZ_KC; web ho přepočte kurzem dne platby
            o["soniox_usd"] = round(o["soniox_usd"] + float(e.get("soniox_kc") or 0) / DAB_KURZ_KC, 4)
            o["den"] = max(o["den"], str(e.get("datum") or "")[:10])  # (zisk za období: kdy se za dabing platilo)
    except Exception:  # noqa: BLE001
        pass
    return out


PRED_LOG = r"S:\EDIT\_cache\ai_predplatne.jsonl"


def predplatne():
    """(16/12 uživatel: „kolik mi to ubralo % ve využití Claude balíčku“) AUTO EDIT přes předplatné stojí 0 Kč, ale bere limit balíčku.
    -> {"den": {den: {...}}, "projekt": {projekt: {...}}, "ted": poslední stav limitů}; v {...}: dotazu, usd_api (kolik by to
    stálo přes API), tyden / h5 = procenta limitu (horní odhad – počítadlo je za celý účet, viz ai_predplatne.spotreba)."""
    try:
        sys.path.insert(0, r"S:\EDIT\tools")
        import ai_predplatne as AP
        zz = []
        for ln in open(PRED_LOG, encoding="utf-8"):
            try:
                z = json.loads(ln)
            except Exception:  # noqa: BLE001
                continue
            if not str(z.get("base") or "").upper().startswith("TEST") and z.get("ts") and z.get("ts") >= time.time() - DNI * 86400:
                zz.append(z)
        den, proj = {}, {}
        for d, p, r in AP.spotreba(zz):
            for cil in (den.setdefault(d, {}), proj.setdefault(p, {})):
                for k, v in r.items():
                    cil[k] = cil.get(k, 0) + v
        r3 = lambda x: {k: round(v, 3) if isinstance(v, float) else v for k, v in x.items()}  # noqa: E731
        return {"den": {d: r3(v) for d, v in sorted(den.items())}, "projekt": {p: r3(v) for p, v in proj.items()},
                "ted": AP.stav_limitu()}
    except Exception:  # noqa: BLE001 – bez záznamů / bez EDIT složky (Mac) -> nic
        return {}


def kurz():
    try:
        sys.path.insert(0, r"S:\EDIT\tools")
        import ai  # noqa: E402
        return round(ai.czk_rate(), 3)
    except Exception:  # noqa: BLE001
        return 23.0


# 💳 (16/12) SKUTEČNÉ KORUNY za Claude API (ověřeno na fakturách v konzoli Anthropicu): ceny v logech jsou čisté dolary
# (sedí s konzolí na cent), ale každé dobití kreditu má navíc 21 % DPH (kredit $20 → faktura $24.20, dobití ~$10 → ~$12.2)
# a banka převádí dolary dráž než ČNB (platba $3.94 = 96 Kč, dobití ~$12.2 ≈ 300 Kč → ~24,4 Kč/$, tj. ČNB + ~6,5 %).
# Web proto Claude (AUTO EDIT i dabing) převádí přes kc_za_usd_api, ne přes holý kurz ČNB.
# Přirážka banky ze SKUTEČNÉ platby kartou 27. 11. 2026: $3.94 = 96 Kč při ČNB 22,312 → 96 / 3.94 / 22.312 = 1.092.
# (Další platby z výpisu – datum + Kč + $ – ji zpřesní; teď je to ±0,5 % kvůli zaokrouhlení 96 Kč.)
DPH_API = 1.21
BANKA_PRIRAZKA = 1.092

# 📅 (16/12 uživatel: „kurz ať se 1:1 přesně upravuje jak se mění v realitě“) každý den svým kurzem ČNB – ne dnešním
# kurzem i pro staré útraty. Celoroční kurzovní lístek ČNB (jeden malý soubor na rok), v cache, obnova co 3 h.
CNB_ROK = "https://www.cnb.cz/cs/financni-trhy/devizovy-trh/kurzy-devizoveho-trhu/kurzy-devizoveho-trhu/rok.txt?rok={}"
KURZY_CACHE = r"S:\EDIT\_cache\cnb_usd.json"


def kurzy_usd(od):
    """{den 'YYYY-MM-DD': Kč za 1 USD podle ČNB} od dne `od` do dneška (jen pracovní dny – víkend/svátek = poslední předchozí)."""
    import urllib.request
    try:
        with open(KURZY_CACHE, encoding="utf-8") as f:
            c = json.load(f)
    except Exception:  # noqa: BLE001
        c = {}
    k = dict(c.get("k") or {})
    dnes = dt.date.today()
    roky = range(int(od[:4]), dnes.year + 1)
    chybi = [r for r in roky if r == dnes.year or not any(d.startswith(f"{r}-12") for d in k)]  # minulé roky se nemění
    if chybi and (time.time() - c.get("at", 0) > 3 * 3600 or any(r != dnes.year for r in chybi)):
        for r in chybi:
            try:
                txt = urllib.request.urlopen(CNB_ROK.format(r), timeout=15).read().decode("utf-8")
            except Exception:  # noqa: BLE001
                continue
            i, n = None, 1
            for ln in txt.splitlines():
                p = ln.strip().split("|")
                if p[0] == "Datum":  # hlavička (může se v roce změnit seznam měn)
                    i = next((j for j, h in enumerate(p) if h.endswith(" USD")), None)
                    n = int(p[i].split()[0]) if i is not None else 1
                elif i is not None and len(p) > i and p[0].count(".") == 2:
                    try:
                        d_, m_, y_ = p[0].split(".")
                        k[f"{y_}-{m_.zfill(2)}-{d_.zfill(2)}"] = round(float(p[i].replace(",", ".")) / n, 4)
                    except ValueError:
                        pass
        try:
            os.makedirs(os.path.dirname(KURZY_CACHE), exist_ok=True)
            with open(KURZY_CACHE, "w", encoding="utf-8") as f:
                json.dump({"at": time.time(), "k": k}, f)
        except Exception:  # noqa: BLE001
            pass
    # i poslední kurz PŘED `od` (útrata o víkendu na začátku okna)
    pred = max((d for d in k if d < od), default=None)
    return {d: v for d, v in sorted(k.items()) if d >= od or d == pred}


def spocitej(zapsat=True):
    cas = cas_prace()
    rows = penize()
    den, proj, celkem, den_proj = {}, {}, {"edit": 0.0, "dabing": 0.0}, {}
    for d, druh, p, usd in rows:
        den.setdefault(d, {"edit": 0.0, "dabing": 0.0})[druh] += usd
        proj.setdefault(p, {"edit": 0.0, "dabing": 0.0})[druh] += usd
        den_proj.setdefault(d, {}).setdefault(p, {"edit": 0.0, "dabing": 0.0})[druh] += usd
        celkem[druh] += usd
    r3 = lambda x: {k: round(v, 3) for k, v in x.items()}  # noqa: E731
    dc = dabing_ceny()
    od = min([d for d in den] + [v.get("den") for v in dc.values() if v.get("den")]
             + [(dt.date.today() - dt.timedelta(days=DNI)).isoformat()])
    try:
        ku = kurzy_usd(od)
    except Exception:  # noqa: BLE001
        ku = {}
    k = ku[max(ku)] if ku else kurz()
    nas = round(BANKA_PRIRAZKA * DPH_API, 5)
    data = {"t": int(time.time() * 1000), "kurz": k, "kc_za_usd_api": round(k * nas, 3), "kc_nasobek": nas, "soniox_nasobek": BANKA_PRIRAZKA, "kurzy_usd": ku, "cas": cas,
            "penize_den": {d: r3(v) for d, v in sorted(den.items())}, "penize_projekt": {p: r3(v) for p, v in proj.items()},
            "penize_den_projekt": {d: {p: r3(v) for p, v in ps.items()} for d, ps in den_proj.items()},
            "penize_celkem": r3(celkem), "dabing_ceny": dc, "predplatne": predplatne()}
    if zapsat:
        try:
            sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
            import vyroba_stav
            vyroba_stav.uloz("statistiky", data)
        except Exception:  # noqa: BLE001
            pass
    return data


if __name__ == "__main__":
    d = spocitej()
    dnes = dt.date.today().isoformat()
    print("dnes:", d["cas"].get(dnes), "| celkem $", d["penize_celkem"], "| kurz", d["kurz"])

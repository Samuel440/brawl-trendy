"""🔔 ODESÍLÁNÍ OZNÁMENÍ Z WEBU PŘES PC (1/1 „grafikovi nefunguje oznámení“)

ntfy.sh od 16. 12. 2026 nebere zprávy poslané přímo z webových stránek (kvůli podvodníkům – odpoví 403 „blocked“,
prohlížeč ukáže jen „Failed to fetch“). Programy posílat smí dál a ntfy samo radí posílat přes vlastní program:
https://docs.ntfy.sh/publish/#publishing-from-a-website

Jak to jde: web uloží vzkaz do složky na Disku (ozn__<e-mail>.json) → Google Drive pro počítač ho stáhne na G: →
tenhle program ho pošle do ntfy → web si u ntfy přečte, že vzkaz opravdu odešel.
Když je PC vypnuté, vzkaz počká a odejde po zapnutí (nejdéle 24 h starý).

Pošle jen do kanálu grafika („brawltrendy-…“) a do Samkova kanálu Výroby, nejvýš 20 vzkazů za hodinu.
Spouští ho sledování Výroby (vyroba_sledovani.py) po startu PC a hlídá, že žije. Ručně: python oznameni_pc.py --smycka
"""
import ctypes
import glob
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vyroba_stav  # noqa: E402

SLOZKA = vyroba_stav.SLOZKA
STAV = r"S:\EDIT\_cache\oznameni_stav.json"   # tep (pid, t) a co už odešlo
LOG = r"S:\EDIT\_cache\oznameni.log"
MUTEX = "BrawlTrendyOznameni"
WEB = vyroba_stav.WEB_URL.split("#")[0]
KROK_S = 3            # tak často se kouká, jestli přibyl vzkaz (jen čas změny pár malých souborů)
SEZNAM_S = 20         # tak často se hledají nové soubory (první vzkaz od někoho)
STARE_S = 24 * 3600   # starší vzkaz už neposílat
ZA_HODINU = 20
KANAL_GRAFIK = re.compile(r"^brawltrendy-[a-z0-9]{10,40}$")


def log(*a):
    r = time.strftime("%d.%m. %H:%M:%S ") + " ".join(str(x) for x in a)
    try:
        print(r, flush=True)
    except Exception:  # noqa: BLE001
        pass
    try:
        if os.path.exists(LOG) and os.path.getsize(LOG) > 5e5:
            os.replace(LOG, LOG + ".stary")
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(r + "\n")
    except Exception:  # noqa: BLE001
        pass


def zprava(z):
    """Vzkaz z webu → zpráva pro ntfy. None = tohle neposílat (cizí kanál, nesmysl)."""
    kanal = str(z.get("topic") or "")
    if not KANAL_GRAFIK.match(kanal) and kanal != vyroba_stav.ntfy_kanal():
        return None
    odkaz = str(z.get("click") or "")
    try:
        priorita = min(5, max(1, int(z.get("priority") or 3)))
    except (TypeError, ValueError):
        priorita = 3
    return {"topic": kanal, "title": str(z.get("title") or "Brawl Trendy")[:200], "message": str(z.get("message") or "")[:1000] or "🔔",
            "priority": priorita, "tags": [str(t)[:30] for t in (z.get("tags") or [])][:3],
            "click": odkaz if odkaz.startswith(WEB) else WEB, "sequence_id": str(z["id"])[:40]}


class Oznameni:
    def __init__(self, posli=None, slozka=SLOZKA, stav=STAV):
        self.posli = posli or (lambda m: vyroba_stav._ntfy("POST", "", m))
        self.slozka, self.stav = slozka, stav
        self.videno, self.soubory, self.seznam_t = {}, [], 0.0
        self.cekaji = {}    # id → (vzkaz, kdy zkusit znovu, kolikátý pokus)
        self.odeslane = []  # časy odeslání (strop za hodinu)
        try:
            with open(stav, encoding="utf-8") as f:
                self.hotovo = dict(json.load(f).get("hotovo") or {})
        except Exception:  # noqa: BLE001
            self.hotovo = {}

    def uloz(self):
        ted = time.time()
        self.hotovo = {k: v for k, v in self.hotovo.items() if ted - v[0] < 2 * STARE_S}
        try:
            with open(self.stav + ".tmp", "w", encoding="utf-8") as f:
                json.dump({"pid": os.getpid(), "t": int(ted * 1000), "hotovo": self.hotovo}, f)
            os.replace(self.stav + ".tmp", self.stav)
        except Exception:  # noqa: BLE001
            pass

    def zaloz(self):
        """Soubor majitele založí PC: mobil přihlášený druhým účtem (plný Disk) nový soubor založit nesmí, jen ho přepsat."""
        for f in glob.glob(os.path.join(self.slozka, "s_bt_cal__*.json")):
            p = os.path.join(self.slozka, "ozn__" + os.path.basename(f)[len("s_bt_cal__"):])
            if not os.path.exists(p):
                with open(p, "w", encoding="utf-8") as g:
                    g.write('{"v":[]}')
                log("založen soubor pro vzkazy majitele")

    def nacti(self):
        ted = time.time()
        if ted - self.seznam_t >= SEZNAM_S:
            self.seznam_t = ted
            self.soubory = glob.glob(os.path.join(self.slozka, "ozn__*.json"))
        for p in self.soubory:
            try:
                s = os.stat(p)
                if self.videno.get(p) == (s.st_mtime_ns, s.st_size):
                    continue
                with open(p, encoding="utf-8") as f:
                    vzkazy = json.load(f).get("v") or []
                self.videno[p] = (s.st_mtime_ns, s.st_size)  # (až po úspěšném přečtení – napůl stažený soubor se zkusí znovu)
            except Exception:  # noqa: BLE001
                continue
            for z in vzkazy:
                i = str((z or {}).get("id") or "")
                if i and i not in self.hotovo and i not in self.cekaji and ted - (z.get("at") or 0) / 1000 < STARE_S:
                    self.cekaji[i] = (z, 0.0, 0)

    def odesli(self):
        ted = time.time()
        zmena = False
        for i, (z, kdy, pokus) in list(self.cekaji.items()):
            if ted < kdy:
                continue
            self.odeslane = [t for t in self.odeslane if ted - t < 3600]
            m = zprava(z)
            if m is None or ted - (z.get("at") or 0) / 1000 > STARE_S:
                log("✖ vzkaz", i, "neposílám (neznámý kanál)" if m is None else "je moc starý")
                kod = -1
            elif len(self.odeslane) >= ZA_HODINU:
                self.cekaji[i] = (z, ted + 60, pokus)
                continue
            else:
                kod = self.posli(m)
                self.odeslane.append(ted)
            if kod == 200 or kod == -1 or kod in (400, 403, 413):
                if kod != -1:
                    log("✔ odesláno" if kod == 200 else f"✖ ntfy odmítlo ({kod})", i, f"za {ted - (z.get('at') or 0) / 1000:.0f} s od kliknutí")
                self.hotovo[i] = [round(ted), kod]
                del self.cekaji[i]
                zmena = True
            else:  # bez internetu / ntfy nejede / denní limit (429) → zkoušet dál
                za = 300 if kod == 429 else min(300, 10 * 2 ** pokus)
                log(f"⏳ vzkaz {i} zatím nejde odeslat (kód {kod}), zkusím za {za} s")
                self.cekaji[i] = (z, ted + za, pokus + 1)
        if zmena:
            self.uloz()

    def krok(self):
        self.nacti()
        self.odesli()


def smycka():
    k = ctypes.windll.kernel32
    k.CreateMutexW.restype = ctypes.c_void_p
    drzim = k.CreateMutexW(None, False, MUTEX)  # noqa: F841 (držet po celou dobu běhu)
    if k.GetLastError() == 183:
        return
    log("▶ odesílání oznámení běží, pid", os.getpid())
    o, tep, zalozeno = Oznameni(), 0.0, False
    while True:
        try:
            if os.path.isdir(SLOZKA):
                if not zalozeno:
                    o.zaloz()
                    zalozeno = True
                o.krok()
        except Exception as e:  # noqa: BLE001
            log("⚠", type(e).__name__, e)
        if time.time() - tep > 60:
            tep = time.time()
            o.uloz()
        time.sleep(KROK_S)


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    ctypes.windll.kernel32.SetPriorityClass(ctypes.c_void_p(-1), 0x4000)  # nižší priorita než OBS, hra a DaVinci
    if "--smycka" in sys.argv:
        smycka()
    else:
        Oznameni().krok()

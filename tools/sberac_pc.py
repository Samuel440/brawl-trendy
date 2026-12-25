"""🖥️ SBĚRAČ GRAFŮ NA PC (25/12 „furt se ten bot zastavuje a nekontroluje 100% statistiky, oprav to jednou navždy“)

Robot na Googlu od 14. 12. stál (Google mu nedal povolení k Disku) a nikdo ho nezastoupil: GitHub měří jen 3–6× denně
a 13 000 starších videí z uložených kanálů se neměřilo nikdy. Tenhle sběrač běží na PC, robota nepotřebuje a dělá totéž:
  📈 co 30 min změří všechna videa, která už mají být změřená znovu (pravidla společná s GitHubem: hist.py)
  🔔 co 10 min nová videa 📌 kanálů z RSS, co 4 h všech sledovaných kanálů + nejnovější videa hledáním podle místního času
     – jen když tohle zrovna nedělá robot na Googlu
  🐦👽 co hodinu posty hráčů z X (Twitteru) a Redditu do „Bugy & leaky“ – jen když je nestáhl robot
  🩺 hlídá všechny tři sběrače; když některý dlouho stojí, pípne mobil
Když robot na Googlu jede, PC jen doměří to, co nestihl.

Čte a píše přes disk G: (Google Drive pro počítač). Píše jen SVOJE soubory s_bt_h_0…f__pc.json a s_bt_new__pc.json –
stránka i GitHub skládají grafy ze souborů všech, takže se nemá co přepsat. Body, které už GitHub převzal do velkých
souborů, se z těch malých zase vyhodí. YouTube: povolení ke čtení, které má PC kvůli zisku (zisk_prijmy.py).

Spouští ho sledování Výroby (vyroba_sledovani.py) po startu PC a hlídá, že žije. Ručně:
  python sberac_pc.py --jednou    jedno kolo a konec (vypíše, co udělal)
  python sberac_pc.py --smycka    pořád dokola (jen jedna kopie)
"""
import calendar
import ctypes
import datetime as dt
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from email.utils import parsedate_to_datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hist  # noqa: E402  (pravidla měření – stejná jako GitHub)
import vyroba_stav  # noqa: E402
import zisk_prijmy  # noqa: E402

SLOZKA = vyroba_stav.SLOZKA
CACHE = r"S:\EDIT\_cache"
PAMET = os.path.join(CACHE, "sberac_pamet.json")
BODY = os.path.join(CACHE, "sberac_body.json")     # moje body, dokud je GitHub nepřevezme (i když je G: odpojený)
STAV = os.path.join(CACHE, "sberac_stav.json")     # tep: pid, kdy naposled co – čte ho hlídač ve vyroba_sledovani
LOG = os.path.join(CACHE, "sberac.log")
MUTEX = "BrawlTrendySberacGrafu"
H = 3600e3
KROK_S = 60
SBER_S, ZVON_S = 30 * 60, 10 * 60
ZIJE_MS = 45 * 60e3           # robot na Googlu zapsal naposledy do 45 min → jede
MAX_DOTAZU = 900
NS_CAP = 55                   # hledání nejnovějších (ze 100 denně) = díl automatiky: robot + PC + stránka DOHROMADY
HLEDANI_MAX = 90              # přes 90 hledání celkem už jen ruční hledání na stránce
VLAKEN = 8

ted_ms = lambda: int(time.time() * 1000)  # noqa: E731

# ---------- 🐦👽 posty hráčů (stejná pravidla jako robot: posty_ v robot-apps-script.gs) ----------
# X z veřejného RSS Google Zpráv, Reddit z Upozornění Google (adresa RSS v _soukrome\reddit_rss.txt, na GitHub nepatří)
REDDIT_RSS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "_soukrome", "reddit_rss.txt")
POSTY_DNU = 7
POSTY_X = ['"brawl stars" site:x.com when:1d', 'brawlstars site:x.com when:1d',
           '"brawl stars" (found OR noticed OR hidden OR secret OR "easter egg" OR teaser OR hint) site:x.com when:2d',
           '"brawl stars" (leak OR leaked OR "sneak peek" OR collab OR "brawl talk") site:x.com when:2d',
           '"brawl stars" (bug OR glitch OR broken OR exploit) site:x.com when:2d',
           '"brawl stars" ("qr code" OR puzzle OR event OR free) site:x.com when:2d',
           '("бравл старс" OR ブロスタ OR 브롤스타즈) site:x.com when:1d']
POSTY_SPAT = re.compile(r"^(.{1,70} \(@\w+\)( on X)?|(reposts|replies|media|posts|likes) by .*|.* reposted|.* - search)$", re.I)
POSTY_18 = re.compile(r"fetish|nsfw|\br ?34\b|rule ?34|hentai|\bporn|onlyfans|🔞|impregnat|lewd", re.I)


def _text(s):
    s = re.sub(r"<!\[CDATA\[|\]\]>", "", s or "")
    for _ in range(2):
        s = re.sub(r"<[^>]+>", " ", html.unescape(s))
    return re.sub(r"\s+", " ", s.replace("\xa0", " ")).strip()


def _tag(x, t):
    m = re.search(rf"<{t}[^>]*>(.*?)</{t}>", x, re.S)
    return m[1] if m else ""


def _klic(t):
    return re.sub(r"[\W_]+", "", re.sub(r"https?://\S+", "", t.lower()))[:60]


def posty_z(xml):
    """Jedna odpověď (RSS Google Zpráv / Atom Upozornění) → [(id, záznam)]"""
    out = []
    for x in re.findall(r"<item>.*?</item>", xml, re.S):
        i = _tag(x, "guid").strip()
        if not re.fullmatch(r"[\w-]{20,400}", i) or not re.search(r'<source url="https://(www\.)?(x|twitter)\.com', x):
            continue
        try:
            pub = int(parsedate_to_datetime(_tag(x, "pubDate")).timestamp() * 1000)
        except Exception:  # noqa: BLE001
            continue
        out.append((i, {"z": "x", "t": re.sub(r" - X$", "", _text(_tag(x, "title")))[:400], "pub": pub}))
    for x in re.findall(r"<entry>.*?</entry>", xml, re.S):
        m = re.search(r'<link [^>]*href="([^"]+)"', x)
        m = m and re.search(r"reddit\.com/r/(\w+)/comments/(\w+)", urllib.parse.unquote(html.unescape(m[1])))
        pub = hist.cas_ms(_tag(x, "published"))
        if not m or not pub:
            continue
        t = re.sub(r" ?: ?r/\w+.*$", "", re.sub(r" ?([:|-] ?(r/\w+|reddit))+\s*$", "", _text(_tag(x, "title")), flags=re.I), flags=re.I)
        out.append((f"r:{m[1]}:{m[2]}", {"z": "reddit", "t": t[:400], "pub": pub, "sn": _text(_tag(x, "content"))[:300]}))
    return out


def log(*a):
    r = time.strftime("%d.%m. %H:%M:%S ") + " ".join(str(x) for x in a)
    try:
        print(r, flush=True)
    except Exception:  # noqa: BLE001
        pass
    try:
        if os.path.exists(LOG) and os.path.getsize(LOG) > 1e6:
            os.replace(LOG, LOG + ".stary")
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(r + "\n")
    except Exception:  # noqa: BLE001
        pass


cti, pis = zisk_prijmy._cti, zisk_prijmy._pis


# ---------- místní čas států (Python na PC nemá databázi časových pásem) ----------
def _nedele(r, m, kolikata):  # den v měsíci: kolikátá neděle (-1 = poslední)
    n = [d for d in range(1, calendar.monthrange(r, m)[1] + 1) if dt.date(r, m, d).weekday() == 6]
    return n[kolikata]


def posun_h(pasmo, u):
    """Posun od UTC v hodinách. pasmo = ('eu'|'us'|'', zimní posun), u = datetime v UTC."""
    pravidlo, z = pasmo
    if pravidlo == "eu":
        od = dt.datetime(u.year, 3, _nedele(u.year, 3, -1), 1)
        do = dt.datetime(u.year, 10, _nedele(u.year, 10, -1), 1)
        return z + (od <= u < do)
    if pravidlo == "us":
        od = dt.datetime(u.year, 3, _nedele(u.year, 3, 1), 2) - dt.timedelta(hours=z)
        do = dt.datetime(u.year, 11, _nedele(u.year, 11, 0), 2) - dt.timedelta(hours=z + 1)
        return z + (od <= u < do)
    return z


def mistni(pasmo, ms=None):
    u = dt.datetime.fromtimestamp((ms or ted_ms()) / 1000, dt.timezone.utc).replace(tzinfo=None)
    return u + dt.timedelta(hours=posun_h(pasmo, u))


PT = ("us", -8)
STATY = {  # id: (jazyk, region, pásmo, hledaný text)
    "it": ("it", "IT", ("eu", 1), None), "de": ("de", "DE", ("eu", 1), None),
    "ru": ("ru", "RU", ("", 3), "brawl stars|бравл старс"), "ua": ("uk", "UA", ("eu", 2), "brawl stars|бравл старс"),
    "pl": ("pl", "PL", ("eu", 1), None), "fr": ("fr", "FR", ("eu", 1), None), "es": ("es", "ES", ("eu", 1), None),
    "br": ("pt", "BR", ("", -3), None), "tr": ("tr", "TR", ("", 3), None),
    "jp": ("ja", "JP", ("", 9), "brawl stars|ブロスタ"), "kr": ("ko", "KR", ("", 9), "brawl stars|브롤스타즈"),
    "en": ("en", "US", ("us", -5), None), "cz": ("cs", "CZ", ("eu", 1), None)}


# ---------- YouTube ----------
class Kvota(Exception):
    pass


class YT:
    def __init__(self):
        self.tok, self.do = None, 0
        self.n = {"s": 0, "q": 0}  # 💰 kolik toho tenhle proces spotřeboval od posledního zápisu do společného počítadla

    def pristup(self):
        if not self.tok or time.time() > self.do:
            self.tok = zisk_prijmy._pristup()
            if not self.tok:
                raise RuntimeError("PC nemá povolení ke čtení YouTube (zisk_prijmy.py --prihlasit)")
            self.do = time.time() + 50 * 60
        return self.tok

    def get(self, co, **p):
        url = f"https://www.googleapis.com/youtube/v3/{co}?" + urllib.parse.urlencode(p)
        for pokus in range(3):
            try:
                req = urllib.request.Request(url, headers={"Authorization": "Bearer " + self.pristup()})
                with urllib.request.urlopen(req, timeout=40) as r:
                    d = json.loads(r.read().decode())
                self.n["q"] += 1
                self.n["s"] += co == "search"
                return d
            except urllib.error.HTTPError as e:
                t = e.read().decode(errors="replace")[:400]
                if e.code == 401:
                    self.tok = None
                elif e.code in (403, 429) and re.search(r"quota|rateLimit", t, re.I):
                    raise Kvota(t[:160]) from None
                elif e.code < 500:
                    raise RuntimeError(f"YouTube {e.code}: {t[:200]}") from None
            except (urllib.error.URLError, TimeoutError, ConnectionError, OSError):
                pass
            time.sleep(2 + 4 * pokus)
        raise RuntimeError("YouTube neodpovídá")


# ---------- sběrač ----------
class Sberac:
    def __init__(self):
        self.yt = YT()
        m = cti(PAMET, {}) or {}
        self.sou = m.get("sou") or {}      # soubor se seznamem videí → {mt, at, typ, ids:{id: minuta vydání}}
        self.last = m.get("last") or {}    # video → [minuta posledního měření, zhlédnutí]
        self.chk = m.get("chk") or {}      # video → minuta, kdy se naposled zkoušelo (beze změny / smazané)
        self.velke = m.get("velke") or {}  # soubor s body → mt, který už mám přečtený
        self.zv = m.get("zv") or {}        # zvoneček: slots, vse_at, ns_last, ns_d, ns_n, nw
        self.pip = m.get("pip") or {}      # kdy naposled pípl mobil
        self.qs = m.get("qs") or {}        # 💰 moje dnešní spotřeba {d, s, q}
        self.body = cti(BODY, {}) or {}
        self.stav = cti(STAV, {}) or {}
        self.soubory = []

    def uloz(self):
        pis(PAMET, {"sou": self.sou, "last": self.last, "chk": self.chk, "velke": self.velke, "zv": self.zv, "pip": self.pip, "qs": self.qs})
        pis(BODY, self.body)

    def tep(self, **kw):
        self.stav.update(kw, pid=os.getpid(), t=ted_ms())
        try:
            pis(STAV, self.stav)
        except Exception:  # noqa: BLE001
            pass

    # --- 💰 společné počítadlo limitů YouTube (stránka, robot, PC a GitHub mají dohromady 100 hledání a 10 000 dotazů denně)
    def pocitadlo(self):
        den, n = mistni(PT).strftime("%Y-%m-%d"), self.yt.n
        novy = self.qs.get("d") != den
        if not (novy or n["s"] or n["q"]):
            return
        if novy:
            self.qs = {"d": den, "s": 0, "q": 0}
        self.qs["s"] += n["s"]
        self.qs["q"] += n["q"]
        self.yt.n = {"s": 0, "q": 0}
        # robot ani GitHub si soubor založit nesmí / neumí → připravit jim ho (dál si ho píšou sami)
        for jm in ("github-action", "github"):
            if not os.path.exists(os.path.join(SLOZKA, f"s_bt_qs__{jm}.json")):
                self.na_disk(os.path.join(SLOZKA, f"s_bt_qs__{jm}.json"), {"k": "bt_qs", "v": {}, "t": 0})
        self.na_disk(os.path.join(SLOZKA, "s_bt_qs__pc.json"), {"k": "bt_qs", "v": {"pc": {
            **self.qs, "who": "", "dev": "🖥️", "at": ted_ms(), "last": self.zv.get("ns_last") or {}}}, "t": ted_ms()})
        self.uloz()

    def ostatni(self, den):
        """(hledání automatiky, hledání všech, kdy kdo naposled prohledal stát) za dnešek, beze mě."""
        radky, posl = {}, {}
        for n, cesta, _ in self.soubory:
            if n.startswith("s_bt_qs__"):
                for i, e in ((self.nacti(cesta) or {}).get("v") or {}).items():
                    if isinstance(e, dict) and (e.get("at") or 0) > (radky.get(i, {}).get("at") or 0):
                        radky[i] = e
        auto = vse = 0
        for i, e in radky.items():
            if i == "pc" or e.get("who"):
                continue
            if e.get("d") == den:
                vse += e.get("s") or 0
                auto += (e.get("s") if i == "robot" else e.get("n")) or 0
            for cid, t in (e.get("last") or {}).items():
                posl[cid] = max(posl.get(cid, 0), t)
        return auto, vse, posl

    # --- Disk
    def projdi(self):
        self.soubory = [(e.name, e.path, int(e.stat().st_mtime * 1000)) for e in os.scandir(SLOZKA)
                        if e.name.startswith("s_bt_") and e.name.endswith(".json")]
        # kdy naposledy psal robot na Googlu: horké soubory grafů a zvoneček
        self.google = max([mt for n, _, mt in self.soubory if "__github-action-hot" in n] or [0])
        self.google_zv = max([mt for n, _, mt in self.soubory if n.startswith("s_bt_new__github-action")] or [0])

    @staticmethod
    def nacti(cesta):
        try:
            with open(cesta, encoding="utf-8") as f:
                d = json.load(f)
            return d if isinstance(d, dict) and isinstance(d.get("v"), dict) else None
        except Exception:  # noqa: BLE001
            return None

    def seznamy(self):
        """Seznamy videí (Novinky/Týden/Měsíc všech států od všech lidí + uložené kanály) – jen změněné soubory."""
        ted, zive = ted_ms(), set()
        for n, cesta, mt in self.soubory:
            typ = "k" if n.startswith("s_bt_chs_") else "s" if re.match(r"s_bt_c_.+_(day|week|month)__", n) else ""
            if not typ:
                continue
            zive.add(n)
            o = self.sou.get(n)
            if o and (o["mt"] == mt or ted - o["at"] < 25 * 60e3):
                continue
            d = self.nacti(cesta)
            if d is None:
                continue  # (zůstane, co vím z minula; zkusí se příště)
            ids = {}
            for it in d["v"].get("items") or []:
                tp = hist.cas_ms(it.get("pub"))
                if tp and it.get("id") and (typ == "k" or ted - tp < 30 * 24 * H):
                    ids[it["id"]] = tp // 60000
            self.sou[n] = {"mt": mt, "at": ted, "typ": typ, "ids": ids}
        for n in [n for n in self.sou if n not in zive]:
            del self.sou[n]
        pub, kan = {}, {}
        for o in self.sou.values():
            for i, m in o["ids"].items():
                if o["typ"] == "k":
                    kan[i] = m * 60000
                elif ted - m * 60000 < 30 * 24 * H:
                    pub[i] = m * 60000
        for i, e in (self.zv.get("nw") or {}).items():  # 🔔 nová videa kanálů ještě nejsou v seznamech
            tp = hist.cas_ms(e.get("pub"))
            if not e.get("s") and i not in pub and tp and ted - tp < 3 * 24 * H:
                pub[i] = tp
        self.n_kan = sum(1 for i in kan if i not in pub)
        for i, tp in kan.items():
            pub.setdefault(i, tp)
        return pub

    def prevezmi(self):
        """Co změřili ostatní: horké soubory robota vždy, velké (GitHub) nejvýš co 2 h, soubory stránek jen poprvé."""
        ted, poprve = ted_ms(), not self.last
        for n, cesta, mt in self.soubory:
            if not n.startswith("s_bt_h_") or n.endswith("__pc.json"):
                continue
            horky, velky = "__github-action-hot" in n, n.endswith("__github-action.json")
            if not (horky or velky or poprve) or self.velke.get(n, [0])[0] == mt:
                continue
            if velky and not poprve and ted - self.velke.get(n, [0, 0])[1] < 2 * H:
                continue
            d = self.nacti(cesta)
            if d is None:
                continue
            for vid, p in d["v"].items():
                if p and p[-1][0] // 60000 > self.last.get(vid, [0])[0]:
                    self.last[vid] = [p[-1][0] // 60000, p[-1][1]]
            if velky:  # moje body, které už ve velkém souboru jsou (nebo tam při prořídnutí vypadly), dál nedržet
                b = self.body.get(d.get("k")) or {}
                for vid in list(b):
                    maji = {x[0] for x in d["v"].get(vid) or []}
                    plno = len(maji) >= hist.HIST_MAX and max(maji) >= b[vid][-1][0]
                    b[vid] = [] if plno else [x for x in b[vid] if x[0] not in maji]
                    if not b[vid]:
                        del b[vid]
            self.velke[n] = [mt, ted]

    # --- 📈 zhlédnutí
    def sber(self):
        t0, ted = time.time(), ted_ms()
        self.projdi()
        self.prevezmi()
        pub = self.seznamy()
        if len(pub) < 100:
            raise RuntimeError(f"na Disku vidím jen {len(pub)} videí – něco je špatně, neměřím")
        google = ted - self.google < ZIJE_MS
        due = []
        for vid, tp in pub.items():
            posl = max(self.last.get(vid, [0])[0], self.chk.get(vid, 0)) * 60e3
            kazdych = hist.kdy_znovu(vid, ted - tp)
            if google:  # robot na Googlu jede → jen to, co nestihl
                kazdych = kazdych * 1.5 + 20 * 60e3
            if ted - posl >= kazdych - 3 * 60e3:
                due.append(vid)
        due.sort(key=lambda v: -pub[v])
        casti = [due[i:i + 50] for i in range(0, len(due), 50)][:MAX_DOTAZU]
        minuta, mereno, konec, chyb = ted // 60000, 0, "", 0

        def jeden(ids):
            if konec:
                return None
            return self.yt.get("videos", part="statistics", maxResults=50, id=",".join(ids)).get("items") or []

        self.yt.pristup()
        with ThreadPoolExecutor(VLAKEN) as ex:
            for ids, f in [(c, ex.submit(jeden, c)) for c in casti]:
                try:
                    r = f.result()
                except Kvota as e:
                    konec = konec or f"denní kvóta YouTube: {e}"
                    continue
                except Exception as e:  # noqa: BLE001
                    chyb += 1
                    log("dotaz selhal:", e)
                    continue
                if r is None:
                    continue
                mam = set()
                for x in r:
                    vid, zhl = x["id"], int((x.get("statistics") or {}).get("viewCount") or 0)
                    mam.add(vid)
                    mereno += 1
                    l = self.last.get(vid)
                    if l and l[1] == zhl and minuta - l[0] < 12 * 60:
                        self.chk[vid] = minuta  # nic nového – jen si zapamatovat kontrolu
                        continue
                    self.body.setdefault(hist.bucket(vid), {}).setdefault(vid, []).append([ted, zhl])
                    self.last[vid] = [minuta, zhl]
                for vid in ids:
                    if vid not in mam:
                        self.chk[vid] = minuta  # smazané / soukromé video – nezkoušet každé kolo
        for d in (self.last, self.chk):
            for vid in [v for v in d if v not in pub]:
                del d[vid]
        zapsano = self.zapis()
        self.uloz()
        # kolik videí je opravdu změřených včas (tohle je těch „100 %“)
        vcas = sum(1 for v, tp in pub.items() if ted_ms() - max(self.last.get(v, [0])[0], self.chk.get(v, 0)) * 60e3
                   <= hist.kdy_znovu(v, ted - tp) * (1.5 if google else 1) + 35 * 60e3)
        proc = 100 * vcas / len(pub)
        log(f"📈 videí {len(pub)} (z kanálů {self.n_kan}) · na řadě {len(due)} · změřeno {mereno} · dotazů {len(casti)}"
            f" · zapsáno souborů {zapsano} · včas {proc:.1f} % · {time.time() - t0:.0f} s"
            + (" · robot na Googlu jede" if google else " · robot na Googlu stojí") + (f" · {konec}" if konec else ""))
        if konec:
            self.stav["kvota_do"] = ted_ms() + 60 * 60e3
        if not casti or mereno:
            self.tep(sber=ted_ms(), videi=len(pub), vcas=round(proc, 1), zmereno=mereno, chyba=konec or (f"{chyb} dotazů selhalo" if chyb else ""))
        elif not konec:
            raise RuntimeError("YouTube nevrátil ani jedno video")

    def zapis(self):
        n = 0
        for b in [f"bt_h_{i:x}" for i in range(16)]:
            v = {vid: hist.thin(p) for vid, p in (self.body.get(b) or {}).items() if p and ted_ms() - p[-1][0] < hist.HIST_DAYS * 24 * H}
            self.body[b] = v
            otisk = f"{len(v)}·{sum(len(p) for p in v.values())}·{max((p[-1][0] for p in v.values()), default=0)}"
            cil = os.path.join(SLOZKA, f"s_{b}__pc.json")
            if self.velke.get("pc·" + b) == otisk and os.path.exists(cil):
                continue
            self.na_disk(cil, {"k": b, "v": v, "t": ted_ms()})
            self.velke["pc·" + b] = otisk
            n += 1
        return n

    @staticmethod
    def na_disk(cil, doc):
        # celý soubor bokem a pak jedním krokem na místo (Drive nahrává jen hotové verze); „~“ = stránka ho nevidí
        tmp = os.path.join(SLOZKA, "~sber_" + os.path.basename(cil) + ".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(json.dumps(doc, ensure_ascii=False, separators=(",", ":")))
        os.replace(tmp, cil)

    # --- 🔔 nová videa (jen když je nehledá robot na Googlu)
    def zvonecek(self):
        t0, ted, zv = time.time(), ted_ms(), self.zv
        self.projdi()
        if ted - self.google_zv < ZIJE_MS:
            self.tep(zvonek=ted)
            return
        # kanály: 📌 ručně přidané + nejčastější sledované (150 na stát) – seznam nejvýš jednou za hodinu
        if ted - zv.get("kan_at", 0) > H or not zv.get("man"):
            man, auto, per = {}, {}, {}
            for n, cesta, _ in self.soubory:
                m = re.match(r"s_bt_ch_([a-z]+)__", n)
                d = self.nacti(cesta) if m else None
                for i, e in ((d or {}).get("v") or {}).items():
                    if not isinstance(e, dict):
                        continue
                    if e.get("manual"):
                        man[i] = m[1]
                    elif e.get("ids"):
                        p = per.setdefault(m[1], {})
                        p[i] = max(p.get(i, 0), len(e["ids"]))
            for cid, p in per.items():
                for i in sorted(p, key=lambda i: -p[i])[:150]:
                    if i not in man:
                        auto[i] = cid
            if not man and not auto:
                raise RuntimeError("na Disku nejsou sledované kanály")
            zv.update(man=man, auto=auto, kan_at=ted)
        man, auto, sloty = zv["man"], zv["auto"], zv.get("sloty") or {}
        vse, kan = ted - zv.get("vse_at", 0) > 4 * H, dict(man)
        minuta = ted // 60000 % 1440
        if vse:
            kan.update(auto)
        else:  # ⏰ kanály, které vydávají pravidelně, se kolem svého času kontrolují pokaždé
            for i, m in sloty.items():
                if i in auto and ((minuta - m) % 1440 <= 80 or (minuta - m) % 1440 >= 1420):
                    kan[i] = auto[i]
        nw = {i: e for i, e in (zv.get("nw") or {}).items() if ted - hist.cas_ms(e.get("pub")) < 4 * 24 * H}
        A, Y = "{http://www.w3.org/2005/Atom}", "{http://www.youtube.com/xml/schemas/2015}"

        def rss(i):
            try:
                with urllib.request.urlopen("https://www.youtube.com/feeds/videos.xml?channel_id=" + i, timeout=20) as r:
                    k = ET.fromstring(r.read())
                return [(e.findtext(Y + "videoId"), e.findtext(A + "published")) for e in k.findall(A + "entry")]
            except Exception:  # noqa: BLE001
                return None

        ids, novych, ok = list(kan), 0, 0
        with ThreadPoolExecutor(VLAKEN) as ex:
            for i, vids in zip(ids, ex.map(rss, ids)):
                if vids is None:
                    continue
                ok += 1
                mins = []
                for vid, pub in vids:
                    tp = hist.cas_ms(pub)
                    if ted - tp < 14 * 24 * H:
                        mins.append(tp // 60000 % 1440)
                    if vid and vid not in nw and ted - tp < 24 * H:
                        nw[vid] = {"cid": kan[i], "pub": pub, "ch": i, "at": ted}
                        novych += 1
                if vse and i in auto:
                    s = self.slot(mins)
                    sloty.pop(i, None) if s is None else sloty.__setitem__(i, s)
        if vse and ok >= len(ids) * 0.5:
            zv["vse_at"] = ted
        zv["sloty"] = sloty
        hledani, z_hledani = self.nejnovejsi(nw, ted)
        zv["nw"] = nw
        # (počet hledání je v bt_qs; s: 0 = starší verze stránky ho nesečte dvakrát)
        robot = {"at": ted, "d": self.qs.get("d", ""), "s": 0, "last": zv.get("ns_last") or {}, "kdo": "pc"}
        self.na_disk(os.path.join(SLOZKA, "s_bt_new__pc.json"), {"k": "bt_new", "v": {**nw, "_robot": robot}, "t": ted})
        self.uloz()
        self.tep(zvonek=ted_ms())
        if vse or novych or z_hledani:
            log(f"🔔 kanálů {len(ids)} (odpovědělo {ok}) · nových videí {novych} · hledání {hledani} (+{z_hledani}), dnes {self.qs.get('s', 0) + self.yt.n['s']} · {time.time() - t0:.0f} s")

    @staticmethod
    def slot(mins):  # obvyklý čas vydávání: aspoň 3 videa do ±45 min od sebe
        nej, kolik = None, 0
        for m in mins:
            n = sum(1 for x in mins if min(abs(x - m), 1440 - abs(x - m)) <= 45)
            if n > kolik:
                nej, kolik = m, n
        return nej if kolik >= 3 else None

    def nejnovejsi(self, nw, ted):
        """🕐 Nejnovější videa států hledáním (stejné intervaly jako robot: nsEvery_). Díl automatiky se uvolňuje postupně do 9:00."""
        zv, pt = self.zv, mistni(PT)
        den, posl = pt.strftime("%Y-%m-%d"), zv.setdefault("ns_last", {})
        if ted < zv.get("ns_stop", 0):
            return 0, 0
        ja = (self.qs.get("s", 0) if self.qs.get("d") == den else 0) + self.yt.n["s"]
        auto, vse, jini = self.ostatni(den)
        auto, vse = auto + ja, vse + ja
        for cid, t in jini.items():
            posl[cid] = max(posl.get(cid, 0), t)
        strop = NS_CAP * min(1, (pt.hour + pt.minute / 60 + 6) / 24)
        rada = []
        for cid, (_, _, pasmo, _) in STATY.items():
            m = mistni(pasmo, ted)
            if not 7 <= m.hour < 23:
                continue
            if m.weekday() >= 5:
                kazdych = 180 if 8 <= m.hour < 17 else 360
            else:
                kazdych = 150 if 12 <= m.hour < 17 else 300
            if ted - posl.get(cid, 0) >= kazdych * 60e3 - 5 * 60e3:
                rada.append(cid)
        kolik = pridano = 0
        for cid in sorted(rada, key=lambda c: posl.get(c, 0))[:2]:
            if auto >= strop or vse >= HLEDANI_MAX or ted < self.stav.get("kvota_do", 0):
                break
            jaz, reg, _, q = STATY[cid]
            try:
                od = dt.datetime.fromtimestamp((ted - 24 * H) / 1000, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                r = self.yt.get("search", part="snippet", type="video", order="date", maxResults=50, q=q or "brawl stars",
                                relevanceLanguage=jaz, regionCode=reg, publishedAfter=od)
            except Kvota as e:
                log("🕐 hledání Google odmítl, za hodinu znovu:", e)
                zv["ns_stop"] = ted + H
                break
            except Exception as e:  # noqa: BLE001
                log("🕐 hledání", cid, e)
                break
            auto, vse, kolik = auto + 1, vse + 1, kolik + 1
            posl[cid] = ted
            for it in r.get("items") or []:
                vid = (it.get("id") or {}).get("videoId")
                if vid and vid not in nw:
                    nw[vid] = {"cid": cid, "pub": it["snippet"]["publishedAt"], "ch": it["snippet"]["channelId"], "at": ted, "s": 1}
                    pridano += 1
        return kolik, pridano

    # --- 🐦👽 posty hráčů z X a Redditu (když je do 100 min stáhl robot, nedělá se nic)
    def posty(self):
        ted, cil = ted_ms(), os.path.join(SLOZKA, "s_bt_posty__github-action.json")
        if not os.path.exists(cil):  # robot si soubor založit nesmí → připravit mu ho
            self.na_disk(cil, {"k": "bt_posty", "v": {}, "t": 0})
        robot = (((self.nacti(cil) or {}).get("v") or {}).get("_robot") or {}).get("at", 0)
        if ted - max(robot, self.zv.get("posty_at", 0)) < 100 * 60e3:
            return
        adresy = ["https://news.google.com/rss/search?" + urllib.parse.urlencode({"q": q, "hl": "en-US", "gl": "US", "ceid": "US:en"}) for q in POSTY_X]
        try:
            with open(REDDIT_RSS, encoding="utf-8-sig") as f:
                adresy += [u for u in f.read().split() if re.match(r"https://www\.google\.[a-z.]+/alerts/feeds/", u)]
        except OSError:
            pass

        def stahni(u):
            try:
                with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0 (compatible; feed-reader)"}), timeout=20) as r:
                    return r.read().decode("utf-8", "replace")
            except Exception:  # noqa: BLE001
                return None

        moje = os.path.join(SLOZKA, "s_bt_posty__pc.json")
        v = {i: e for i, e in ((self.nacti(moje) or {}).get("v") or {}).items() if i[0] != "_" and ted - e["pub"] < POSTY_DNU * 24 * H}
        uz, novych, ok = {e["z"] + _klic(e["t"]) for e in v.values()}, 0, 0
        with ThreadPoolExecutor(3) as ex:
            for xml in ex.map(stahni, adresy):
                if xml is None:
                    continue
                ok += 1
                for i, e in posty_z(xml):
                    k = _klic(e["t"])
                    if i in v or len(k) < 8 or ted - e["pub"] >= POSTY_DNU * 24 * H or e["z"] + k in uz or POSTY_SPAT.match(e["t"]) or POSTY_18.search(e["t"]):
                        continue
                    uz.add(e["z"] + k)
                    v[i] = e
                    novych += 1
        if not ok:
            raise RuntimeError("Google Zprávy neodpovídají")
        n = {z: sum(1 for e in v.values() if e["z"] == z) for z in ("x", "reddit")}
        v["_robot"] = {"at": ted, **n, "kdo": "pc"}
        self.na_disk(moje, {"k": "bt_posty", "v": v, "t": ted})
        self.zv["posty_at"] = ted
        self.uloz()
        log(f"🐦 posty hráčů +{novych} (X {n['x']}, Reddit {n['reddit']}) · kanálů {ok}/{len(adresy)}")

    # --- 🩺 hlídání všech tří sběračů
    def hlidej(self):
        ted = ted_ms()

        def pipni(co, kazdych_h, titul, text):
            if ted - self.pip.get(co, 0) > kazdych_h * H and 9 <= time.localtime().tm_hour < 22:
                self.pip[co] = ted
                log("📲", titul)
                vyroba_stav.upozorni(titul, text)
                self.uloz()

        self.projdi()
        g = ted - self.google
        self.stav["google"] = self.google
        if g > 12 * H:
            pipni("google", 24 * 7, "🤖 Robot na Googlu stojí",
                  f"Už {int(g // (24 * H))} dní – grafy zatím měří PC a GitHub, takže se nic neztrácí (jen v noci řidčeji). "
                  "Oprava: Apps Script „Brawl Trendy robot“ → funkce nastavit → ▶ Spustit → povolit.")
        try:  # veřejný seznam běhů (bez přihlášení)
            req = urllib.request.Request("https://api.github.com/repos/Samuel440/brawl-trendy/actions/workflows/grafy.yml/runs?status=success&per_page=1",
                                         headers={"User-Agent": "sberac"})
            with urllib.request.urlopen(req, timeout=30) as r:
                b = (json.loads(r.read().decode()).get("workflow_runs") or [{}])[0]
            gh = hist.cas_ms(b.get("created_at"))
            self.stav["github"] = gh
            if gh and ted - gh > 26 * H:
                pipni("github", 24 * 3, "🤖 Sběr grafů na GitHubu stojí", f"Poslední dobrý běh před {int((ted - gh) // H)} h. PC měří dál.")
        except Exception as e:  # noqa: BLE001
            log("GitHub se nepodařilo zkontrolovat:", e)
        s = self.stav.get("sber") or ted
        if ted - s > 3 * H and time.time() - START > 3 * 3600:
            pipni("pc", 24, "🖥️ PC sběrač grafů nic nezměřil", f"Už {int((ted - s) // H)} h: {self.stav.get('chyba') or 'neznámá chyba'}")
        self.tep()


START = time.time()


def smycka():
    k = ctypes.windll.kernel32
    k.CreateMutexW.restype = ctypes.c_void_p
    drzim = k.CreateMutexW(None, False, MUTEX)  # noqa: F841 (držet po celou dobu běhu)
    if k.GetLastError() == 183:
        return
    log("▶ sběrač na PC běží, pid", os.getpid())
    s = Sberac()
    s.tep()
    dalsi = {"zvonecek": time.time() + 5, "sber": time.time() + 20, "posty": time.time() + 90, "hlidej": time.time() + 600}
    kazdych = {"zvonecek": ZVON_S, "sber": SBER_S, "posty": 20 * 60, "hlidej": 3 * 3600}
    while True:
        for co in ("zvonecek", "sber", "posty", "hlidej"):
            if time.time() < dalsi[co]:
                continue
            dalsi[co] = time.time() + kazdych[co]
            if not os.path.isdir(SLOZKA):  # Disk G: ještě nenaběhl / je odpojený → zkusit za chvíli
                dalsi[co] = time.time() + 120
                s.stav["chyba"] = "disk G: není připojený (Google Drive pro počítač)"
                continue
            if co == "sber" and ted_ms() < s.stav.get("kvota_do", 0):
                dalsi[co] = s.stav["kvota_do"] / 1000 + 30
                continue
            try:
                getattr(s, co)()
            except Exception as e:  # noqa: BLE001
                log(f"⚠ {co}: {type(e).__name__}: {e}")
                s.stav["chyba"] = f"{co}: {e}"[:300]
                dalsi[co] = time.time() + min(kazdych[co], 300)  # po chybě zkusit znovu za 5 min
            try:
                s.pocitadlo()
            except Exception as e:  # noqa: BLE001
                log("💰 počítadlo:", e)
        s.tep()
        time.sleep(KROK_S)


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    # IDLE priorita – OBS, hra ani DaVinci to nesmí poznat
    ctypes.windll.kernel32.SetPriorityClass(ctypes.c_void_p(-1), 0x40)
    if "--smycka" in sys.argv:
        smycka()
    else:
        S = Sberac()
        S.zvonecek()
        S.sber()
        S.posty()
        S.pocitadlo()

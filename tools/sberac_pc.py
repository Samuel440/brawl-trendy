"""🖥️ SBĚRAČ GRAFŮ NA PC (25/12 „furt se ten bot zastavuje a nekontroluje 100% statistiky, oprav to jednou navždy“)

Robot na Googlu od 14. 12. stál (Google mu nedal povolení k Disku) a nikdo ho nezastoupil: GitHub měří jen 3–6× denně
a 13 000 starších videí z uložených kanálů se neměřilo nikdy. Tenhle sběrač běží na PC, robota nepotřebuje a dělá totéž:
  📈 co 30 min změří všechna videa, která už mají být změřená znovu (pravidla společná s GitHubem: hist.py)
  🔔 co 10 min nová videa 📌 kanálů z RSS, co 4 h všech sledovaných kanálů + nejnovější videa hledáním podle místního času
     – jen když tohle zrovna nedělá robot na Googlu
  🐦👽 co 5 min posty z X, Redditu, Telegramu Chosena a videa ověřených kanálů do „Bugy & leaky“ (postupně, ať Google neodmítne)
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
# X a Reddit z veřejného RSS Google Zpráv, r/Brawlstars a X účty Chosen + Brawl Stars navíc z Upozornění Google (tam je i číslo postu
# → oficiální vložený post: fotka a u X i lajky; adresy RSS jsou v _soukrome\reddit_rss.txt, na GitHub nepatří), Chosen z veřejné stránky jeho Telegramu (fotky), videa z RSS YouTube (bez kvóty)
REDDIT_RSS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "_soukrome", "reddit_rss.txt")
POSTY_DNU, POSTY_DNU_ZDROJ, POSTY_MAX = 7, 30, 900
# ⭐ ověřené zdroje (26/12 „brawl chosen, ash brawl a vývojáře“): od nich se bere všechno. Jména a role zná stránka (ZDROJE).
# „Nevyřazuj účty, co napsaly před 2 lety“ (26/12): tichý vývojář je nejcennější, když se ozve → hlídají se pořád, celá skupina
# jedním dotazem (nejvýš 5 jmen – při víc jménech Google přestane řadit podle času); kdo přesně psal, řekne hned potom jeho vlastní kanál.
# @Frank_Supercell je dnes parodie, Frank píše jako FTMKeienburg.
SKUPINY_X = {"?dev": (10, ["Dani_Supercell", "Paula_Supercell", "MarzioBaca", "FTMKeienburg", "AJfromBrawl"]),
             "?tvurce": (20, ["AshBrawlStars", "AshBS_", "KairosTime_YT", "Lex_YouTube", "SpenLC"])}
ZDROJE_X = {"BrawlStars": 10, "BrawlNetworkX": 15, "Ark_BrawlStars": 60, "zeleph_bs": 60, **{h: 120 for _, s in SKUPINY_X.values() for h in s}}
ZDROJE_YT = ["UC0zi-7Zx7WUlQrDsJo88TQw", "UC874WmmCVtIwTG4gQbWHKUQ", "UCooVYzDxdwTtGYAkcPmOgOw", "UCmG2EhfOwSjpPMX4LjGY__A",
             "UCsuS8BRN4y6_QoBvAqTtSSg", "UCUZks0tPvD_ZbNwtBzyR_JQ", "UC4yh9rj_cPT77it63N14HQg", "UCcvJdy945lh9KNQnW2yr_0A"]
POSTY_Q = [('"brawl stars" site:x.com when:1d', 15), ('site:reddit.com/r/Brawlstars when:1d', 15), ('brawlstars site:x.com when:1d', 40),
           ('"brawl stars" (found OR noticed OR hidden OR secret OR "easter egg" OR teaser OR hint) site:x.com when:2d', 40),
           ('"brawl stars" (leak OR leaked OR "sneak peek" OR collab OR "brawl talk") site:x.com when:2d', 40),
           ('"brawl stars" (bug OR glitch OR broken OR exploit) site:x.com when:2d', 40),
           ('"brawl stars" ("qr code" OR puzzle OR event OR free) site:x.com when:2d', 60),
           ('("бравл старс" OR ブロスタ OR 브롤스타즈) site:x.com when:1d', 60)]
POSTY_SPAT = re.compile(r"^(.{1,70} \(@\w+\)( on X)?|(reposts|replies|media|posts|likes) by .*|.* reposted|.* - search|(r/)?brawl ?stars)$", re.I)
POSTY_18 = re.compile(r"fetish|nsfw|\br ?34\b|rule ?34|hentai|\bporn|onlyfans|🔞|impregnat|lewd", re.I)
OBECNY_TAG = re.compile(r"^(brawl_?stars?\w*|brawl|shorts?|supercell|gaming|games?|viral|fyp|bs|esports?|mobilegame\w*)$")


def posty_tema(v, ted):
    """Hashtagy, které teď používají ověřené zdroje (#Brawlidays…) → podle nich se hledají i posty bez slov „Brawl Stars“"""
    n = {}
    for e in v.values():
        if e.get("a") and ted - e["pub"] < 10 * 24 * H:
            for h in {x.lower() for x in re.findall(r"#(\w{4,30})", e["t"] + " " + e.get("sn", ""))}:
                if not OBECNY_TAG.match(h):
                    n[h] = n.get(h, 0) + 1
    return sorted(sorted(n), key=lambda h: -n[h])[:5]


def posty_kanaly(tema, reddit):
    """[(klíč, po kolika minutách, adresa, autor)] – gn: = Google Zprávy (ty se dávkují)"""
    gn = lambda q: "https://news.google.com/rss/search?" + urllib.parse.urlencode({"q": q, "hl": "en-US", "gl": "US", "ceid": "US:en"})
    k = [("tg:brawlnetworkx", 5, "https://t.me/s/brawlnetworkx", "BrawlNetworkX")]
    k += [(f"al:{i}", 5, u, "") for i, u in enumerate(reddit)]
    k += [("yt:" + c, 15, "https://www.youtube.com/feeds/videos.xml?channel_id=" + c, c) for c in ZDROJE_YT]
    k += [("gn:" + s, m, gn(" OR ".join("site:x.com/" + h for h in l) + " when:30d"), s) for s, (m, l) in SKUPINY_X.items()]
    k += [("gn:@" + h, m, gn(f"site:x.com/{h} when:14d"), h) for h, m in ZDROJE_X.items()]
    k += [(f"gn:{i}", m, gn(q), "") for i, (q, m) in enumerate(POSTY_Q)]
    return k + [("gn:tema", 15, gn("(" + " OR ".join(f'"{h}"' for h in [*tema, "starr park"]) + ") site:x.com when:1d"), "")]


def _text(s):
    s = re.sub(r"<!\[CDATA\[|\]\]>", "", s or "")
    for _ in range(2):
        s = re.sub(r"<[^>]+>", " ", html.unescape(s))
    return re.sub(r"\s+", " ", s.replace("\xa0", " ")).strip()


def _tag(x, t):
    m = re.search(rf"<{t}[^>]*>(.*?)</{t}>", x, re.S)
    return m[1] if m else ""


# (26/12) Upozornění Google: první dávka je bez data (rok 1970) a občas přijde i dávno starý post → stáří hlídá pořadové číslo postu
# (Reddit jich přidá asi 1,4 milionu denně; nejnovější v kanálu = jeho datum, nebo teď). Z úryvku se maže omáčka stránky.
REDDIT_DENNE = 1.4e6
POSTY_OMACKA = re.compile(r"(\S+ · )?\S+ Open\. Upvote .*$|\S+ subscribers in the \w+ community\..*$|This video cannot be played\.( \.\.\.)?", re.I)


def _klic(t):
    return re.sub(r"[\W_]+", "", re.sub(r"https?://\S+", "", t.lower()))[:60]


def _pocet(s):
    m = re.match(r"([\d.,]+)([KM]?)", s or "", re.I)
    return int(float(m[1].replace(",", "")) * {"": 1, "K": 1e3, "M": 1e6}[m[2].upper()]) if m and re.search(r"\d", m[1]) else 0


# (26/12 „u X chybí lajky“) z čísla postu na X je vidět i přesný čas; Google Zprávy číslo nemají, ale čas mají na vteřinu stejný → tak se
# pozná, že jde o tentýž post. POZOR: „32 likes“ v úryvku Upozornění patří cizí odpovědi pod postem, ne postu → nebrat.
X_ID = re.compile(r"(?:x|twitter)\.com/(\w{1,15})/status(?:es)?/(\d{15,20})")
X_NAZEV = re.compile(r'(?:.{1,60}? on X: )?["“]\s*(.*?)\s*(?:["”] / X|\.\.\.|…)?$')


def _stejny_x(a, b):
    if abs(a["pub"] - b["pub"]) > 3000:
        return False
    if a.get("a") and a.get("a") == b.get("a"):
        return True
    k, m = _klic(a["t"]), _klic(b["t"])
    n = len(os.path.commonprefix([k, m]))
    return n >= 25 or (n >= 10 and n == min(len(k), len(m)))


POSTY_HLASY = re.compile(r"^([\d.,]+[KM]?) votes?, ([\d.,]+[KM]?) comments?\.\s*", re.I)
_reddit_t = lambda s: re.sub(r" ?: ?r/\w+.*$", "", re.sub(r" ?([:|-] ?(r/\w+|reddit))+\s*$", "", _text(s), flags=re.I), flags=re.I)  # noqa: E731


def posty_z(xml, autor=""):
    """Jedna odpověď (RSS Google Zpráv / Atom Upozornění / Atom YouTube / stránka Telegramu) → [(id, záznam)]"""
    out, a = [], {"a": autor} if autor else {}
    for x in re.findall(r"<item>.*?</item>", xml, re.S):
        i, s = _tag(x, "guid").strip(), re.search(r'<source url="https://(?:www\.)?(x|twitter|reddit)\.com', x)
        if not s or not re.fullmatch(r"[\w-]{20,400}", i):
            continue
        try:
            pub = int(parsedate_to_datetime(_tag(x, "pubDate")).timestamp() * 1000)
        except Exception:  # noqa: BLE001
            continue
        if s[1] == "reddit":
            out.append((i, {"z": "reddit", "t": _reddit_t(_tag(x, "title"))[:400], "pub": pub}))
        else:
            out.append((i, {"z": "x", "t": re.sub(r" - X$", "", _text(_tag(x, "title")))[:400], "pub": pub, **a}))
    red = []
    for x in re.findall(r"<entry>.*?</entry>", xml, re.S):
        y = _tag(x, "yt:videoId").strip()
        if re.fullmatch(r"[\w-]{11}", y):
            m = lambda r: int((re.search(r, x) or [0, 0])[1])  # noqa: E731,B023
            out.append(("y:" + y, {"z": "yt", "t": _text(_tag(x, "title"))[:300], "pub": hist.cas_ms(_tag(x, "published")), **a,
                                   "l": m(r'<media:starRating count="(\d+)"'), "w": m(r'<media:statistics views="(\d+)"')}))
            continue
        m = re.search(r'<link [^>]*href="([^"]+)"', x)
        m = m and urllib.parse.unquote(html.unescape(m[1]))
        p = m and X_ID.search(m)
        if p:
            t, sn = X_NAZEV.match(_text(_tag(x, "title"))), re.sub(r"\s*(\.\.\.|…)$", "", _text(_tag(x, "content")))
            t = t[1] if t else ""
            kdo = next((h for h in ZDROJE_X if h.lower() == p[1].lower()), "")
            out.append(("x:" + p[2], {"z": "x", "t": (sn if not t or _klic(sn).startswith(_klic(t)[:30]) else t)[:400],  # (název je zkrácený, úryvek delší)
                                      "pub": (int(p[2]) >> 22) + 1288834974657, "x": p[2], **({"a": kdo} if kdo else {})}))
            continue
        m = m and re.search(r"reddit\.com/r/(\w+)/comments/([0-9a-z]+)", m)
        if not m:
            continue
        t, sn = _reddit_t(_tag(x, "title")), POSTY_OMACKA.sub("", _text(_tag(x, "content"))).strip()
        e, h = {"z": "reddit", "t": t[:400]}, POSTY_HLASY.match(sn)
        if h:
            e["l"], e["c"], sn = _pocet(h[1]), _pocet(h[2]), sn[h.end():]
        holy = lambda s: re.sub(r"[\W_]+", "", s.lower())  # noqa: E731
        if sn and not holy(t).startswith(holy(sn)):  # (jen zopakovaný název ne)
            e["sn"] = sn[:300]
        red.append((int(m[2], 36), f"r:{m[1]}:{m[2]}", hist.cas_ms(_tag(x, "published")), e))
    if red:
        n0, _, d0, _ = max(red, key=lambda e: e[0])
        for n, i, d, e in red:
            odhad = int((d0 or ted_ms()) - (n0 - n) / REDDIT_DENNE * 24 * H)
            out.append((i, {**e, "pub": min(d or odhad, odhad)}))
    for x in re.split(r'(?=<div class="tgme_widget_message_wrap)', xml)[1:]:
        i, d = re.search(r'data-post="(\w+)/(\d+)"', x), re.search(r'<time datetime="([^"]+)"', x)
        t = _text(re.sub(r"<br ?/?>", " ", (re.search(r'class="tgme_widget_message_text[^>]*>(.*?)</div>', x, re.S) or ["", ""])[1]))
        if not i or not d or not t:
            continue
        f = re.search(r"tgme_widget_message_(?:photo|video|roundvideo)_(?:wrap|thumb)[^>]*background-image:url\('(https://[^']+)'\)", x)
        w = re.search(r'tgme_widget_message_views">([^<]+)<', x)
        out.append((f"t:{i[1]}:{i[2]}", {"z": "tg", "t": t[:400], "pub": hist.cas_ms(d[1]), **a, "w": _pocet(w and w[1]), **({"f": f[1]} if f else {})}))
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

    # --- 🐦👽 posty: každých 5 min to, co je na řadě (z Google Zpráv nejvýš 3 dotazy; když odmítne, půl hodiny pauza)
    def posty(self):
        ted, cil = ted_ms(), os.path.join(SLOZKA, "s_bt_posty__github-action.json")
        if not os.path.exists(cil):  # robot si soubor založit nesmí → připravit mu ho
            self.na_disk(cil, {"k": "bt_posty", "v": {}, "t": 0})
        moje = os.path.join(SLOZKA, "s_bt_posty__pc.json")
        doba = lambda e: (POSTY_DNU_ZDROJ if e.get("a") else POSTY_DNU) * 24 * H  # noqa: E731
        v = {i: e for i, e in ((self.nacti(moje) or {}).get("v") or {}).items() if i[0] != "_" and ted - e["pub"] < doba(e)}
        try:
            with open(REDDIT_RSS, encoding="utf-8-sig") as f:
                reddit = [u for u in f.read().split() if re.match(r"https://www\.google\.[a-z.]+/alerts/feeds/", u)]
        except OSError:
            reddit = []
        tema, kdy = posty_tema(v, ted), self.zv.setdefault("posty_kdy", {})
        rada = sorted(((ted - kdy.get(k[0], 0)) / (k[1] * 60e3), k) for k in posty_kanaly(tema, reddit))
        rada = [k for p, k in reversed(rada) if p >= .97]
        zpravy = [] if ted < self.zv.get("posty_stop", 0) else [k for k in rada if k[0].startswith("gn:")][:3]
        rada = [k for k in rada if not k[0].startswith("gn:")][:8] + zpravy
        if not rada:
            return

        def stahni(k):
            try:
                with urllib.request.urlopen(urllib.request.Request(k[2], headers={"User-Agent": "Mozilla/5.0 (compatible; feed-reader)"}), timeout=20) as r:
                    return r.read().decode("utf-8", "replace")
            except Exception as e:  # noqa: BLE001
                return getattr(e, "code", 0) or 1

        uz, novych, cisel, ok, zmena = {e["z"] + _klic(e["t"]): i for i, e in v.items()}, 0, 0, 0, False
        with ThreadPoolExecutor(3) as ex:
            for k, xml in zip(rada, ex.map(stahni, rada)):
                kdy[k[0]] = ted
                if isinstance(xml, int):
                    if k[0].startswith("gn:") and xml in (429, 503):
                        self.zv["posty_stop"] = ted + 30 * 60e3
                        log("🐦 Google Zprávy chtějí pauzu (30 min)")
                    continue
                ok += 1
                skupina = SKUPINY_X.get(k[3], (0, []))[1]
                for i, e in posty_z(xml, k[3]):
                    kl = _klic(e["t"])
                    if i.startswith("x:") and i not in v:  # post s číslem: když ho už známe z Google Zpráv, jen se k němu číslo přidá
                        j = next((j for j, o in v.items() if o["z"] == "x" and (o.get("x") == e["x"] or not o.get("x") and _stejny_x(o, e))), None)
                        if j:
                            if not v[j].get("x"):
                                v[j]["x"], cisel = e["x"], cisel + 1
                            if e.get("a") and (v[j].get("a") or "?")[0] == "?":
                                v[j]["a"] = e["a"]
                            continue
                    if skupina and (i in v or uz.get(e["z"] + kl) in v) and v[i if i in v else uz[e["z"] + kl]].get("a"):
                        e.pop("a")  # autor už je známý přesně
                    elif skupina and not POSTY_SPAT.match(e["t"]) and ted - e["pub"] < doba(e):  # někdo ze skupiny se ozval → hned zjistit kdo
                        kdy.update({"gn:@" + h: 0 for h in skupina})
                    if i in v:  # známý post: jen čerstvé lajky, zhlédnutí, fotka, autor
                        n = {p: e[p] for p in ("l", "c", "w", "f", "a") if e.get(p) and e[p] != v[i].get(p)}
                        zmena, _ = zmena or bool(n), v[i].update(n)
                        continue
                    jiny = uz.get(e["z"] + kl)
                    if not jiny and e["z"] == "x" and not i.startswith("x:"):  # …a opačně: nejdřív přišlo číslo, teď celý text
                        jiny = next((j for j, o in v.items() if j.startswith("x:") and _stejny_x(o, e)), None)
                        if jiny and len(e["t"]) > len(v[jiny]["t"]):
                            v[jiny]["t"], uz[e["z"] + kl], zmena = e["t"], jiny, True
                    if jiny and i.startswith("r:") and jiny in v and not jiny.startswith("r:"):  # stejný post, ale s číslem (= i s fotkou)
                        del v[jiny]
                    elif jiny:
                        if e.get("a") and jiny in v and (v[jiny].get("a") or "?")[0] == "?":
                            v[jiny]["a"] = e["a"]
                        continue
                    if len(kl) < 8 or ted - e["pub"] >= doba(e) or POSTY_SPAT.match(e["t"]) or POSTY_18.search(e["t"]):
                        continue
                    uz[e["z"] + kl] = i
                    v[i] = e
                    novych += 1
        for z in ("x", "reddit"):  # strop, ať soubor neroste (ověřené zdroje zůstávají)
            for i in sorted((i for i, e in v.items() if e["z"] == z and not e.get("a")), key=lambda i: -v[i]["pub"])[POSTY_MAX:]:
                del v[i]
        if ok and (novych or cisel or (zmena and ted - self.zv.get("posty_at", 0) > 14 * 60e3) or ted - self.zv.get("posty_at", 0) > 30 * 60e3):
            n = {z: sum(1 for e in v.values() if e["z"] == z) for z in ("x", "reddit", "tg", "yt")}
            self.na_disk(moje, {"k": "bt_posty", "v": {**v, "_robot": {"at": ted, **n, "kdo": "pc", "tema": posty_tema(v, ted)}}, "t": ted})
            self.zv["posty_at"] = ted
            if novych or cisel:
                log(f"🐦 posty +{novych}{f', čísel X +{cisel}' if cisel else ''} (X {n['x']}, Reddit {n['reddit']}, Telegram {n['tg']}, YouTube {n['yt']}) · kanálů {ok}/{len(rada)}")
        self.uloz()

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
    kazdych = {"zvonecek": ZVON_S, "sber": SBER_S, "posty": 5 * 60, "hlidej": 3 * 3600}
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

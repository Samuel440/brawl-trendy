"""💵 (16/12) PŘÍJMY Z YOUTUBE PRO „ZISK Z VIDEÍ“ VE VÝROBĚ – stahuje je tenhle počítač SÁM, každý den hned,
jak YouTube přidá nový den příjmů (kontrola co 2 h, nový den = celé stažení; jinak nejvýš jednou za 20 h).

Proč přes PC: web smí číst příjmy jen hodinu po přihlášení Googlem. PC má jednou uložené povolení (refresh token)
v SOUKROMÉ složce na tomhle disku (_soukrome – nikdy na GitHub ani na Disk).
Kam: G:\\Můj disk\\Brawl Trendy – soukromé\\zisk_prijmy.json – soukromá složka (NENÍ sdílená s grafikem, na rozdíl
od „Brawl Trendy – data“). Web majitele si soubor najde na Disku; grafikův účet ho nevidí.
Z Analytics se bere jen odhad příjmů (estimatedRevenue, v Kč) – nic jiného.

Přihlášení (jednou):  python zisk_prijmy.py --prihlasit   → v prohlížeči vyber kanál ULTRA SAMI → Povolit
Ruční stažení:        python zisk_prijmy.py
Spouští se samo ze sledování Výroby (vyroba_sledovani.py).
"""
import base64
import datetime as dt
import glob
import hashlib
import http.server
import json
import os
import secrets
import shutil
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

KANAL = "UCNTZ-KNhpz9TZDSQSRlyhPQ"          # ULTRA SAMI
SOUKROME = r"S:\NÁPADY\BRAWL TRENDY\_soukrome"
KLIENT = os.path.join(SOUKROME, "google_pc_klient.json")      # OAuth klient „Brawl Trendy PC prijmy“ (Desktop)
TOKEN = os.path.join(SOUKROME, "youtube_prijmy_token.json")    # povolení ke čtení příjmů (refresh token)
STAV = os.path.join(SOUKROME, "zisk_stav.json")                # kdy se naposled kontrolovalo / stahovalo
KOPIE = os.path.join(SOUKROME, "zisk_prijmy.json")             # místní kopie toho, co jde na Disk
VYSTUP_SLOZKA = r"G:\Můj disk\Brawl Trendy – soukromé"
VYSTUP = os.path.join(VYSTUP_SLOZKA, "zisk_prijmy.json")
SDILENA = r"G:\Můj disk\Brawl Trendy – data"                  # sdílená s grafikem – sem příjmy NIKDY
SCOPES = ("https://www.googleapis.com/auth/youtube.readonly "
          "https://www.googleapis.com/auth/yt-analytics-monetary.readonly")
OBDOBI = (7, 30, 90, 365)
MESICU = 24   # kalendářní měsíce zpět (filtr Listopad, Říjen…)
KONTROLA_S = 2 * 3600       # jak často se ptát, jestli YouTube už má nový den
CELE_S = 20 * 3600          # celé stažení nejvýš takhle často, když nový den nepřišel (odhady se zpětně zpřesňují)


def _cti(cesta, vychozi=None):
    try:
        with open(cesta, encoding="utf-8") as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return vychozi


def _pis(cesta, data):
    os.makedirs(os.path.dirname(cesta), exist_ok=True)
    tmp = cesta + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, cesta)


def _stazene():
    """Složka Stažené soubory (i když je přesunutá jinam)."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
            return os.path.expandvars(winreg.QueryValueEx(k, "{374DE290-123F-4565-9164-39C4925E467B}")[0])
    except Exception:  # noqa: BLE001
        return os.path.join(os.path.expanduser("~"), "Downloads")


def klient():
    """client_id + client_secret. Poprvé si soubor stažený z Google Cloud (client_secret_*.json, typ Desktop)
    převezme ze Stažených souborů do soukromé složky – klíč se nikde nevypisuje."""
    k = _cti(KLIENT)
    if not k:
        kandidati = sorted(glob.glob(os.path.join(_stazene(), "client_secret_*.json")), key=os.path.getmtime, reverse=True)
        for c in kandidati:
            d = _cti(c) or {}
            if d.get("installed", {}).get("client_secret"):
                os.makedirs(SOUKROME, exist_ok=True)
                shutil.copy2(c, KLIENT)
                k = d
                break
    k = (k or {}).get("installed") or {}
    if not k.get("client_id") or not k.get("client_secret"):
        raise RuntimeError("Chybí soubor klienta z Google Cloud (Download JSON u „Brawl Trendy PC prijmy“).")
    return k["client_id"], k["client_secret"]


def _post(url, data):
    req = urllib.request.Request(url, data=urllib.parse.urlencode(data).encode(), method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Google odpověděl {e.code}: {e.read().decode(errors='replace')[:300]}") from None


def _get(url, tok):
    req = urllib.request.Request(url, headers={"Authorization": "Bearer " + tok})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"YouTube odpověděl {e.code}: {e.read().decode(errors='replace')[:300]}") from None


def prihlasit():
    """Jednorázové povolení: otevře prohlížeč (vyber kanál ULTRA SAMI), odpověď chytí na 127.0.0.1 a uloží refresh token."""
    cid, sec = klient()
    overovac = secrets.token_urlsafe(64)
    vyzva = base64.urlsafe_b64encode(hashlib.sha256(overovac.encode()).digest()).decode().rstrip("=")
    stav = secrets.token_urlsafe(16)
    vysledek = {}

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            if q.get("state", [""])[0] == stav:
                vysledek.update({k: v[0] for k, v in q.items()})
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            ok = "code" in vysledek
            self.wfile.write(("<h2>" + ("✅ Hotovo – Brawl Trendy teď bude příjmy stahovat samo. Okno můžeš zavřít."
                                         if ok else "⚠ Povolení se nepovedlo – zkus to znovu.") + "</h2>").encode())

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    redirect = f"http://127.0.0.1:{srv.server_port}"
    url = "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode({
        "client_id": cid, "redirect_uri": redirect, "response_type": "code", "scope": SCOPES,
        "access_type": "offline", "prompt": "consent", "state": stav,
        "code_challenge": vyzva, "code_challenge_method": "S256"})
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    webbrowser.open(url)
    print("Otevřel jsem prohlížeč – vyber kanál ULTRA SAMI a povol čtení příjmů (max 30 min).", flush=True)
    konec = time.time() + 1800
    while "code" not in vysledek and "error" not in vysledek and time.time() < konec:
        time.sleep(0.5)
    srv.shutdown()
    if "code" not in vysledek:
        raise RuntimeError("Povolení nedokončeno: " + vysledek.get("error", "vypršel čas"))
    t = _post("https://oauth2.googleapis.com/token", {
        "code": vysledek["code"], "client_id": cid, "client_secret": sec, "redirect_uri": redirect,
        "grant_type": "authorization_code", "code_verifier": overovac})
    if not t.get("refresh_token"):
        raise RuntimeError("Google nevrátil trvalé povolení – zkus to znovu.")
    ch = (_get("https://www.googleapis.com/youtube/v3/channels?part=id,snippet&mine=true", t["access_token"])
          .get("items") or [{}])[0]
    if ch.get("id") != KANAL:
        raise RuntimeError(f"Vybraný kanál „{ch.get('snippet', {}).get('title', '?')}“ není ULTRA SAMI – spusť znovu a vyber ULTRA SAMI.")
    _pis(TOKEN, {"refresh_token": t["refresh_token"], "scope": t.get("scope", ""), "at": int(time.time())})
    print("✅ Uloženo. Příjmy se teď budou stahovat samy.")


def _pristup():
    t = _cti(TOKEN)
    if not t or not t.get("refresh_token"):
        return None
    cid, sec = klient()
    r = _post("https://oauth2.googleapis.com/token", {
        "client_id": cid, "client_secret": sec, "refresh_token": t["refresh_token"], "grant_type": "refresh_token"})
    return r["access_token"]


def _report(tok, od, do, **kw):
    p = {"ids": "channel==MINE", "startDate": od, "endDate": do, "metrics": "estimatedRevenue", "currency": "CZK", **kw}
    return _get("https://youtubeanalytics.googleapis.com/v2/reports?" + urllib.parse.urlencode(p), tok).get("rows") or []


def _posledni_den(tok):
    dnes = dt.date.today()
    rows = _report(tok, (dnes - dt.timedelta(days=10)).isoformat(), dnes.isoformat(), dimensions="day", sort="day")
    dny = [d for d, v in rows if v]
    return max(dny) if dny else None


def stahni(tok=None):
    """Celé stažení: denní příjem kanálu (~14 měsíců), příjem po videích za 7/30/90/365 dní a celou dobu, názvy
    a jména nahraných souborů (podle nich se video páruje s projektem ve Výrobě)."""
    tok = tok or _pristup()
    if not tok:
        raise RuntimeError("PC ještě nemá povolení – spusť: python zisk_prijmy.py --prihlasit")
    ch = (_get("https://www.googleapis.com/youtube/v3/channels?part=id,snippet&mine=true", tok).get("items") or [{}])[0]
    if ch.get("id") != KANAL:
        raise RuntimeError("Povolení patří jinému kanálu než ULTRA SAMI.")
    dnes = dt.date.today()
    dny = {d: round(v, 2) for d, v in _report(tok, (dnes - dt.timedelta(days=430)).isoformat(), dnes.isoformat(),
                                              dimensions="day", sort="day")}
    s_daty = [d for d, v in dny.items() if v]
    den = max(s_daty) if s_daty else (dnes - dt.timedelta(days=2)).isoformat()
    den_d = dt.date.fromisoformat(den)
    zalozen = (ch.get("snippet", {}).get("publishedAt") or "2015-01-01")[:10]
    obdobi = {}
    for n in OBDOBI:
        od = (den_d - dt.timedelta(days=n - 1)).isoformat()
        rows = _report(tok, od, den, dimensions="video", sort="-estimatedRevenue", maxResults=200)
        obdobi[str(n)] = {"od": od, "do": den, "celkem": round(sum(v for d, v in dny.items() if od <= d <= den), 2),
                          "videa": {vid: round(v, 2) for vid, v in rows}}
    # 📅 (16/12 „ať je tam i na výběr čistě měsíce jako Listopad, Říjen… jako filtr“) – kalendářní měsíce, posledních 24
    m = den_d.replace(day=1)
    for _ in range(MESICU):
        do_m = min((m.replace(day=28) + dt.timedelta(days=4)).replace(day=1) - dt.timedelta(days=1), den_d)
        od, do = m.isoformat(), do_m.isoformat()
        if do < zalozen:
            break
        rows = _report(tok, od, do, dimensions="video", sort="-estimatedRevenue", maxResults=200)
        if dny and od >= min(dny):
            celkem = sum(v for d, v in dny.items() if od <= d <= do)
        else:
            c = _report(tok, od, do)
            celkem = c[0][0] if c else 0
        obdobi["m" + od[:7]] = {"od": od, "do": do, "celkem": round(celkem, 2), "videa": {vid: round(v, 2) for vid, v in rows}}
        m = (m - dt.timedelta(days=1)).replace(day=1)
    rows = _report(tok, zalozen, den, dimensions="video", sort="-estimatedRevenue", maxResults=200)
    celkem_vse = _report(tok, zalozen, den)
    obdobi["vse"] = {"od": zalozen, "do": den, "celkem": round(celkem_vse[0][0], 2) if celkem_vse else 0,
                     "videa": {vid: round(v, 2) for vid, v in rows}}
    # názvy + jméno nahraného souboru (fileDetails vidí jen majitel) – i pro nejnovější videa bez příjmu (párování nákladů)
    ids = list(dict.fromkeys(v for o in obdobi.values() for v in o["videa"]))
    upl = "UU" + KANAL[2:]
    r = _get("https://www.googleapis.com/youtube/v3/playlistItems?part=contentDetails&maxResults=50&playlistId=" + upl, tok)
    ids += [i["contentDetails"]["videoId"] for i in r.get("items", []) if i["contentDetails"]["videoId"] not in ids]
    # 💯 příjem za celou dobu i u videí mimo top 200 (dotaz přímo podle ID) – web podle toho počítá „prodělal jsi“
    # a hodinovku videa za celou dobu (16/12 „u prodělávání započítávat za celou dobu… v minulosti jsem na nich vydělával“)
    vse = obdobi["vse"]["videa"]
    chybi = [v for v in ids if v not in vse]
    for i in range(0, len(chybi), 50):
        for vid, v in _report(tok, zalozen, den, dimensions="video", filters="video==" + ",".join(chybi[i:i + 50])):
            vse[vid] = round(v, 2)
    videa = {}
    for i in range(0, len(ids), 50):
        r = _get("https://www.googleapis.com/youtube/v3/videos?part=snippet,fileDetails,status&id=" + ",".join(ids[i:i + 50]), tok)
        for v in r.get("items", []):
            # priv: web soukromá videa vůbec neukazuje (16/12 „ať se tam neukazují soukromá videa“)
            videa[v["id"]] = {"t": v["snippet"]["title"], "file": (v.get("fileDetails") or {}).get("fileName", ""),
                              "pub": v["snippet"]["publishedAt"], "priv": (v.get("status") or {}).get("privacyStatus", "")}
    data = {"v": 1, "at": int(time.time() * 1000), "den": den, "mena": "CZK", "dny": dny, "obdobi": obdobi, "videa": videa}
    _pis(KOPIE, data)
    if os.path.isdir(os.path.dirname(VYSTUP_SLOZKA)):  # G: připojený
        assert os.path.normcase(os.path.abspath(VYSTUP_SLOZKA)) != os.path.normcase(os.path.abspath(SDILENA))
        _pis(VYSTUP, data)
    return data


def mozna_stahni():
    """Volá sledování Výroby (co 30 min): co 2 h se zeptá, jestli YouTube má nový den příjmů; když ano (nebo už
    20 h nic), stáhne všechno. Bez povolení nedělá nic."""
    if not os.path.exists(TOKEN):
        return None
    st = _cti(STAV, {}) or {}
    ted = time.time()
    if ted - st.get("kontrola", 0) < KONTROLA_S:
        return None
    st["kontrola"] = ted
    try:
        tok = _pristup()
        den = _posledni_den(tok)
        if (den and den != st.get("den")) or ted - st.get("cele", 0) >= CELE_S or not os.path.exists(VYSTUP):
            data = stahni(tok)
            st.update({"cele": ted, "den": data["den"], "chyba": ""})
        else:
            st["chyba"] = ""
    except Exception as e:  # noqa: BLE001
        st["chyba"] = str(e)[:300]
    _pis(STAV, st)
    return st


if __name__ == "__main__":
    if "--prihlasit" in sys.argv:
        prihlasit()
    d = stahni()
    o = d["obdobi"]["30"]
    print(f"Příjmy do {d['den']}: 30 dní {o['celkem']:.0f} Kč, {len(o['videa'])} videí, uloženo na Disk (soukromá složka).")

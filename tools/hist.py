# 🤖 Brawl Trendy – sběr bodů do grafů zhlédnutí, i když jsou všechna zařízení vypnutá.
# Běží na GitHubu (Actions). Čte sdílenou složku „Brawl Trendy – data“ na Google Disku (servisní účet, kterému je
# složka nasdílená jako Editor), vezme videa z Novinek/Týdne/Měsíce všech států A VIDEA ULOŽENÝCH KANÁLŮ, stáhne jejich
# aktuální zhlédnutí z YouTube a připíše body do souborů s_bt_h_0…f__github-action.json
# (ty předpřipraví stránka – servisní účet sám soubory zakládat nesmí).
#
# (25/12 „furt se ten bot zastavuje a nekontroluje 100% statistiky, oprav to jednou navždy“)
# Sběrače jsou TŘI a na sobě nezávislé – když jeden stojí, měří ostatní:
#   1) robot na Googlu (robot-apps-script.gs) – co 30 min, potřebuje povolení majitele
#   2) PC (sberac_pc.py) – co 30 min, když je PC zapnuté a něco není změřené včas
#   3) tenhle na GitHubu – servisní účet, povolení NIKDY nevyprší; GitHub ho ale pouští jen 3–6× denně
# Pravidla (co má být jak čerstvé) jsou jen tady – PC si je odsud bere (kdy_znovu, thin, bucket).
import json, os, sys, time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

FOLDER = 'Brawl Trendy – data'
ROBOT = 'github-action'
DAPI = 'https://www.googleapis.com/drive/v3'
HIST_DAYS, HIST_MAX = 45, 40
H = 3600 * 1000
# (stáří do, obnovit po) – stejné jako robot na Googlu (TIERS)
TIERS = [(24 * H, 30 * 60 * 1000), (48 * H, 2 * H), (72 * H, 3 * H), (7 * 24 * H, 4 * H), (30 * 24 * H, 24 * H)]
CH_EVERY = 48 * H   # 👥 videa uložených kanálů starší 30 dní: co 2 dny (graf kanálu „za celou dobu“)
MAX_CALLS = 900     # pojistka: nejvýš tolik dotazů na YouTube za jeden běh (1 dotaz = 50 videí = 1 jednotka z 10 000 denně)

def log(*a): print(*a, flush=True)

def thin(p):
    # STEJNĚ jako stránka (thinPts) a Apps Script robot (thin_): posledních 20 měření všech, starší část řídne uprostřed
    p = sorted({x[0]: x for x in p}.values())
    if len(p) <= HIST_MAX: return p
    keep = HIST_MAX // 2
    head, tail = p[:len(p) - keep], p[len(p) - keep:]
    t0, th = head[0][0], head[-1][0]
    while len(head) > HIST_MAX - keep:
        best, bc = 1, float('inf')
        for i in range(1, len(head) - 1):
            c = (head[i + 1][0] - head[i - 1][0]) / (min(head[i][0] - t0, th - head[i][0]) + H)
            if c < bc: best, bc = i, c
        del head[best]
    return head + tail

def bucket(vid): return 'bt_h_' + format(ord(vid[0]) % 16, 'x')

def jitter(vid):  # 0–1 stabilně podle videa (ať se 14 000 starších videí neměří všechna ve stejnou chvíli)
    h = 0
    for c in vid: h = (h * 31 + ord(c)) % 1000
    return h / 1000

def kdy_znovu(vid, stari):
    """Po kolika ms má být video změřené znovu (stari = ms od vydání)."""
    for lim, e in TIERS:
        if stari < lim: return e
    return CH_EVERY * (0.9 + 0.2 * jitter(vid))

def cas_ms(pub):
    try: return int(datetime.fromisoformat((pub or '').replace('Z', '+00:00')).timestamp() * 1000)
    except Exception: return 0

def drive_session():
    import requests
    from google.oauth2 import service_account
    from google.auth.transport.requests import Request
    info = json.loads(os.environ['GDRIVE_SA_JSON'])
    # jeden servisní účet na Disk i na YouTube (veřejné počty zhlédnutí) – samostatný API klíč není potřeba
    cred = service_account.Credentials.from_service_account_info(info, scopes=['https://www.googleapis.com/auth/drive', 'https://www.googleapis.com/auth/youtube.readonly'])
    cred.refresh(Request())
    s = requests.Session(); s.headers['Authorization'] = 'Bearer ' + cred.token
    s.mount('https://', requests.adapters.HTTPAdapter(pool_maxsize=16, max_retries=requests.adapters.Retry(total=3, backoff_factor=1, status_forcelist=[500, 502, 503], allowed_methods=['GET', 'PATCH'])))
    return s, info.get('client_email', '')

def dlist(s, q):
    out, page = [], None
    while True:
        p = {'q': q, 'pageSize': 1000, 'fields': 'nextPageToken,files(id,name,modifiedTime,owners(emailAddress))'}
        if page: p['pageToken'] = page
        r = s.get(DAPI + '/files', params=p, timeout=60); r.raise_for_status(); j = r.json()
        out += j.get('files', []); page = j.get('nextPageToken')
        if not page: return out

def dget(s, f):
    try:
        r = s.get(f"{DAPI}/files/{f['id']}", params={'alt': 'media'}, timeout=120)
        if r.status_code != 200: log('nejde přečíst', f['name'], r.status_code); return None
        d = r.json(); return d if isinstance(d, dict) else None
    except Exception as e: log('nejde přečíst', f['name'], e); return None

def pocitadlo(s, folder, calls):
    # 💰 společné počítadlo limitů YouTube (stránka, robot, PC, GitHub – viz robot-apps-script.gs): můj řádek „github“.
    # Soubor zakládá PC (servisní účet zakládat nesmí); když chybí, nic se neděje.
    from zoneinfo import ZoneInfo
    f = dlist(s, f"'{folder}' in parents and name='s_bt_qs__github.json' and trashed=false")
    if not f or not calls: return
    den, now = datetime.now(ZoneInfo('America/Los_Angeles')).strftime('%Y-%m-%d'), int(time.time() * 1000)
    e = ((dget(s, f[0]) or {}).get('v') or {}).get('github') or {}
    q = calls + (e.get('q') or 0 if e.get('d') == den else 0)
    doc = {'k': 'bt_qs', 'v': {'github': {'d': den, 's': 0, 'q': q, 'who': '', 'dev': '🐙', 'at': now}}, 't': now}
    r = s.patch(f"https://www.googleapis.com/upload/drive/v3/files/{f[0]['id']}", params={'uploadType': 'media'}, data=json.dumps(doc).encode(), headers={'Content-Type': 'application/json'}, timeout=60)
    log(f'počítadlo: dnes {q} dotazů' if r.status_code < 300 else f'počítadlo se nezapsalo: {r.status_code}')

def main():
    # YouTube: platný API klíč (AIza…), jinak přihlášení servisním účtem – stačí tedy jen GDRIVE_SA_JSON
    key = os.environ.get('YT_API_KEY', '').strip().strip('"\'')
    if not key.startswith('AIza'): key = ''
    if not os.environ.get('GDRIVE_SA_JSON'):
        log('Chybí tajná hodnota GDRIVE_SA_JSON (Settings → Secrets → Actions) – zatím nic nedělám.'); return
    import requests
    s, sa_email = drive_session()
    folders = dlist(s, f"name='{FOLDER}' and mimeType='application/vnd.google-apps.folder' and trashed=false")
    if not folders: sys.exit(f'Složka „{FOLDER}“ není nasdílená servisnímu účtu {sa_email} – nasdílej ji jako Editor.')
    # robot soubory říkají, která složka je ta pravá (připravil je majitel)
    folder = None
    for f in folders:
        if dlist(s, f"'{f['id']}' in parents and name contains '__{ROBOT}' and trashed=false"): folder = f['id']; break
    if not folder: sys.exit('Ve složce chybí soubory s_bt_h_*__github-action.json – otevři stránku a připoj Disk majitelským účtem (založí je sama).')
    files = [f for f in dlist(s, f"'{folder}' in parents and name contains 's_' and trashed=false")
             if f['name'].endswith('.json') and f['name'].startswith(('s_bt_c_', 's_bt_h_', 's_bt_chs_'))]
    hist, robot, hot = {}, {}, {}
    now = int(time.time() * 1000)
    pub, kan = {}, {}
    with ThreadPoolExecutor(8) as ex:
        for f, doc in zip(files, ex.map(lambda f: dget(s, f), files)):
            if not doc: continue
            name, k, v = f['name'], doc.get('k'), doc.get('v')
            if not k or v is None: continue
            if k.startswith('bt_h_'):
                if name.endswith(f'__{ROBOT}.json'): robot[k] = f
                elif name.endswith(f'__{ROBOT}-hot.json'): hot[k] = f
                h = hist.setdefault(k, {})
                for vid, pts in v.items(): h.setdefault(vid, []).extend(pts)
            elif k.startswith('bt_chs_') or k.rsplit('_', 1)[-1] in ('day', 'week', 'month'):
                # sjednocení seznamů VŠECH lidí (dřív jen nejnovější soubor → videa, která měl jen ten druhý, se neměřila)
                cil = kan if k.startswith('bt_chs_') else pub
                for it in v.get('items', []):
                    tp = cas_ms(it.get('pub'))
                    if tp and (cil is kan or now - tp < 30 * 24 * H): cil[it['id']] = tp
    for vid in kan:
        if vid not in pub: pub[vid] = kan[vid]
    due = []
    for vid, tp in pub.items():
        pts = hist.get(bucket(vid), {}).get(vid)
        last = max(p[0] for p in pts) if pts else 0
        if now - last >= kdy_znovu(vid, now - tp) - 60 * 1000: due.append(vid)
    due.sort(key=lambda v: -pub[v])  # nejnovější první (když narazíme na pojistku, ať se obnoví hlavně ty)
    log(f'videí: {len(pub)} (z toho z uložených kanálů {len(kan)}), k obnovení: {len(due)}')
    nove, calls, mereno = {}, 0, 0
    for i in range(0, len(due), 50):
        if calls >= MAX_CALLS: log('pojistka – zbytek příště'); break
        part = due[i:i + 50]
        params = {'part': 'statistics', 'maxResults': 50, 'id': ','.join(part)}
        try:
            if key: r = requests.get('https://www.googleapis.com/youtube/v3/videos', params={**params, 'key': key}, timeout=60)
            else: r = s.get('https://www.googleapis.com/youtube/v3/videos', params=params, timeout=60)  # servisní účet
        except Exception as e: log('YouTube nedostupný', e); continue
        calls += 1
        if r.status_code != 200:
            log('YouTube chyba', r.status_code, r.text[:300])
            if key and 'API key' in r.text:  # klíč nefunguje → zkusit servisní účet
                log('YT_API_KEY nefunguje – přepínám na servisní účet.'); key = ''; continue
            if r.status_code in (401, 403, 429): break
            continue
        for x in r.json().get('items', []):
            nove.setdefault(bucket(x['id']), {})[x['id']] = [now, int(x.get('statistics', {}).get('viewCount', 0))]; mereno += 1
    log(f'dotazů na YouTube: {calls}, změřeno videí: {mereno}, souborů k zápisu: {len(nove)}')
    try: pocitadlo(s, folder, calls)
    except Exception as e: log('počítadlo:', e)
    chyb = 0
    for b in sorted(nove):
        if b not in robot: log('chybí robot soubor', b); chyb += 1; continue
        # těsně před zápisem znovu přečíst soubor robota (i horký) – mezitím do něj mohl připsat robot na Googlu
        h = hist.setdefault(b, {})
        cerstve = [dget(s, f) for f in (robot[b], hot.get(b)) if f]
        if cerstve[0] is None: chyb += 1; continue  # nepřečtený soubor nepřepisovat (body by zmizely)
        for d in cerstve:
            for vid, pts in ((d or {}).get('v') or {}).items(): h.setdefault(vid, []).extend(pts)
        for vid, p in nove[b].items(): h.setdefault(vid, []).append(p)
        out = {}
        for vid, pts in h.items():
            p = thin(pts)
            if p and now - p[-1][0] < HIST_DAYS * 24 * H: out[vid] = p
        body = json.dumps({'k': b, 'v': out, 't': now}, separators=(',', ':'))
        r = s.patch(f"https://www.googleapis.com/upload/drive/v3/files/{robot[b]['id']}", params={'uploadType': 'media'}, data=body.encode(), headers={'Content-Type': 'application/json'}, timeout=120)
        if r.status_code >= 300: log('zápis selhal', b, r.status_code, r.text[:300]); chyb += 1
    log('hotovo' + (f' – {chyb} souborů se nepovedlo' if chyb else ''))
    if chyb and chyb >= len(nove): sys.exit('Nic se nezapsalo.')  # ať je běh na GitHubu červený (PC na to upozorní mobil)

if __name__ == '__main__':
    main()

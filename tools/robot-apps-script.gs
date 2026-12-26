// 🤖 Brawl Trendy – robot pro grafy zhlédnutí (Google Apps Script)
// Běží zdarma na tvém Google účtu každých 30 minut, i když jsou všechna zařízení vypnutá.
// Vezme videa z Novinek/Týdne/Měsíce všech států + videa uložených kanálů (👥 panel kanálu) ze složky
// „Brawl Trendy – data“, stáhne jejich aktuální zhlédnutí z YouTube a připíše body do s_bt_h_0…f__github-action(-hot).json.
// Videa do 24 h každých 30 min, 2. den co 2 h, 3. den co 3 h, do týdne co 4 h, 7–30 dní 1× denně,
// starší videa uložených kanálů co 2 dny (graf kanálu „za celou dobu“).
//
// (16/12) ZRYCHLENÍ: soubory na Disku a dotazy na YouTube jdou SOUBĚŽNĚ (UrlFetchApp.fetchAll) – dřív po jednom,
// běh trval 1–5 min (hlavně čtení/zápis 16 velkých souborů) a robot spálil denní limit Googlu → „nouze“ (jen videa do 24 h).
// Seznam souborů se už neprochází celý při každém běhu (jen změněné od minula), seznamy videí se čtou jen když se změnily
// a velké soubory se „splachují“ po kouscích (4 koše za běh, každý co 12 h – dřív všech 16 naráz co 6 h).
//
// 🩺 SAMOOPRAVA: robot je zveřejněný i jako webová aplikace (Implementovat → Webová aplikace, spouštět jako Já,
// přístup Kdokoli). Volá ji stránka (každé otevření), PC (sledování času) a GitHub. Když spouštěče přestanou běžet,
// webová aplikace udělá sběr sama (běh webové aplikace se do limitu spouštěčů nepočítá) a spouštěče založí znovu.
// Když robot běží normálně, volání nic nedělá – jen vrátí stav. (Adresa je veřejná, ale nic jiného než sběr neumí.)
//
// Nastavení (jednou): vlevo „Služby +“ → YouTube Data API v3 → Přidat, pak nahoře vybrat funkci „nastavit“ → Spustit.

const FOLDER = 'Brawl Trendy – data', ROBOT = 'github-action';
// paměť robota (mezipaměť Apps Scriptu, ne Disk): co se od minula nezměnilo, se znovu nestahuje.
function memLoad_() {
  try {
    const c = CacheService.getScriptCache(), n = +c.get('mem_n') || 0; if (!n) return {};
    const keys = Array.from({length: n}, (_, i) => 'mem_' + i), parts = c.getAll(keys);
    return JSON.parse(keys.map(k => parts[k] || '').join(''));
  } catch (e) { return {}; }
}
function memSave_(obj) {
  const s = JSON.stringify(obj), CH = 90000, out = {};
  let n = 0; for (let i = 0; i < s.length; i += CH) out['mem_' + n++] = s.slice(i, i + CH);
  out.mem_n = String(n);
  try { CacheService.getScriptCache().putAll(out, 6 * 3600); } catch (e) { console.log('paměť se neuložila:', e.message); }
  return Math.round(s.length / 1024);
}
const HIST_DAYS = 45, HIST_MAX = 40, H = 3600e3;
// [stáří do, obnovit po] – 1. den co 30 min, 2. den co 2 h, 3. den co 3 h, do týdne co 4 h, pak do měsíce 1× denně
const TIERS = [[24 * H, 30 * 60e3], [48 * H, 2 * H], [72 * H, 3 * H], [7 * 24 * H, 4 * H], [30 * 24 * H, 24 * H]];
// 👥 videa z uložených kanálů (panel kanálu → „Načíst dalších…“) starší 30 dní: co 2 dny (přírůstek se v grafu
// kanálu rozpočítá rovnoměrně do dní mezi měřeními). Dotaz na 50 videí = 1 jednotka z 10 000 denních, hledání žádné.
const CH_EVERY = 48 * H, CH_MAX = 25000;
// seznamy videí: změněný seznam stačí přečíst nejvýš takhle často (nová videa mezitím hlásí 🔔 zvoneček)
const SET_EVERY = {day: 50 * 60e3, week: 3 * H, month: 6 * H, chs: 6 * H};

// ⏱ Hlídání denního limitu Googlu (90 min běhu SPOUŠTĚČŮ denně zdarma, počítá se za posledních 24 h).
//   0 = normál · 1 = úspora (starší videa o krok řidčeji) · 2 = nouze (jen videa do 24 h a 📌 kanály)
// Běhy z webové aplikace (samooprava) se do limitu nepočítají → tam vždy naplno.
const BUDGET_MIN = 60;
const ZV_BUDGET = 22; // 🔔 zvoneček má vlastní strop, ať zbude čas grafům
const ZV_MAX = 80; // nejvýš kanálů za jeden zvoneček (80 × 144 běhů = 11 500 denně; Google dovolí 20 000 dotazů denně i s grafy)
const ZV_MS = 40e3, ZV_STROP = 30; // po 40 s už zvoneček další kanály nezačíná; přes 30 min za 24 h se vynechá, ať grafům nikdy nesebere čas
function usage_() {
  const p = PropertiesService.getScriptProperties(), all = p.getProperties(), now = Date.now();
  const k = 'rh_' + Math.floor(now / H);
  let used = 0, zv = 0;
  for (const key in all) {
    if (!/^r[hz]_\d+$/.test(key) || now - +key.slice(3) * H >= 24 * H) continue;
    if (key[1] === 'h') used += +all[key] || 0; else zv += +all[key] || 0;
  }
  return {p, k, used, zv, cur: +(all[k] || 0), all};
}
function addUsage_(ms, zvon) {
  const lock = LockService.getScriptLock(), ok = lock.tryLock(10000);
  try {
    const u = usage_(), now = Date.now(); u.p.setProperty(u.k, String(u.cur + ms));
    if (zvon) { const kz = 'rz_' + Math.floor(now / H); u.p.setProperty(kz, String((+u.all[kz] || 0) + ms)); }
    for (const key in u.all) if ((/^r[hz]_\d+$/.test(key) && now - +key.slice(3) * H >= 25 * H) || /^rt_/.test(key)) u.p.deleteProperty(key);
  } finally { if (ok) lock.releaseLock(); }
}
// „běží“ značka v mezipaměti: dva stejné běhy přes sebe nepojedou (5,5 min = nejdelší možný běh)
function running_(name) { const c = CacheService.getScriptCache(); if (c.get('run_' + name)) return true; c.put('run_' + name, '1', 330); return false; }
function done_(name) { CacheService.getScriptCache().remove('run_' + name); }
function saving_() {
  const min = usage_().used / 60e3;
  if (min > BUDGET_MIN - 10) return 2;
  if (min > BUDGET_MIN - 30) return 1;
  return 0;
}
const plno_ = () => usage_().used / 60e3 > BUDGET_MIN;
const SAVE_NAME = ['normál', '🟡 úspora – starší videa řidčeji', '🔴 nouze – jen videa do 24 h a 📌 kanály'];
const MAX_CALLS = 600; // pojistka: nejvýš tolik dotazů na YouTube za jeden běh (600 × 50 videí)
const MAX_MS = 4.5 * 60e3; // Google dovolí běh max 6 min – po 4,5 min se zbytek nechá na příště
const beat_ = (k, v) => PropertiesService.getScriptProperties().setProperty(k, String(v || Date.now()));

// ▶ Spusť jednou ručně: nastaví spouštění (grafy co 30 min, zvoneček co 10 min) a hned jednou proběhne.
function nastavit() {
  // (25/12) všechna povolení NAJEDNOU – jinak si Google říká po jednom (časovač, čtení Disku, zápis…) a okno se vrací pořád dokola
  ScriptApp.requireAllScopes(ScriptApp.AuthMode.FULL);
  spoustece_();
  console.log('✅ Robot nastavený – grafy každých 30 minut, 🔔 zvoneček každých 10 minut. Teď proběhne poprvé:');
  zvonecek_(); beat_('b_zv');
  run_(true); beat_('b_sber');
}
function spoustece_() {
  for (const t of ScriptApp.getProjectTriggers()) ScriptApp.deleteTrigger(t);
  ScriptApp.newTrigger('sber').timeBased().everyMinutes(30).create();
  ScriptApp.newTrigger('zvonecek').timeBased().everyMinutes(10).create();
  beat_('b_trig'); beat_('b_heal');
}
// ⏹ Kdybys robota chtěl vypnout (pozor: samooprava ho při dalším zavolání zase zapne – vypni i webovou aplikaci)
function vypnout() {
  for (const t of ScriptApp.getProjectTriggers()) ScriptApp.deleteTrigger(t);
  console.log('⏹ Robot vypnutý.');
}

// 🩺 webová aplikace: ?a=tick (výchozí) = udělat, co je na řadě a spouštěč to nestihl · ?a=stav = jen stav
function doGet(e) {
  const a = (e && e.parameter && e.parameter.a) || 'tick';
  let out;
  try { out = a === 'stav' ? stav_() : tick_(); } catch (err) { out = {ok: false, err: String((err && err.message) || err)}; }
  return ContentService.createTextOutput(JSON.stringify(out)).setMimeType(ContentService.MimeType.JSON);
}
function stav_() {
  const p = PropertiesService.getScriptProperties().getProperties(), u = usage_();
  return {ok: true, now: Date.now(), sber: +p.b_sber || 0, zvonecek: +p.b_zv || 0, spoustec: +p.b_trig || 0, web: +p.b_web || 0,
    oprava: +p.b_heal || 0, min24: Math.round(u.used / 60e3), limit: BUDGET_MIN, uroven: saving_(), info: p.b_info || ''};
}
function tick_() {
  const p = PropertiesService.getScriptProperties(), now = Date.now(), g = k => +p.getProperty(k) || 0, akce = [];
  p.setProperty('b_web', String(now));
  // spouštěče přes hodinu nic nespustily → založit znovu (nejvýš jednou za 30 min)
  if (now - g('b_trig') > 65 * 60e3 && now - g('b_heal') > 30 * 60e3) { spoustece_(); akce.push('spouštěče znovu založené'); }
  // sběr / zvoneček je na řadě a spouštěč ho nestihl → udělat hned tady (nepočítá se do limitu spouštěčů)
  if (now - g('b_sber') > 40 * 60e3 && !running_('sber')) {
    try { run_(true); p.setProperty('b_sber', String(Date.now())); akce.push('sběr'); try { posty_(); } catch (e) { console.log('🐦 posty:', e.message); } } finally { done_('sber'); }
  } else if (now - g('b_zv') > 25 * 60e3 && !running_('zv')) {
    try { zvonecek_(); p.setProperty('b_zv', String(Date.now())); akce.push('zvoneček'); } finally { done_('zv'); }
  }
  const st = stav_(); st.akce = akce; return st;
}

// složka s daty (id si pamatujeme, hledání podle jména stojí čas)
function folder_() {
  const c = CacheService.getScriptCache(), id = c.get('folder');
  if (id) try { return DriveApp.getFolderById(id); } catch (e) {}
  const it = DriveApp.getFoldersByName(FOLDER);
  while (it.hasNext()) { const f = it.next(); if (f.searchFiles(`title contains '__${ROBOT}' and trashed = false`).hasNext()) { c.put('folder', f.getId(), 6 * 3600); return f; } }
  throw new Error(`Nenašel jsem složku „${FOLDER}“ se soubory robota. Jednou otevři web s připojeným Diskem (majitelským účtem).`);
}
function robotFile_(folder, k) {
  const it = folder.getFilesByName(`s_${k}__${ROBOT}.json`);
  return it.hasNext() ? it.next() : null;
}
// ⚡ Disk a YouTube souběžně (REST + přihlášení robota) – po 20 požadavcích najednou
const tok_ = () => ScriptApp.getOAuthToken();
// (25/12) Google utne moc dotazů v krátkém čase („Služba byla v krátkém čase vyvolána vícekrát…“) a dřív na tom spadl celý běh
// → počkat 2, 4, 8, 16 s a zkusit stejnou dávku znovu. Denní limit (20 000 dotazů) čekáním nepovolí → hned konec.
// Bez timeoutSeconds čeká Google na odpověď až 6 minut → každý dotaz má strop (jiná chyba než brzdění = jen 1 opakování).
const FETCH_DEN = /one day|per day|jednoho dne|jeden den|za den|denní/i, FETCH_BRZDA = /krátkém čase|short time|too many times|bandwidth/i;
function fetchAll_(reqs, size) {
  const out = [], n = size || 20;
  for (let i = 0; i < reqs.length; i += n) {
    const part = reqs.slice(i, i + n).map(r => Object.assign({timeoutSeconds: 60}, r));
    for (let pokus = 0; ; pokus++) {
      try { out.push(...UrlFetchApp.fetchAll(part)); break; }
      catch (e) {
        const m = String((e && e.message) || e);
        if (pokus >= (FETCH_BRZDA.test(m) ? 4 : 1) || FETCH_DEN.test(m)) throw e;
        console.log(`⏳ dotaz neprošel (${m.slice(0, 80)}) – čekám ${2 << pokus} s`);
        Utilities.sleep((2 << pokus) * 1000);
      }
    }
  }
  return out;
}
function dGetAll_(ids) { // [id] → [JSON | null]
  if (!ids.length) return [];
  const t = tok_();
  return fetchAll_(ids.map(id => ({url: `https://www.googleapis.com/drive/v3/files/${id}?alt=media&supportsAllDrives=true`, headers: {Authorization: 'Bearer ' + t}, muteHttpExceptions: true})), 8)
    .map((r, i) => { if (r.getResponseCode() !== 200) { console.log('čtení selhalo', ids[i], r.getResponseCode()); return null; } try { return JSON.parse(r.getContentText()); } catch (e) { return null; } });
}
function dPutAll_(list) { // [{id, doc}] → [true/false]
  if (!list.length) return [];
  const t = tok_();
  return fetchAll_(list.map(x => ({url: `https://www.googleapis.com/upload/drive/v3/files/${x.id}?uploadType=media&supportsAllDrives=true`, method: 'patch',
    contentType: 'application/json', payload: JSON.stringify(x.doc), headers: {Authorization: 'Bearer ' + t}, muteHttpExceptions: true})))
    .map((r, i) => { const ok = r.getResponseCode() < 300; if (!ok) console.log('zápis selhal', list[i].id, r.getResponseCode(), r.getContentText().slice(0, 200)); return ok; });
}
function ytAll_(chunks) { // [[id…50]] → [{items, err}]
  const t = tok_();
  return fetchAll_(chunks.map(ids => ({url: 'https://www.googleapis.com/youtube/v3/videos?part=statistics&maxResults=50&id=' + ids.join(','), headers: {Authorization: 'Bearer ' + t}, muteHttpExceptions: true})))
    .map(r => { const c = r.getResponseCode(); if (c !== 200) return {err: c + ' ' + r.getContentText().slice(0, 200), items: []}; try { return {items: JSON.parse(r.getContentText()).items || []}; } catch (e) { return {err: 'json', items: []}; } });
}

// 💰 SPOLEČNÉ POČÍTADLO (25/12 „už to využilo limit v 18:38“): limit YouTube (100 hledání + 10 000 dotazů denně, od 9:00 do 9:00)
// je JEDEN pro stránku, robota, PC i GitHub. Každý si dřív hlídal jen svůj strop → dohromady ho přečerpali. Teď má každý
// svůj řádek ve sdíleném bt_qs (soubory s_bt_qs__*.json) a robot se před hledáním podívá, kolik už vzali ostatní.
const den_ = () => Utilities.formatDate(new Date(), 'America/Los_Angeles', 'yyyy-MM-dd');
const hodina_ = () => { const [h, m] = Utilities.formatDate(new Date(), 'America/Los_Angeles', 'H:m').split(':').map(Number); return h + m / 60; }; // hodin od 9:00
function qsSoubory_() { // {moje, vse} – id souborů počítadla (hledá se na Disku jen jednou za 6 h; soubor robota zakládá PC)
  const c = CacheService.getScriptCache(), z = JSON.parse(c.get('qs_files') || 'null'); if (z) return z;
  const o = {moje: '', vse: []}, it = folder_().searchFiles("title contains 's_bt_qs__' and trashed = false");
  while (it.hasNext()) { const f = it.next(), n = f.getName(); if (!/^s_bt_qs__.*\.json$/.test(n)) continue; o.vse.push(f.getId()); if (n === `s_bt_qs__${ROBOT}.json`) o.moje = f.getId(); }
  c.put('qs_files', JSON.stringify(o), o.moje ? 21600 : 1200);
  return o;
}
function qsCti_() { // řádky všech (u každého platí ten nejnovější)
  const out = {};
  for (const d of dGetAll_(qsSoubory_().vse)) for (const id in (d && d.v) || {}) { const e = d.v[id]; if (e && (!out[id] || (e.at || 0) > (out[id].at || 0))) out[id] = e; }
  return out;
}
function spotreba_(s, q) { // připočítat moje hledání / dotazy; vrátí dnešní součet robota
  const lock = LockService.getScriptLock(), ok = lock.tryLock(10000);
  try {
    const p = PropertiesService.getScriptProperties(), d = den_(), dnes = p.getProperty('qs_d') === d;
    const o = {d, s: (dnes ? +p.getProperty('qs_s') || 0 : 0) + s, q: (dnes ? +p.getProperty('qs_q') || 0 : 0) + q};
    if (s || q || !dnes) p.setProperties({qs_d: d, qs_s: String(o.s), qs_q: String(o.q)});
    return o;
  } finally { if (ok) lock.releaseLock(); }
}
function qsZapis_() {
  const f = qsSoubory_(), o = spotreba_(0, 0), now = Date.now();
  if (!f.moje) { console.log('💰 chybí s_bt_qs__github-action.json – založí ho sběrač na PC'); return; }
  const last = JSON.parse(PropertiesService.getScriptProperties().getProperty('ns_last') || '{}');
  if (!dPutAll_([{id: f.moje, doc: {k: 'bt_qs', v: {robot: {d: o.d, s: o.s, q: o.q, who: '', dev: '🤖', at: now, last}}, t: now}}])[0]) CacheService.getScriptCache().remove('qs_files');
}

// 🔔 Zvoneček: každých 10 minut RSS ručně přidaných (📌) kanálů – zdarma, nebere kvótu YouTube.
// Nové video hned zapíše do s_bt_new__github-action.json; stránka si ho doplní do Novinek a sběr grafů mu hned počítá body.
function zvonecek(e) {
  beat_('b_trig');
  if (running_('zv')) return;
  const t0 = Date.now(); let ran = false;
  try { if (plno_() || usage_().zv / 60e3 > ZV_STROP) { console.log('⏸ limit 24 h skoro vyčerpaný – zvoneček tentokrát vynechán (nová videa hlídá PC)'); return; } zvonecek_(); ran = true; }
  finally { addUsage_(Date.now() - t0, true); done_('zv'); if (ran) beat_('b_zv'); }
}
function zvonecek_() {
  const t0 = Date.now(), cache = CacheService.getScriptCache();
  // (25/12) hledání na Disku podle jména někdy trvá i minuty → jen když opravdu musí (adresu souboru si pamatujeme 6 h)
  let fol = null; const slozka = () => fol || (fol = folder_());
  let tk = t0; const kroky = [], krok = n => { const d = Date.now() - tk; if (d > 3000) kroky.push(`${n} ${Math.round(d / 1000)} s`); tk = Date.now(); };
  // kanály ze sledovaných (bt_ch_<stát> ze všech účtů) – seznam se načítá jen jednou za hodinu.
  let lists = JSON.parse(cache.get('zv_chans2') || 'null');
  if (!lists) {
    const manual = {}, auto = {}, per = {}, ids = [];
    const files = slozka().searchFiles("title contains 's_bt_ch_' and trashed = false");
    while (files.hasNext()) { const f = files.next(); if (/^s_bt_ch_[a-z]+__/.test(f.getName())) ids.push(f.getId()); }
    for (const doc of dGetAll_(ids)) {
      if (!doc || !doc.k || !doc.v) continue;
      const cid = doc.k.replace('bt_ch_', '');
      for (const id in doc.v) {
        const e = doc.v[id]; if (!e) continue;
        if (e.manual) manual[id] = cid;
        else if ((e.ids || []).length) { const p = per[cid] = per[cid] || {}; p[id] = Math.max(p[id] || 0, e.ids.length); }
      }
    }
    for (const cid in per) Object.keys(per[cid]).sort((a, b) => per[cid][b] - per[cid][a]).slice(0, 150).forEach(id => { if (!manual[id]) auto[id] = cid; });
    lists = {manual, auto};
    cache.put('zv_chans2', JSON.stringify(lists), 3600);
  }
  krok('seznam kanálů');
  const u0 = usage_(), chans = Object.assign({}, lists.auto, lists.manual), lvl = saving_(), light = u0.zv / 60e3 > ZV_BUDGET || u0.used / 60e3 > BUDGET_MIN - 12;
  if (!Object.keys(chans).length) { console.log('🔔 žádné sledované kanály'); return; }
  // (25/12) za běh nejvýš ZV_MAX kanálů: nejdřív ty, které na kontrolu čekají nejdéle vůči svému intervalu. Dřív šlo přes 1600 kanálů
  // naráz → Google to utnul, běh spadl a za 10 min zkoušel to samé znovu. Když je jich na řadě moc, všechny se jen o něco zpozdí.
  // 📌 každých 10 min · ⏰ kanály, které vydávají PRAVIDELNĚ ve stejnou dobu, kolem jejich času taky co 10 min · ostatní co 4 h
  const slots = JSON.parse(cache.get('zv_slots') || '{}'), seen = JSON.parse(cache.get('zv_seen') || '{}');
  const minT = Math.floor(Date.now() / 60e3), nowMin = minT % 1440;
  let nSlot = 0;
  const ids = Object.keys(chans).map(id => {
    let every = 10;
    if (!lists.manual[id]) {
      const d = slots[id] == null ? -1 : (nowMin - slots[id] + 1440) % 1440, slot = d >= 0 && (d <= 80 || d >= 1420);
      if (slot) nSlot++; else { if (lvl === 2 || light) return null; every = (lvl ? 6 : 4) * 60; }
    }
    return {id, p: seen[id] ? (minT - seen[id]) / every : 1.5 + jitter_(id)};
  }).filter(x => x && x.p >= 0.8).sort((a, b) => b.p - a.p).slice(0, ZV_MAX).map(x => x.id);
  let fid = cache.get('zv_new');
  if (!fid) { const f = robotFile_(slozka(), 'bt_new'); if (f) { fid = f.getId(); cache.put('zv_new', fid, 21600); } }
  if (!fid) { console.log('🔔 chybí soubor s_bt_new__github-action.json – jednou otevři web s připojeným Diskem (majitelským účtem).'); return; }
  krok('hledání souboru');
  const doc = dGetAll_([fid])[0];
  if (!doc) { cache.remove('zv_new'); console.log('🔔 soubor s novými videi se nepovedlo přečíst – nic nepřepisuju, zkusím to příště'); return; }
  const nw = doc.v || {}, now = Date.now();
  krok('čtení');
  let added = 0;
  const res = [];
  for (let i = 0; i < ids.length && Date.now() - t0 < ZV_MS; i += 20) {
    const part = ids.slice(i, i + 20);
    try { res.push(...fetchAll_(part.map(id => ({url: 'https://www.youtube.com/feeds/videos.xml?channel_id=' + id, muteHttpExceptions: true, timeoutSeconds: 10})))); }
    catch (e) { console.log('🔔 dávka kanálů neodpověděla, zkusí se příště:', e.message); part.forEach(() => res.push(null)); if (FETCH_DEN.test(e.message)) break; } // zbytek se i tak uloží
  }
  krok('kanály');
  const atom = XmlService.getNamespace('http://www.w3.org/2005/Atom'), yt = XmlService.getNamespace('yt', 'http://www.youtube.com/xml/schemas/2015');
  res.forEach((r, i) => {
    seen[ids[i]] = minT;
    if (!r || r.getResponseCode() !== 200) return;
    let entries;
    try { entries = XmlService.parse(r.getContentText()).getRootElement().getChildren('entry', atom); } catch (e) { return; }
    const mins = [];
    for (const e of entries) {
      const vid = e.getChildText('videoId', yt), pub = e.getChildText('published', atom), tp = Date.parse(pub);
      if (now - tp < 14 * 24 * H) mins.push(Math.floor(tp / 60e3) % 1440);
      if (!vid || nw[vid] || !(now - tp < 24 * H)) continue;
      nw[vid] = {cid: chans[ids[i]], pub, ch: ids[i], at: now}; added++;
    }
    if (lists.auto[ids[i]]) { const s = slot_(mins); if (s == null) delete slots[ids[i]]; else slots[ids[i]] = s; }
  });
  for (const id in seen) if (!chans[id]) delete seen[id];
  for (const id in slots) if (!chans[id]) delete slots[id];
  try { cache.putAll({zv_slots: JSON.stringify(slots), zv_seen: JSON.stringify(seen)}, 21600); } catch (e) { console.log('paměť zvonečku se neuložila:', e.message); }
  krok('zpracování');
  const ns = !light && usage_().used / 60e3 < BUDGET_MIN - 2 ? novinky_(nw, now, t0) : 0; added += ns;
  krok('hledání nových');
  for (const vid in nw) if (vid[0] !== '_' && now - Date.parse(nw[vid].pub) > 4 * 24 * H) delete nw[vid];
  if ((added || (nw._robot && nw._robot.at === now)) && !dPutAll_([{id: fid, doc: {k: 'bt_new', v: nw, t: now}}])[0]) cache.remove('zv_new');
  krok('zápis');
  const u = usage_();
  console.log(`🔔 zkontrolováno ${res.filter(Boolean).length} kanálů (celkem ${Object.keys(lists.manual).length} 📌, ${nSlot} ⏰ v jejich čase, ${Object.keys(lists.auto).length} sledovaných), nových videí: ${added} (z hledání ${ns}), hledání dnes ${spotreba_(0, 0).s} (automatika smí ${NS_CAP}), trvalo ${Math.round((Date.now() - t0) / 1000)} s${kroky.length ? ` (nejdéle: ${kroky.join(', ')})` : ''} · za 24 h ${Math.round(u.used / 60e3)}/${BUDGET_MIN} min (zvoneček ${Math.round(u.zv / 60e3)}/${ZV_BUDGET}${light ? ' – šetří, jen 📌 a ⏰' : ''}) · ${SAVE_NAME[lvl]}`);
}
// obvyklý čas vydávání kanálu (minuta dne v UTC): aspoň 3 videa za 14 dní vyšla do ±45 min od sebe, jinak null
function slot_(mins) {
  let best = null, bestN = 0;
  for (const m of mins) {
    const n = mins.filter(x => { const d = Math.abs(x - m); return Math.min(d, 1440 - d) <= 45; }).length;
    if (n > bestN) { bestN = n; best = m; }
  }
  return bestN >= 3 ? best : null;
}

// 🕐 Nejnovější videa každého státu (hledání order=date) podle místního času – v hlavní čas vydávání častěji, v noci vůbec.
// (25/12) intervaly spočítané tak, aby 13 států vyšlo na CELÝ den z dílu automatiky (NS_CAP); stejné má stránka (newestEvery) a PC
const COUNTRIES = [
  {id:'it', lang:'it', region:'IT', tz:'Europe/Rome'}, {id:'de', lang:'de', region:'DE', tz:'Europe/Berlin'},
  {id:'ru', lang:'ru', region:'RU', tz:'Europe/Moscow', q:'brawl stars|бравл старс'}, {id:'ua', lang:'uk', region:'UA', tz:'Europe/Kyiv', q:'brawl stars|бравл старс'},
  {id:'pl', lang:'pl', region:'PL', tz:'Europe/Warsaw'}, {id:'fr', lang:'fr', region:'FR', tz:'Europe/Paris'},
  {id:'es', lang:'es', region:'ES', tz:'Europe/Madrid'}, {id:'br', lang:'pt', region:'BR', tz:'America/Sao_Paulo'},
  {id:'tr', lang:'tr', region:'TR', tz:'Europe/Istanbul'}, {id:'jp', lang:'ja', region:'JP', tz:'Asia/Tokyo', q:'brawl stars|ブロスタ'},
  {id:'kr', lang:'ko', region:'KR', tz:'Asia/Seoul', q:'brawl stars|브롤스타즈'}, {id:'en', lang:'en', region:'US', tz:'America/New_York'},
  {id:'cz', lang:'cs', region:'CZ', tz:'Europe/Prague'}];
const NS_CAP = 55, HLEDANI_MAX = 90; // díl automatiky (robot + PC + stránka, když robot stojí) · přes 90 celkem už jen tvoje ruční hledání
function nsEvery_(c, d) {
  const h = +Utilities.formatDate(d, c.tz, 'H'), wd = Utilities.formatDate(d, c.tz, 'u'), weekend = wd === '6' || wd === '7';
  if (h < 7 || h >= 23) return 0;
  return weekend ? (h >= 8 && h < 17 ? 180 : 360) : h >= 12 && h < 17 ? 150 : 300;
}
function novinky_(nw, now, t0) {
  const p = PropertiesService.getScriptProperties(), day = den_(), last = JSON.parse(p.getProperty('ns_last') || '{}'), d = new Date(now);
  const naRade = () => COUNTRIES.map(c => ({c, every: nsEvery_(c, d)})).filter(x => x.every && now - (last[x.c.id] || 0) >= x.every * 60e3 - 5 * 60e3)
    .sort((a, b) => (last[a.c.id] || 0) - (last[b.c.id] || 0)).slice(0, 2);
  let due = now < (+p.getProperty('ns_stop') || 0) ? [] : naRade(), added = 0, hledano = 0;
  const ja = spotreba_(0, 0); let auto = ja.s, vse = ja.s;
  const strop = NS_CAP * Math.min(1, (hodina_() + 6) / 24); // díl se uvolňuje postupně, ať zbude i na noc a ráno
  if (due.length) { // kolik dnes vzali ostatní a co před chvílí prohledal PC
    const r = qsCti_();
    for (const id in r) {
      const e = r[id]; if (id === 'robot' || e.who) continue;
      if (e.d === day) { vse += e.s || 0; auto += id === 'pc' ? e.s || 0 : e.n || 0; }
      for (const cid in e.last || {}) last[cid] = Math.max(last[cid] || 0, e.last[cid]);
    }
    due = naRade();
  }
  for (const {c} of due) {
    if (Date.now() - t0 > MAX_MS - 30e3) break;
    if (auto >= strop || vse >= HLEDANI_MAX) { console.log(`🕐 hledání počká – automatika dnes ${auto} (teď smí ${Math.floor(strop)}), všichni dohromady ${vse}/100`); break; }
    let r;
    try { r = YouTube.Search.list('snippet', {type: 'video', order: 'date', maxResults: 50, q: c.q || 'brawl stars', relevanceLanguage: c.lang, regionCode: c.region,
      publishedAfter: new Date(now - 24 * H).toISOString().replace(/\.\d+Z$/, 'Z')}); }
    catch (e) { console.log('🕐 hledání', c.id, e.message); if (/quota/i.test(e.message)) p.setProperty('ns_stop', String(now + H)); break; } // odmítnuto → za hodinu znovu
    spotreba_(1, 1); auto++; vse++; hledano++; last[c.id] = now;
    for (const it of r.items || []) {
      const vid = it.id && it.id.videoId; if (!vid || nw[vid]) continue;
      nw[vid] = {cid: c.id, pub: it.snippet.publishedAt, ch: it.snippet.channelId, at: now, s: 1}; added++;
    }
    console.log(`🕐 nejnovější ${c.id}: +${added}`);
  }
  if (hledano) { p.setProperty('ns_last', JSON.stringify(last)); qsZapis_(); }
  nw._robot = {at: now, d: day, s: 0, last}; // (počet hledání je v bt_qs; s: 0 = starší verze stránky ho nesečte dvakrát)
  return added;
}

// 🐦👽 (25/12 „přidej do bugy a leaky i TWITTER a REDDIT“, 26/12 ověřené zdroje) POSTY – po každém sběru grafů, stejná pravidla jako PC (sberac_pc.py)
// Reddit v listopadu 2026 zrušil RSS i volné čtení a X dává posty jen za peníze → čtou se veřejné kanály pro čtečky: X a Reddit z Google Zpráv,
// r/Brawlstars a X účty Chosen + Brawl Stars navíc z Upozornění Google (tam je i číslo postu → oficiální vložený post: fotka a u X i lajky;
// adresy RSS jsou ve vlastnosti skriptu reddit_rss, víc adres = mezera),
// Chosen z veřejné stránky jeho Telegramu (fotky), videa ověřených kanálů z RSS YouTube (bez kvóty).
// Zapisuje se do s_bt_posty__github-action.json (soubor zakládá PC nebo stránka); co z toho je zajímavé, vybírá stránka.
const POSTY_DNU = 7, POSTY_DNU_ZDROJ = 30, POSTY_MAX = 900;
// tichý vývojář je nejcennější, když se ozve (26/12) → skupiny se hlídají pořád jedním dotazem (nejvýš 5 jmen), kdo přesně psal, řekne jeho vlastní kanál
const SKUPINY_X = {'?dev': [10, ['Dani_Supercell', 'Paula_Supercell', 'MarzioBaca', 'FTMKeienburg', 'AJfromBrawl']],
  '?tvurce': [20, ['AshBrawlStars', 'AshBS_', 'KairosTime_YT', 'Lex_YouTube', 'SpenLC']]};
const ZDROJE_X = {BrawlStars: 10, BrawlNetworkX: 15, Ark_BrawlStars: 60, zeleph_bs: 60};
Object.keys(SKUPINY_X).forEach(s => SKUPINY_X[s][1].forEach(h => ZDROJE_X[h] = 120));
const ZDROJE_YT = ['UC0zi-7Zx7WUlQrDsJo88TQw', 'UC874WmmCVtIwTG4gQbWHKUQ', 'UCooVYzDxdwTtGYAkcPmOgOw', 'UCmG2EhfOwSjpPMX4LjGY__A',
  'UCsuS8BRN4y6_QoBvAqTtSSg', 'UCUZks0tPvD_ZbNwtBzyR_JQ', 'UC4yh9rj_cPT77it63N14HQg', 'UCcvJdy945lh9KNQnW2yr_0A'];
const POSTY_Q = [['"brawl stars" site:x.com when:1d', 15], ['site:reddit.com/r/Brawlstars when:1d', 15], ['brawlstars site:x.com when:1d', 40],
  ['"brawl stars" (found OR noticed OR hidden OR secret OR "easter egg" OR teaser OR hint) site:x.com when:2d', 40],
  ['"brawl stars" (leak OR leaked OR "sneak peek" OR collab OR "brawl talk") site:x.com when:2d', 40],
  ['"brawl stars" (bug OR glitch OR broken OR exploit) site:x.com when:2d', 40],
  ['"brawl stars" ("qr code" OR puzzle OR event OR free) site:x.com when:2d', 60],
  ['("бравл старс" OR ブロスタ OR 브롤스타즈) site:x.com when:1d', 60]];
const POSTY_SPAT = /^(.{1,70} \(@\w+\)( on X)?|(reposts|replies|media|posts|likes) by .*|.* reposted|.* - search|(r\/)?brawl ?stars)$/i;
const POSTY_18 = /fetish|nsfw|\br ?34\b|rule ?34|hentai|\bporn|onlyfans|🔞|impregnat|lewd/i;
const OBECNY_TAG = /^(brawl_?stars?[\p{L}\p{N}_]*|brawl|shorts?|supercell|gaming|games?|viral|fyp|bs|esports?|mobilegame[\p{L}\p{N}_]*)$/u;
// hashtagy, které teď používají ověřené zdroje (#Brawlidays…) → podle nich se hledají i posty bez slov „Brawl Stars“
function postyTema_(v, now) {
  const n = {};
  for (const id in v) { const e = v[id]; if (id[0] === '_' || !e.a || now - e.pub >= 10 * 24 * H) continue;
    for (const h of new Set(((e.t + ' ' + (e.sn || '')).match(/#[\p{L}\p{N}_]{4,30}/gu) || []).map(x => x.slice(1).toLowerCase()))) if (!OBECNY_TAG.test(h)) n[h] = (n[h] || 0) + 1; }
  return Object.keys(n).sort().sort((a, b) => n[b] - n[a]).slice(0, 5);
}
function postyKanaly_(tema, reddit) { // [klíč, po kolika minutách, adresa, autor]
  const gn = q => 'https://news.google.com/rss/search?q=' + encodeURIComponent(q) + '&hl=en-US&gl=US&ceid=US:en';
  return [['tg:brawlnetworkx', 5, 'https://t.me/s/brawlnetworkx', 'BrawlNetworkX']].concat(reddit.map((u, i) => ['al:' + i, 5, u, '']),
    ZDROJE_YT.map(c => ['yt:' + c, 15, 'https://www.youtube.com/feeds/videos.xml?channel_id=' + c, c]),
    Object.keys(SKUPINY_X).map(s => ['gn:' + s, SKUPINY_X[s][0], gn(SKUPINY_X[s][1].map(h => 'site:x.com/' + h).join(' OR ') + ' when:30d'), s]),
    Object.keys(ZDROJE_X).map(h => ['gn:@' + h, ZDROJE_X[h], gn(`site:x.com/${h} when:14d`), h]), POSTY_Q.map(([q, m], i) => ['gn:' + i, m, gn(q), '']),
    [['gn:tema', 15, gn('(' + [...tema, 'starr park'].map(h => `"${h}"`).join(' OR ') + ') site:x.com when:1d'), '']]);
}
function text_(s) { // HTML z RSS → čistý text
  const e = {amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", nbsp: ' ', middot: '·', hellip: '…', ndash: '–', mdash: '—', rsquo: '’', lsquo: '‘', ldquo: '“', rdquo: '”', bull: '•'};
  const d = x => x.replace(/<!\[CDATA\[|\]\]>/g, '').replace(/&(#x?[0-9a-f]+|\w+);/gi, (m, k) => k[0] === '#' ? String.fromCodePoint(/^#x/i.test(k) ? parseInt(k.slice(2), 16) : +k.slice(1)) : e[k] || m);
  return d(d(String(s || '')).replace(/<[^>]+>/g, ' ')).replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim();
}
// (26/12) Upozornění Google: první dávka je bez data (rok 1970) a občas přijde i dávno starý post → stáří hlídá pořadové číslo postu
// (Reddit jich přidá asi 1,4 milionu denně; nejnovější v kanálu = jeho datum, nebo teď). Z úryvku se maže omáčka stránky.
const REDDIT_DENNE = 1.4e6;
const POSTY_OMACKA = /(\S+ · )?\S+ Open\. Upvote .*$|\S+ subscribers in the \w+ community\..*$|This video cannot be played\.( \.\.\.)?/gi;
const tag_ = (x, t) => (x.match(new RegExp('<' + t + '[^>]*>([\\s\\S]*?)</' + t + '>')) || [])[1] || '';
const pocet_ = s => { const m = String(s || '').match(/^([\d.,]+)([KM]?)/i); return m && /\d/.test(m[1]) ? Math.trunc(parseFloat(m[1].replace(/,/g, '')) * ({K: 1e3, M: 1e6}[m[2].toUpperCase()] || 1)) : 0; };
const redditT_ = s => text_(s).replace(/ ?([:|-] ?(r\/\w+|reddit))+\s*$/i, '').replace(/ ?: ?r\/\w+.*$/i, '');
// (26/12 „u X chybí lajky“) z čísla postu na X je vidět i přesný čas; Google Zprávy číslo nemají, ale čas mají na vteřinu stejný → tak se
// pozná, že jde o tentýž post. POZOR: „32 likes“ v úryvku Upozornění patří cizí odpovědi pod postem, ne postu → nebrat.
const X_ID = /(?:x|twitter)\.com\/(\w{1,15})\/status(?:es)?\/(\d{15,20})/, X_NAZEV = /^(?:.{1,60}? on X: )?["“]\s*(.*?)\s*(?:["”] \/ X|\.\.\.|…)?$/;
const klic_ = t => t.toLowerCase().replace(/https?:\/\/\S+/g, '').replace(/[^\p{L}\p{N}]+/gu, '').slice(0, 60);
function stejnyX_(a, b) {
  if (Math.abs(a.pub - b.pub) > 3000) return false;
  if (a.a && a.a === b.a) return true;
  const k = klic_(a.t), m = klic_(b.t); let n = 0; while (n < k.length && n < m.length && k[n] === m[n]) n++;
  return n >= 25 || (n >= 10 && n === Math.min(k.length, m.length));
}
function postyZ_(xml, autor) { // jedna odpověď (RSS Google Zpráv / Atom Upozornění / Atom YouTube / stránka Telegramu) → [{id, z, t, pub…}]
  const out = [], red = [], a = autor ? {a: autor} : {}, holy = s => s.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, '');
  for (const x of xml.match(/<item>[\s\S]*?<\/item>/g) || []) {
    const id = tag_(x, 'guid').trim(), s = x.match(/<source url="https:\/\/(?:www\.)?(x|twitter|reddit)\.com/), pub = Date.parse(tag_(x, 'pubDate'));
    if (!s || !/^[\w-]{20,400}$/.test(id) || !pub) continue;
    out.push(s[1] === 'reddit' ? {id, z: 'reddit', t: redditT_(tag_(x, 'title')).slice(0, 400), pub} : {id, z: 'x', t: text_(tag_(x, 'title')).replace(/ - X$/, '').slice(0, 400), pub, ...a});
  }
  for (const x of xml.match(/<entry>[\s\S]*?<\/entry>/g) || []) {
    const y = tag_(x, 'yt:videoId').trim();
    if (/^[\w-]{11}$/.test(y)) { const m = r => +(x.match(r) || [])[1] || 0;
      out.push({id: 'y:' + y, z: 'yt', t: text_(tag_(x, 'title')).slice(0, 300), pub: Date.parse(tag_(x, 'published')), ...a, l: m(/<media:starRating count="(\d+)"/), w: m(/<media:statistics views="(\d+)"/)}); continue; }
    let m = text_((x.match(/<link [^>]*href="([^"]+)"/) || [])[1]); try { m = decodeURIComponent(m); } catch (e) {}
    const px = m.match(X_ID);
    if (px) {
      const nz = (text_(tag_(x, 'title')).match(X_NAZEV) || [])[1] || '', sn = text_(tag_(x, 'content')).replace(/\s*(\.\.\.|…)$/, ''), kdo = Object.keys(ZDROJE_X).find(h => h.toLowerCase() === px[1].toLowerCase());
      out.push({id: 'x:' + px[2], z: 'x', t: (!nz || klic_(sn).startsWith(klic_(nz).slice(0, 30)) ? sn : nz).slice(0, 400), // (název je zkrácený, úryvek delší)
        pub: Math.floor(Number(px[2]) / 4194304) + 1288834974657, x: px[2], ...(kdo ? {a: kdo} : {})}); continue;
    }
    m = m.match(/reddit\.com\/r\/(\w+)\/comments\/([0-9a-z]+)/); if (!m) continue;
    const t = redditT_(tag_(x, 'title')), e = {id: `r:${m[1]}:${m[2]}`, z: 'reddit', t: t.slice(0, 400)};
    let sn = text_(tag_(x, 'content')).replace(POSTY_OMACKA, '').trim(); const h = sn.match(/^([\d.,]+[KM]?) votes?, ([\d.,]+[KM]?) comments?\.\s*/i);
    if (h) { e.l = pocet_(h[1]); e.c = pocet_(h[2]); sn = sn.slice(h[0].length); }
    if (sn && !holy(t).startsWith(holy(sn))) e.sn = sn.slice(0, 300); // (jen zopakovaný název ne)
    red.push({n: parseInt(m[2], 36), d: Date.parse(tag_(x, 'published')) || 0, e});
  }
  const n0 = red.reduce((a, e) => e.n > a.n ? e : a, {n: 0});
  for (const {n, d, e} of red) { const odhad = Math.trunc((n0.d || Date.now()) - (n0.n - n) / REDDIT_DENNE * 24 * H); out.push({...e, pub: Math.min(d || odhad, odhad)}); }
  for (const x of xml.split(/(?=<div class="tgme_widget_message_wrap)/).slice(1)) {
    const i = x.match(/data-post="(\w+)\/(\d+)"/), d = x.match(/<time datetime="([^"]+)"/), t = text_(((x.match(/class="tgme_widget_message_text[^>]*>([\s\S]*?)<\/div>/) || [])[1] || '').replace(/<br ?\/?>/g, ' '));
    if (!i || !d || !t) continue;
    const f = x.match(/tgme_widget_message_(?:photo|video|roundvideo)_(?:wrap|thumb)[^>]*background-image:url\('(https:\/\/[^']+)'\)/), w = x.match(/tgme_widget_message_views">([^<]+)</);
    out.push({id: `t:${i[1]}:${i[2]}`, z: 'tg', t: t.slice(0, 400), pub: Date.parse(d[1]), ...a, w: pocet_(w && w[1]), ...(f ? {f: f[1]} : {})});
  }
  return out;
}
function posty_() {
  const p = PropertiesService.getScriptProperties(), c = CacheService.getScriptCache(), now = Date.now();
  let fid = c.get('posty_id');
  if (!fid) { const f = robotFile_(folder_(), 'bt_posty'); if (!f) { console.log('🐦 chybí s_bt_posty__github-action.json – založí ho sběrač na PC'); return; } fid = f.getId(); c.put('posty_id', fid, 21600); }
  const doc = dGetAll_([fid])[0];
  if (!doc) { c.remove('posty_id'); return; }
  const v = doc.v || {}, doba = e => (e.a ? POSTY_DNU_ZDROJ : POSTY_DNU) * 24 * H, klic = klic_, uz = {};
  for (const id in v) if (id[0] !== '_') { if (now - v[id].pub >= doba(v[id])) delete v[id]; else uz[v[id].z + klic(v[id].t)] = id; }
  let kdy = {}; try { kdy = JSON.parse(p.getProperty('posty_kdy') || '{}'); } catch (e) {}
  const reddit = (p.getProperty('reddit_rss') || '').split(/\s+/).filter(u => /^https:\/\/www\.google\.[a-z.]+\/alerts\/feeds\//.test(u));
  const rada = postyKanaly_(postyTema_(v, now), reddit).filter(k => now - (kdy[k[0]] || 0) >= k[1] * 58e3 && (k[0].slice(0, 3) !== 'gn:' || now > (kdy.stop || 0)))
    .sort((a, b) => (now - (kdy[b[0]] || 0)) / b[1] - (now - (kdy[a[0]] || 0)) / a[1]).filter((zprav => k => k[0].slice(0, 3) !== 'gn:' || zprav++ < 14)(0)); // z Google Zpráv nejvýš 14 najednou, nejdřív nejdéle nečtené
  if (!rada.length) return;
  const res = fetchAll_(rada.map(k => ({url: k[2], muteHttpExceptions: true, timeoutSeconds: 20})), 6);
  let ok = 0, novych = 0, cisel = 0;
  res.forEach((r, i) => {
    const k = rada[i], kod = r.getResponseCode(); kdy[k[0]] = now;
    if (kod !== 200) { console.log('🐦 kanál neodpověděl:', k[0].slice(0, 6), kod); if (k[0].slice(0, 3) === 'gn:' && (kod === 429 || kod === 503)) kdy.stop = now + 55 * 60e3; return; }
    ok++;
    const skupina = SKUPINY_X[k[3]];
    for (const e of postyZ_(r.getContentText(), k[3])) {
      const {id, ...x} = e, kl = klic(x.t), znam = v[id] || v[uz[x.z + kl]];
      if (/^x:/.test(id) && !v[id]) { // post s číslem: když ho už známe z Google Zpráv, jen se k němu číslo přidá
        const j = Object.keys(v).find(j => j[0] !== '_' && v[j].z === 'x' && (v[j].x === x.x || (!v[j].x && stejnyX_(v[j], x))));
        if (j) { if (!v[j].x) { v[j].x = x.x; cisel++; } if (x.a && (v[j].a || '?')[0] === '?') v[j].a = x.a; continue; }
      }
      if (skupina && znam && znam.a) delete x.a; // autor už je známý přesně
      else if (skupina && !POSTY_SPAT.test(x.t) && now - x.pub < doba(x)) skupina[1].forEach(h => { kdy['gn:@' + h] = 0; }); // někdo ze skupiny se ozval → příště hned zjistit kdo
      if (v[id]) { for (const q of ['l', 'c', 'w', 'f', 'a']) if (x[q]) v[id][q] = x[q]; continue; } // známý post: jen čerstvé lajky, zhlédnutí, fotka
      let jiny = uz[x.z + kl];
      if (!jiny && x.z === 'x' && !/^x:/.test(id)) { // …a opačně: nejdřív přišlo číslo, teď celý text
        jiny = Object.keys(v).find(j => /^x:/.test(j) && stejnyX_(v[j], x));
        if (jiny && x.t.length > v[jiny].t.length) { v[jiny].t = x.t; uz[x.z + kl] = jiny; }
      }
      if (jiny && /^r:/.test(id) && v[jiny] && !/^r:/.test(jiny)) delete v[jiny]; // stejný post, ale s číslem (= i s fotkou)
      else if (jiny) { if (x.a && v[jiny] && (v[jiny].a || '?')[0] === '?') v[jiny].a = x.a; continue; }
      if (kl.length < 8 || !(now - x.pub < doba(x)) || POSTY_SPAT.test(x.t) || POSTY_18.test(x.t)) continue;
      uz[x.z + kl] = id; v[id] = x; novych++;
    }
  });
  p.setProperty('posty_kdy', JSON.stringify(kdy));
  if (!ok) return; // nic neodpovědělo → nechat, zkusí se při dalším sběru
  for (const z of ['x', 'reddit']) Object.keys(v).filter(id => id[0] !== '_' && v[id].z === z && !v[id].a).sort((a, b) => v[b].pub - v[a].pub).slice(POSTY_MAX).forEach(id => delete v[id]); // strop, ať soubor neroste
  const n = {x: 0, reddit: 0, tg: 0, yt: 0}; for (const id in v) if (id[0] !== '_') n[v[id].z]++;
  v._robot = {at: now, ...n, tema: postyTema_(v, now)};
  if (!dPutAll_([{id: fid, doc: {k: 'bt_posty', v, t: now}}])[0]) { c.remove('posty_id'); return; }
  p.setProperty('b_posty', String(now));
  console.log(`🐦 posty: +${novych}, čísel X +${cisel} (celkem X ${n.x}, Reddit ${n.reddit}, Telegram ${n.tg}, YouTube ${n.yt}), kanálů ${ok}/${rada.length}, ${Math.round((Date.now() - now) / 1000)} s`);
}

// 📈 Sběr grafů (spouštěč co 30 min)
function sber(e) {
  beat_('b_trig');
  if (running_('sber')) { console.log('Předchozí sběr ještě neskončil – přeskakuji.'); return; }
  const t0 = Date.now(); let ran = false;
  try {
    if (plno_()) { console.log('⏸ limit 24 h skoro vyčerpaný – sběr tentokrát vynechán (udělá ho samooprava)'); return; }
    // samooprava (web) ho před chvílí udělala → teď ne (šetří limit spouštěčů)
    if (Date.now() - (+PropertiesService.getScriptProperties().getProperty('b_sber') || 0) < 20 * 60e3) { console.log('Sběr proběhl před chvílí (samooprava) – přeskakuji.'); return; }
    run_(false); ran = true;
    try { posty_(); } catch (e) { console.log('🐦 posty se nepovedly (grafy jsou hotové):', e.message); }
  } finally { addUsage_(Date.now() - t0); done_('sber'); if (ran) beat_('b_sber'); }
}

// prořídit na 40 bodů STEJNĚ jako stránka (thinPts): posledních 20 měření všech, starší část řídne uprostřed
function thin_(p) {
  const m = {};
  for (const x of p) m[x[0]] = x;
  p = Object.values(m).sort((a, b) => a[0] - b[0]);
  if (p.length <= HIST_MAX) return p;
  const KEEP = HIST_MAX / 2, head = p.slice(0, p.length - KEEP), t0 = head[0][0], tH = head[head.length - 1][0];
  while (head.length > HIST_MAX - KEEP) {
    let best = 1, bc = Infinity;
    for (let i = 1; i < head.length - 1; i++) { const c = (head[i + 1][0] - head[i - 1][0]) / (Math.min(head[i][0] - t0, tH - head[i][0]) + H); if (c < bc) { bc = c; best = i; } }
    head.splice(best, 1);
  }
  return head.concat(p.slice(-KEEP));
}
function bucket_(vid) { return 'bt_h_' + (vid.charCodeAt(0) % 16).toString(16); }
function mergePts_(tgt, v) { for (const vid in v || {}) tgt[vid] = thin_((tgt[vid] || []).concat(v[vid])); return tgt; }
const utc_ = t => Utilities.formatDate(new Date(t), 'UTC', "yyyy-MM-dd'T'HH:mm:ss");
const jitter_ = vid => { let h = 0; for (let i = 0; i < vid.length; i++) h = (h * 31 + vid.charCodeAt(i)) % 1000; return h / 1000; }; // 0–1 stabilně podle videa

// seznam souborů: celý jen jednou za 12 h (a bez paměti), jinak jen soubory změněné od minula (1 rychlý dotaz)
function scan_(folder, mem, now) {
  const full = !mem.f || !mem.f.at || now - mem.f.at > 12 * H;
  const f = full ? {sets: {}, chs: {}, robot: {}, hot: {}, at: now} : mem.f;
  f.chs = f.chs || {};
  const q = full ? "title contains 's_bt_' and trashed = false" : `title contains 's_bt_' and modifiedDate > '${utc_(f.scan - 5 * 60e3)}' and trashed = false`;
  const it = folder.searchFiles(q);
  while (it.hasNext()) {
    const x = it.next(), name = x.getName(); if (!name.endsWith('.json')) continue;
    const m = name.match(/^s_(bt_c_.+_(?:day|week|month)|bt_chs_[A-Za-z0-9_-]+)__/);
    if (m) {
      const tgt = m[1].startsWith('bt_chs_') ? f.chs : f.sets, when = x.getLastUpdated().getTime(), o = tgt[m[1]];
      if (!o || when >= o.when) tgt[m[1]] = {id: x.getId(), when};
      continue;
    }
    if (name === `s_bt_new__${ROBOT}.json`) { f.newId = x.getId(); f.newWhen = x.getLastUpdated().getTime(); continue; }
    const k = (name.match(/^s_(bt_h_[0-9a-f])__/) || [])[1]; if (!k) continue;
    if (name.endsWith(`__${ROBOT}.json`)) f.robot[k] = x.getId();
    else if (name.endsWith(`__${ROBOT}-hot.json`)) f.hot[k] = x.getId();
  }
  f.scan = now;
  return f;
}

function run_(web) {
  const t0 = Date.now(), now = t0;
  const folder = folder_();
  const mem = memLoad_(), f = scan_(folder, mem, now);
  const buckets = Object.keys(f.robot).sort();
  // paměť ztracená (nebo poprvé) → poslední měření všech videí znovu ze souborů robota (velké + horké, všech 16 košů)
  const rebuild = !mem.last;
  let read = 0, wrote = 0;

  // 1) seznamy videí (Novinky/Týden/Měsíc všech států) a uložené kanály – jen změněné, a i ty nejvýš jednou za SET_EVERY
  const oldSets = mem.sets || {}, newSets = {}, oldChs = mem.chs || {}, newChs = {}, toRead = [];
  for (const k in f.sets) { const per = k.slice(k.lastIndexOf('_') + 1), o = oldSets[k];
    if (o && (o.when === f.sets[k].when || now - (o.at || 0) < SET_EVERY[per])) newSets[k] = o; else toRead.push(['s', k, f.sets[k]]); }
  for (const k in f.chs) { const o = oldChs[k];
    if (o && (o.when === f.chs[k].when || now - (o.at || 0) < SET_EVERY.chs)) newChs[k] = o; else toRead.push(['c', k, f.chs[k]]); }
  const newRead = f.newId && (rebuild || !mem.nw || mem.nwWhen !== f.newWhen);
  const docs = dGetAll_([...toRead.map(x => x[2].id), ...(newRead ? [f.newId] : [])]); read += docs.length;
  toRead.forEach(([kind, k, cur], i) => {
    const doc = docs[i], ids = {}, old = kind === 's' ? oldSets[k] : oldChs[k];
    if (!doc || !doc.v) { if (old) (kind === 's' ? newSets : newChs)[k] = old; return; }
    for (const v of doc.v.items || []) { const tp = Date.parse(v.pub); if (tp && (kind === 'c' || now - tp < 30 * 24 * H)) ids[v.id] = Math.round(tp / 60e3); }
    (kind === 's' ? newSets : newChs)[k] = {when: cur.when, ids, at: now};
  });
  // 🔔 videa od zvonečku (ještě nemusí být v seznamech) – jen z 📌/sledovaných KANÁLŮ (ne výsledky hledání), do 3 dnů
  let nw = mem.nw || {};
  if (newRead) { const nd = docs[docs.length - 1]; nw = {}; for (const id in (nd && nd.v) || {}) { const e = nd.v[id], tp = Date.parse(e.pub); if (id[0] !== '_' && tp && !e.s && now - tp < 3 * 24 * H) nw[id] = [Math.round(tp / 60e3), e.cid]; } }

  const pub = {}, cidOf = {}, isCh = {};
  for (const k in newSets) { const cid = k.split('_')[2]; for (const id in newSets[k].ids) if (now - newSets[k].ids[id] * 60e3 < 30 * 24 * H) { pub[id] = newSets[k].ids[id] * 60e3; cidOf[id] = cid; } }
  for (const id in nw) if (!pub[id] && now - nw[id][0] * 60e3 < 3 * 24 * H) { pub[id] = nw[id][0] * 60e3; cidOf[id] = nw[id][1]; }
  let nCh = 0;
  for (const k in newChs) for (const id in newChs[k].ids) { if (pub[id] || nCh >= CH_MAX) continue; pub[id] = newChs[k].ids[id] * 60e3; isCh[id] = 1; nCh++; }

  // 2) poslední měření každého videa – z paměti; bez paměti z úplných souborů robota
  const hist = {}; // koš → {video: body} (jen při obnově / spláchnutí)
  let last = rebuild ? {} : mem.last;
  const fl = mem.fl || {};
  // 💧 spláchnutí (velký soubor = všechno, horký vyprázdnit) – po kouscích: nejvýš 4 koše za běh (webová aplikace 8),
  // každý koš co ~12 h (horký soubor pak nenaroste – stránka ho stahuje při každé změně); při obnově paměti všech 16
  const flushB = rebuild ? buckets : buckets.filter(b => now - (fl[b] || 0) > 12 * H || !f.hot[b])
    .sort((a, b) => (fl[a] || 0) - (fl[b] || 0)).slice(0, web ? 8 : 4);
  if (flushB.length) {
    const ids = []; for (const b of flushB) { ids.push(f.robot[b]); if (f.hot[b]) ids.push(f.hot[b]); }
    const ds = dGetAll_(ids); read += ds.length;
    let i = 0; for (const b of flushB) { const h = hist[b] = {}; mergePts_(h, (ds[i++] || {}).v); if (f.hot[b]) mergePts_(h, (ds[i++] || {}).v); }
    if (rebuild) for (const b in hist) for (const vid in hist[b]) { const p = hist[b][vid], l = p[p.length - 1]; if (l) last[vid] = [Math.round(l[0] / 60e3), l[1]]; }
  }

  // 3) která videa jsou na řadě (podle stáří a posledního měření)
  const chk = mem.chk || {}, newChk = {};
  for (const id in pub) if (chk[id]) newChk[id] = chk[id];
  const lvl = web ? 0 : saving_();
  const night = {}; for (const c of COUNTRIES) { const h = +Utilities.formatDate(new Date(now), c.tz, 'H'); night[c.id] = h >= 22 || h < 7; }
  const tiers = lvl === 2 ? [[24 * H, 30 * 60e3], [30 * 24 * H, Infinity]]
    : lvl === 1 ? [[24 * H, 30 * 60e3], [48 * H, 3 * H], [72 * H, 4 * H], [7 * 24 * H, 6 * H], [30 * 24 * H, 24 * H]] : TIERS;
  const due = Object.keys(pub).filter(vid => {
    const age = now - pub[vid], lastM = Math.max((last[vid] || [0])[0] * 60e3, (chk[vid] || 0) * 60e3);
    let every;
    if (age >= 30 * 24 * H) { if (!isCh[vid] || lvl === 2) return false; every = CH_EVERY * (lvl ? 1.5 : 1) * (0.9 + 0.2 * jitter_(vid)); }
    else { every = tiers.find(x => age < x[0])[1]; if (night[cidOf[vid]]) every = Math.max(every, 4 * H); }
    return now - lastM >= every - 60e3;
  }).sort((a, b) => pub[b] - pub[a]); // nejnovější první (když dojde čas, ať se obnoví hlavně ty)
  console.log(`${web ? '🩺 samooprava · ' : ''}videí: ${Object.keys(pub).length} (z kanálů ${nCh}), k obnovení: ${due.length}${flushB.length ? `, spláchnout ${flushB.length} košů` : ''} · za 24 h ${Math.round(usage_().used / 60e3)}/${BUDGET_MIN} min · ${SAVE_NAME[lvl]}`);

  // 4) zhlédnutí z YouTube po 50 videích, 20 dotazů souběžně (1 dotaz = 1 jednotka z 10 000 denních)
  const pend = mem.pend || {}; let calls = 0, npts = 0;
  const chunks = []; for (let i = 0; i < due.length && chunks.length < MAX_CALLS; i += 50) chunks.push(due.slice(i, i + 50));
  const nowMin = Math.round(now / 60e3);
  for (let i = 0; i < chunks.length; i += 20) {
    if (Date.now() - t0 > MAX_MS - 90e3) { console.log('pojistka času – zbytek příště'); break; }
    const part = chunks.slice(i, i + 20); let res;
    try { res = ytAll_(part); } catch (e) { console.log('YouTube: zbytek příště –', e.message); break; } // co se změřilo, se i tak uloží
    calls += part.length;
    let stop = false;
    res.forEach((r, j) => {
      if (r.err) { console.log('YouTube chyba:', r.err); if (/quota|forbidden|403/i.test(r.err)) stop = true; return; }
      const got = {};
      for (const x of r.items) {
        got[x.id] = 1;
        const views = +((x.statistics && x.statistics.viewCount) || 0), l = last[x.id];
        if (l && l[1] === views && now - l[0] * 60e3 < 12 * H) { newChk[x.id] = nowMin; continue; } // nic nového – jen si zapamatovat kontrolu
        const b = bucket_(x.id), pb = pend[b] = pend[b] || {};
        pb[x.id] = (pb[x.id] || []).concat([[now, views]]);
        last[x.id] = [nowMin, views]; npts++;
      }
      for (const id of part[j]) if (!got[id]) newChk[id] = nowMin; // smazané / soukromé video – nezkoušet každý běh
    });
    if (stop) break;
  }

  if (calls) try { spotreba_(0, calls); qsZapis_(); } catch (e) { console.log('💰 počítadlo:', e.message); }

  // 5) zápis (souběžně): spláchnuté koše (velký soubor se vším + prázdný horký) a horké soubory s novými body
  // (přečíst + připsat + zapsat jen koše, kam přibyly body; co se nepovede, zkusí se příště – body čekají v paměti)
  const hotB = Object.keys(pend).filter(b => flushB.indexOf(b) < 0 && f.hot[b] && Object.keys(pend[b]).length);
  const hotDocs = dGetAll_(hotB.map(b => f.hot[b])); read += hotDocs.length;
  const puts = [], what = [];
  for (const b of flushB) {
    const h = mergePts_(hist[b], pend[b]), out = {};
    for (const vid in h) { const p = h[vid]; if (p.length && now - p[p.length - 1][0] < HIST_DAYS * 24 * H) out[vid] = p; }
    puts.push({id: f.robot[b], doc: {k: b, v: out, t: now}}); what.push(['c', b]);
  }
  hotB.forEach((b, i) => { const hd = hotDocs[i]; if (!hd) return; puts.push({id: f.hot[b], doc: {k: b, v: mergePts_(hd.v || {}, pend[b]), t: now}}); what.push(['h', b]); });
  const ok = dPutAll_(puts); wrote = ok.filter(Boolean).length;
  const coldOk = [];
  what.forEach(([kind, b], i) => {
    if (!ok[i]) return;
    if (kind === 'c') { coldOk.push(b); fl[b] = now; }
    delete pend[b];
  });
  // horký soubor vyprázdnit, až když se velký soubor (se všemi jeho body) opravdu zapsal
  const clr = coldOk.filter(b => f.hot[b]);
  wrote += dPutAll_(clr.map(b => ({id: f.hot[b], doc: {k: b, v: {}, t: now}}))).filter(Boolean).length;

  // paměť: jen sledovaná videa
  for (const vid in last) if (!pub[vid]) delete last[vid];
  const waiting = Object.keys(pend).reduce((a, b) => a + Object.keys(pend[b]).length, 0);
  const kb = memSave_({sets: newSets, chs: newChs, chk: newChk, last, pend, fl, f, nw, nwWhen: newRead ? f.newWhen : mem.nwWhen});
  const info = `${Object.keys(pub).length} videí (z kanálů ${nCh}) · změřeno ${npts} · dotazů ${calls} · spláchnuto ${coldOk.length} · ${Math.round((Date.now() - t0) / 1000)} s${web ? ' · samooprava' : ''}`;
  PropertiesService.getScriptProperties().setProperty('b_info', info);
  console.log(`staženo souborů: ${read}, dotazů na YouTube: ${calls}, nových bodů: ${npts}, zapsaných souborů: ${wrote}${waiting ? `, čeká na zápis ${waiting} videí` : ''}, paměť ${kb} kB, trvalo ${Math.round((Date.now() - t0) / 1000)} s – hotovo`);
}

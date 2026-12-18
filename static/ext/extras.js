// Extra's: Verder kijken, Agenda, Ontdek, Overzicht, bulk selecteren, toegang & back-up.
(()=>{
const st=document.createElement('style');
st.textContent=`.cont{display:flex;gap:12px;padding:10px;border:1px solid var(--line);border-radius:12px;background:var(--card);margin-bottom:10px;align-items:center}
.cont .cp{width:64px;flex:none;aspect-ratio:2/3;border-radius:8px;overflow:hidden;background:var(--bg);position:relative;cursor:pointer;display:flex;align-items:center;justify-content:center;font-size:11px;color:var(--mut);text-align:center}
.cont .cp img{position:absolute;inset:0;width:100%;height:100%;object-fit:cover}
.cont .cb{flex:1;min-width:0}.cont .cb b{cursor:pointer}
.pbar{height:5px;background:var(--line);border-radius:3px;overflow:hidden;margin:6px 0}.pbar i{display:block;height:100%;background:var(--ok)}
.agd{font-weight:700;margin:14px 0 6px;color:var(--acc)}
.mbar{display:flex;align-items:flex-end;gap:6px;height:90px;margin:8px 0}.mbar div{flex:1;max-width:64px;display:flex;flex-direction:column;justify-content:flex-end;align-items:center;font-size:11px;color:var(--mut);min-width:0}
.mbar i{display:block;width:100%;background:var(--acc);border-radius:4px 4px 0 0;min-height:2px}
.tile.sel .poster{outline:3px solid var(--acc);outline-offset:-3px}.tile.sel::after{content:"✓";position:absolute;top:6px;right:6px;background:var(--acc);color:#04111f;width:24px;height:24px;border-radius:50%;display:flex;align-items:center;justify-content:center;font-weight:700;z-index:3}
#selbar{position:fixed;left:0;right:0;bottom:var(--tb,0px);z-index:9;background:var(--card);border-top:1px solid var(--acc);padding:8px 12px;display:flex;gap:6px;flex-wrap:wrap;align-items:center}`;
document.head.appendChild(st);

const nameOf=(i)=>esc(titleOf(i));
const epLabel=n=>{if(!n)return '';const t=cleanName(String(n.title||'').replace(/^.*?S\d+E\d+\s*[-–]?\s*/i,'')).trim();return `S${String(n.season).padStart(2,'0')}A${String(n.num).padStart(2,'0')}${t?' · '+esc(t):''}`};

// ---------- Verder kijken ----------
EXT.views.push({id:'verder',label:'Verder kijken',async render(el){
  el.innerHTML='<p class="mut">laden…</p>';
  const d=await api('/api/continue');
  const rows=d.series.map(i=>`<div class="cont"><div class="cp" data-open="${i.id}" aria-hidden="true">${i.poster?`<img loading="lazy" src="/img/${i.id}" alt="" onerror="this.remove()">`:''}</div>
    <div class="cb"><b data-open="${i.id}" data-kb tabindex="0" role="button">${nameOf(i)}</b>
    <div class="mut">${i.next?'Volgende: '+epLabel(i.next):(i.progress.total?'Alles gezien':'Afleveringen nog niet bekend — open de serie')}</div>
    ${i.progress.total?`<div class="pbar"><i style="width:${Math.round(100*i.progress.done/i.progress.total)}%"></i></div><div class="mut">${i.progress.done} van ${i.progress.total} afleveringen gezien</div>`:''}
    <div class="row" style="margin:6px 0 0">${i.next?`<button class="chip" data-seen="${esc(i.next.ep_id)}">Deze aflevering gezien</button>`:''}<button class="chip" data-wis="series:${esc(i.ext_id)}" data-n="${i.progress.done}" data-name="${esc(titleOf(i))}">Wissen</button><button class="chip" data-open="${i.id}">Open</button></div></div></div>`).join('');
  el.innerHTML=`<h3 style="margin:8px 0">Series waar je mee bezig bent</h3>${rows||'<p class="mut">Nog niets. Zodra je afleveringen als gezien markeert (of een serie op Bezig zet), staat hier de volgende aflevering klaar.</p>'}
    ${d.movies.length?`<h3 style="margin:18px 0 8px">Films waar je mee bezig bent</h3>${d.movies.map(i=>`<div class="cont"><div class="cp" data-open="${i.id}" aria-hidden="true">${i.poster?`<img loading="lazy" src="/img/${i.id}" alt="" onerror="this.remove()">`:''}</div>
      <div class="cb"><b data-open="${i.id}" data-kb tabindex="0" role="button">${esc(titleOf(i))}</b><div class="mut">${esc(i.year||'')}</div>
      <div class="row" style="margin:6px 0 0"><button class="chip" data-mseen="${esc(i.ext_id)}">Gezien</button><button class="chip" data-wis="vod:${esc(i.ext_id)}" data-name="${esc(titleOf(i))}">Wissen</button><button class="chip" data-open="${i.id}">Open</button></div></div></div>`).join('')}`:''}`;
  const mv=(attr,st,msg)=>el.querySelectorAll('['+attr+']').forEach(b=>b.onclick=async()=>{const k=focusKey(b);b.disabled=true;const ext=b.getAttribute(attr),again=()=>EXT.views.find(v=>v.id==='verder').render(el);
    const r=await post('/api/state',{kind:'vod',ext_id:ext,toggle:st});await again();refocus(k);if(r.ok===false)return;
    toast(msg,async()=>{await post('/api/state',{kind:'vod',ext_id:ext,set:r.prev});if(S.view==='verder')again()})});
  mv('data-mseen','seen','Film als gezien gemarkeerd.');
  el.querySelectorAll('[data-wis]').forEach(b=>b.onclick=async()=>{const [kind,...rest]=b.dataset.wis.split(':'),ext_id=rest.join(':'),n=+b.dataset.n||0,again=()=>EXT.views.find(v=>v.id==='verder').render(el);
    if(n&&!await sure(`“${b.dataset.name}” wissen?`,`${n} gekeken aflevering(en) worden vergeten en tellen niet meer mee.`,'Wissen'))return;
    b.disabled=true;const r=await post('/api/continue/forget',{kind,ext_id});await again();if(r.ok===false)return;
    toast('Gewist uit Verder kijken.',async()=>{await post('/api/continue/forget',{undo:r.undo});if(S.view==='verder')again()})});
  el.querySelectorAll('[data-open]').forEach(b=>b.onclick=()=>openItem(b.dataset.open));
  el.querySelectorAll('[data-seen]').forEach(b=>b.onclick=async()=>{const k=focusKey(b);b.disabled=true;const id=b.dataset.seen,again=()=>EXT.views.find(v=>v.id==='verder').render(el);await post('/api/episodes',{ids:[id],status:'seen'});await again();refocus(k);
    toast('Aflevering als gezien gemarkeerd.',async()=>{await post('/api/episodes',{ids:[id],status:null});if(S.view==='verder')again()})});
}});

// ---------- Agenda ----------
const dagNaam=ds=>{const d=new Date(ds+'T12:00:00'),t=new Date();t.setHours(12,0,0,0);const n=Math.round((d-t)/864e5);
  const w=d.toLocaleDateString(LOC,{weekday:'long',day:'numeric',month:'long'});return n===0?'Vandaag · '+w:n===1?'Morgen · '+w:n===-1?'Gisteren · '+w:w};
let followedOpen=false;
EXT.views.push({id:'agenda',label:'Nieuwe afleveringen',async render(el){
  el.innerHTML='<p class="mut">laden…</p>';
  const d=await api('/api/agenda');
  const list=(rows)=>{let last='',h='';for(const r of rows){if(r.date!==last){h+=`<div class="agd">${esc(dagNaam(r.date))}</div>`;last=r.date}
    h+=`<div class="cont"><div class="cp" data-open="${r.item.id}" aria-hidden="true">${r.item.poster?`<img loading="lazy" src="/img/${r.item.id}" alt="" onerror="this.remove()">`:''}</div>
      <div class="cb"><b data-open="${r.item.id}" data-kb tabindex="0" role="button">${nameOf(r.item)}</b><div class="mut">${r.item.kind==='series'?'Nieuwe aflevering · ':''}${esc(statusText(r.tmdb_status))}${r.item.status==='bezig'?' · bezig':' · Mijn lijst'}</div></div></div>`}return h};
  el.innerHTML=`<h3 style="margin:8px 0">Binnenkort</h3>${d.upcoming.length?list(d.upcoming):`<p class="mut">${!d.tmdb?'Voor de agenda is een TMDB-sleutel nodig. '+goSet('koppelingen','Koppelingen en onderhoud'):!d.followed?'Je volgt nog geen series. Zet een serie op Mijn lijst of Bezig.':'Geen aankomende afleveringen bekend voor de series die je volgt (de komende vier maanden).'}</p>`}
    ${d.recent.length?`<h3 style="margin:22px 0 8px">Net uitgekomen (laatste 3 weken)</h3>${list(d.recent)}`:''}`;
  el.querySelectorAll('[data-open]').forEach(b=>b.onclick=()=>openItem(b.dataset.open));
  // Alle gevolgde series, ook de afgelopen en stille, ingeklapt eronder (seriesplus.js vult de lijst).
  if(d.followed&&window.renderFollowed){
    el.insertAdjacentHTML('beforeend',`<details style="margin-top:22px" ${followedOpen?'open':''}><summary class="chip">Alle gevolgde series</summary><div></div></details>`);
    const det=el.querySelector('details:last-child');det.ontoggle=()=>{followedOpen=det.open};
    window.renderFollowed(det.lastElementChild,()=>{if(S.view==='agenda')EXT.views.find(v=>v.id==='agenda').render(el)});
  }
}});

// ---------- Ontdek ----------
EXT.views.push({id:'ontdek',label:'Ontdek',async render(el){
  el.innerHTML='<p class="mut">Aanbevelingen zoeken op basis van wat je zag en op je lijst hebt…</p>';
  const d=await api('/api/recommend');
  if(!d.tmdb){el.innerHTML='<p class="mut">Voor aanbevelingen is een TMDB-sleutel nodig. '+goSet('koppelingen','Koppelingen en onderhoud')+'</p>';return}
  el.innerHTML=`<h3 style="margin:8px 0">Aanbevolen voor jou</h3>
    <p class="mut">Gebaseerd op ${d.seeds} titels die je zag of op je lijst hebt, en alleen wat je provider heeft en je nog niet markeerde.${d.pending?` Nog ${d.pending} titel(s) worden op de achtergrond opgezocht: ververs over een minuut voor meer.`:''}</p>
    ${d.items.length?`<div class="grid">${d.items.map(tile).join('')}</div>`:'<p class="mut">Nog geen aanbevelingen. Markeer een paar titels als gezien of zet ze op je lijst.</p>'}`;
}});

// ---------- Overzicht ----------
const genres=rows=>{const m={};for(const [k,v] of rows){const t=cleanName(k).replace(/\b(4K|UHD|FHD|HD|SD|X26[45]|H26[45]|HEVC|MULTI(SUB)?|3D)\b/gi,'').replace(/[()\[\]]/g,'').replace(/\bACTION\b/i,'Actie').replace(/\s{2,}/g,' ').trim();
  if(!t)continue;const n=t[0].toUpperCase()+t.slice(1).toLowerCase();m[n]=(m[n]||0)+v}return Object.entries(m).sort((a,b)=>b[1]-a[1])};
const mnd=m=>new Date(m+'-15').toLocaleDateString(LOC,{month:'short'});
EXT.views.push({id:'overzicht',label:'Mijn kijkgedrag',async render(el){
  el.innerHTML='<p class="mut">laden…</p>';
  const [s,g]=await Promise.all([api('/api/stats'),api('/api/gone')]);
  const c=s.counts||{},n=k=>c[k]||0;
  const max=Math.max(1,...s.months.map(m=>m.vod+m.series+m.ep));
  el.innerHTML=`<div class="card"><h3>Jouw kijkgedrag</h3>
    <div class="bar"><span class="chip">${n('vod:seen')} films gezien</span><span class="chip">${n('series:seen')} series afgekeken</span><span class="chip">${n('ep:seen')} afleveringen gezien</span>
    <span class="chip">${n('vod:want')+n('series:want')} op Mijn lijst</span><span class="chip">${n('series:bezig')+n('vod:bezig')} bezig</span><span class="chip">${n('vod:ignore')+n('series:ignore')} genegeerd</span></div>
    ${s.months.length>1?`<div class="mut">Gezien per maand (films + series + afleveringen)</div><div class="mbar">${s.months.map(m=>{const t=m.vod+m.series+m.ep;return `<div title="${t} titels/afleveringen"><span>${t}</span><i style="height:${Math.max(3,Math.round(70*t/max))}px"></i><span>${mnd(m.month)}</span></div>`}).join('')}</div>`:''}
    ${genres(s.top_cats).length?`<div class="mut" style="margin-top:8px">Meest gekeken categorieën</div><div class="bar">${genres(s.top_cats).map(([k,v])=>`<span class="chip">${esc(k)} <span style="opacity:.7">${v}</span></span>`).join('')}</div>`:''}</div>
    <div class="card"><h3>Verdwenen titels</h3>
    <p class="mut">Titels op je lijst, in Bezig of in een playlist die je provider niet meer heeft.</p>
    ${g.items.length?`<table>${g.items.map(i=>`<tr><td><b>${esc(titleOf(i))}</b> <span class="mut">${i.kind==='series'?'Serie':'Film'}${i.year?' · '+esc(i.year):''}</span></td><td class="mut">${esc(i.status==='want'?'Mijn lijst':i.status==='bezig'?'bezig':i.status)}</td><td class="mut">weg sinds ${fmtDate(i.removed)}</td></tr>`).join('')}</table>`:'<p class="okc">Alles wat je volgt is nog beschikbaar.</p>'}</div>
    <details class="det" id="ov-stats"><summary>Statistieken: alle profielen en groei van het aanbod</summary><div></div></details>`;
  const st=$('#ov-stats');st.ontoggle=()=>{const t=st.lastElementChild,v=EXT.views.find(v=>v.id==='statistieken');if(st.open&&v&&!t.innerHTML)v.render(t)};
}});

// ---------- selecteren en bulkacties ----------
let lastSel='';
let SEL=null; // Map id -> {kind,ext_id} wanneer selectiemodus aan staat
const selBar=()=>{
  let b=$('#selbar');
  if(!SEL){if(b)b.remove();return}
  if(!b){b=document.createElement('div');b.id='selbar';document.body.appendChild(b)}
  const n=SEL.size;
  b.innerHTML=`<b>${n} geselecteerd</b><span class="sp"></span>
    ${window.bulkListMenu?bulkListMenu(n):''}<button class="chip" data-bulk="seen" ${n?'':'disabled'}>Gezien</button>
    <details class="lm up more"><summary class="chip">Meer ▾</summary><div class="lmbox"><button class="chip" data-bulk="bezig" ${n?'':'disabled'}>Bezig</button><button class="chip" data-bulk="ignore" ${n?'':'disabled'}>Negeer</button>
    <button class="chip" id="sel-all">Alles op scherm</button><button class="chip danger" data-bulk="clear" ${n?'':'disabled'}>Markeringen weghalen</button></div></details>
    <button class="chip" id="sel-off">Klaar</button>`;
  document.body.style.setProperty('--selh',b.offsetHeight+'px');
  $('#selstat').textContent=plural(n,'titel geselecteerd','titels geselecteerd');
};
document.body.insertAdjacentHTML('beforeend','<span id="selstat" class="sr" role="status"></span>');
// Meer dan 300 titels gaat in porties; het antwoord zegt per titel wat de vorige markeringen waren.
window.bulkState=async body=>{const key=body.restore?'restore':'items',all=body[key];let prev=[];
  for(let i=0;i<all.length;i+=300){const r=await post('/api/state/bulk',{...body,[key]:all.slice(i,i+300)});
    if(!r.ok){toast('Niet alles is aangepast. Probeer het opnieuw.');break}prev=prev.concat(r.prev||[])}
  return prev};
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&SEL&&!$('#ov')&&!$('dialog[open]')&&!document.querySelector('.lm[open]'))$('#sel-off')?.click()});
const selToggleBtn=()=>{
  const bar=$('#main .bar');
  if(!bar||$('#selbtn')||!$('#grid'))return;
  const b=document.createElement('button');b.id='selbtn';b.className='chip'+(SEL?' on':'');b.textContent='Selecteren';b.title='Meerdere titels tegelijk markeren';b.setAttribute('aria-pressed',!!SEL);
  b.onclick=()=>{SEL=SEL?null:new Map();b.classList.toggle('on',!!SEL);b.setAttribute('aria-pressed',!!SEL);selBar();document.querySelectorAll('.tile.sel').forEach(t=>t.classList.remove('sel'))};
  bar.appendChild(b);
};
let selKey='';
new MutationObserver(()=>{
  const k=S.view+JSON.stringify(S.f)+(S.meta?.profile?.slug||'');if(k!==selKey){selKey=k;if(SEL){SEL=null;selBar();$('#selbtn')?.classList.remove('on');$('#selbtn')?.setAttribute('aria-pressed','false');document.querySelectorAll('.tile.sel').forEach(t=>t.classList.remove('sel'))}}
  selToggleBtn();document.querySelectorAll('.tile').forEach(t=>{const on=!!SEL&&SEL.has(t.dataset.id);t.classList.toggle('sel',on);if(SEL){if(t.getAttribute('aria-pressed')!==String(on))t.setAttribute('aria-pressed',on)}else t.removeAttribute('aria-pressed')})}).observe(document.body,{childList:true,subtree:true});
document.addEventListener('click',e=>{
  if(!SEL)return;
  const t=e.target.closest('.tile');if(!t)return;
  e.stopImmediatePropagation();e.preventDefault();
  const it=(S.items||[]).find(x=>String(x.id)===t.dataset.id);if(!it)return;
  const all=[...document.querySelectorAll('#grid .tile')],a=all.findIndex(x=>x.dataset.id===lastSel),z=all.indexOf(t);
  if(e.shiftKey&&a>=0&&z>=0){all.slice(Math.min(a,z),Math.max(a,z)+1).forEach(x=>{const v=(S.items||[]).find(y=>String(y.id)===x.dataset.id);if(v){SEL.set(x.dataset.id,{kind:v.kind,ext_id:v.ext_id});x.classList.add('sel')}})}
  else if(SEL.has(t.dataset.id))SEL.delete(t.dataset.id);else SEL.set(t.dataset.id,{kind:it.kind,ext_id:it.ext_id});
  lastSel=t.dataset.id;
  t.classList.toggle('sel',SEL.has(t.dataset.id));t.setAttribute('aria-pressed',SEL.has(t.dataset.id));selBar();
},true);
document.addEventListener('click',async e=>{
  if(e.target.id==='sel-off'){SEL=null;selBar();const b=$('#selbtn');if(b){b.classList.remove('on');b.setAttribute('aria-pressed','false');b.focus({preventScroll:true})}document.querySelectorAll('.tile.sel').forEach(t=>t.classList.remove('sel'));return}
  if(e.target.id==='sel-all'&&SEL){document.querySelectorAll('.tile').forEach(t=>{const it=(S.items||[]).find(x=>String(x.id)===t.dataset.id);if(it){SEL.set(t.dataset.id,{kind:it.kind,ext_id:it.ext_id});t.classList.add('sel')}});selBar();return}
  if(e.target.closest('[data-lm-add]')&&SEL&&SEL.size){if(await bulkAddToLists(e.target.closest('.lm'),[...SEL.values()])){SEL=new Map();selBar();await refreshGrid()}return}
  const b=e.target.closest('[data-bulk]');if(!b||!SEL||!SEL.size)return;
  const items=[...SEL.values()],act=b.dataset.bulk;
  if(act==='clear'){if(!await sure('Markeringen weghalen?',`Alle markeringen van ${items.length} titel(s) worden gewist.`,'Weghalen'))return;
    const prev=await bulkState({restore:items.map(i=>({...i,set:[]}))});
    toast('Markeringen gewist bij '+plural(prev.length,'titel','titels')+'.',prev.length?async()=>{await bulkState({restore:prev});await refreshGrid()}:null)}
  else{
    if(act==='seen'&&!await sure(`${items.length} titel(s) als gezien markeren?`,'Bij series gaan alle afleveringen mee.','Markeren',false))return;
    const prev=await bulkState({items,op:'add',status:act});
    const n={want:'op Mijn lijst gezet',bezig:'op Bezig gezet',seen:'als gezien gemarkeerd',ignore:'genegeerd'}[act];
    toast(plural(prev.length,'titel','titels')+' '+n+'.',prev.length?async()=>{await bulkState({restore:prev});await refreshGrid()}:null)}
  SEL=new Map();selBar();await refreshGrid();
});

// ---------- instellingen: taal ----------
EXT.settings.unshift(async()=>`<div class="card" data-sec="apparaat" data-ord="2"><h3>Taal</h3>
  <p class="mut">Taal van de interface. Wordt op dit apparaat onthouden. Namen van titels en categorieën van de aanbieder blijven ongewijzigd.</p>
  <div class="bar" data-notr><select id="ui-lang" onchange="I18N.set(this.value)">${Object.entries(I18N.LANGS).map(([k,n])=>`<option value="${k}" ${k===I18N.lang?'selected':''}>${n}</option>`).join('')}</select></div></div>`);

// ---------- instellingen: toegang & back-up ----------
EXT.settings.push(async()=>{
  const t=await api('/api/auth/token');
  const link=`${location.origin}/#token=${t.token}`;
  return `<div class="card" data-sec="apparaat" data-ord="3"><h3>Toegang &amp; app</h3>
    <p class="mut">Met een toegangscode kan alleen iemand met de code de tracker gebruiken, ook als hij van buiten je netwerk bereikbaar is (bv. via Tailscale). De tv-apps (Xtream) blijven werken met hun eigen inlog. Elke code hoort bij één profiel.</p>
    <p><a class="chip" href="/app" style="text-decoration:none">Mobiele app openen</a></p>
    <div class="bar"><label><input type="checkbox" id="ax-req" ${t.required?'checked':''}> Toegangscode verplicht</label></div>
    <p class="mut">Profiel <b>${esc(t.name)}</b> · koppel-link voor een nieuw apparaat of de app (opent de tracker en logt direct in):</p>
    <div class="bar"><input id="ax-link" type="password" readonly value="${esc(link)}" style="flex:1;min-width:260px"><button id="ax-copy">Kopieer link</button></div>
    ${/IPTVTrackerApp/.test(navigator.userAgent)?'<div class="bar"><a class="chip" href="https://localhost/?setup=1" style="text-decoration:none">↩ Serveradres van de app wijzigen</a></div>':''}
    ${t.required?'':'<p class="err">De code is nu niet verplicht: iedereen die deze pagina kan openen, kan alles aanpassen.</p>'}
    <div class="bar"><span class="mut">Toegangscode:</span> <code id="ax-tok" style="word-break:break-all">${'•'.repeat(12)}</code> <button class="chip" id="ax-show">Tonen</button> <button class="chip" id="ax-rot">Nieuwe code maken</button></div>
    <p class="mut">Een nieuwe code logt andere apparaten van dit profiel uit.</p><p id="ax-msg" class="mut"></p></div>
    <div class="card" data-sec="koppelingen" data-ord="4"><h3>Mijn lijsten overzetten</h3>
    <p class="mut">Download je lijsten (gezien, mijn lijst, bezig en playlists) van dit profiel als bestand, of lees zo'n bestand weer in. Bestaande markeringen worden aangevuld, niet overschreven.</p>
    <div class="bar"><a class="chip" href="/api/my/export" style="text-decoration:none">⬇ Exporteren</a>
    <label class="chip" style="cursor:pointer">⬆ Importeren<input type="file" id="ax-imp" accept="application/json,.json" class="sr"></label></div><p id="ax-imsg" class="mut"></p></div>`;
});
EXT.bind.push(async()=>{
  const m=$('#ax-msg');if(!m)return;
  const t=await api('/api/auth/token');
  $('#ax-copy').onclick=async()=>{const i=$('#ax-link');i.select();try{await navigator.clipboard.writeText(i.value);m.textContent='Link gekopieerd.'}catch(e){document.execCommand('copy');m.textContent='Link gekopieerd.'}};
  $('#ax-show').onclick=()=>{const c=$('#ax-tok');const shown=c.dataset.s==='1';c.textContent=shown?'•'.repeat(12):t.token;c.dataset.s=shown?'0':'1';$('#ax-show').textContent=shown?'Tonen':'Verbergen';$('#ax-link').type=shown?'password':'text'};
  $('#ax-req').onchange=async e=>{
    const on=e.target.checked;if(on&&!await sure('Toegangscode verplicht maken?','Andere apparaten moeten dan één keer de koppel-link openen of de code invullen. Jij blijft ingelogd.','Verplicht maken',false)){e.target.checked=false;return}
    await post('/api/auth/required',{on});m.textContent=on?'Toegangscode is nu verplicht.':'Toegangscode is niet meer verplicht.';await refreshAuth()};
  $('#ax-rot').onclick=async()=>{if(!await sure('Nieuwe code maken?','Je andere apparaten moeten daarna opnieuw koppelen.','Nieuwe code'))return;await post('/api/auth/rotate',{});vSet()};
  $('#ax-imp').onchange=async e=>{const f=e.target.files[0];if(!f)return;let j;try{j=JSON.parse(await f.text())}catch(x){$('#ax-imsg').textContent='Dit bestand kon niet gelezen worden.';return}
    const r=await post('/api/my/import',j);$('#ax-imsg').textContent=r.ok?`Klaar: ${r.state} markeringen en ${r.playlists} playlist(s) toegevoegd.`:(r.error||'Mislukt.')};
});
})();

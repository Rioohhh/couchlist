// Live-tv: tabblad 'Gids' (nu/straks per kanaal, favorieten, verbergen) en sectie 'Live-tv & gids' in Instellingen.
(()=>{
const L={tab:'nu',cat:'',q:'',hid:false,items:[],total:0,list:null,cq:''};
// eigen en originele namen niet door de vertaallaag halen
const nm=s=>`<span data-notr>${esc(s)}</span>`;
const hm=t=>new Date(t*1000).toLocaleTimeString(LOC,{hour:'2-digit',minute:'2-digit'});
const pct=(s,e)=>Math.max(0,Math.min(100,(Date.now()/1000-s)/(e-s)*100));
const WD=['ma','di','wo','do','vr','za','zo'];
let qt;

function progHtml(pr){
  if(!pr||!pr.length)return '<span class="mut">geen gids</span>';
  const now=Date.now()/1000,a=pr[0],b=pr[1];
  const cur=a.start<=now?a:null,nxt=cur?b:a;
  return (cur?`<div><b>${esc(cur.title)}</b> <span class="mut">${hm(cur.start)}–${hm(cur.stop)}</span>
    <div style="height:3px;background:var(--line);border-radius:2px;margin-top:3px"><div style="height:3px;width:${pct(cur.start,cur.stop)}%;background:var(--acc);border-radius:2px"></div></div></div>`:'')+
    (nxt?`<div class="mut">Straks ${hm(nxt.start)}: ${esc(nxt.title)}</div>`:'');
}

async function render(el){
  // De tabbladen staan in de vaste tabbalk bovenaan, net als bij de andere pagina's.
  const st=$('#subtabs');
  st.innerHTML=`<button class="chip ${L.tab==='nu'?'on':''}" aria-pressed="${L.tab==='nu'}" data-lt="nu">Nu & straks</button><button class="chip ${L.tab==='cats'?'on':''}" aria-pressed="${L.tab==='cats'}" data-lt="cats">Lijsten & kanalen</button>`;
  if(typeof showTab==='function')showTab(st);
  el.innerHTML='<div id="lt-body"><p class="mut">laden…</p></div>';
  st.querySelectorAll('[data-lt]').forEach(b=>b.onclick=()=>{L.tab=b.dataset.lt;L.list=null;render(el)});
  if(L.tab==='nu')guide(el);else if(L.list!==null)channels();else cats();
}

async function load(more){
  const p=new URLSearchParams({cat:L.cat,q:L.q,hidden:L.hid?'1':'',offset:more?L.items.length:0});
  const d=await api('/api/livetv/guide?'+p);
  L.d=d;L.items=more?L.items.concat(d.chans):d.chans;L.total=d.total;
  return d;
}

async function guide(el){
  const d=await load(false),body=$('#lt-body');
  if(!d.enabled){body.innerHTML='<div class="card"><p>Live-tv staat nog uit. Zet het per abonnement aan; daarna worden de kanalen bij de volgende ophaalronde opgehaald.</p><p>'+goSet('aanbod','Abonnementen')+'</p></div>';return}
  const opts=[['','Alle zichtbare kanalen'],['fav',`★ Favorieten (${d.favs})`]].concat(d.dead?[['dead',`⚠ Mogelijk dood (${d.dead})`]]:[])
    .concat(d.cats.filter(c=>L.hid||!c.hidden).map(c=>[String(c.id),`${cleanCat(c.name)} (${c.n})${c.hidden?' · verborgen':''}`]));
  body.innerHTML=`<div class="bar"><input id="lt-q" placeholder="Kanaal zoeken…" value="${esc(L.q)}" style="min-width:200px">
    <select id="lt-cat" style="max-width:340px">${opts.map(([k,n])=>`<option value="${esc(k)}" ${L.cat===k?'selected':''}>${esc(n)}</option>`).join('')}</select>
    <label class="mut"><input type="checkbox" id="lt-hid" ${L.hid?'checked':''}> verborgen tonen</label></div>
    ${d.fa?`<div class="card"><div class="bar" style="margin:0"><b style="min-width:180px">Filmavond <span class="lbl">experimenteel</span></b><div style="flex:1">${progHtml(d.fa.progs)}</div></div></div>`:''}
    <div id="lt-list"></div>`;
  $('#lt-q').oninput=e=>{L.q=e.target.value;clearTimeout(qt);qt=setTimeout(async()=>{await load(false);paint()},300)};
  $('#lt-cat').onchange=async e=>{L.cat=e.target.value;await load(false);paint()};
  $('#lt-hid').onchange=e=>{L.hid=e.target.checked;guide(el)};
  paint();
}

function paint(){
  const el=$('#lt-list');if(!el)return;
  el.innerHTML=`<div class="mut" style="margin-bottom:6px">${L.total} kanalen</div><div class="card" style="padding:4px 12px"><table class="lt-g">${L.items.map((c,k)=>`<tr style="${c.hidden||c.hcat?'opacity:.45':''}">
    <td style="width:34px"><button class="chip ${c.fav?'on':''}" data-lfav="${c.id}" title="favoriet" aria-label="Favoriet: ${esc(c.name)}">★</button></td>
    <td style="width:48px">${c.icon?`<img src="${esc(c.icon)}" loading="lazy" referrerpolicy="no-referrer" style="max-width:44px;max-height:28px" onerror="this.remove()">`:''}</td>
    <td style="min-width:150px"><b data-notr>${esc(c.name)}</b>${c.dead?' <span class="err" title="De nachtelijke controle vond dit kanaal twee keer niet">⚠ mogelijk dood</span>':''}${k&&L.items[k-1].cat_id===c.cat_id?'':`<div class="mut"><a href="#" data-lopen="${c.cat_id}" title="Alle kanalen van deze lijst"><span data-notr>${esc(cleanCat(c.cat))}</span> ›</a></div>`}</td>
    <td>${progHtml(c.progs)}</td>
    <td style="width:40px"><button class="chip" data-lhide="${c.id}" data-h="${c.hidden?1:0}" title="${c.hidden?'weer tonen':'verbergen voor dit profiel'}" aria-label="${c.hidden?'Kanaal weer tonen':'Kanaal verbergen'}: ${esc(c.name)}">${c.hidden?'Toon':'<svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><path d="M2.5 12S6 6 12 6s9.5 6 9.5 6-3.5 6-9.5 6-9.5-6-9.5-6z"/><circle cx="12" cy="12" r="3"/><path d="M4 4l16 16"/></svg>'}</button></td></tr>`).join('')}</table></div>`+
    (L.items.length<L.total?'<p><button id="lt-more">Meer laden</button></p>':'');
  el.querySelectorAll('[data-lfav]').forEach(b=>b.onclick=async()=>{const on=!b.classList.contains('on');await post('/api/livetv/fav',{id:+b.dataset.lfav,fav:on});b.classList.toggle('on',on)});
  el.querySelectorAll('[data-lhide]').forEach(b=>b.onclick=async()=>{const id=+b.dataset.lhide,hide=b.dataset.h!=='1',set=async h=>{await post('/api/livetv/hidden',{kind:'ch',id,hidden:h});await load(false);paint()};await set(hide);
    toast(hide?'Kanaal verborgen, ook op de tv.':'Kanaal weer zichtbaar.',()=>set(!hide))});
  el.querySelectorAll('[data-lopen]').forEach(a=>a.onclick=e=>{e.preventDefault();openList(+a.dataset.lopen)});
  const m=$('#lt-more');if(m)m.onclick=async()=>{await load(true);paint()};
}

function openList(id){history.replaceState({...history.state,v:'gids',lt:L.tab},'','#gids');L.tab='cats';L.list=id;L.cq='';history.pushState({v:'gids',list:id},'','#gids');render($('#main'));window.scrollTo(0,0)}
addEventListener('popstate',e=>{if(S.view!=='gids'||$('#ov'))return;const l=e.state?.list??null;if(l!==L.list){L.list=l;if(l!==null)L.tab='cats';else if(e.state?.lt)L.tab=e.state.lt;render($('#main'))}});

// naam vervangen door een invoerveld; Enter of ✓ bewaart, Esc annuleert
function editName(cell,kind,id,name,done){
  cell.innerHTML=`<span style="display:flex;gap:6px;flex-wrap:wrap"><input value="${esc(name)}" maxlength="120" style="flex:1;min-width:160px" aria-label="Nieuwe naam"><button class="chip" data-ok title="Opslaan">✓</button><button class="chip" data-no title="Annuleren">✕</button></span>`;
  const i=cell.querySelector('input'),save=async()=>{await post('/api/livetv/rename',{kind,id,name:i.value});done()};
  i.focus();i.select();
  i.onkeydown=e=>{if(e.key==='Enter')save();else if(e.key==='Escape'){e.stopPropagation();done()}};
  cell.querySelector('[data-ok]').onclick=save;cell.querySelector('[data-no]').onclick=done;
}

// alle kanalen van één lijst: aan/uit, favoriet, hernoemen en origineel herstellen
async function channels(){
  const id=L.list,r=await fetch('/api/livetv/cat/'+id),body=$('#lt-body');
  if(!r.ok){L.list=null;return cats()}
  const d=await r.json(),renamed=d.name!==d.orig||d.chans.some(c=>c.name!==c.orig);
  body.innerHTML=`<div class="bar"><button id="lc-back">‹ Alle lijsten</button></div>
    <div class="card"><div class="bar" style="margin:0"><div id="lc-title" style="flex:1;min-width:200px"><b data-notr style="font-size:18px">${esc(d.name)}</b>
        ${d.name!==d.orig?`<div class="mut">Origineel: ${nm(d.orig)}</div>`:''}</div>
      <button class="chip" id="lc-ren">✎ Lijst hernoemen</button>
      ${d.name!==d.orig?'<button class="chip" id="lc-orig">↩ Originele lijstnaam</button>':''}
      <span class="mut">lijst aan</span><button class="sw ${d.hidden?'':'on'}" id="lc-on" aria-label="lijst aan/uit"></button></div>
      ${d.hidden?'<p class="mut">Deze lijst staat uit: de kanalen verschijnen niet in de gids en niet in de tv-app.</p>':''}</div>
    <div class="bar"><input id="lc-q" placeholder="Zoeken in deze lijst…" value="${esc(L.cq)}" style="min-width:200px">
      <button class="chip" id="lc-all">Alles aan</button><button class="chip" id="lc-none">Alles uit</button>
      ${renamed?'<button class="chip" id="lc-restore">↩ Alle originele namen in deze lijst</button>':''}</div>
    <div class="mut" id="lc-count" style="margin-bottom:6px"></div>
    <div class="card" style="padding:4px 12px"><table id="lc-t" class="lt-c">${d.chans.map(c=>`<tr data-id="${c.id}" data-s="${esc((c.name+' '+c.orig).toLowerCase())}" style="${c.hidden?'opacity:.45':''}">
      <td style="width:50px"><button class="sw ${c.hidden?'':'on'}" data-on aria-label="kanaal aan/uit: ${esc(c.name)}"></button></td>
      <td style="width:34px"><button class="chip ${c.fav?'on':''}" data-fav title="favoriet" aria-label="Favoriet: ${esc(c.name)}">★</button></td>
      <td style="width:48px">${c.icon?`<img src="${esc(c.icon)}" loading="lazy" referrerpolicy="no-referrer" style="max-width:44px;max-height:28px" onerror="this.remove()">`:''}</td>
      <td data-name><b data-notr>${esc(c.name)}</b>${c.dead?' <span class="err">⚠ mogelijk dood</span>':''}${c.name!==c.orig?`<div class="mut">Origineel: ${nm(c.orig)}</div>`:''}</td>
      <td style="width:90px;text-align:right;white-space:nowrap"><button class="chip" data-ren title="Hernoemen">✎</button>${c.name!==c.orig?' <button class="chip" data-orig title="Originele naam terugzetten">↩</button>':''}</td></tr>`).join('')}</table></div>`;
  const again=async()=>{const y=scrollY;await channels();window.scrollTo(0,y)};
  const shown=()=>[...body.querySelectorAll('#lc-t tr')].filter(t=>!t.hidden);
  const filter=()=>{const w=L.cq.toLowerCase().split(/\s+/).filter(Boolean);
    body.querySelectorAll('#lc-t tr').forEach(t=>t.hidden=!w.every(x=>t.dataset.s.includes(x)));
    $('#lc-count').textContent=`${shown().length} kanalen`};
  filter();
  $('#lc-q').oninput=e=>{L.cq=e.target.value;filter()};
  $('#lc-back').onclick=()=>{if(history.state?.list)return history.back();L.list=null;cats();window.scrollTo(0,0)};
  $('#lc-ren').onclick=()=>editName($('#lc-title'),'cat',id,d.name,again);
  const o=$('#lc-orig');if(o)o.onclick=async()=>{await post('/api/livetv/rename',{kind:'cat',id,name:''});again()};
  $('#lc-on').onclick=async()=>{await post('/api/livetv/hidden',{kind:'cat',id,hidden:!d.hidden});again()};
  // Alles aan/uit geldt voor wat je nu ziet, dus ook na zoeken
  const all=async hidden=>{await post('/api/livetv/hidden',{kind:'ch',ids:shown().map(t=>+t.dataset.id),hidden});again()};
  $('#lc-all').onclick=()=>{if(shown().length)all(false)};
  $('#lc-none').onclick=()=>{if(shown().length)sure(`${shown().length} kanalen uitzetten?`,'Ze verdwijnen uit de gids en de tv-app.','Uitzetten').then(ok=>ok&&all(true))};
  const rs=$('#lc-restore');if(rs)rs.onclick=async()=>{if(!await sure('Originele namen terugzetten?','Alle eigen namen in deze lijst worden gewist.','Terugzetten'))return;await post('/api/livetv/restore',{cat:id});again()};
  body.querySelectorAll('#lc-t tr').forEach(t=>{
    const c=d.chans.find(x=>x.id===+t.dataset.id);
    t.querySelector('[data-on]').onclick=async e=>{const on=!e.target.classList.contains('on');await post('/api/livetv/hidden',{kind:'ch',id:c.id,hidden:!on});e.target.classList.toggle('on',on);t.style.opacity=on?'':'.45'};
    t.querySelector('[data-fav]').onclick=async e=>{const on=!e.target.classList.contains('on');await post('/api/livetv/fav',{id:c.id,fav:on});e.target.classList.toggle('on',on)};
    t.querySelector('[data-ren]').onclick=()=>editName(t.querySelector('[data-name]'),'ch',c.id,c.name,again);
    const back=t.querySelector('[data-orig]');if(back)back.onclick=async()=>{await post('/api/livetv/rename',{kind:'ch',id:c.id,name:''});again()};
  });
}

async function cats(){
  const d=await api('/api/livetv/guide?hidden=1&cat=none'),body=$('#lt-body');
  if(!d.enabled){body.innerHTML='<p class="mut">Live-tv staat nog uit.</p>';return}
  const groups={};d.cats.forEach(c=>(groups[c.lang]=groups[c.lang]||[]).push(c));
  const open=L.open||(L.open=new Set());
  const renamed=d.cats.some(c=>c.name!==c.orig||c.renamed);
  body.innerHTML=`<p class="mut">Klap een taal open en klik op een lijst voor de losse kanalen. Wat je uitzet of hernoemt, geldt voor <b>${esc(S.meta.profile.name)}</b>, in de gids én in de tv-app.</p>
    ${renamed?'<div class="bar"><button class="chip" id="lt-restore">↩ Alle originele namen terugzetten</button></div>':''}<div class="card">`+
    Object.entries(groups).map(([g,cs])=>{const vis=cs.filter(c=>!c.hidden).length,tot=cs.reduce((x,c)=>x+c.n,0);
      return `<details data-lg="${esc(g)}" ${open.has(g)?'open':''}><summary style="display:flex;gap:10px;align-items:center;padding:8px 0;cursor:pointer;border-bottom:1px solid var(--line)">
        <b style="min-width:70px">${esc(g)}</b><span class="mut" style="flex:1">${plural(cs.length,'categorie','categorieën')} · ${plural(tot,'kanaal','kanalen')} · ${vis} zichtbaar</span>
        <button class="sw ${!vis?'':vis<cs.length?'part':'on'}" role="switch" aria-checked="${!vis?'false':vis<cs.length?'mixed':'true'}" aria-label="Hele groep ${esc(g)}" data-lgrp="${esc(cs.map(c=>c.id).join(','))}" data-off="${esc(cs.filter(c=>c.hidden).map(c=>c.id).join(','))}" title="${vis&&vis<cs.length?'deels aan: tik zet de hele groep aan':'hele groep aan/uit'}"></button></summary>
        <table>${cs.map(c=>`<tr><td><a href="#" data-lopen="${c.id}"><b data-notr>${esc(c.name)}</b> ›</a>${c.name!==c.orig?`<div class="mut">Origineel: ${nm(c.orig)}</div>`:''}</td><td class="mut">${plural(c.n,'kanaal','kanalen')}${c.off?` · ${c.off} uit`:''}</td><td style="width:50px"><button class="sw ${c.hidden?'':'on'}" data-lcat="${c.id}"></button></td></tr>`).join('')}</table></details>`}).join('')+'</div>';
  body.querySelectorAll('[data-lopen]').forEach(a=>a.onclick=e=>{e.preventDefault();openList(+a.dataset.lopen)});
  const ra=$('#lt-restore');if(ra)ra.onclick=async()=>{if(!await sure('Originele namen terugzetten?','Alle eigen namen van lijsten en kanalen worden gewist.','Terugzetten'))return;await post('/api/livetv/restore',{});cats()};
  body.querySelectorAll('details[data-lg]').forEach(x=>x.ontoggle=()=>{x.open?open.add(x.dataset.lg):open.delete(x.dataset.lg)});
  body.querySelectorAll('[data-lgrp]').forEach(b=>b.onclick=async e=>{e.preventDefault();
    const num=v=>v?v.split(',').map(Number):[],ids=num(b.dataset.lgrp),off=num(b.dataset.off),hide=b.getAttribute('aria-checked')==='true';
    if(hide&&ids.length-off.length>5&&!await sure((ids.length-off.length)+' lijsten verbergen?','De kanalen verdwijnen uit de gids en van de tv. Je kunt dit ongedaan maken.','Verbergen'))return;
    const set=async(l,hidden)=>{if(l.length)await post('/api/livetv/hidden',{kind:'cat',ids:l,hidden})};
    await set(ids,hide);cats();
    toast(hide?'Hele groep verborgen, ook op de tv.':'Hele groep weer zichtbaar.',async()=>{
      await set(off,true);await set(ids.filter(i=>!off.includes(i)),false);if(S.view==='gids')cats()})});
  body.querySelectorAll('[data-lcat]').forEach(b=>b.onclick=async()=>{await post('/api/livetv/hidden',{kind:'cat',id:+b.dataset.lcat,hidden:b.classList.contains('on')});cats()});
}

EXT.views.push({id:'gids',label:'Gids',render});

// ---------- Instellingen ----------
let LS=null;
const ago=t=>t?fmtTime(t):'nog niet';
function provRow(p){
  const s=p.sync||{},e=p.epg||{};
  const st=s.ts?(s.ok?`<span class="okc">${s.channels} kanalen</span>${s.skipped?` · <span class="err">${s.skipped} overgeslagen (id te groot)</span>`:''}`:`<span class="err">${esc(errText(s.error||'mislukt'))}</span>`):'nog niet opgehaald';
  const ep=e.ts?[e.provider!=null?`provider-EPG: ${e.provider} programma's`:'',e.provider_error?`<span class="err">provider-EPG: ${esc(errText(e.provider_error))}</span>`:'',
    e.extern!=null?`externe EPG: ${e.extern}`:'',e.extern_error?`<span class="err">externe EPG: ${esc(errText(e.extern_error))}</span>`:'',
    `${e.mapped||0} kanalen met gids`].filter(Boolean).join(' · '):'gids nog niet opgehaald';
  return `<div class="card pv ${p.on?'':'off'}" data-sec="aanbod" data-ord="6"><div class="bar" style="margin-bottom:6px"><h3 style="margin:0;flex:1">${esc(p.name)}${p.enabled?'':' <span class="mut">(abonnement uit)</span>'}</h3>
    <span class="mut">live-tv</span><button class="sw ${p.on?'on':''}" data-lon="${p.id}" title="live-tv voor dit abonnement aan/uit"></button></div>
    ${p.slot_ok?'':'<p class="err">Dit abonnement valt buiten het live-id-schema (max. 20 abonnementen).</p>'}
    <p style="margin:4px 0">Kanalen: ${st} <span class="mut">· ${ago(s.ts)}</span></p>
    <p style="margin:4px 0">Gids: ${ep} <span class="mut">· ${ago(e.ts)}</span></p>
    <label class="fld">Externe XMLTV-URL (optioneel, vult kanalen aan die de provider-EPG mist)<input data-lurl="${p.id}" value="${esc(p.epg_url)}" placeholder="https://…/epg.xml.gz"></label>
    <div class="row"><button data-lsave="${p.id}">URL opslaan</button><button data-lref="${p.id}">Kanalen en gids nu ophalen</button>
    <label class="mut" style="align-self:center"><input type="checkbox" data-lhealth="${p.id}" ${p.health?'checked':''}> nachtelijke gezondheidscontrole van favorieten</label></div></div>`;
}
EXT.settings.push(async()=>{
  LS=await api('/api/livetv/settings');
  const d=LS,fa=d.fa,h=d.hlog||{};
  const xml=`http://${S.meta.host}/xmltv.php?username=${encodeURIComponent(d.profile.slug)}&password=${encodeURIComponent(d.out_pass)}`;
  const sw=(id,on,label)=>`<button class="sw ${on?'on':''}" id="${id}" title="${label} aan/uit" aria-label="${label} aan/uit"></button>`;
  const head=`<div class="card" data-sec="aanbod" data-ord="5"><div class="bar"><h3 style="margin:0;flex:1">Live-tv & gids</h3>${sw('lm-on',d.master,'Live-tv')}</div>`;
  if(!d.master)return head+'<p class="mut">Uit. Er worden geen kanalen opgehaald en de tv krijgt geen live-tv.</p></div>';
  return `${head}<p class="mut">Live-tv staat per abonnement standaard uit. Aan = bij elke ophaalronde de kanaallijst ophalen (alleen als er een lijn vrij is) en 1× per dag de gids (komende 3 dagen).
   De tv-app krijgt de kanalen via dezelfde playlist; afspelen gaat rechtstreeks naar de provider (doorverwijzing, geen doorgifte).</p>
   <p class="mut">Gids-URL voor dit profiel (de tv-app vindt hem meestal zelf): <code>${esc(xml)}</code></p></div>
  ${d.providers.length?d.providers.map(provRow).join(''):'<div class="card" data-sec="aanbod" data-ord="6"><p class="mut">Nog geen abonnementen.</p></div>'}
  <div class="card" data-sec="aanbod" data-ord="7" data-adv><h3>Filmavond-zender <span class="lbl">experimenteel</span> <span class="mut" style="font-weight:400">· profiel ${esc(d.profile.name)}</span></h3>
   <p class="mut" style="margin-top:0">Een eigen live-kanaal dat op de gekozen avonden films uit <b>★ Mijn lijst</b> (${d.fa_films} films) plant. De gids toont het programma.
   Zet je de zender aan, dan start de film die nu zou lopen, altijd vanaf het begin. Buiten de filmtijden start de eerstvolgende film.</p>
   <div class="bar"><label class="mut"><input type="checkbox" id="lfa-on" ${fa.on?'checked':''}> aan</label>
   ${WD.map((w,i)=>`<label class="mut"><input type="checkbox" data-lfad="${i}" ${fa.days.includes(i)?'checked':''}> ${w}</label>`).join('')}
   <label class="mut">om <input id="lfa-time" type="time" value="${esc(fa.time)}" style="width:110px"></label>
   <label class="mut">films per avond <select id="lfa-per">${[1,2,3].map(n=>`<option ${fa.per===n?'selected':''}>${n}</option>`).join('')}</select></label>
   <button id="lfa-save">Opslaan</button></div></div>
  <div class="card" data-sec="aanbod" data-ord="8" data-adv><div class="bar"><h3 style="margin:0;flex:1">Gezondheidscontrole</h3>${sw('lh-on',d.health_all,'Gezondheidscontrole')}</div>
   ${d.health_all?`<p class="mut" style="margin-top:0">Alleen 's nachts (03:00–06:00), alleen voor favoriete kanalen van abonnementen waar hij aanstaat, en nooit als er iemand kijkt.
   Per kanaal een korte HEAD-aanvraag (max. 2 s) die direct wordt gesloten. Na twee mislukte nachten heet een kanaal 'mogelijk dood'.</p>
   <div class="bar"><label class="mut">max. tests per nacht <input id="lh-max" type="number" min="0" max="200" value="${d.health_max}" style="width:90px"></label>
   <label class="mut"><input type="checkbox" id="lh-single" ${d.health_single?'checked':''}> ook testen bij abonnementen met maar 1 lijn</label><button id="lh-save">Opslaan</button></div>
   <p class="mut">Afgelopen nacht: ${h.night?`${esc(h.night)} · ${h.done||0} getest · ${h.ok||0} ok · ${h.fail||0} mislukt${h.note?' · '+esc(h.note):''}`:'nog niet gedraaid'}</p>
   ${d.dead.length?`<table>${d.dead.map(x=>`<tr><td>⚠ ${esc(x.name)}</td><td class="mut">sinds ${fmtDate(x.since)}</td><td><button data-ldc="${x.id}">Markering wissen</button></td></tr>`).join('')}</table><p><button id="ldc-all">Alle markeringen wissen</button></p>`:'<p class="mut">Geen dode kanalen gevonden.</p>'}`:'<p class="mut">Uit. Er worden geen kanalen getest.</p>'}</div>`;
});
EXT.bind.push(()=>{
  if(!LS||!$('#lm-on'))return;
  const re=()=>vSet();
  $('#lm-on').onclick=async()=>{if(LS.master&&!await sure('Live-tv uitzetten?','Alle kanalen en de gids verdwijnen van de tv.','Uitzetten'))return;await post('/api/livetv/global',{master:!LS.master});re()};
  if(!LS.master)return;
  $('#lh-on').onclick=async()=>{await post('/api/livetv/global',{health_all:!LS.health_all});re()};
  document.querySelectorAll('[data-lon]').forEach(b=>b.onclick=async()=>{await post('/api/livetv/provider/'+b.dataset.lon,{on:!b.classList.contains('on')});re()});
  document.querySelectorAll('[data-lhealth]').forEach(c=>c.onchange=async()=>{await post('/api/livetv/provider/'+c.dataset.lhealth,{health:c.checked})});
  document.querySelectorAll('[data-lsave]').forEach(b=>b.onclick=async()=>{const r=await post('/api/livetv/provider/'+b.dataset.lsave,{epg_url:document.querySelector(`[data-lurl="${b.dataset.lsave}"]`).value});
    if(r.ok===false)toast(r.error);else{b.textContent='Opgeslagen';setTimeout(()=>b.textContent='URL opslaan',1500)}});
  document.querySelectorAll('[data-lref]').forEach(b=>b.onclick=async()=>{
    if(!await sure('Kanaallijst en gids nu ophalen?','Gebeurt alleen als er een lijn vrij is. Kost geen kijklijn, wel een paar aanvragen.','Ophalen',false))return;
    const r=await post('/api/livetv/refresh',{id:+b.dataset.lref});b.textContent=r.ok?'Gestart… (even geduld)':(r.error||'Niet gestart: probeer het later');if(r.ok)setTimeout(re,8000)});
  $('#lfa-save').onclick=async()=>{const days=[...document.querySelectorAll('[data-lfad]')].filter(c=>c.checked).map(c=>+c.dataset.lfad);
    await post('/api/livetv/filmavond',{on:$('#lfa-on').checked,days,time:$('#lfa-time').value||'20:30',per:+$('#lfa-per').value});re()};
  if($('#lh-save'))$('#lh-save').onclick=async()=>{await post('/api/livetv/global',{health_max:+$('#lh-max').value,health_single:$('#lh-single').checked});re()};
  document.querySelectorAll('[data-ldc]').forEach(b=>b.onclick=async()=>{await post('/api/livetv/dead/clear',{id:+b.dataset.ldc});re()});
  const all=$('#ldc-all');if(all)all.onclick=async()=>{await post('/api/livetv/dead/clear',{});re()};
});
})();

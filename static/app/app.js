// Couchlist voor de telefoon: voortgang, voorstellen, playlists en zoeken. Gebruikt dezelfde API als de site.
'use strict';
const $=s=>document.querySelector(s);
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const cleanName=n=>String(n??'').replace(/^\s*[A-Z0-9+\-]{2,8}\s*[┃|│｜]\s*/,'');
const titleOf=i=>{let t=cleanName(i.name),o;do{o=t;t=t.replace(/\s*[-–|]\s*(4K|UHD|FHD|HD|SD)\s*$/i,'');if(i.year)t=t.replace(new RegExp('\\s*[-(]\\s*'+i.year+'\\)?\\s*$'),'')}while(o!==t&&t);return t||cleanName(i.name)};
const plural=(n,een,meer)=>(+n||0).toLocaleString('nl-NL')+' '+(+n===1?een:meer);
const store={get(k,d){try{return JSON.parse(localStorage.getItem('app_'+k))??d}catch(e){return d}},set(k,v){localStorage.setItem('app_'+k,JSON.stringify(v))}};
const S={tab:'nu',meta:null,lists:[],max:10,kind:store.get('kind','all'),lang:store.get('lang',['NL','EN']),days:store.get('days',7),sort:store.get('sort','new'),filtOpen:false,q:'',list:'want',addTo:null,seq:0};
const TITLES={nu:'Nu',ontdek:'Ontdek',aanbod:'Nieuw aanbod',lijsten:'Lijsten',zoek:'Zoek'};
const inShell=/IPTVTrackerApp/.test(navigator.userAgent);

// ---------- server ----------
class Stop extends Error{}
async function api(url,opt){
  let r;
  try{r=await fetch(url,{cache:'no-store',...opt})}
  catch(e){throw new Error('Geen verbinding met je tracker. Ben je niet thuis, zet dan Tailscale aan.')}
  if(r.status===401){login();throw new Stop()}
  const j=await r.json().catch(()=>null);
  if(!j)throw new Error('De server gaf een fout ('+r.status+'). Probeer het zo nog eens.');
  if(j.ok===false)throw new Error(j.error||'Dat lukte niet. Probeer het opnieuw.');
  return j;
}
const post=(url,body)=>api(url,{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify(body)});
addEventListener('unhandledrejection',e=>{if(e.reason instanceof Stop)return e.preventDefault();e.preventDefault();toast(e.reason?.message||'Dat lukte niet. Probeer het opnieuw.')});

// ---------- meldingen en vensters ----------
let toastT;
function toast(msg,undo){
  const t=$('#toast');t.hidden=false;t.innerHTML=`<span>${esc(msg)}</span>${undo?'<button>Ongedaan maken</button>':''}`;
  clearTimeout(toastT);toastT=setTimeout(()=>{t.hidden=true},undo?8000:4500);
  if(undo)t.querySelector('button').onclick=()=>{t.hidden=true;undo()};
}
function dialog(html,onOpen){return new Promise(res=>{
  const d=document.createElement('dialog');d.innerHTML=`<form method="dialog">${html}</form>`;document.body.appendChild(d);
  const done=v=>{d.close();d.remove();res(v)};
  d.oncancel=e=>{e.preventDefault();done(null)};
  d.querySelector('form').onsubmit=e=>{e.preventDefault();const b=e.submitter;done(!b||b.value==='no'?null:(d.querySelector('input')?.value.trim()??b.value))};
  d.showModal();onOpen&&onOpen(d);
})}
const askName=(title,value='')=>dialog(`<label>${esc(title)}<input maxlength="40" value="${esc(value)}" required></label><div class="acts"><button value="no" formnovalidate>Annuleren</button><button value="ok" class="pri">Opslaan</button></div>`);
const sure=(title,text,ok)=>dialog(`<strong>${esc(title)}</strong><p class="mut">${esc(text)}</p><div class="acts"><button value="no" autofocus>Annuleren</button><button value="ok" class="danger">${esc(ok)}</button></div>`);

function login(){
  if($('#login'))return;
  const s=$('#sheet');s.hidden=false;
  s.innerHTML=`<div class="sbody" id="login"><h3>Verbinden met je tracker</h3><p class="mut">Vul je toegangscode in. Die vind je op de site bij Instellingen → Mijn apparaat → Toegang &amp; app.</p>
    <form><input type="password" autocomplete="current-password" aria-label="Toegangscode" placeholder="Toegangscode" required><p class="mut" id="lm" role="alert"></p><button class="pri" style="width:100%">Verbinden</button></form>${S.meta?'<p><a href="/app">Annuleren</a></p>':''}</div>`;
  s.querySelector('form').onsubmit=async e=>{e.preventDefault();
    const r=await fetch('/api/login',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({token:s.querySelector('input').value.trim()})}).then(r=>r.json()).catch(()=>({}));
    if(r.ok)location.reload();else $('#lm').textContent=r.error||'Inloggen is niet gelukt.'};
}

// ---------- bouwstenen ----------
const art=i=>`<button class="art" ${i.poster?`data-zoom="${i.id}" aria-label="Poster vergroten: ${esc(titleOf(i))}"`:`data-open="${i.id}" aria-hidden="true" tabindex="-1"`}><span>${esc(titleOf(i))}</span>${i.poster?`<img loading="lazy" src="/img/${i.id}" alt="" onerror="this.remove()">`:''}</button>`;
const meta=i=>[i.kind==='series'?'Serie':'Film',i.year,i.rating?'★ '+(+i.rating).toFixed(1):'',i.lang_tag&&i.lang_tag!=='NL'?i.lang_tag:''].filter(Boolean).map(esc).join(' · ');
const row=(i,extra='')=>`<div class="row" data-row="${i.id}">${art(i)}<div class="body"><button class="name" data-open="${i.id}">${esc(titleOf(i))}</button><div class="mut">${meta(i)}</div>${extra}</div></div>`;
const empty=(text,btn)=>`<div class="empty"><p>${esc(text)}</p>${btn||''}</div>`;
const hasState=(d,st)=>d.status===st||(d.extra||[]).includes(st);

// Markering zetten, met terugzetten van precies wat er stond.
async function setState(i,toggle,msg,after){
  const r=await post('/api/state',{kind:i.kind,ext_id:i.ext_id,toggle});
  await after?.();
  toast(msg,async()=>{await post('/api/state',{kind:i.kind,ext_id:i.ext_id,set:r.prev});await after?.();if(!after)render()});
}
async function loadLists(){const d=await api('/api/playlists');S.lists=d.lists;S.max=d.max}
const manual=()=>S.lists.filter(l=>!l.src&&!l.smart);

// ---------- schermen ----------
const VIEWS={
 async nu(){
  const [c,a]=await Promise.all([api('/api/continue'),api('/api/agenda')]);
  const epName=n=>`S${String(n.season).padStart(2,'0')}A${String(n.num).padStart(2,'0')}`;
  const series=c.series.map(i=>row(i,`<div class="mut">${i.next?'Volgende: '+epName(i.next):'Open de serie om de afleveringen op te halen'}</div>
    ${i.progress.total?`<div class="bar" role="img" aria-label="${i.progress.done} van ${i.progress.total} gezien"><i style="width:${Math.round(100*i.progress.done/i.progress.total)}%"></i></div><div class="mut">${i.progress.done} van ${i.progress.total} gezien</div>`:''}
    <div class="acts">${i.next?`<button class="pri" data-ep="${esc(i.next.ep_id)}">${epName(i.next)} gezien</button>`:''}<button data-wis="${i.id}" data-n="${i.progress.done}">Wissen</button></div>`)).join('');
  const movies=c.movies.map(i=>row(i,`<div class="acts"><button class="pri" data-st="seen" data-id="${i.id}">Gezien</button><button data-wis="${i.id}">Wissen</button></div>`)).join('');
  const soon=a.upcoming.slice(0,8).map(u=>row(u.item,`<div class="mut">Nieuwe aflevering op ${new Date(u.date+'T12:00:00').toLocaleDateString('nl-NL',{weekday:'long',day:'numeric',month:'long'})}</div>`)).join('');
  const html=(series?'<h2>Verder kijken</h2>'+series:'')+(movies?'<h2>Films waar je mee bezig bent</h2>'+movies:'')+(soon?'<h2>Binnenkort</h2>'+soon:'');
  return {items:[...c.series,...c.movies,...a.upcoming.map(u=>u.item)],
    html:html||empty('Je bent nergens mee bezig. Zet een serie op Bezig of markeer een aflevering, dan staat hier wat je hierna kunt kijken.','<button class="pri" data-tab="ontdek">Iets nieuws zoeken</button>')};
 },
 async ontdek(){
  const lang=S.lang.length?'&lang='+S.lang.join(','):'';
  const body_extra=()=>'<p class="mut">Alles wat nieuw is bij de provider staat onder Nieuw.</p>';
  const [rec,top]=await Promise.all([api('/api/recommend'),api(`/api/rated?kind=${S.kind}${lang}`)]);
  const open=l=>l.filter(i=>!i.status&&(S.kind==='all'||i.kind===S.kind));
  const used=new Set(),take=(l,n)=>open(l).filter(i=>{const k=i.kind+titleOf(i).toLowerCase()+i.year;return !used.has(k)&&used.add(k)}).slice(0,n);
  const card=i=>row(i,`<div class="acts"><button class="pri" data-st="want" data-id="${i.id}">+ Mijn lijst</button><button data-st="ignore" data-id="${i.id}">Niet voor mij</button></div>`);
  const sec=(title,list)=>list.length?`<h2>${title}</h2>${list.map(card).join('')}`:'';
  const a=take(rec.items||[],12),b=take(top.items||[],15),c=[];
  const chips=`<div class="chips" role="group" aria-label="Filters">${[['all','Alles'],['vod','Films'],['series','Series']].map(([k,n])=>`<button class="${S.kind===k?'on':''}" aria-pressed="${S.kind===k}" data-kind="${k}">${n}</button>`).join('')}
    ${['NL','EN','MULTI'].map(l=>`<button class="${S.lang.includes(l)?'on':''}" aria-pressed="${S.lang.includes(l)}" data-lang="${l}">${l==='MULTI'?'Meertalig':l}</button>`).join('')}</div>`;
  const body=sec('Voor jou',a)+sec('Nieuw en goed beoordeeld',b)+(top.pending?'<p class="mut">De beoordelingen van nieuwe titels worden nog nagekeken. Kom zo terug voor meer.</p>':'');
  return {items:[...a,...b,...c],html:chips+(rec.tmdb?'':'<p class="mut">Persoonlijke tips verschijnen zodra er op de site een TMDB-sleutel is ingesteld.</p>')+(body?body+body_extra():empty('Geen voorstellen met deze filters. Zet een taal erbij of kies Alles. Wat er pas bij de provider is bijgekomen, vind je onder Nieuw.','<button class="pri" data-tab="aanbod">Bekijk wat nieuw is</button>'))};
 },
 async aanbod(){
  const lang=S.lang.length?'&lang='+S.lang.join(','):'';
  const d=await api(`/api/items?kind=${S.kind}&hide_seen=1&days=${S.days}&order=${S.sort}&per=60${lang}`);
  const seen=new Set(),list=d.items.filter(i=>{if(i.status==='ignore')return false;const k=i.kind+titleOf(i).toLowerCase()+i.year;return !seen.has(k)&&seen.add(k)});
  const chip=(attr,val,cur,txt)=>`<button class="${cur?'on':''}" aria-pressed="${cur}" data-${attr}="${val}">${txt}</button>`;
  const kindTxt={all:'Alles',vod:'Films',series:'Series'}[S.kind],langTxt=S.lang.length?S.lang.map(l=>l==='MULTI'?'Meertalig':l).join(', '):'alle talen';
  const chips=`<div class="chips" role="group" aria-label="Periode">${[[1,'Vandaag'],[7,'7 dagen'],[30,'30 dagen']].map(([n,t])=>chip('days',n,S.days===n,t)).join('')}</div>
    <details class="filt" ${S.filtOpen?'open':''}><summary>Filter: ${kindTxt} · ${esc(langTxt)} · ${S.sort==='rating'?'beste eerst':'nieuwste eerst'}</summary>
      <div class="chips wrap" role="group" aria-label="Soort">${[['all','Alles'],['vod','Films'],['series','Series']].map(([k,n])=>chip('kind',k,S.kind===k,n)).join('')}</div>
      <div class="chips wrap" role="group" aria-label="Taal">${['NL','EN','MULTI'].map(l=>chip('lang',l,S.lang.includes(l),l==='MULTI'?'Meertalig':l)).join('')}</div>
      <div class="chips wrap" role="group" aria-label="Sorteren">${[['new','Nieuwste eerst'],['rating','Beste eerst']].map(([k,n])=>chip('sort',k,S.sort===k,n)).join('')}</div></details>`;
  const add=i=>{const on=i.status==='want';return `<div class="row compact" data-row="${i.id}">${art(i)}<div class="body"><button class="name" data-open="${i.id}">${esc(titleOf(i))}</button><div class="mut">${meta(i)}</div></div><button class="add ${on?'on':''}" data-st="want" data-id="${i.id}" aria-pressed="${on}" aria-label="${on?'Van Mijn lijst halen':'Op Mijn lijst zetten'}: ${esc(titleOf(i))}">${on?'✓':'+'}</button></div>`};
  const more=d.total>d.items.length?`<p class="mut">De ${S.sort==='rating'?'best beoordeelde':'nieuwste'} ${d.items.length} staan hier. Meer vind je op de site bij Aanbod.</p>`:'';
  const longer=S.days<30?`<button class="pri" data-days="30">30 dagen bekijken</button>`:'';
  return {items:list,html:chips+`<p class="mut">${plural(d.total,'titel','titels')} ${S.days===1?'vandaag':'in de laatste '+S.days+' dagen'} erbij.</p>`+(list.map(add).join('')||empty('Niets nieuws in deze periode met deze filters. Kies een langere periode of zet een taal erbij.',longer))+more,
    after:()=>{const f=$('.filt');f&&f.addEventListener('toggle',()=>{S.filtOpen=f.open});markSeen()}};
 },
 async lijsten(){
  await loadLists();
  if(S.list!=='want'&&S.list!=='watch'&&!S.lists.some(l=>l.id===S.list))S.list='want';
  const [want,watch]=await Promise.all([api('/api/items?kind=all&status=want&per=500&order=name'),api('/api/watch')]);
  const cur=S.lists.find(l=>l.id===S.list);
  const items=cur?(await api('/api/playlists/'+cur.id+'/items')).items||[]:want.items;
  const locked=cur&&(cur.src||cur.smart);
  const zoekchip=`<button class="${S.list==='watch'?'on':''}" data-list="watch">Zoeklijst (${watch.watches.length})</button>`;
  const chips=`<div class="chips" role="group" aria-label="Lijsten"><button class="${cur||S.list==='watch'?'':'on'}" data-list="want">Mijn lijst (${want.total})</button>${zoekchip}${S.lists.map(l=>`<button class="${l.id===S.list?'on':''}" data-list="${l.id}">${esc(l.name)}${l.smart?'':' ('+l.items.length+')'}</button>`).join('')}${S.lists.length<S.max?'<button data-newlist>+ Nieuwe lijst</button>':''}</div>`;
  if(S.list==='watch')return watchView(chips,watch);
  const tools=`<div class="acts">${locked?'':'<button class="pri" data-addmode>Titel toevoegen</button>'}${cur?'<button data-rename>Hernoemen</button><button class="danger" data-dellist>Verwijderen</button>':''}</div>
    <p class="mut">${!cur?'Op de tv is dit de categorie “★ Mijn lijst”.':cur.src?'Deze lijst volgt Trakt. Wijzig hem daar.':cur.smart?'Slimme lijst: die vult zichzelf. Pas het filter aan op de site.':'Deze lijst staat als eigen categorie op de tv.'}</p>`;
  return {items,html:chips+tools+(items.map(i=>row(i,locked?'':`<div class="acts"><button data-remove="${i.id}">Uit lijst halen</button></div>`)).join('')||empty('Deze lijst is nog leeg.'))};
 },
 async zoek(){
  const adding=S.addTo&&(S.addTo==='want'?{name:'Mijn lijst'}:S.lists.find(l=>l.id===S.addTo));
  return {items:[],html:`${adding?`<div class="acts"><span style="flex:1">Toevoegen aan <b>${esc(adding.name)}</b></span><button data-adddone>Klaar</button></div>`:''}
    <div style="padding-top:12px"><input id="q" type="search" placeholder="Zoek een film of serie" aria-label="Zoek een film of serie" value="${esc(S.q)}" autocomplete="off" enterkeyhint="search"></div>
    <div class="chips" role="group" aria-label="Soort">${[['all','Alles'],['vod','Films'],['series','Series']].map(([k,n])=>`<button class="${S.kind===k?'on':''}" aria-pressed="${S.kind===k}" data-kind="${k}">${n}</button>`).join('')}</div>
    <div id="res" aria-live="polite"></div>`,after:()=>{const q=$('#q');let t;q.oninput=()=>{S.q=q.value;clearTimeout(t);t=setTimeout(search,300)};search()}};
 }
};
let items=new Map(),searchN=0;
const KIND_NAME={all:'Film of serie',vod:'Film',series:'Serie'};
function watchView(chips,d){
  const found=d.watches.flatMap(w=>w.items);
  const warn=!d.alerts||!d.phone?'<p class="mut">Er is nog niet ingesteld waar meldingen heen gaan. Doe dat op de site bij Instellingen → Meldingen.</p>':'';
  const form=`<form id="wf" style="display:flex;gap:8px;padding-top:12px"><input id="wq" placeholder="Titel die je zoekt" aria-label="Titel die je zoekt" required maxlength="80"><button class="pri">Erbij</button></form>`;
  const list=d.watches.map(w=>`<h2>${esc(w.q)}${w.year?' ('+esc(w.year)+')':''} · ${KIND_NAME[w.kind]||''}</h2>
    <p class="mut">${w.total?plural(w.total,'titel staat','titels staan')+' er nu al':'Nog niet in het aanbod'}</p>${w.items.slice(0,4).map(i=>row(i)).join('')}
    <div class="acts"><button data-unwatch="${w.id}" data-q="${esc(w.q)}">Van de zoeklijst halen</button></div>`).join('');
  return {items:found,html:chips+form+warn+(list||empty('Je zoeklijst is leeg. Zet er een film of serie op die je provider nog niet heeft.')),
    after:()=>{$('#wf').onsubmit=async e=>{e.preventDefault();const q=$('#wq').value.trim();if(q){await addWatch(q,'all');render(true)}}}};
}
async function addWatch(q,kind){
  const d=await api('/api/watch');
  if(d.watches.some(w=>w.q.toLowerCase()===q.toLowerCase()&&w.kind===kind)){toast(`“${q}” staat al op de zoeklijst.`);return}
  await post('/api/watch',{q,kind});
  toast(d.alerts&&d.phone?`“${q}” staat op de zoeklijst. Je krijgt bericht als hij verschijnt.`:`“${q}” staat op de zoeklijst.`);
}
async function search(){
  const box=$('#res');if(!box)return;
  const q=S.q.trim(),n=++searchN;
  if(q.length<2){box.innerHTML='<p class="mut">Typ minstens twee letters.</p>';return}
  const d=await api(`/api/items?per=40&order=name&kind=${S.kind}&q=${encodeURIComponent(q)}`);
  if(n!==searchN||!$('#res'))return;
  d.items.forEach(i=>items.set(String(i.id),i));
  const cur=S.lists.find(l=>l.id===S.addTo);
  const inList=i=>S.addTo==='want'?hasState(i,'want'):cur?.items.some(x=>x[0]===i.kind&&x[1]===String(i.ext_id));
  box.innerHTML=d.items.map(i=>row(i,`<div class="acts">${S.addTo?(inList(i)?'<button disabled>✓ Staat erin</button>':`<button class="pri" data-add="${i.id}">Toevoegen</button>`):
    hasState(i,'want')?`<button class="on" data-st="want" data-id="${i.id}" aria-pressed="true">Op Mijn lijst</button>`:`<button data-st="want" data-id="${i.id}" aria-pressed="false">+ Mijn lijst</button>`}</div>`)).join('')
    ||empty(`Niets gevonden voor “${q}”.`);
  if(!S.addTo)box.innerHTML+=`<div class="empty"><p>Staat hij er niet bij? Zet “${esc(q)}” op de zoeklijst, dan krijg je bericht als hij verschijnt.</p><button class="${d.items.length?'':'pri'}" data-watch="${esc(q)}">Op de zoeklijst</button></div>`;
}

async function render(keepScroll){
  const n=++S.seq,y=scrollY;
  $('#title').textContent=TITLES[S.tab];
  document.querySelectorAll('#tabs button').forEach(b=>b.dataset.tab===S.tab?b.setAttribute('aria-current','page'):b.removeAttribute('aria-current'));
  const main=$('#main');main.setAttribute('aria-busy','true');
  if(!keepScroll)main.innerHTML='<p class="mut">Laden…</p>';
  try{
    const v=await VIEWS[S.tab]();
    if(n!==S.seq)return;
    items=new Map(v.items.map(i=>[String(i.id),i]));
    main.innerHTML=v.html;v.after?.();
    scrollTo(0,keepScroll?y:0);
  }catch(e){
    if(n!==S.seq||e instanceof Stop)return;
    main.innerHTML=empty(e.message,'<button class="pri" data-retry>Opnieuw proberen</button>');
  }finally{if(n===S.seq)main.removeAttribute('aria-busy')}
}
function go(tab){if(tab!=='zoek')S.addTo=null;const wissel=tab!==S.tab;S.tab=tab;history[wissel?'pushState':'replaceState']({tab},'','#'+tab);render()}

// ---------- detailvenster ----------
let openId=null,opener=null;
function openSheet(id){opener=document.activeElement;history.pushState({tab:S.tab,id},'','#'+S.tab);return showItem(id)}
function closeSheet(){
  openId=null;const s=$('#sheet');s.hidden=true;s.innerHTML='';
  ['#top','#main','#tabs'].forEach(q=>$(q).inert=false);document.body.style.overflow='';
  render(true).then(()=>opener?.isConnected&&opener.focus({preventScroll:true}));
}
async function showItem(id){
  const s=$('#sheet'),fresh=openId!==String(id);openId=String(id);
  const openSeasons=new Set([...s.querySelectorAll('details[open]')].map(e=>e.dataset.s)),y=s.scrollTop;
  const shell=(title,body)=>{s.innerHTML=`<div class="shead"><button data-back aria-label="Terug">←</button><h2>${esc(title)}</h2></div><div class="sbody">${body}</div>`;
    s.hidden=false;['#top','#main','#tabs'].forEach(q=>$(q).inert=true);document.body.style.overflow='hidden';s.setAttribute('role','dialog');s.setAttribute('aria-modal','true');s.setAttribute('aria-label',title)};
  if(fresh){shell(titleOf(items.get(openId)||{name:''}),'<p class="mut">Laden…</p>');s.querySelector('[data-back]').focus()}
  let d;
  try{d=await api('/api/item/'+id);await loadLists()}
  catch(e){if(openId===String(id)&&!(e instanceof Stop))shell('Niet geladen',empty(e.message,`<button class="pri" data-reopen="${id}">Opnieuw proberen</button>`));return}
  if(openId!==String(id))return;
  const info=d.info||{},name=titleOf(d),state=(st,label)=>`<button class="${hasState(d,st)?'on':''}" aria-pressed="${hasState(d,st)}" data-det="${st}">${label}</button>`;
  const yt=/^[\w-]{6,20}$/.test(info.youtube_trailer||'')?'https://www.youtube.com/watch?v='+info.youtube_trailer:'';
  const seasons=Object.entries(d.seasons||{});
  const lists=manual().map(l=>`<label class="check"><input type="checkbox" data-pl="${l.id}" ${l.items.some(x=>x[0]===d.kind&&x[1]===String(d.ext_id))?'checked':''}> ${esc(l.name)}</label>`).join('');
  shell(name,`<div class="hero"><${d.poster?`button class="art" data-zoom="${d.id}" aria-label="Poster vergroten"`:'div class="art"'}><span>${esc(name)}</span>${d.poster?`<img src="/img/${d.id}" alt="" onerror="this.remove()">`:''}</${d.poster?'button':'div'}>
      <div><h3>${esc(name)}</h3><div class="mut">${[d.kind==='series'?'Serie':'Film',d.year,d.rating?'★ '+(+d.rating).toFixed(1):'',info.genre,info.duration].filter(Boolean).map(esc).join(' · ')}</div>${d.removed?'<p class="mut" style="color:var(--bad)">Niet meer bij de provider.</p>':''}${yt?`<p><a href="${yt}" target="_blank" rel="noopener noreferrer">Trailer bekijken</a></p>`:''}${d.tmdb_id?`<p><a href="https://www.themoviedb.org/${d.kind==='series'?'tv':'movie'}/${encodeURIComponent(d.tmdb_id)}" target="_blank" rel="noopener noreferrer" referrerpolicy="no-referrer">Bekijk op TMDB ↗</a></p>`:''}</div></div>
    <div class="states">${state('want','Mijn lijst')}${state('bezig','Bezig')}${state('seen','Gezien')}${state('ignore','Niet voor mij')}</div>
    ${info.plot?`<p>${esc(info.plot)}</p>`:''}${info.cast?`<p class="mut">Met ${esc(info.cast)}</p>`:''}
    ${d.kind==='series'?'<h2>Afleveringen</h2>'+(seasons.map(([k,l])=>`<details data-s="${esc(k)}" ${(!fresh&&openSeasons.has(k))?'open':''}><summary>Seizoen ${esc(k)}<span class="mut">${l.filter(e=>e.seen).length} van ${l.length} gezien</span></summary>
      <div class="acts" style="margin:0 0 8px">${l.every(e=>e.seen)?`<button data-season="${esc(k)}" data-set="unseen">Seizoen ongezien</button>`:`<button data-season="${esc(k)}" data-set="seen">Seizoen gezien</button>`}</div>
      ${l.map(e=>`<div class="ep"><span>${e.num}. ${esc(cleanName(String(e.title||'').replace(/^.*?S\d+E\d+\s*[-–]?\s*/i,''))||'Aflevering '+e.num)}</span><button class="${e.seen?'on':''}" aria-pressed="${!!e.seen}" data-epd="${esc(e.id)}">Gezien</button></div>`).join('')}</details>`).join('')||empty('De afleveringen zijn nog niet opgehaald.',`<button data-reopen="${id}">Opnieuw proberen</button>`)):''}
    ${(d.vw||[]).length?`<h2>Wie vond het leuk?</h2><p class="mut">Hiermee worden de tips beter.${d.kind==='vod'?' Een film komt dan ook op Gezien.':''}</p>${(()=>{const on=d.vw.filter(v=>v.watched).map(v=>v.name+(v.verdict===1?' 👍':v.verdict===-1?' 👎':''));return `<details class="vwsel" ${S.vwOpen?'open':''}><summary class="chip ${on.length?'on':''}">${on.length?esc(on.join(', ')):'Kies wie'} ▾</summary><div class="vwpanel">${d.vw.map(v=>`<div class="ep"><label class="check"><input type="checkbox" data-vwc="${v.id}" ${v.watched&&v.verdict!==-1?'checked':''}> ${esc(v.name)}</label><button class="${v.watched&&v.verdict===-1?'on':''}" aria-pressed="${v.watched&&v.verdict===-1}" aria-label="${esc(v.name)} vond het niet leuk" data-vw="${v.id}" data-v="-1" style="min-width:56px">👎</button></div>`).join('')}</div></details>`})()}`:''}
    <h2>In playlists</h2>${lists||'<p class="mut">Je hebt nog geen playlist.</p>'}${S.lists.length<S.max?'<div class="acts"><button data-newfor>+ Nieuwe lijst met deze titel</button></div>':''}`);
  s.scrollTop=y;s.dataset.kind=d.kind;s.dataset.ext=d.ext_id;s._item=d;
}
const reshow=id=>openId===String(id)?showItem(id):null;

// ---------- beveiliging ----------
function openSecurity(){opener=$('#prof');history.pushState({tab:S.tab,sec:1},'','#'+S.tab);return showSecurity()}
async function showSecurity(){
  const s=$('#sheet');openId=null;
  const [pin,auth]=await Promise.all([api('/api/pin'),api('/api/auth')]);
  const locked=pin.set&&!pin.open,field=(id,label)=>`<label class="mut" style="display:block;margin-top:8px">${label}<input id="${id}" type="password" inputmode="numeric" pattern="[0-9]{4,12}" autocomplete="off" required></label>`;
  s.innerHTML=`<div class="shead"><button data-back aria-label="Terug">←</button><h2>Beveiliging</h2></div><div class="sbody" id="sec">
    ${locked?`<p>Beheer is vergrendeld. Vul de pincode in om iets te wijzigen.</p><form id="unlock">${field('p0','Pincode')}<button class="pri" style="width:100%;margin-top:10px">Ontgrendelen</button></form>`:`
    <h2>Pincode op Beheer</h2><p class="mut">${pin.set?'Staat aan.':'Staat uit: iedereen die de tracker opent kan abonnementen en profielen wijzigen.'}</p>
    <form id="pinf">${field('p1',pin.set?'Nieuwe pincode (4 tot 12 cijfers)':'Pincode (4 tot 12 cijfers)')}${field('p2','Nog een keer')}<button class="pri" style="width:100%;margin-top:10px">Pincode opslaan</button></form>
    ${pin.set?'<div class="acts"><button id="pinoff" class="danger">Pincode verwijderen</button></div>':''}
    <h2>Toegangscode</h2><p class="mut">${auth.required?'Staat aan: elk toestel moet eerst inloggen.':'Staat uit: iedereen op je thuisnetwerk kan de tracker openen.'} De tv-app werkt in beide gevallen gewoon door.</p>
    <div class="acts"><button id="authb" class="${auth.required?'':'pri'}">${auth.required?'Toegangscode uitzetten':'Toegangscode aanzetten'}</button><button id="linkb">Koppel-link voor een ander toestel</button></div><div id="linkbox"></div>`}
    <h2>Buiten de deur</h2><p class="mut">Thuis werkt alles vanzelf. Onderweg zet je Tailscale op je telefoon aan; je thuisnetwerk moet daarin gedeeld zijn en het adres van je tracker moet er te vinden zijn (split-DNS). Zet hem niet open naar het internet.</p></div>`;
  s.hidden=false;['#top','#main','#tabs'].forEach(q=>$(q).inert=true);document.body.style.overflow='hidden';s.setAttribute('role','dialog');s.setAttribute('aria-modal','true');s.setAttribute('aria-label','Beveiliging');
  const on=(q,ev,fn)=>{const el=s.querySelector(q);if(el)el[ev]=async e=>{e.preventDefault();await fn()}};
  const done=async msg=>{await showSecurity();toast(msg)};
  on('#unlock','onsubmit',async()=>{await post('/api/pin/unlock',{pin:$('#p0').value});await done('Beheer is ontgrendeld.')});
  on('#pinf','onsubmit',async()=>{if($('#p1').value!==$('#p2').value){toast('De pincodes zijn niet gelijk. Probeer het opnieuw.');return}await post('/api/pin/set',{pin:$('#p1').value});await done('Pincode opgeslagen.')});
  on('#pinoff','onclick',async()=>{if(await sure('Pincode verwijderen?','Iedereen die de tracker opent kan daarna de instellingen wijzigen.','Verwijderen')){await post('/api/pin/set',{pin:''});await done('Pincode verwijderd.')}});
  on('#authb','onclick',async()=>{
    if(auth.required){if(await sure('Toegangscode uitzetten?','Iedereen op je netwerk kan de tracker dan weer openen.','Uitzetten')){await post('/api/auth/required',{on:false});await done('Toegangscode staat uit.')}}
    else if(await sure('Toegangscode aanzetten?','Andere toestellen en browsers moeten daarna inloggen met de koppel-link of de code. Dit toestel blijft ingelogd.','Aanzetten')){await post('/api/auth/required',{on:true});await done('Toegangscode staat aan.')}});
  on('#linkb','onclick',async()=>{const t=await api('/api/auth/token'),link=location.origin+'/app#token='+t.token;
    $('#linkbox').innerHTML=`<p class="mut">Voor profiel ${esc(t.name)}. Wie deze link heeft, kan alles wat jij kunt: deel hem alleen met je eigen toestellen.</p><input id="lnk" readonly aria-label="Koppel-link" value="${esc(link)}"><div class="acts"><button id="cp">Kopiëren</button></div>`;
    s.querySelector('#cp').onclick=async()=>{try{await navigator.clipboard.writeText(link);toast('Gekopieerd.')}catch(e){s.querySelector('#lnk').select();toast('Selecteer de link en kopieer hem zelf.')}}});
}

// ---------- poster vergroten ----------
function zoomPoster(id){
  const z=document.createElement('button');z.id='zoom';z.setAttribute('aria-label','Sluiten');
  z.innerHTML=`<img src="/img/${esc(String(id))}" alt="">`;
  const prev=document.activeElement;
  const key=ev=>{if(ev.key==='Escape'){ev.stopPropagation();close()}};
  zoomEl={z,key,prev};
  const close=()=>history.state?.zoom?history.back():removeZoom();
  z.addEventListener('click',ev=>{ev.stopPropagation();close()});document.addEventListener('keydown',key,true);
  history.pushState({...(history.state||{}),zoom:1},'');
  document.body.appendChild(z);z.focus();
}
let zoomEl=null;
function removeZoom(){if(!zoomEl)return false;const{z,key,prev}=zoomEl;zoomEl=null;z.remove();document.removeEventListener('keydown',key,true);prev&&prev.isConnected&&prev.focus&&prev.focus({preventScroll:true});return true}

// ---------- bediening ----------
document.addEventListener('click',async e=>{
  const b=e.target.closest('button');if(!b||b.disabled||b.closest('dialog,#toast,#login,#sec'))return;
  const ds=b.dataset,d=$('#sheet')._item;
  if(ds.tab)return go(ds.tab);
  if(ds.zoom)return zoomPoster(ds.zoom);
  if(ds.open)return openSheet(ds.open);
  if('back' in ds)return history.back();
  if('retry' in ds)return render();
  if(ds.reopen){openId=null;return showItem(ds.reopen)}
  if(b.id==='prof')return profiles();
  if(ds.sort){S.sort=ds.sort;store.set('sort',S.sort);return render(true)}
  if(ds.days){S.days=+ds.days;store.set('days',S.days);return render(true)}
  if(ds.kind){S.kind=ds.kind;store.set('kind',S.kind);return render(true)}
  if(ds.lang){S.lang=S.lang.includes(ds.lang)?S.lang.filter(l=>l!==ds.lang):S.lang.concat(ds.lang);store.set('lang',S.lang);return render(true)}
  if(ds.list){S.list=ds.list==='want'||ds.list==='watch'?ds.list:+ds.list;return render(true)}
  if('addmode' in ds){S.addTo=S.list;S.q='';S.tab='zoek';history.replaceState({tab:'zoek'},'','#zoek');await render();return $('#q')?.focus()}
  if('adddone' in ds){S.list=S.addTo;return go('lijsten')}
  b.disabled=true;
  const was_=b.getAttribute('aria-pressed');
  if(ds.epd||ds.det){const on=was_!=='true';b.setAttribute('aria-pressed',on);b.classList.toggle('on',on)}
  try{
    if(ds.ep){await post('/api/episodes',{ids:[ds.ep],status:'seen'});await render(true);
      toast('Aflevering als gezien gemarkeerd.',async()=>{await post('/api/episodes',{ids:[ds.ep],status:null});render(true)})}
    else if(ds.watch){await addWatch(ds.watch,S.kind)}
    else if(ds.unwatch){const w={q:ds.q};if(await sure(`“${w.q}” van de zoeklijst halen?`,'Je krijgt dan geen bericht meer voor deze titel.','Weghalen')){await api('/api/watch/'+ds.unwatch,{method:'DELETE'});await render(true);toast('Van de zoeklijst gehaald.')}}
    else if(ds.vw){const id=openId,vid=+ds.vw,v=+ds.v,old=d.vw.find(x=>x.id===vid),had=[d.status,...(d.extra||[])].filter(Boolean),off=old.watched&&old.verdict===v;
      const send=(watched,verdict)=>post('/api/viewers/watch',{item_id:d.id,viewer_id:vid,watched,verdict});
      await send(!off,off?0:v);await reshow(id);
      toast(off?`Duim van ${old.name} weggehaald.`:`Opgeslagen voor ${old.name}.`,async()=>{await send(old.watched,old.verdict);
        if(d.kind==='vod'&&!had.includes('seen'))await post('/api/state',{kind:'vod',ext_id:d.ext_id,set:had});await reshow(id)})}
    else if(ds.wis){const i=items.get(ds.wis),n=+ds.n||0;
      if(!n||await sure(`“${titleOf(i)}” wissen?`,`${plural(n,'gekeken aflevering wordt','gekeken afleveringen worden')} vergeten en ${n===1?'telt':'tellen'} niet meer mee.`,'Wissen')){
        const r=await post('/api/continue/forget',{kind:i.kind,ext_id:i.ext_id});await render(true);
        toast('Gewist uit Verder kijken.',async()=>{await post('/api/continue/forget',{undo:r.undo});render(true)})}}
    else if(ds.st){const i=items.get(ds.id),was=hasState(i,ds.st);
      const msg={want:was?'Van Mijn lijst gehaald.':'Op Mijn lijst gezet, ook op de tv.',seen:'Als gezien gemarkeerd.',bezig:'Niet meer bezig.',ignore:'Verborgen, ook op de tv.'}[ds.st];
      await setState(i,ds.st,msg,async()=>{await render(true)})}
    else if(ds.add){const i=items.get(ds.add);
      if(S.addTo==='want')await post('/api/state',{kind:i.kind,ext_id:i.ext_id,toggle:'want'});
      else await post(`/api/playlists/${S.addTo}/item`,{kind:i.kind,ext_id:i.ext_id,on:true});
      await loadLists();if(S.addTo==='want')i.status='want';toast('Toegevoegd.');await search()}
    else if(ds.remove){const i=items.get(ds.remove),list=S.list;
      const set=on=>list==='want'?post('/api/state/bulk',{items:[{kind:i.kind,ext_id:i.ext_id}],op:on?'add':'remove',status:'want'}):post(`/api/playlists/${list}/item`,{kind:i.kind,ext_id:i.ext_id,on});
      await set(false);await render(true);toast('Uit de lijst gehaald.',async()=>{await set(true);render(true)})}
    else if('newlist' in ds){const name=await askName('Naam van de nieuwe lijst');if(name){const r=await post('/api/playlists',{name});S.list=r.id;await render(true)}}
    else if('rename' in ds){const l=S.lists.find(l=>l.id===S.list),name=await askName('Nieuwe naam',l.name);if(name){await post('/api/playlists/'+l.id,{name});await render(true)}}
    else if('dellist' in ds){const l=S.lists.find(l=>l.id===S.list);if(await sure(`Lijst “${l.name}” verwijderen?`,'De lijst verdwijnt ook van de tv. De titels zelf blijven bestaan.','Verwijderen')){await api('/api/playlists/'+l.id,{method:'DELETE'});S.list='want';await render(true);toast('Lijst verwijderd.')}}
    else if(ds.det){const id=openId,was=hasState(d,ds.det);
      const msg={want:'Mijn lijst',bezig:'Bezig',seen:'Gezien',ignore:'Niet voor mij'}[ds.det]+(was?' uitgezet.':' aangezet'+(ds.det==='seen'&&d.kind==='series'?' voor alle afleveringen.':'.'));
      await setState(d,ds.det,msg,()=>reshow(id))}
    else if(ds.epd){const id=openId,on=was_!=='true';await post('/api/episodes',{ids:[ds.epd],status:on?'seen':null});await reshow(id)}
    else if(ds.season&&ds.set==='unseen'){const id=openId,ids=d.seasons[ds.season].filter(e=>e.seen).map(e=>e.id);if(!ids.length)return;await post('/api/episodes',{ids,status:null});await reshow(id);
      toast(`Seizoen ${ds.season} op ongezien gezet.`,async()=>{await post('/api/episodes',{ids,status:'seen'});reshow(id)})}
    else if(ds.season){const id=openId,ids=d.seasons[ds.season].filter(e=>!e.seen).map(e=>e.id);await post('/api/episodes',{ids,status:'seen'});await reshow(id);
      toast(`Seizoen ${ds.season}: ${plural(ids.length,'aflevering','afleveringen')} als gezien gemarkeerd.`,async()=>{await post('/api/episodes',{ids,status:null});reshow(id)})}
    else if('newfor' in ds){const id=openId,name=await askName('Naam van de nieuwe lijst');if(name){const r=await post('/api/playlists',{name});await post(`/api/playlists/${r.id}/item`,{kind:d.kind,ext_id:d.ext_id,on:true});await reshow(id);toast(`Toegevoegd aan ${name}, ook op de tv.`)}}
  }catch(err){if(was_!==null&&b.isConnected){b.setAttribute('aria-pressed',was_);b.classList.toggle('on',was_==='true')}throw err}
  finally{if(b.isConnected)b.disabled=false}
});
document.addEventListener('toggle',e=>{if(e.target.matches?.('.vwsel'))S.vwOpen=e.target.open},true);
document.addEventListener('change',async e=>{
  const w=e.target.closest('[data-vwc]');
  if(w){const d=$('#sheet')._item,id=openId,vid=+w.dataset.vwc,old=d.vw.find(x=>x.id===vid),had=[d.status,...(d.extra||[])].filter(Boolean);w.disabled=true;
    const send=(watched,verdict)=>post('/api/viewers/watch',{item_id:d.id,viewer_id:vid,watched,verdict});
    try{await send(w.checked,w.checked?1:0);await reshow(id);
      toast(w.checked?`Opgeslagen voor ${old.name}.`:`${old.name} weggehaald.`,async()=>{await send(old.watched,old.verdict);
        if(d.kind==='vod'&&!had.includes('seen'))await post('/api/state',{kind:'vod',ext_id:d.ext_id,set:had});await reshow(id)})}
    catch(err){w.checked=!w.checked;w.disabled=false;throw err}
    return}
  const c=e.target.closest('[data-pl]');if(!c)return;
  const d=$('#sheet')._item,name=S.lists.find(l=>l.id===+c.dataset.pl)?.name;c.disabled=true;
  try{await post(`/api/playlists/${c.dataset.pl}/item`,{kind:d.kind,ext_id:d.ext_id,on:c.checked});await loadLists();toast((c.checked?'Toegevoegd aan ':'Uit ')+name+(c.checked?', ook op de tv.':' gehaald.'))}
  catch(err){c.checked=!c.checked;throw err}
  finally{c.disabled=false}
});

async function profiles(){
  const m=S.meta,locked=(await api('/api/auth').catch(()=>({}))).required;
  const slug=await dialog(`<strong>Profiel</strong><p class="mut">Elk profiel heeft eigen lijsten en een eigen playlist op de tv.</p>
    ${locked?`<p>Je bent ingelogd als <b>${esc(m.profile.name)}</b>. Een ander profiel? Log in met de code van dat profiel.</p><div style="margin-bottom:8px"><button value="__code" style="width:100%">Andere code invoeren</button></div>`:m.profiles.map(p=>`<div style="margin-bottom:8px"><button value="${esc(p.slug)}" class="${p.slug===m.profile.slug?'on':''}" style="width:100%">${esc(p.name)}</button></div>`).join('')}
    <div style="margin-bottom:8px"><button value="__sec" style="width:100%">Beveiliging en buiten de deur</button></div><p><a href="/">Volledige site openen</a>${inShell?' · <a href="https://localhost/?setup=1">Serveradres wijzigen</a>':''}</p><div class="acts"><button value="no">Sluiten</button></div>`);
  if(slug==='__code')return login();
  if(slug==='__sec')return openSecurity();
  if(slug&&slug!==m.profile.slug){await post('/api/select',{slug});await boot();S.list='want';render()}
}
async function boot(){
  S.meta=await api('/api/meta');
  const p=$('#prof');p.hidden=false;p.textContent=S.meta.profile.name+' ▾';p.setAttribute('aria-label','Profiel: '+S.meta.profile.name+'. Tik om te wisselen.');
}
addEventListener('popstate',e=>{
  const st=e.state||{};
  if(removeZoom())return;
  if(st.sec)return showSecurity();
  if(!st.id){
    if(!$('#sheet').hidden&&!$('#login')){if(st.tab)S.tab=st.tab;closeSheet();return}
    if(st.tab&&st.tab!==S.tab){S.tab=st.tab;if(st.tab!=='zoek')S.addTo=null;render()}
    return}
  openId=null;showItem(st.id);
});
(async()=>{
  const hm=location.hash.match(/token=([\w-]+)/);
  if(hm){await fetch('/api/login',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({token:hm[1]})}).catch(()=>{});history.replaceState(null,'',location.pathname)}
  const h=location.hash.slice(1);if(TITLES[h])S.tab=h;
  history.replaceState({tab:S.tab},'','#'+S.tab);
  try{await boot()}catch(e){if(!(e instanceof Stop))$('#main').innerHTML=empty(e.message,'<button class="pri" onclick="location.reload()">Opnieuw proberen</button>');return}
  render();refreshBadge();
})();
if('serviceWorker' in navigator&&(location.protocol==='https:'||location.hostname==='localhost'))navigator.serviceWorker.register('/sw.js').catch(()=>{});

// ---------- badge: wat is er bijgekomen sinds je vorige bezoek aan Nieuw ----------
function setBadge(n){const b=$('#tabs [data-tab=aanbod] .badge');if(!b)return;b.hidden=!n;b.textContent=n>99?'99+':String(n)}
function markSeen(){store.set('aanbod_seen',Math.floor(Date.now()/1000));setBadge(0)}
async function refreshBadge(){
  const last=store.get('aanbod_seen',0);
  if(!last){store.set('aanbod_seen',Math.floor(Date.now()/1000));return}
  if(S.tab==='aanbod')return;
  try{
    const lang=S.lang.length?'&lang='+S.lang.join(','):'';
    const d=await api('/api/items?kind=all&hide_seen=1&days=30&order=new&per=500'+lang);
    const seen=new Set();let n=0;
    for(const i of d.items){if(!((i.date||i.first_seen)>last)||i.status==='ignore')continue;const k=i.kind+titleOf(i).toLowerCase()+i.year;if(!seen.has(k)){seen.add(k);n++}}
    setBadge(n);
  }catch(e){}
}
document.addEventListener('visibilitychange',()=>{if(!document.hidden)refreshBadge()});

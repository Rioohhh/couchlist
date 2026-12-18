// Kijkers: wie heeft gekeken + duim omhoog/omlaag (detailvenster) en de pagina Aanbevelingen.
(function(){
const sel=()=>new Set(JSON.parse(localStorage.getItem('vw_sel')||'[]'));
const TH={'1':'👍','-1':'👎','0':'👀'};

// ---- Detailvenster ----
EXT.detail.push(d=>{
  const vs=d.vw||[];
  if(!vs.length)return '<div class="mut" style="margin:6px 0">Voeg bij Beheer → Kijkers mensen toe om bij te houden wie dit keek.</div>';
  const b=(v,label,on,watched,verdict,title)=>`<button class="chip ${on?'on':''}" title="${title}" aria-pressed="${!!on}" data-vw="${v.id}" data-item="${d.id}" data-w="${watched}" data-vd="${verdict}">${label}</button>`;
  const now=v=>!v.watched?'':v.verdict===1?' · 👍':v.verdict===-1?' · 👎':' · 👀';
  const names=vs.filter(v=>v.watched).map(v=>v.name+(v.verdict===1?' 👍':v.verdict===-1?' 👎':''));
  const rows=vs.map(v=>`<div class="vwrow"><label class="check"><input type="checkbox" data-vwc="${v.id}" data-item="${d.id}" ${v.watched&&v.verdict!==-1?'checked':''}> ${esc(v.name)}</label>${b(v,'👎',v.watched&&v.verdict===-1,1,v.watched&&v.verdict===-1?0:-1,'Niet leuk')}</div>`).join('');
  return `<div class="vwbox" style="margin:12px 0"><b>Wie vond het leuk? (alleen voor tips)</b><details class="vwsel" ${window._vwOpen?'open':''}><summary class="chip ${names.length?'on':''}">${names.length?esc(names.join(', ')):'Kies wie'} ▾</summary><div class="vwpanel">${rows}</div></details>`+(vs.some(v=>v.watched)&&d.status!=='seen'&&!(d.extra||[]).includes('seen')?`<button class="chip" data-vwseen>Ook als gezien markeren voor profiel ${esc(S.meta.profile.name)}</button>`:'')+'</div>';
});
document.addEventListener('toggle',e=>{if(e.target.matches?.('.vwsel'))window._vwOpen=e.target.open},true);
document.addEventListener('change',async e=>{
  const c=e.target.closest('[data-vwc]');if(!c)return;
  c.disabled=true;const item=c.dataset.item,vw=+c.dataset.vwc,old=(await api('/api/item/'+item)).vw?.find(v=>v.id===vw)||{};
  const set=async(watched,verdict)=>{await post('/api/viewers/watch',{item_id:+item,viewer_id:vw,watched,verdict});if($('#ov'))openItem(item)};
  await set(c.checked,c.checked?1:0);toast(c.checked?'Opgeslagen voor '+(old.name||'kijker')+'.':'Weggehaald voor '+(old.name||'kijker')+'.',()=>set(!!old.watched,old.verdict||0));
});
document.addEventListener('click',async e=>{
  if(e.target.closest('[data-vwseen]')){$('#ov [data-st="seen"]')?.click();return}
  const b=e.target.closest('[data-vw]');
  if(b){b.disabled=true;
    const item=b.dataset.item,vw=+b.dataset.vw,old=(await api('/api/item/'+item)).vw?.find(v=>v.id===vw)||{};
    const set=async(watched,verdict)=>{await post('/api/viewers/watch',{item_id:+item,viewer_id:vw,watched,verdict});if($('#ov'))openItem(item)};
    await set(b.dataset.w==='1',+b.dataset.vd);toast('Opgeslagen voor '+(old.name||'kijker')+'.',()=>set(!!old.watched,old.verdict||0));return}
});

// ---- Pagina Aanbevelingen ----
let kind='all',run=0,byProfile=localStorage.getItem('vw_prof')==='1';
async function render(el){
  const me=++run;
  const viewers=(await api('/api/viewers')).viewers.filter(v=>v.enabled);
  if(me!==run||S.view!=='aanbevolen')return;
  const prof=byProfile||!viewers.length;
  const s=new Set(prof?[]:[...sel()].filter(id=>viewers.some(v=>v.id===id))),picked=viewers.filter(v=>s.has(v.id));
  el.innerHTML=`
    ${!(S.meta.tmdb||{}).enabled?`<div class="card"><p>Voor aanbevelingen is een TMDB-sleutel nodig.</p><p>${goSet('koppelingen','Koppelingen en onderhoud')}</p></div><div id="vw-recs" hidden></div><p class="mut" id="vw-basis" hidden></p>`
    :viewers.length?`<p class="mut">Voor wie zoek je iets? Kies één of meer namen.</p>
    <p class="mut" id="vw-basis"></p>
    <div class="row"><span class="mut">Kijkers:</span><button class="chip ${prof||picked.length?'':'on'}" data-pick="0">Iedereen</button>${viewers.map(v=>`<button class="chip ${s.has(v.id)?'on':''}" data-pick="${v.id}">${esc(v.name)} <span style="opacity:.7">${v.n} gekeken</span></button>`).join('')}</div>
    <div class="row"><span class="mut">Of op basis van het profiel:</span><button class="chip ${prof?'on':''}" data-pick="p" title="Op basis van wat dit profiel zag en op de lijst zette">${esc(S.meta.profile.name)}</button></div>
    ${prof?'':`<div class="row">${[['all','Alles'],['vod','Films'],['series','Series']].map(([k,l])=>`<button class="chip ${kind===k?'on':''}" data-kind="${k}">${l}</button>`).join('')}</div>`}
    <div id="vw-recs"><p class="mut">Aanbevelingen zoeken…</p></div>`
    :'<p class="mut">Er staan nog geen kijkers aan.</p><div id="vw-recs"></div>'}
    <p style="margin-top:18px"><button data-v="kijkers">Kijkers beheren</button></p>
    <div id="vw-hist"></div>`;
  el.querySelectorAll('[data-pick]').forEach(b=>b.onclick=()=>{byProfile=b.dataset.pick==='p';localStorage.setItem('vw_prof',byProfile?'1':'0');
    if(byProfile)return render(el);
    const id=+b.dataset.pick,x=sel();
    if(!id)x.clear();else x.has(id)?x.delete(id):x.add(id);
    localStorage.setItem('vw_sel',JSON.stringify([...x]));render(el)});
  el.querySelectorAll('[data-kind]').forEach(b=>b.onclick=()=>{kind=b.dataset.kind;render(el)});

  const h=await api('/api/viewers/history');
  if(me!==run||S.view!=='aanbevolen')return;
  const mine=h.items.filter(i=>!picked.length||i.who.some(w=>s.has(w.id)));
  $('#vw-hist').innerHTML=mine.length?`<div class="card"><h3>Gekeken (${mine.length})</h3><table>${mine.map(i=>`<tr><td><a href="#" data-vwopen="${i.id}" style="color:var(--acc)">${esc(i.name)}</a> <span class="mut">${esc(i.year||'')} · ${i.kind==='vod'?'film':'serie'}</span></td><td>${i.who.map(w=>`<span class="lbl">${TH[w.verdict]} ${esc(w.name)}</span>`).join(' ')}</td></tr>`).join('')}</table></div>`:'';
  el.querySelectorAll('[data-vwopen]').forEach(a=>a.onclick=e=>{e.preventDefault();if(+a.dataset.vwopen)openItem(a.dataset.vwopen)});
  if(!(S.meta.tmdb||{}).enabled)return;
  if(!prof){const used=(picked.length?picked:viewers).filter(v=>v.n),lim=(picked.length?picked:viewers).map(v=>v.max_age).filter(Boolean);
    $('#vw-basis').textContent=(used.length?'Gebaseerd op wat '+used.map(v=>v.name).join(', ')+' keek.':'')+(lim.length?' Alleen titels tot en met '+Math.min(...lim)+' jaar.':'')}
  if(prof){const o=EXT.views.find(v=>v.id==='ontdek');if(o)await o.render($('#vw-recs'));return}

  const d=await api('/api/viewers/recs?v='+picked.map(v=>v.id).join(','));
  if(me!==run||S.view!=='aanbevolen')return;
  const items=d.items.filter(i=>kind==='all'||i.kind===kind);
  const why=i=>i.why?`<div class="s">${i.why.liked?'omdat leuk gevonden: ':'omdat gekeken: '}${esc(i.why.name)}</div>`:'';
  $('#vw-recs').innerHTML=!d.tmdb?'<p class="mut">Voor aanbevelingen is een TMDB-sleutel nodig. '+goSet('koppelingen','Koppelingen en onderhoud')+'</p>'
    :items.length?(d.pending?`<p class="mut">Nog niet alles is opgezocht. Ververs straks voor meer.</p>`:'')+`<div class="grid">${items.map(i=>tile(i).replace(/<\/div>\s*$/,why(i)+'</div>')).join('')}</div>`
    :`<p class="mut">${d.seeds?'Niets gevonden dat je provider heeft. Geef meer titels een duim.':'Nog niets bekeken. Zoek een film of serie, open die en tik op 👍 of 👎 bij je naam.'}</p>`;
}
EXT.views.push({id:'aanbevolen',label:'Aanbevelingen',render});

// ---- Beheer: kijkers ----
async function manage(el){
  const {viewers}=await api('/api/viewers');
  if(S.view!=='kijkers')return;
  el.innerHTML=`
    <p class="mut">De namen bij “Wie vond het leuk?” in het venster van een titel en op de pagina Aanbevelingen. Uitzetten verbergt iemand; wat die persoon keek blijft bewaard.</p>
    <div class="card">${viewers.map(v=>`<div class="row vwm" style="align-items:center;margin:0;padding:8px 0;border-bottom:1px solid var(--line)">
      <label style="min-width:56px"><input type="checkbox" data-on="${v.id}" ${v.enabled?'checked':''}> Aan</label>
      <input data-name="${v.id}" value="${esc(v.name)}" maxlength="30" aria-label="Naam" style="width:160px">
      <label class="mut">Leeftijdsgrens <select data-age="${v.id}">${[0,6,9,12,14,16].map(a=>`<option value="${a}" ${v.max_age===a?'selected':''}>${a?'t/m '+a+' jaar':'geen'}</option>`).join('')}</select></label>
      <span class="mut" style="flex:1">${v.n} gekeken</span><button class="chip danger" data-rm="${v.id}" data-n="${esc(v.name)}">Verwijderen</button></div>`).join('')||'<p class="mut">Nog niemand.</p>'}
      <div class="row" style="margin-top:12px"><input id="vw-new" maxlength="30" placeholder="Nieuwe naam"><button id="vw-add">Toevoegen</button></div></div>`;
  const save=async p=>{const r=await p;if(r&&r.ok===false)toast(r.error);manage(el)};
  const add=()=>{const n=$('#vw-new').value.trim();if(n)save(post('/api/viewers',{name:n}))};
  $('#vw-add').onclick=add;$('#vw-new').onkeydown=e=>{if(e.key==='Enter')add()};
  el.querySelectorAll('[data-on]').forEach(c=>c.onchange=()=>save(post('/api/viewers/'+c.dataset.on,{enabled:c.checked})));
  el.querySelectorAll('[data-age]').forEach(s=>s.onchange=()=>save(post('/api/viewers/'+s.dataset.age,{max_age:+s.value})));
  el.querySelectorAll('[data-name]').forEach(i=>i.onchange=async()=>{const n=i.value.trim();if(!n)return;const r=await post('/api/viewers/'+i.dataset.name,{name:n});if(r&&r.ok===false){toast(r.error);manage(el)}else toast('Naam opgeslagen.')});
  el.querySelectorAll('[data-rm]').forEach(b=>b.onclick=()=>{sure('Kijker “'+b.dataset.n+'” verwijderen?','Wat deze persoon keek en de duimpjes verdwijnen.').then(ok=>ok&&save(api('/api/viewers/'+b.dataset.rm,{method:'DELETE'})))});
}
EXT.views.push({id:'kijkers',label:'Kijkers',render:manage});
})();

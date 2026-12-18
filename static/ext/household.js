// Huishouden: kinderprofielen (Instellingen + detailvenster) en tabblad Statistieken.
(function(){
const H={};
const num=n=>(+n||0).toLocaleString(LOC);
const MON=Array.from({length:12},(_,m)=>new Date(2000,m,1).toLocaleString(LOC,{month:'short'}).replace('.',''));

// ---- Instellingen ----
EXT.settings.push(async()=>{
  const d=await api('/api/household/settings');
  H.kids=d.profiles.filter(p=>p.max_age>0);
  // De leeftijdsgrens staat in de kaart van elk profiel (data-slot), de uitleg eronder.
  return `${d.profiles.map(p=>`<div data-slot="age" data-pid="${p.id}" class="bar"><label class="mut">Leeftijdsgrens <select data-hh-age="${p.id}">${d.ages.map(a=>`<option value="${a}" ${p.max_age===a?'selected':''}>${a?'t/m '+a+' jaar':'uit (geen beperking)'}</option>`).join('')}</select></label>
      ${p.max_age?`<span class="mut">${num(p.allowed)} vrijgegeven · ${num(p.unknown)} te beoordelen</span><button data-hh-rev="${p.id}">Te beoordelen titels</button>`:''}</div>`).join('')}
  <div class="card" data-sec="gezin" data-ord="3" id="hh-set"><h3>Kinderprofielen</h3>
    <p class="mut">Zet bij een profiel een leeftijdsgrens. Dan zie je daar alleen titels waarvan TMDB een leeftijdsclassificatie kent (Kijkwijzer NL, anders US) die daaronder valt.
    Titels zonder bekende classificatie blijven verborgen totdat je ze vrijgeeft. Categorieën met XXX of adult in de naam zijn altijd verborgen.</p>
    ${d.tmdb?`<p class="mut">TMDB-cache: ${num(d.cached)} titels opgehaald, waarvan ${num(d.rated)} met een leeftijd. Het ophalen loopt rustig op de achtergrond.</p>`
      :'<p class="err">Er is geen TMDB-sleutel ingesteld: classificaties en smaakprofielen kunnen niet worden opgehaald. In een kinderprofiel is dan alleen zichtbaar wat je handmatig vrijgeeft.</p>'}
    <div id="hh-review"></div></div>`;
});
EXT.bind.push(()=>{
  document.querySelectorAll('[data-hh-age]').forEach(s=>s.onchange=async()=>{
    await post('/api/household/age',{profile_id:+s.dataset.hhAge,age:+s.value});
    if($('#stabs'))vSet()});
  document.querySelectorAll('[data-hh-rev]').forEach(b=>b.onclick=()=>review(+b.dataset.hhRev));
});
async function review(pid){
  const el=$('#hh-review');if(!el)return;
  el.innerHTML='<p class="mut">laden…</p>';
  const d=await api('/api/household/review?profile='+pid+'&limit=60');
  el.innerHTML=d.items.length?`<p class="mut" style="margin-top:12px">De 60 nieuwste titels zonder bekende leeftijd. Vrijgeven maakt ze zichtbaar voor dit profiel.</p>
    <table>${d.items.map(i=>`<tr data-hh-row="${i.id}"><td><a href="#" data-hh-open="${i.id}" style="color:var(--acc)">${esc(i.name)}</a>
      <span class="mut">${[i.year,i.kind==='vod'?'film':'serie',i.cat].filter(Boolean).map(esc).join(' · ')}</span></td>
      <td class="mut">${esc(i.reason)}</td>
      <td><button data-hh-rel="${i.id}" data-k="${i.kind}" data-e="${esc(i.ext_id)}" data-p="${pid}">Vrijgeven</button></td></tr>`).join('')}</table>`
    :'<p class="okc" style="margin-top:12px">Niets meer te beoordelen.</p>';
}
document.addEventListener('click',async e=>{
  const o=e.target.closest('[data-hh-open]');
  if(o){e.preventDefault();openItem(o.dataset.hhOpen);return}
  const r=e.target.closest('[data-hh-rel]');
  if(r){await post('/api/household/allow',{profile_id:+r.dataset.p,kind:r.dataset.k,ext_id:r.dataset.e,allow:true});
    const row=r.closest('tr');if(row)row.remove();return}
  const a=e.target.closest('[data-hh-allow]');
  if(a){await post('/api/household/allow',{profile_id:+a.dataset.p,kind:a.dataset.k,ext_id:a.dataset.e,allow:a.dataset.hhAllow==='1'});openItem(a.dataset.id)}
});

// ---- Detailvenster ----
EXT.detail.push(d=>{
  const h=d.hh;if(!h||!h.kids||!h.kids.length)return '';
  const age=h.age!=null?`leeftijd ${h.age}${h.cert?' ('+esc(h.cert)+')':''}`:'leeftijd onbekend';
  return `<div class="mut" style="margin:6px 0">🧒 Kinderprofielen: ${age}`+h.kids.map(k=>{
    const state=k.adult?'verborgen (adult-categorie)':k.visible?(k.allowed?'vrijgegeven':'zichtbaar'):'verborgen';
    const btn=k.adult?'':(k.allowed?`<button class="chip" data-hh-allow="0" data-p="${k.pid}" data-k="${d.kind}" data-e="${esc(d.ext_id)}" data-id="${d.id}">intrekken</button>`
      :(!k.visible?`<button class="chip" data-hh-allow="1" data-p="${k.pid}" data-k="${d.kind}" data-e="${esc(d.ext_id)}" data-id="${d.id}">vrijgeven</button>`:''));
    return `<div>· ${esc(k.name)} (t/m ${k.max}): ${state} ${btn}</div>`}).join('')+'</div>';
});

// ---- Statistieken ----
function bars(rows,label,col){
  const mx=Math.max(1,...rows.map(r=>r.n));
  return rows.length?rows.map(r=>`<div style="display:flex;gap:8px;align-items:center;margin:3px 0"><span style="width:150px;font-size:13px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="${esc(label(r))}">${esc(label(r))}</span>
    <span style="flex:1;background:var(--line);border-radius:4px;height:12px"><span style="display:block;height:12px;border-radius:4px;background:${col||'var(--acc)'};width:${Math.max(2,r.n/mx*100)}%"></span></span>
    <span class="mut" style="width:44px;text-align:right">${num(r.n)}</span></div>`).join(''):'<p class="mut">Nog geen gegevens.</p>';
}
function monthChart(ms){
  const mx=Math.max(1,...ms.map(x=>x.n)),w=34,h=90;
  return `<svg role="img" aria-label="${esc('Kijken per maand: '+ms.map(x=>MON[+x.m.slice(5)-1]+' '+x.n).join(', '))}" viewBox="0 0 ${ms.length*w} ${h+30}" style="width:100%;max-width:560px;display:block">`+ms.map((x,i)=>{
    const bh=x.n/mx*h,mm=+x.m.slice(5)-1;
    return `<rect x="${i*w+5}" y="${h-bh+14}" width="${w-10}" height="${bh}" rx="3" fill="var(--acc)"><title>${x.m}: ${x.n}</title></rect>
      <text x="${i*w+w/2}" y="${h-bh+10}" font-size="12" text-anchor="middle" fill="var(--mut)">${x.n||''}</text>
      <text x="${i*w+w/2}" y="${h+27}" font-size="12" text-anchor="middle" fill="var(--mut)">${MON[mm]}</text>`}).join('')+'</svg>';
}
function growthChart(g){
  const pts=g.points;if(pts.length<2)return `<p class="mut">${esc(g.name)}: nog te weinig ophaalrondes voor een grafiek${pts.length?' ('+num(pts[0].vod+pts[0].series)+' titels)':''}.</p>`;
  const W=560,Hh=120,P=34,vals=pts.map(p=>p.vod+p.series),lo=Math.min(...vals),hi=Math.max(...vals),span=Math.max(1,hi-lo);
  const t0=pts[0].t,t1=pts[pts.length-1].t,xs=p=>P+(p.t-t0)/Math.max(1,t1-t0)*(W-P-8),ys=v=>8+(1-(v-lo)/span)*(Hh-16);
  const line=pts.map((p,i)=>(i?'L':'M')+xs(p).toFixed(1)+' '+ys(p.vod+p.series).toFixed(1)).join(' ');
  return `<div style="margin-bottom:10px"><b>${esc(g.name)}</b> <span class="mut">${num(vals[0])} → ${num(vals[vals.length-1])} titels (${vals[vals.length-1]-vals[0]>=0?'+':''}${num(vals[vals.length-1]-vals[0])})</span>
   <svg viewBox="0 0 ${W} ${Hh+16}" style="width:100%;max-width:${W}px;display:block"><path d="${line}" fill="none" stroke="var(--ok)" stroke-width="2"/>
   <text x="2" y="14" font-size="10" fill="var(--mut)">${num(hi)}</text><text x="2" y="${Hh-4}" font-size="10" fill="var(--mut)">${num(lo)}</text>
   <text x="${P}" y="${Hh+12}" font-size="10" fill="var(--mut)">${fmtDate(t0)}</text><text x="${W-8}" y="${Hh+12}" font-size="10" text-anchor="end" fill="var(--mut)">${fmtDate(t1)}</text></svg></div>`;
}
EXT.views.push({id:'statistieken',label:'Statistieken',async render(el){
  el.innerHTML='<p class="mut">laden…</p>';
  const d=await api('/api/household/stats');
  el.innerHTML=(d.genres_known?'':'<p class="mut">Genres verschijnen zodra TMDB-gegevens zijn opgehaald (TMDB-sleutel nodig).</p>')+
   d.profiles.map(p=>`<div class="card"><h3>👤 ${esc(p.name)} <span class="mut" style="font-weight:400">${num(p.total)} keer gekeken (12 maanden: ${num(p.months.reduce((a,m)=>a+m.n,0))})</span></h3>
     <h4 style="margin:8px 0 4px">Kijken per maand</h4>${monthChart(p.months)}
     <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:18px;margin-top:10px">
      <div><h4 style="margin:0 0 4px">Favoriete genres</h4>${bars(p.genres,r=>r.name)}</div>
      <div><h4 style="margin:0 0 4px">Favoriete talen</h4>${bars(p.langs,r=>r.name,'var(--warn)')}</div>
      <div><h4 style="margin:0 0 4px">Top-categorieën</h4>${bars(p.cats,r=>r.name,'var(--ok)')}</div>
     </div>
     <details style="margin-top:10px"><summary class="mut" style="cursor:pointer">Ongebruikte categorieën (${p.unused.length} grootste, nooit iets uit gekeken of op de lijst gezet)</summary>
      <table>${p.unused.map(u=>`<tr><td>${esc(u.name)}</td><td class="mut">${u.kind==='vod'?'films':'series'}</td><td class="mut">${num(u.n)} titels</td></tr>`).join('')||'<tr><td class="mut">Alles gebruikt of verborgen.</td></tr>'}</table></details></div>`).join('')+
   `<div class="card"><h3>Groei van het aanbod per abonnement</h3>${d.growth.map(growthChart).join('')||'<p class="mut">Nog geen abonnementen.</p>'}</div>`;
}});
})();

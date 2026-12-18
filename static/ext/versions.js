// Versies & kwaliteit: badges, versielijst in het detailvenster, TMDB-koppeling en instellingen per profiel.
(function(){
const VS={};
const q=(s,r)=>(r||document).querySelector(s);
const qa=(s,r)=>[...(r||document).querySelectorAll(s)];
const badge=(t,c)=>`<span class="lbl" ${c?`style="${c}"`:''}>${esc(t)}</span>`;
const badgesOf=i=>[i.quality?badge(i.quality,'color:var(--acc)'):'',i.lang_tag?badge(i.lang_tag):'',...(i.tags||[]).map(t=>badge(t))].join(' ');

// --- badges op de tegels ---
(function(){
  const t0=window.tile;
  if(typeof t0!=='function')return;
  window.tile=function(i){
    let h=t0(i);
    try{
      const b=[];
      if(i.quality)b.push(i.quality);
      if(i.versions>1)b.push(i.versions+' versies');else if(i.lang_tag&&i.lang_tag!=='NL')b.push(i.lang_tag);
      // Onder de titel in plaats van over de poster: daar staat alleen de status.
      if(b.length)h=h.replace(/(<div class="s">)([^<]*)/,(m,a,t)=>a+[t,...b.map(esc)].filter(Boolean).join(' · '));
    }catch(e){}
    return h;
  };
})();

// --- detailvenster ---
EXT.detail.push(d=>{
  setTimeout(()=>vsLoad(d),30);
  return `<div data-vs-root="${d.id}" style="margin:8px 0">
    <div>${badgesOf(d)}${d.versions>1?' '+badge(d.versions+' versies'):''}</div>
    <div id="vs-list" class="mut"></div>
    <div class="mut" style="margin-top:6px">TMDB: ${d.tmdb_id?`<a href="https://www.themoviedb.org/${d.kind==='series'?'tv':'movie'}/${encodeURIComponent(d.tmdb_id)}" target="_blank" rel="noopener noreferrer" referrerpolicy="no-referrer" title="Openen op themoviedb.org"><code>${esc(d.tmdb_id)}</code> ↗</a>`:'niet gekoppeld'}
      <button class="chip" data-vs-tm="${d.id}">${d.tmdb_id?'Wijzig':'Koppel'} TMDB-id</button></div>
    <div id="vs-tm"></div></div>`;
});
async function vsLoad(d,n){
  n=n||0;
  const box=q('#vs-list');
  if(!box){if(n<20)setTimeout(()=>vsLoad(d,n+1),50);return}
  if(!(d.versions>1))return;
  try{
    const r=await api('/api/versions/item/'+d.id);
    box.innerHTML='<b>Versies</b>'+r.versions.map(v=>`<div class="ep" ${v.current?'':`data-vs-open="${v.id}" data-kb tabindex="0" role="button" style="cursor:pointer"`}>
      <span style="flex:1">${esc(cleanName(v.name))}</span>${badgesOf(v)} ${v.best?badge('beste','color:var(--ok)'):''}
      <span class="mut">${esc(v.provider||'')}${v.cat?' · '+esc(v.cat):''}</span>${v.current?'<span class="mut">← deze</span>':''}</div>`).join('');
  }catch(e){}
}
function tmForm(id,kind,name){
  q('#vs-tm').innerHTML=`<div class="card" style="margin-top:8px">
    <div class="bar"><input id="vs-tmid" placeholder="TMDB-id of link (leeg = ontkoppelen)" style="min-width:230px">
    <button id="vs-tmsave" data-id="${id}">Opslaan</button><button id="vs-tmfind" data-id="${id}" data-kind="${kind}" data-name="${esc(name)}">Zoek op titel</button></div>
    <label class="mut"><input type="checkbox" id="vs-tmgrp" checked> ook op de andere versies van deze titel</label>
    <div id="vs-tmres" class="mut"></div></div>`;
}
document.addEventListener('click',async e=>{
  const t=e.target.closest('[data-vs-tm],[data-vs-open],#vs-tmsave,#vs-tmfind,[data-vs-pick]');
  if(!t)return;
  e.stopPropagation();
  if(t.dataset.vsTm){
    if(q('#vs-tm').innerHTML){q('#vs-tm').innerHTML='';return}
    const d=await api('/api/item/'+t.dataset.vsTm);tmForm(d.id,d.kind,d.name);return;
  }
  if(t.dataset.vsOpen){openItem(+t.dataset.vsOpen);return}
  if(t.dataset.vsPick){q('#vs-tmid').value=t.dataset.vsPick;q('#vs-tmsave').click();return}
  if(t.id==='vs-tmfind'){
    const r=await api('/api/versions/tmdb_search?kind='+t.dataset.kind+'&q='+encodeURIComponent(t.dataset.name));
    q('#vs-tmres').innerHTML=r.ok?(r.results.length?r.results.map(x=>`<div class="ep"><span style="flex:1">${esc(x.title)} <span class="mut">${esc(x.year)} · id ${x.id}${x.rating?' · ★ '+x.rating.toFixed(1):''}</span></span>
      <button class="chip" data-vs-pick="${x.id}">Kies</button></div>`).join(''):'Niets gevonden.'):`<span class="err">${esc(r.error||'zoeken mislukt')}</span>`;
    return;
  }
  if(t.id==='vs-tmsave'){
    const id=+t.dataset.id,v=q('#vs-tmid').value.trim();
    if(!v&&!await sure('TMDB-koppeling verwijderen?','De titel is daarna niet meer gekoppeld.','Verwijderen'))return;
    t.disabled=true;
    const r=await post('/api/versions/tmdb',{item_id:id,tmdb:v,group:q('#vs-tmgrp').checked});
    if(r.ok)openItem(id);else{t.disabled=false;q('#vs-tmres').innerHTML=`<span class="err">${esc(r.error||'mislukt')}</span>`}
  }
},true);

// --- instellingen ---
const CRIT={'lang,quality':'Eerst taal, dan kwaliteit','quality,lang':'Eerst kwaliteit, dan taal'};
EXT.settings.push(async()=>{
  const r=await api('/api/versions/prefs');
  VS.noise=r.noise;
  return `<div class="card" data-sec="aanbod" data-ord="4" data-adv><h3>Versies &amp; kwaliteit</h3>
    <p class="mut">${(r.stats.items||0).toLocaleString(LOC)} titels in ${(r.stats.groups||0).toLocaleString(LOC)} groepen; ${(r.stats.multi||0).toLocaleString(LOC)} titels hebben meer dan één versie.
    Met <b>Eén versie per titel</b> toont het profiel (en de tv) alleen de beste versie volgens de volgorde hieronder.</p>
    <div style="overflow-x:auto"><table class="stack">${r.profiles.map(p=>`<tr data-vs-p="${p.id}"><td>👤 ${esc(p.name)}</td>
      <td><label class="mut"><input type="checkbox" data-vs-one ${p.one?'checked':''}> Eén versie per titel</label></td>
      <td><select data-vs-crit>${Object.entries(CRIT).map(([k,n])=>`<option value="${k}" ${k===p.crit?'selected':''}>${n}</option>`).join('')}</select></td>
      <td><input data-vs-langs value="${esc(p.langs.join(', '))}" title="Voorkeursvolgorde taal" style="width:170px"></td>
      <td><input data-vs-quals value="${esc(p.quals.join(', '))}" title="Voorkeursvolgorde kwaliteit" style="width:190px"></td>
      <td><button data-vs-save>Opslaan</button> <span class="mut" data-vs-msg></span></td></tr>`).join('')}</table></div>
    <p class="mut">Talen: NL, MULTI, NL-SUB, EN (of een ander tweeletterig label). Kwaliteit: 4K, 1080P, 720P, HD, SD. Standaard: NL &gt; 4K &gt; 1080P.</p>
    <h3 style="margin-top:14px">Providerprefixen en ruiswoorden</h3>
    <p class="mut">Eén per regel. Deze woorden worden uit de titel gehaald voordat die bij TMDB wordt opgezocht en voordat dubbelen worden herkend (bv. <code>NF</code>, <code>AMZN</code>, <code>PRIME</code>).</p>
    <textarea id="vs-noise" rows="4" style="width:100%;max-width:420px;background:var(--card);color:var(--tx);border:1px solid var(--line);border-radius:8px;padding:8px">${esc(r.noise.join('\n'))}</textarea>
    <div class="bar"><button id="vs-nsave">Opslaan</button><button id="vs-nretry">Opslaan en TMDB opnieuw proberen</button><span id="vs-nmsg" class="mut"></span></div></div>`;
});
EXT.bind.push(()=>{
  qa('[data-vs-save]').forEach(b=>b.onclick=async()=>{
    const tr=b.closest('tr'),msg=q('[data-vs-msg]',tr);
    const r=await post('/api/versions/prefs',{profile_id:+tr.dataset.vsP,one:q('[data-vs-one]',tr).checked,crit:q('[data-vs-crit]',tr).value,
      langs:q('[data-vs-langs]',tr).value,quals:q('[data-vs-quals]',tr).value});
    msg.innerHTML=r.ok?'<span class="okc">opgeslagen</span>':'<span class="err">mislukt</span>';
  });
  const ns=async retry=>{
    const r=await post('/api/versions/noise',{noise:q('#vs-noise').value,retry:retry});
    q('#vs-nmsg').innerHTML=r.ok?`<span class="okc">opgeslagen (${r.count})${retry?` · ${r.retry} titels opnieuw in de wachtrij`:''}</span>`:'<span class="err">mislukt</span>';
  };
  const a=q('#vs-nsave'),b=q('#vs-nretry');
  if(a)a.onclick=()=>ns(false);
  if(b)b.onclick=()=>ns(true);
});
})();

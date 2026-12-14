(()=>{
// Seriesplus: badges (seriecontrole, filmreeksen), tabblad 'Volgen', trailerknop en overzicht in het detailvenster.
const st=document.createElement('style');
st.textContent=`.spb{display:inline-block;font-size:11px;font-weight:700;padding:2px 6px;border-radius:5px;margin:0 3px 3px 0;background:#2a3b52;color:#dbe7f5}
.spb.ok{background:#1f6b45;color:#fff}.spb.warn{background:#9a6a12;color:#fff}.spb.info{background:#2563a8;color:#fff}
.sp-box{margin:8px 0;padding:8px 10px;border:1px solid var(--line);border-radius:8px;font-size:13px}
.sp-box table{border-collapse:collapse;width:100%}.sp-box td{padding:2px 6px 2px 0}
.sp-have{color:#4caf7d}.sp-miss{color:#e0a43a}`;
document.head.appendChild(st);

const badges=l=>(l||[]).map(b=>`<span class="spb ${esc(b.k)}">${esc(b.t)}</span>`).join('');

// badges op de tegels: de bestaande tile() krijgt de extra labels erbij
if(typeof tile==='function'){
  const orig=tile;
  window.tile=function(i){
    const h=orig(i);
    if(!i.sp_badges||!i.sp_badges.length)return h;
    return h.replace('<div class="badge">','<div class="badge">'+badges(i.sp_badges));
  };
}

function trailerUrl(v){
  if(!v)return '';
  v=String(v);
  if(/^[\w-]{6,20}$/.test(v))return 'https://www.youtube.com/watch?v='+v;
  return /^https:\/\/(www\.)?(youtube\.com|youtu\.be)\//.test(v)?v:'';
}

EXT.detail.push(d=>{
  let h='';
  if(d.sp_badges&&d.sp_badges.length)h+=`<div>${badges(d.sp_badges)}</div>`;
  const sp=d.sp;
  if(sp&&sp.kind==='series'&&sp.rows&&sp.rows.length){
    h+=`<div class="sp-box"><b>Seriecontrole</b> <span class="mut">${esc(statusText(sp.status))}${sp.next_air?' · volgende aflevering '+esc(longDate(sp.next_air)):''}</span><table>`+
      sp.rows.map(r=>`<tr><td>Seizoen ${r.s}</td><td>${r.have}/${r.aired} afl.</td><td class="${r.miss?'sp-miss':'sp-have'}">${r.miss?'mist '+esc(r.miss):'compleet'}</td></tr>`).join('')+`</table></div>`;
  }
  if(sp&&sp.kind==='movie'&&sp.parts){
    h+=`<div class="sp-box"><b>Filmreeks: ${esc(sp.col)}</b><table>`+
      sp.parts.map(p=>`<tr><td>Deel ${p.pos}</td><td>${esc(p.title)}</td><td class="mut">${esc((p.date||'').slice(0,4))}</td>
      <td class="${p.have?'sp-have':(p.released?'sp-miss':'mut')}">${p.have?'bij provider':(p.released?'ontbreekt':'nog niet uit')}</td></tr>`).join('')+`</table></div>`;
  }
  const u=trailerUrl(d.info&&d.info.youtube_trailer);
  if(u)h+=`<div><a class="chip" href="${esc(u)}" target="_blank" rel="noopener noreferrer" style="text-decoration:none">Trailer</a></div>`;
  return h;
});

EXT.views.push({id:'volgen',label:'Volgen',async render(el){
  el.innerHTML='<p class="mut">laden…</p>';
  let d;
  try{d=await api('/api/seriesplus/follow')}catch(e){el.innerHTML='<p class="err">Kon de lijst niet laden.</p>';return}
  const rows=d.items||[];
  if(!rows.length){el.innerHTML='<p class="mut">Je volgt nog geen series. Zet een serie op Mijn lijst of Bezig.</p>';return}
  el.innerHTML=`<h3 style="margin:8px 0">Gevolgde series (${rows.length})</h3>`+(d.tmdb?'':'<p class="mut">Zonder TMDB-sleutel is er geen seriecontrole.</p>')+
   `<table class="stack" style="width:100%;border-collapse:collapse">`+rows.map(i=>`<tr class="sprow" data-id="${i.id}" style="cursor:pointer;border-bottom:1px solid var(--line)">
    <td style="padding:8px 6px"><b data-kb tabindex="0" role="button">${esc(cleanName(i.name))}</b><div class="mut">${[i.year,i.provider&&S.nprov>1?i.provider:'',statusText(i.tmdb_status)].filter(Boolean).map(esc).join(' · ')}</div></td>
    <td style="padding:8px 6px">${i.status==='bezig'?'Bezig':'Mijn lijst'}</td>
    <td style="padding:8px 6px">${i.seen_eps} gezien</td>
    <td style="padding:8px 6px">${i.sp_badges&&i.sp_badges.length?badges(i.sp_badges.slice(0,1)):i.upd?'<span class="spb info">nieuwe afl.</span>':''}${i.checked?'':'<span class="mut">nog niet gecontroleerd</span>'}</td>
    <td style="padding:8px 6px;text-align:right"><button class="chip" data-unf="${i.id}" title="Niet meer volgen (de serie blijft gewoon in je aanbod)">✕ Niet meer volgen</button></td></tr>`).join('')+`</table>`;
  el.querySelectorAll('.sprow').forEach(r=>r.onclick=()=>openItem(r.dataset.id));
  el.querySelectorAll('[data-unf]').forEach(b=>b.onclick=async e=>{e.stopPropagation();
    const it=rows.find(x=>String(x.id)===b.dataset.unf);if(!it)return;
    const mark=status=>post('/api/state',{kind:it.kind||'series',ext_id:it.ext_id,status}),redo=()=>{if(S.view==='volgen')EXT.views.find(v=>v.id==='volgen').render(el)};
    await mark(null);redo();toast(cleanName(it.name)+' niet meer gevolgd.',async()=>{await mark(it.status);redo()})});
}});
})();

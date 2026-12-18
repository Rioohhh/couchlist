// Genegeerde films en series: overzicht om ze weer terug te zetten.
(()=>{
const st={kind:'all',q:''};
EXT.views.push({id:'genegeerd',label:'Genegeerd',async render(el){
  el.innerHTML='<p class="mut">laden…</p>';
  const r=await api('/api/items?status=ignore&order=name&per=200&kind='+st.kind+'&q='+encodeURIComponent(st.q));
  const rows=r.items||[];
  el.innerHTML=`<h3 style="margin:8px 0">Genegeerd (${r.total||0})</h3>
    <p class="mut">Deze titels staan niet in je overzicht en niet in je tv-lijst. Zet ze terug om ze weer te tonen.</p>
    <div class="bar">${[['all','Alles'],['vod','Films'],['series','Series']].map(([k,n])=>`<button class="chip ${st.kind===k?'on':''}" data-gk="${k}">${n}</button>`).join('')}
    <input id="ig-q" placeholder="Zoeken…" value="${esc(st.q)}"><button id="ig-go">Zoeken</button>
    ${rows.length?'<button class="chip" id="ig-all">Alles terugzetten ('+rows.length+')</button>':''}</div>
    ${rows.length?`<table style="width:100%;border-collapse:collapse">${rows.map(i=>`<tr style="border-bottom:1px solid var(--line)">
      <td style="padding:6px"><a href="#" data-gi="${i.id}"><b>${esc(titleOf(i))}</b></a><div class="mut">${i.kind==='series'?'Serie':'Film'}${i.year?' · '+esc(i.year):''}${i.cat?' · '+esc(cleanCat(i.cat)):''}</div></td>
      <td style="text-align:right"><button class="chip" data-gu="${esc(i.kind)}|${esc(i.ext_id)}">↩ Terugzetten</button></td></tr>`).join('')}</table>`:'<p class="mut">Niets genegeerd.</p>'}
    ${(r.total||0)>rows.length?`<p class="mut">De eerste ${rows.length} van ${r.total} worden getoond; zoek om te verfijnen.</p>`:''}`;
  const redo=()=>EXT.views.find(v=>v.id==='genegeerd').render(el);
  el.querySelectorAll('[data-gk]').forEach(b=>b.onclick=()=>{st.kind=b.dataset.gk;redo()});
  const go=()=>{st.q=$('#ig-q').value.trim();redo()};
  $('#ig-go').onclick=go;$('#ig-q').onkeydown=e=>{if(e.key==='Enter')go()};
  el.querySelectorAll('[data-gi]').forEach(a=>a.onclick=e=>{e.preventDefault();openItem(a.dataset.gi)});
  el.querySelectorAll('[data-gu]').forEach(b=>b.onclick=async()=>{const[k,e]=b.dataset.gu.split('|');await post('/api/state',{kind:k,ext_id:e,status:null});redo();
    toast('Teruggezet, ook op de tv.',async()=>{await post('/api/state',{kind:k,ext_id:e,status:'ignore'});if(S.view==='genegeerd')redo()})});
  const all=$('#ig-all');if(all)all.onclick=async()=>{if(!await sure(`${rows.length} titels terugzetten?`,'Ze verschijnen weer in de lijsten en op de tv.','Terugzetten',false))return;
    for(const i of rows)await post('/api/state',{kind:i.kind,ext_id:i.ext_id,status:null});redo();
    toast(rows.length+' titels teruggezet.',async()=>{for(const i of rows)await post('/api/state',{kind:i.kind,ext_id:i.ext_id,status:'ignore'});if(S.view==='genegeerd')redo()})};
}});
})();

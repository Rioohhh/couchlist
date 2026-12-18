// Eigen playlists: titels toevoegen aan een lijst die als categorie op de tv verschijnt (per profiel).
(()=>{
let PL={lists:[],max:10};
const load=async()=>{try{PL=await api('/api/playlists')}catch(e){}};
// Slimme playlists: filter in plaats van losse titels
const smartForm=(f,pre)=>{f=f||{};return `<div class="card"><div class="bar">
  <label class="mut">Soort <select id="${pre}kind">${[['all','Films en series'],['vod','Alleen films'],['series','Alleen series']].map(([k,n])=>`<option value="${k}" ${(f.kind||'all')===k?'selected':''}>${n}</option>`).join('')}</select></label>
  <label class="mut">Zoekwoord <input id="${pre}q" value="${esc(f.q||'')}" placeholder="bv. dokter" style="width:140px"></label>
  <label class="mut">Categorie bevat <input id="${pre}cat" value="${esc(f.cat_like||'')}" placeholder="bv. documentaire" style="width:160px"></label>
  <label class="mut">Talen <input id="${pre}lang" value="${esc((f.lang||[]).join(', '))}" placeholder="NL, EN" style="width:100px"></label></div>
  <div class="bar"><label class="mut">Jaar van <input id="${pre}yf" value="${esc(f.year_from||'')}" style="width:80px"></label>
  <label class="mut">tot <input id="${pre}yt" value="${esc(f.year_to||'')}" style="width:80px"></label>
  <label class="mut">Min. beoordeling <input id="${pre}mr" value="${esc(f.min_rating||'')}" placeholder="bv. 7" style="width:70px"></label>
  <label class="mut">Nieuw binnen (dagen) <input id="${pre}days" value="${esc(f.days||'')}" style="width:70px"></label>
  <label class="mut">Sorteren <select id="${pre}ord">${[['rating','Beoordeling'],['new','Nieuwste'],['name','Naam'],['year','Jaar']].map(([k,n])=>`<option value="${k}" ${(f.order||'rating')===k?'selected':''}>${n}</option>`).join('')}</select></label>
  <label class="mut"><input type="checkbox" id="${pre}un" ${f.unseen?'checked':''}> alleen wat ik nog niet zag</label></div></div>`};
const readSmart=pre=>({kind:$('#'+pre+'kind').value,q:$('#'+pre+'q').value.trim(),cat_like:$('#'+pre+'cat').value.trim(),
  lang:$('#'+pre+'lang').value.split(/[ ,]+/).map(x=>x.trim().toUpperCase()).filter(Boolean),year_from:$('#'+pre+'yf').value.trim(),
  year_to:$('#'+pre+'yt').value.trim(),min_rating:$('#'+pre+'mr').value.trim(),days:$('#'+pre+'days').value.trim(),
  order:$('#'+pre+'ord').value,unseen:$('#'+pre+'un').checked});
const prevText=r=>['vod','series'].filter(k=>r[k]).map(k=>`${k==='vod'?'Films':'Series'}: ${r[k].n}${r[k].n?' — '+r[k].names.slice(0,4).map(esc).join(', ')+(r[k].n>4?'…':''):''}`).join('<br>')||'Niets gevonden met dit filter.';

load();
const orig=window.openItem;
window.openItem=async function(id){const was=!!$('#ov');await load();if(was&&!$('#ov'))return;return orig(id)};

// Keuzelijst met vinkjes: in welke lijsten zit deze titel (of zet de selectie erin).
const st=document.createElement('style');
st.textContent=`.plc{position:relative}button.plx{position:absolute;top:2px;right:2px;z-index:3;width:44px;height:44px;min-height:0;padding:8px;background:none;border:0;border-radius:50%}
.plx svg{width:28px;height:28px;display:block;fill:#000b;stroke:#fff;stroke-width:2;stroke-linecap:round}button.plx:hover svg{fill:#c23a3a}
.lm.more .lmbox{left:auto;right:0;min-width:200px}.lm.more .lmbox button{min-height:44px}.lm{position:relative}.lm>summary{list-style:none;cursor:pointer}.lm>summary::-webkit-details-marker{display:none}
.lmbox{position:absolute;left:0;top:calc(100% + 6px);z-index:40;display:flex;flex-direction:column;gap:2px;min-width:220px;max-width:calc(100vw - 24px);max-height:50vh;overflow:auto;padding:8px;background:var(--card);border:1px solid var(--acc);border-radius:10px;box-shadow:0 8px 24px #0009}
.lmbox label{display:flex;align-items:center;gap:10px;min-height:44px;white-space:nowrap;cursor:pointer}.lm.up .lmbox{top:auto;bottom:calc(100% + 6px)}
@media(max-width:700px){#selbar .lm{position:static}#selbar .lm .lmbox{left:12px;right:12px;min-width:0}.acts .lm .lmbox{top:auto;bottom:calc(100% + 10px)}.lm>summary{min-height:44px;display:flex;align-items:center}}`;
document.head.appendChild(st);
const manual=()=>PL.lists.filter(l=>!l.src&&!l.smart);
const inList=(l,k,e)=>(l.has||l.items).some(x=>x[0]===k&&x[1]===String(e));
const row=(key,name,on)=>`<label><input type="checkbox" data-lm="${key}" ${on?'checked':''}> ${esc(name)}</label>`;
const newBtn=()=>PL.lists.length<PL.max?'<button type="button" class="chip" data-lm-new>+ Nieuwe lijst…</button>':'';
let keepOpen=false;
window.listMenu=d=>{
  const want=d.status==='want'||(d.extra||[]).includes('want'),mine=manual().filter(l=>inList(l,d.kind,d.ext_id)),n=mine.length,open=keepOpen;keepOpen=false;
  return `<button class="chip ${want?'on':''}" data-st="want" aria-pressed="${want}" title="Sneltoets L">Mijn lijst</button><details class="lm" data-k="${esc(d.kind)}" data-e="${esc(d.ext_id)}" data-id="${d.id}" ${open?'open':''}><summary class="chip ${n?'on':''}">${n===1?'In “'+esc(mine[0].name)+'”':n?'In '+plural(n,'playlist','playlists'):'Playlists'} ▾</summary>
    <div class="lmbox">${manual().map(l=>row(l.id,l.name,inList(l,d.kind,d.ext_id))).join('')}${newBtn()}</div></details>`;
};
window.bulkListMenu=n=>`<details class="lm up" data-bulkmenu><summary class="chip">Aan lijst toevoegen ▾</summary>
  <div class="lmbox">${row('want','⭐ Mijn lijst')}${manual().map(l=>row(l.id,l.name)).join('')}<button type="button" class="chip on" data-lm-add ${n?'':'disabled'}>Toevoegen</button></div></details>`;

const done=async(id,key)=>{await load();if($('#ov')?.dataset.id!==String(id))return;keepOpen=true;await openItem(id);$(`#modal [data-lm="${key}"]`)?.focus({preventScroll:true})};
document.addEventListener('change',async e=>{
  const c=e.target.closest('[data-lm]');if(!c)return;
  const m=c.closest('.lm');if(!m||m.hasAttribute('data-bulkmenu'))return;
  const {k,e:ext,id}=m.dataset,key=c.dataset.lm,on=c.checked,name=key==='want'?'Mijn lijst':manual().find(l=>String(l.id)===key)?.name;
  c.disabled=true;
  if(key==='want')await setWant(k,ext,on);
  else{const r=await post('/api/playlists/'+key+'/item',{kind:k,ext_id:ext,on});if(r&&r.ok===false)toast(r.error||'De lijst is niet aangepast. Probeer het opnieuw.')}
  await done(id,key);
  toast(on?'Toegevoegd aan '+name+', ook op de tv.':'Uit '+name+' gehaald.');
});
document.addEventListener('click',async e=>{
  document.querySelectorAll('.lm[open]').forEach(m=>{if(!m.contains(e.target)&&!e.target.closest('dialog'))m.open=false});
  if(!e.target.closest('[data-lm-new]'))return;
  const m=e.target.closest('.lm'),{k,e:ext,id}=m.dataset;
  const name=await ask('Naam van de nieuwe playlist (bv. Kinderfilms)',{ok:'Aanmaken'});if(!name)return;
  const r=await post('/api/playlists',{name});
  if(!r.ok){toast(r.error||'Aanmaken mislukt.');return}
  await post('/api/playlists/'+r.id+'/item',{kind:k,ext_id:ext,on:true});
  await done(id,r.id);toast('Toegevoegd aan '+name+', ook op de tv.');
});
// Meerdere geselecteerde titels tegelijk in de aangevinkte lijsten.
window.bulkAddToLists=async(box,items)=>{
  const keys=[...box.querySelectorAll('[data-lm]:checked')].map(c=>c.dataset.lm);
  if(!keys.length){toast('Vink eerst een lijst aan.');return false}
  await load();
  const added=[];
  for(const key of keys){
    if(key==='want'){const cur=(await wantItems()).items,todo=items.filter(i=>!cur.some(x=>x.kind===i.kind&&String(x.ext_id)===String(i.ext_id)));
      if(todo.length){await bulkState({items:todo,op:'add',status:'want'});added.push(['want',todo])}}
    else{const l=manual().find(l=>String(l.id)===key);if(!l)continue;
      const todo=items.filter(i=>!inList(l,i.kind,i.ext_id));
      for(const i of todo)await post('/api/playlists/'+key+'/item',{kind:i.kind,ext_id:i.ext_id,on:true});
      if(todo.length)added.push([key,todo])}
  }
  await load();
  toast(plural(items.length,'titel','titels')+' toegevoegd aan '+plural(keys.length,'lijst','lijsten')+'.',added.length?async()=>{
    for(const [key,list] of added){if(key==='want')await bulkState({items:list,op:'remove',status:'want'});
      else for(const i of list)await post('/api/playlists/'+key+'/item',{kind:i.kind,ext_id:i.ext_id,on:false})}
    await load();await refreshGrid()}:null);
  return true;
};

// ⭐ Mijn lijst staat als vaste eerste lijst op deze pagina (de status 'want', dus ook de ster in het detailvenster)
const wantItems=async()=>{const r=await api('/api/items?kind=all&status=want&per=500&order=name');return {total:r.total,items:r.items||[]}};
const setWant=(k,e,on)=>post('/api/state/bulk',{items:[{kind:k,ext_id:e}],op:on?'add':'remove',status:'want'});
let wkind='all';

// Bewerkpagina
EXT.views.push({id:'playlists',label:'Playlists',async render(el){
  await load();
  const sel=window.__plSel&&PL.lists.find(l=>l.id===window.__plSel)?window.__plSel:'want';
  window.__plSel=sel;
  const want=await wantItems();
  const tabs=`<button class="chip ${sel==='want'?'on':''}" data-pls="want">Mijn lijst (${want.total})</button>`+PL.lists.map(l=>`<button class="chip ${l.id===sel?'on':''}" data-pls="${l.id}">${esc(l.name)}${l.smart?' (slim)':''}${l.smart?'':' ('+l.items.length+')'}</button>`).join('');
  let body='';
  const card=(i,rm)=>`<div class="plc"><a href="#" data-pli="${i.id}" style="display:block;color:inherit;text-decoration:none">
      <div class="poster">${i.poster?`<img loading="lazy" src="/img/${i.id}" alt="" onerror="this.remove()">`:''}<span>${esc(titleOf(i))}</span></div>
      <div class="t">${esc(titleOf(i))}</div><div class="s">${i.kind==='series'?'Serie':'Film'}${i.year?' · '+esc(i.year):''}</div></a>
      ${rm?`<button class="plx" data-plx="${esc(i.kind)}|${esc(i.ext_id)}" title="Uit de lijst halen" aria-label="${esc(titleOf(i))} uit de lijst halen"><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="10"/><path d="M8.5 8.5l7 7M15.5 8.5l-7 7"/></svg></button>`:''}</div>`;
  const addBox=`<h3 style="margin:16px 0 6px">Titel toevoegen</h3>
      <div class="bar"><input id="pl-q" placeholder="Zoek een serie of film…" style="min-width:260px">
      <select id="pl-k" aria-label="Soort"><option value="all">Alles</option><option value="series">Series</option><option value="vod">Films</option></select><button id="pl-go">Zoeken</button></div>
      <div id="pl-res" style="margin-top:8px"></div>`;
  if(sel==='want'){
    const shown=want.items.filter(i=>wkind==='all'||i.kind===wkind);
    body=`<p class="mut" style="margin:10px 0">Wat je bij een titel met de knop “Mijn lijst” markeert, komt hier. Op de tv is dit de categorie “★ Mijn lijst”.</p>
      <div class="bar">${[['all','Alles'],['vod','Films'],['series','Series']].map(([v,n])=>`<button class="chip ${wkind===v?'on':''}" data-wk="${v}">${n}</button>`).join('')}</div>
      ${shown.length?`<div class="grid">${shown.map(i=>card(i,true)).join('')}</div>`:'<p class="mut">Nog leeg. Zoek hieronder een titel, of tik bij een titel op “Mijn lijst”.</p>'}
      ${want.total>want.items.length?`<p class="mut">De eerste ${want.items.length} van ${want.total} titels.</p>`:''}${addBox}`;
  }else{
    const cur=PL.lists.find(l=>l.id===sel);
    const d=await api('/api/playlists/'+sel+'/items');
    const lk=!!cur.src;
    if(cur.smart){window.__smItems=d.items||[]}
    const cards=(d.items||[]).map(i=>card(i,!lk)).join('');
    if(cur.smart)body=`<div class="bar" style="margin:10px 0"><b>${esc(cur.name)}</b>
      <button class="chip" id="pl-ren">Hernoemen</button><button class="chip" id="pl-cp">Kopiëren naar profiel…</button><button class="chip danger" id="pl-del">Playlist verwijderen</button></div>
      <p class="mut">Een slimme playlist vult zichzelf: alles wat bij het filter past staat erin, ook nieuwe titels na een volgende ophaalronde.</p>
      ${smartForm(cur.smart,'se-')}<div class="bar"><button id="se-save">Filter opslaan</button><button class="chip" id="se-prev">Voorbeeld</button></div><p id="se-msg" class="mut"></p>
      <h3 style="margin:12px 0 6px">Nu in deze playlist (${(d.items||[]).length})</h3>
      <div class="grid">${(d.items||[]).slice(0,100).map(i=>card(i)).join('')}</div>`;
    else body=`<div class="bar" style="margin:10px 0"><b>${esc(cur.name)}</b><button class="chip" id="pl-cp">Kopiëren naar profiel…</button>
      <button class="chip" id="pl-ren">Hernoemen</button><button class="chip danger" id="pl-del">Playlist verwijderen</button>${lk?'<button class="chip" id="pl-sync">Nu bijwerken vanuit Trakt</button>':''}</div>
      ${lk?`<p class="mut">Gekoppeld aan Trakt: de inhoud volgt je Trakt-lijst en wordt elke 6 uur bijgewerkt. ${esc(cur.src_note||'Wordt opgehaald…')}${cur.src_ts?' · bijgewerkt '+fmtTime(cur.src_ts):''}</p>`:''}
      ${cards?`<div class="grid">${cards}</div>`:'<p class="mut">Nog leeg. Zoek hieronder een titel om toe te voegen.</p>'}
      ${lk?'':addBox}`;
  }
  el.innerHTML=`<p class="mut" style="margin:0 0 8px">Lijsten die als categorie op de tv staan.</p>
    <div class="bar">${tabs}</div><details class="pld" style="margin-bottom:10px"><summary class="chip">+ Nieuwe lijst ▾</summary><div class="bar" style="margin:8px 0 0"><input id="pl-nn" placeholder="Naam van de playlist" style="min-width:160px"><button id="pl-mk">Aanmaken</button>
    <button class="chip" id="pl-sm">Slimme playlist…</button><button class="chip" id="pl-tr">Trakt-lijst koppelen…</button></div></details><div id="pl-trbox"></div>${body}`;
  const redo=()=>EXT.views.find(v=>v.id==='playlists').render(el);
  el.querySelectorAll('[data-pls]').forEach(b=>b.onclick=()=>{window.__plSel=b.dataset.pls==='want'?'want':+b.dataset.pls;redo()});
  $('#pl-mk').onclick=async()=>{const n=$('#pl-nn').value.trim();if(!n){$('#pl-nn').focus();return toast('Geef de playlist eerst een naam.')}const r=await post('/api/playlists',{name:n});if(!r.ok)return toast(r.error||'De playlist is niet aangemaakt. Probeer het opnieuw.');window.__plSel=r.id;redo()};
  $('#pl-tr').onclick=async()=>{
    const box=$('#pl-trbox');box.innerHTML='<p class="mut">Trakt-lijsten ophalen…</p>';
    const r=await api('/api/trakt/lists');
    if(!r.ok){box.innerHTML=`<p class="err">${esc(r.error||'De Trakt-lijsten zijn niet opgehaald.')} Verbind dit profiel eerst: ${goSet('gezin','Profielen')}</p>`;return}
    box.innerHTML=`<div class="card"><div class="bar"><select id="pl-ts">${r.lists.map(l=>`<option value="${esc(l.id)}" data-n="${esc(l.name)}">${esc(l.name)}${l.count!=null?' ('+l.count+')':''}</option>`).join('')}</select>
      <input id="pl-tn" placeholder="Naam van de playlist op de tv"><button id="pl-tgo">Koppelen</button></div>
      <p class="mut">De lijst wordt een tv-playlist met de titels die je provider heeft. Wijzig de lijst op Trakt, dan volgt de playlist vanzelf.</p><p id="pl-tm" class="err"></p></div>`;
    const sync=()=>{const o=$('#pl-ts').selectedOptions[0];$('#pl-tn').value='Trakt: '+o.dataset.n};
    $('#pl-ts').onchange=sync;sync();
    $('#pl-tgo').onclick=async()=>{const rr=await post('/api/trakt/link',{list_id:$('#pl-ts').value,name:$('#pl-tn').value});
      if(!rr.ok){$('#pl-tm').textContent=rr.error||'Koppelen is niet gelukt. Controleer de Trakt-verbinding.';return}
      setTimeout(async()=>{await load();window.__plSel=Math.max(0,...PL.lists.map(l=>l.id))||'want';redo()},2500)};
  };
  $('#pl-sm').onclick=()=>{const box=$('#pl-trbox');
    box.innerHTML=`<div class="card"><h3>Nieuwe slimme playlist</h3><div class="bar"><input id="sn-name" placeholder="Naam, bv. Nederlandse docu's"></div>${smartForm({unseen:true},'sn-')}
      <div class="bar"><button id="sn-go">Aanmaken</button><button class="chip" id="sn-prev">Voorbeeld</button></div><p id="sn-msg" class="mut"></p></div>`;
    $('#sn-prev').onclick=async()=>{$('#sn-msg').innerHTML='Even kijken…';const r=await post('/api/playlists/preview',{smart:readSmart('sn-')});$('#sn-msg').innerHTML=prevText(r)};
    $('#sn-go').onclick=async()=>{const n=$('#sn-name').value.trim();if(!n){$('#sn-msg').textContent='Geef de playlist een naam.';return}
      const r=await post('/api/playlists',{name:n,smart:readSmart('sn-')});if(!r.ok){$('#sn-msg').textContent=r.error||'De playlist is niet aangemaakt. Controleer het filter.';return}window.__plSel=r.id;redo()}};
  el.querySelectorAll('[data-wk]').forEach(b=>b.onclick=()=>{wkind=b.dataset.wk;redo()});
  el.querySelectorAll('[data-pli]').forEach(a=>a.onclick=e=>{e.preventDefault();if(+a.dataset.pli)openItem(a.dataset.pli)});
  el.querySelectorAll('[data-plx]').forEach(b=>b.onclick=async()=>{const[k,e]=b.dataset.plx.split('|');
    if(sel==='want')await setWant(k,e,false);else await post('/api/playlists/'+sel+'/item',{kind:k,ext_id:e,on:false});redo();
    const from=sel;toast('Verwijderd uit de lijst.',async()=>{if(from==='want')await setWant(k,e,true);else await post('/api/playlists/'+from+'/item',{kind:k,ext_id:e,on:true});if(S.view==='playlists')redo()})});
  const search=async()=>{
    const q=$('#pl-q').value.trim();if(!q)return;
    const r=await api('/api/items?per=30&order=name&kind='+$('#pl-k').value+'&q='+encodeURIComponent(q));
    const have=new Set(sel==='want'?want.items.map(i=>i.kind+'|'+i.ext_id):PL.lists.find(l=>l.id===sel).items.map(x=>x[0]+'|'+x[1]));
    $('#pl-res').innerHTML=(r.items||[]).map(i=>`<div style="padding:4px 0;border-bottom:1px solid var(--line)"><button class="chip" data-pla="${esc(i.kind)}|${esc(i.ext_id)}" ${have.has(i.kind+'|'+i.ext_id)?'disabled':''}>${have.has(i.kind+'|'+i.ext_id)?'✓ erin':'Toevoegen'}</button> ${i.poster?`<img loading="lazy" src="/img/${i.id}" alt="" style="width:32px;height:48px;object-fit:cover;border-radius:4px;vertical-align:middle">`:''} ${esc(titleOf(i))} <span class="mut">${[i.kind==='series'?'Serie':'Film',i.year,i.quality,i.lang_tag,i.cat&&cleanCat(i.cat)].filter(Boolean).map(esc).join(' · ')}</span></div>`).join('')||'<p class="mut">Niets gevonden.</p>';
    $('#pl-res').querySelectorAll('[data-pla]').forEach(b=>b.onclick=async()=>{const[k,e]=b.dataset.pla.split('|');
      if(sel==='want')await setWant(k,e,true);else await post('/api/playlists/'+sel+'/item',{kind:k,ext_id:e,on:true});window.__plQ=q;await redo();$('#pl-q')?.focus({preventScroll:true})});
  };
  const sb=$('#pl-go');
  if(sb){sb.onclick=search;$('#pl-q').onkeydown=e=>{if(e.key==='Enter')search()};
    if(window.__plQ){$('#pl-q').value=window.__plQ;search();window.__plQ=''}}
  if(sel==='want')return;
  const cp=$('#pl-cp');if(cp)cp.onclick=async()=>{const others=(S.meta.profiles||[]).filter(p=>p.slug!==S.meta.profile.slug);
    if(!others.length){toast('Er is geen ander profiel.');return}
    const slug=await ask('Kopiëren naar welk profiel?',{options:others.map(p=>[p.slug,p.name]),ok:'Kopiëren'});if(!slug)return;
    const r=await post('/api/playlists/'+sel+'/copy',{slug});toast(r.ok?'Gekopieerd.':(r.error||'Kopiëren is niet gelukt. Misschien heeft dat profiel al 10 playlists.'))};
  const sv=$('#se-save');if(sv){sv.onclick=async()=>{await post('/api/playlists/'+sel,{smart:readSmart('se-')});redo()};
    $('#se-prev').onclick=async()=>{$('#se-msg').innerHTML='Even kijken…';const r=await post('/api/playlists/preview',{smart:readSmart('se-')});$('#se-msg').innerHTML=prevText(r)}}
  const sy=$('#pl-sync');if(sy)sy.onclick=async()=>{sy.textContent='Bezig…';await post('/api/trakt/lists/refresh',{});setTimeout(redo,4000)};
  $('#pl-ren').onclick=async()=>{const n=await ask('Nieuwe naam',{value:PL.lists.find(l=>l.id===sel).name});if(!n)return;await post('/api/playlists/'+sel,{name:n});redo()};
  $('#pl-del').onclick=async()=>{if(!await sure('Playlist “'+PL.lists.find(l=>l.id===sel).name+'” verwijderen?','De lijst verdwijnt ook van de tv. De titels zelf blijven bestaan.'))return;await api('/api/playlists/'+sel,{method:'DELETE'});window.__plSel=null;redo()};
}});
})();

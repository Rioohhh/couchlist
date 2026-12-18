// Meldingen, Home Assistant, back-up/export (features/notify.py)
(function(){
const CH=[['whatsapp','WhatsApp'],['telegram','Telegram-bot'],['ntfy','ntfy'],['webhook','Eigen webhook']];
const ST={pending:'wacht',approved:'goedgekeurd',available:'beschikbaar',rejected:'afgewezen'};
const fmtB=n=>n>1048576?(n/1048576).toFixed(1)+' MB':Math.round(n/1024)+' kB';
const hv=v=>v===null||v===undefined?'':v;

function chBox(p,ch,group){
  const t=p[ch]||{},err=t.err?`<span class="err">laatste fout: ${esc(t.err)}</span>`:'';
  let f='';
  if(ch==='whatsapp')f=`${t.url_set?'':'<p class="err">WhatsApp is nog niet ingesteld. Doe dat bij Meldingen, of kies een ander kanaal.</p>'}
    <div class="bar">${group?`<label class="mut">Sturen naar <select data-f="dest"><option value="own" ${p.dest==='own'?'selected':''}>eigen nummer</option><option value="group" ${p.dest==='group'?'selected':''}>groep: ${esc(group)}</option></select></label>`:''}
    <label class="mut">Eigen nummer <input data-f="phone" value="${esc(p.phone)}" placeholder="bv. 0612345678" inputmode="tel" style="width:150px"></label></div>`;
  if(ch==='telegram')f=`<div class="fld"><span class="mut">Bot-token ${t.token?'<b class="okc">ingesteld</b>':''}</span><input type="password" autocomplete="new-password" data-k="telegram.token" placeholder="${t.token?'ingesteld, leeg laten = ongewijzigd':'123456:ABC...'}"></div>
    <div class="fld"><span class="mut">Chat-id</span><input data-k="telegram.chat_id" value="${esc(t.chat_id||'')}" placeholder="bv. 123456789"></div>`;
  if(ch==='ntfy')f=`<div class="fld"><span class="mut">Server</span><input data-k="ntfy.server" value="${esc(t.server||'')}" placeholder="https://ntfy.sh"></div>
    <div class="fld"><span class="mut">Topic ${t.topic?'<b class="okc">ingesteld</b>':''}</span><input type="password" autocomplete="new-password" data-k="ntfy.topic" placeholder="${t.topic?'ingesteld, leeg laten = ongewijzigd':'geheime topicnaam'}"></div>
    <div class="fld"><span class="mut">Toegangstoken (optioneel) ${t.token?'<b class="okc">ingesteld</b>':''}</span><input type="password" autocomplete="new-password" data-k="ntfy.token" placeholder="${t.token?'ingesteld, leeg laten = ongewijzigd':''}"></div>`;
  if(ch==='webhook')f=`<div class="fld"><span class="mut">URL ${t.url?'<b class="okc">ingesteld</b>':''} (ontvangt JSON {text, profile})</span><input type="password" autocomplete="new-password" data-k="webhook.url" placeholder="${t.url?'ingesteld, leeg laten = ongewijzigd':'https://...'}"></div>`;
  return `<div data-ch="${ch}" style="display:${p.channel===ch?'block':'none'}">${f}
    <div class="bar"><button data-test="${ch}">Opslaan en testen</button>${ch!=='whatsapp'?`<button data-clr="${ch}">Instellingen wissen</button>`:''} <span data-tm="${ch}" class="mut"></span> ${err}</div></div>`;
}

async function build(){
  const c=await api('/api/notify/config');
  const s=c.settings;
  const hostUrl='http://'+location.host;
  const yaml=`rest:
  - resource: ${hostUrl}/api/ha/summary
    scan_interval: 900
    ${c.ha_token?`headers:
      X-Token: !secret couchlist_token
    `:''}sensor:
      - name: "IPTV nieuw vandaag"
        value_template: "{{ value_json.new_today.total }}"
        json_attributes:
          - new_today
          - counts
          - providers
          - lines
          - last_sync
          - profiles
      - name: "IPTV lijnen in gebruik"
        value_template: "{{ value_json.lines.in_use }}"
      - name: "IPTV abonnement verloopt over"
        value_template: "{{ (value_json.providers | map(attribute='days_left') | reject('none') | list | min) if (value_json.providers | map(attribute='days_left') | reject('none') | list) else none }}"
        unit_of_measurement: "dagen"`;
  const profCards=c.profiles.map(p=>`<div data-slot="notify" data-pid="${p.id}" data-pf="${p.id}">
    <div class="bar"><label class="mut"><input type="checkbox" data-f="digest" ${p.digest?'checked':''}> Dagelijkse samenvatting van nieuwe titels (na 8 uur)</label></div>
    <div class="bar"><label class="mut">Kanaal <select data-f="channel">${CH.map(([k,n])=>`<option value="${k}" ${p.channel===k?'selected':''}>${n}</option>`).join('')}</select></label>
    <label class="mut">Stille uren: van <input aria-label="Stil vanaf" data-f="qs" type="number" min="0" max="23" value="${hv(p.quiet_start)}" style="width:68px"> tot <input aria-label="Stil tot" data-f="qe" type="number" min="0" max="23" value="${hv(p.quiet_end)}" style="width:68px"> uur</label>
    <span class="mut">${p.queued?`${p.queued} bericht(en) wachten tot de stille uren voorbij zijn`:'leeg = altijd melden, bv. 23 tot 8'}</span></div>
    ${CH.map(([k])=>chBox(p,k,c.group_name)).join('')}
    <div class="bar"><button data-save>Opslaan</button> <span data-sm class="mut"></span></div>
    <p class="mut">Geheimen (token, topic, URL) worden na opslaan nooit meer getoond.</p></div>`).join('');
  const overview=`<div class="card" data-sec="meldingen" data-ord="3"><h3>Meldingen per profiel</h3><table class="stack">${c.profiles.map(p=>`<tr><td>👤 ${esc(p.name)}</td>
    <td>${esc(Object.fromEntries(CH)[p.channel])}${p.channel==='whatsapp'?(p.dest==='group'?' · groep '+esc(c.group_name):p.phone?' · '+esc(p.phone):' · <span class="err">geen nummer</span>'):''}</td>
    <td class="mut">${p.quiet_start!=null&&p.quiet_end!=null?`stil van ${p.quiet_start} tot ${p.quiet_end} uur`:'altijd melden'}</td>
    <td class="mut">${p.digest?'met dagelijkse samenvatting':'zonder dagelijkse samenvatting'}</td></tr>`).join('')}</table>
    <p class="mut">Iedereen krijgt berichten van de eigen zoeklijst en over een aflopend abonnement. Aanpassen doe je bij Profielen.</p>
    <p><button class="chip" data-stab="gezin">Naar Profielen</button></p></div>`;
  return `${profCards}${overview}
  <div class="card" data-sec="meldingen" data-ord="4"><h3>Wijzigingsmeldingen</h3>
    <p class="mut">Na elke ophaalronde vergeleken met de vorige. Per soort maximaal 1 melding per dag, naar het beheerprofiel hieronder.</p>
    <div class="bar"><label class="mut"><input type="checkbox" id="nt-en" ${s.enabled?'checked':''}> Aan</label>
    <label class="mut">Beheerprofiel <select id="nt-ad">${c.profiles.map(p=>`<option value="${p.id}" ${p.id===s.admin?'selected':''}>${esc(p.name)}</option>`).join('')}</select></label>
    <label class="mut">Verlies vanaf <input id="nt-tl" type="number" min="1" value="${s.thr_loss}" style="width:90px"> titels</label>
    <label class="mut">Categorie weg bij minstens <input id="nt-tc" type="number" min="1" value="${s.thr_cat}" style="width:80px"> titels</label>
    <label class="mut">Mislukt <input id="nt-tf" type="number" min="1" max="50" value="${s.thr_fail}" style="width:64px">x achter elkaar</label>
    <button id="nt-sv">Opslaan</button> <span id="nt-sm" class="mut"></span></div>
    ${c.log.length?`<table>${c.log.map(l=>`<tr><td class="mut" style="white-space:nowrap">${fmtTime(l.ts)}</td><td>${esc(l.text).replace(/\n/g,'<br>')}</td><td>${l.sent?'<span class="okc">verstuurd</span>':'<span class="err">niet verstuurd</span>'}</td></tr>`).join('')}</table>`:''}</div>
  <div class="card" data-sec="koppelingen" data-ord="2"><div class="bar"><h3 style="margin:0;flex:1">Home Assistant</h3><button class="sw ${c.ha_on?'on':''}" id="ha-on" title="Home Assistant aan/uit" aria-label="Home Assistant aan/uit"></button></div>
    ${c.ha_on?`<p class="mut">Samenvatting op <code>${esc(hostUrl)}/api/ha/summary</code>. Token: ${c.ha_token?'<b class="okc">ingesteld</b> (stuur mee als header X-Token)':'<b>geen</b> (iedereen in het netwerk kan lezen)'}.</p>
    <div class="bar"><button id="ha-gen">${c.ha_token?'Nieuw token maken':'Token maken'}</button>${c.ha_token?'<button id="ha-clr">Token verwijderen</button>':''} <span id="ha-tok"></span></div>
    <p class="mut">Voorbeeld voor <code>configuration.yaml</code>${c.ha_token?' (zet het token in <code>secrets.yaml</code> als <code>couchlist_token</code>)':''}:</p>
    <pre style="background:#0f1218;padding:10px;border-radius:8px;overflow:auto;font-size:12px">${esc(yaml)}</pre>`:'<p class="mut">Uit. Home Assistant kan niets opvragen.</p>'}</div>
  <div class="card" data-sec="koppelingen" data-ord="3"><h3>Back-up &amp; export</h3>
    <p class="mut">Elke nacht na 04:00 een consistente back-up (laatste 7). Een back-up bevat alles, ook de abonnementswachtwoorden: bewaar die veilig. De JSON-export bevat geen wachtwoorden of geheimen.</p>
    <div class="bar"><button id="bk-run">Nu back-up maken</button><a href="/api/backup/download"><button>⬇ Back-up downloaden</button></a>
    <a href="/api/export"><button>⬇ Export (JSON)</button></a>
    <label class="mut">Import (samenvoegen): <input type="file" id="im-f" accept=".json,application/json"></label> <span id="bk-m" class="mut"></span></div>
    ${c.backups.length?fold('backups',`${c.backups.length} back-ups · laatste ${fmtTime(Math.max(...c.backups.map(b=>b.ts)))}`,`<table>${c.backups.map(b=>`<tr><td>${esc(b.name)}</td><td class="mut">${fmtTime(b.ts)} · ${fmtB(b.size)}</td><td><a href="/api/backup/download?name=${encodeURIComponent(b.name)}">downloaden</a></td></tr>`).join('')}</table>`):'<p class="mut">Nog geen back-ups.</p>'}</div>`;
}

function collect(card){
  const q=s=>card.querySelector(s),d={channel:q('[data-f=channel]').value,quiet_start:q('[data-f=qs]').value,quiet_end:q('[data-f=qe]').value};
  if(q('[data-f=dest]'))d.dest=q('[data-f=dest]').value;
  card.querySelectorAll('[data-k]').forEach(i=>{const [a,b]=i.dataset.k.split('.');(d[a]=d[a]||{})[b]=i.value});
  return d;
}
async function saveCard(card){
  await post('/api/profiles/'+card.dataset.pf,{phone:card.querySelector('[data-f=phone]').value,digest:card.querySelector('[data-f=digest]').checked});
  return post('/api/notify/profile/'+card.dataset.pf,collect(card))}
async function reload(){if($('#stabs')){await loadMeta();vSet()}}

function bind(){
  if(!$('#ha-on'))return;
  $('#ha-on').onclick=async()=>{await post('/api/ha/switch',{on:!$('#ha-on').classList.contains('on')});reload()};
  document.querySelectorAll('[data-pf]').forEach(card=>{
    const sel=card.querySelector('[data-f=channel]');
    sel.onchange=()=>card.querySelectorAll('[data-ch]').forEach(b=>b.style.display=b.dataset.ch===sel.value?'block':'none');
    card.querySelector('[data-save]').onclick=async()=>{const m=card.querySelector('[data-sm]');try{await saveCard(card);m.innerHTML='<span class="okc">opgeslagen</span>';setTimeout(reload,600)}catch(e){m.innerHTML='<span class="err">opslaan mislukt</span>'}};
    card.querySelectorAll('[data-test]').forEach(b=>b.onclick=async()=>{const ch=b.dataset.test,m=card.querySelector(`[data-tm=${ch}]`);m.textContent='bezig…';
      try{await saveCard(card);const r=await post('/api/notify/test',{profile_id:+card.dataset.pf,channel:ch});m.innerHTML=r.ok?'<span class="okc">verstuurd</span>':'<span class="err">mislukt: '+esc(r.error||'')+'</span>'}catch(e){m.innerHTML='<span class="err">mislukt</span>'}});
    card.querySelectorAll('[data-clr]').forEach(b=>b.onclick=async()=>{await post('/api/notify/profile/'+card.dataset.pf,{[b.dataset.clr]:{clear:true}});reload()});
  });
  $('#nt-sv').onclick=async()=>{await post('/api/notify/settings',{enabled:$('#nt-en').checked,admin:+$('#nt-ad').value,thr_loss:+$('#nt-tl').value,thr_cat:+$('#nt-tc').value,thr_fail:+$('#nt-tf').value});$('#nt-sm').innerHTML='<span class="okc">opgeslagen</span>'};
  if($('#ha-gen'))$('#ha-gen').onclick=async()=>{const r=await post('/api/ha/token',{});$('#ha-tok').innerHTML=`Token (eenmalig zichtbaar): <code>${esc(r.token)}</code>`;};
  const hc=$('#ha-clr');if(hc)hc.onclick=async()=>{await post('/api/ha/token',{clear:true});reload()};
  $('#bk-run').onclick=async()=>{$('#bk-m').textContent='bezig…';await post('/api/backup/run',{});reload()};
  $('#im-f').onchange=async e=>{const f=e.target.files[0];if(!f)return;const m=$('#bk-m');
    try{const r=await post('/api/import',JSON.parse(await f.text()));m.innerHTML=r.ok?`<span class="okc">geïmporteerd: ${r.profielen} profielen, ${r.status} statussen, ${r.zoeklijst} zoekopdrachten, ${r.verborgen} verborgen categorieën</span>`:'<span class="err">'+esc(r.error||'mislukt')+'</span>'}catch(x){m.innerHTML='<span class="err">ongeldig bestand</span>'}};
}

EXT.settings.push(build);
EXT.bind.push(bind);
})();

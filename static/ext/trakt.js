// Trakt-koppeling per profiel (features/trakt.py)
(function(){
let timer=null;

function card(p){
  const q=p.queue,qs=[q.pending?`${q.pending} wachten`:'',q.wait?`${q.wait} wachten (titel zoeken op TMDB of serie nog niet geopend; wordt elk uur opnieuw geprobeerd)`:'',q.fail?`<span class="err">${q.fail} mislukt</span>`:'',q.skip?`${q.skip} overgeslagen`:''].filter(Boolean).join(' · ')||'leeg';
  let body;
  if(p.linked){
    body=`<p>${p.bad?`<b class="err">Verbinding verlopen</b>`:`<b class="okc">Verbonden</b> als <b>${esc(p.username||'onbekend')}</b>`}
      <span class="mut"> · laatste sync: ${p.last_sync?fmtTime(p.last_sync):'nog niet'}${p.syncing?' (bezig…)':''}</span></p>
      <p class="mut">Verzonden naar Trakt: ${p.sent} · Geïmporteerd: ${p.imported}${p.wl?` · Watchlist overgenomen: ${p.wl_n}`:''} · Wachtrij: ${qs}</p>
      ${p.err?`<p class="err">${esc(p.err)}</p>`:''}
      <div class="bar"><label class="mut"><input type="checkbox" data-t="send" ${p.send?'checked':''}> Gezien naar Trakt sturen</label>
      <label class="mut"><input type="checkbox" data-t="wl" ${p.wl?'checked':''}> Trakt-watchlist overnemen</label></div>
      <div class="bar"><button data-a="sync">Nu synchroniseren</button><button data-a="off">Ontkoppelen</button>${p.bad?'<button data-a="on">Opnieuw koppelen</button>':''} <span class="mut" data-m></span></div>`;
  }else if(p.device&&!p.device.err){
    body=`<p>Ga naar <a href="${esc(p.device.url)}" target="_blank" rel="noopener"><b>${esc(p.device.url.replace('https://',''))}</b></a> en voer deze code in:
      <b style="font-size:1.4em;letter-spacing:3px">${esc(p.device.user_code)}</b></p>
      <div class="bar"><button data-a="check">Controleren</button><button data-a="on">Nieuwe code</button> <span class="mut" data-m>Dit scherm controleert zelf elke paar seconden.</span></div>`;
  }else{
    body=`${p.device&&p.device.err?`<p class="err">${esc(p.device.err)}</p>`:''}<p class="mut">Niet verbonden.</p>
      <div class="bar"><button data-a="on">Verbinden met Trakt</button> <span class="mut" data-m></span></div>`;
  }
  return `<div data-slot="trakt" data-pid="${p.id}" data-tp="${p.id}">${body}</div>`;
}

async function build(){
  const c=await api('/api/trakt/config');
  const head=`<div class="card" data-sec="koppelingen" data-ord="1"><div class="bar"><h3 style="margin:0;flex:1">Trakt</h3><button class="sw ${c.on?'on':''}" id="tr-on" title="Trakt aan/uit" aria-label="Trakt aan/uit"></button></div>
    <p class="mut">Houd je kijkgeschiedenis gelijk met <a href="https://trakt.tv" target="_blank" rel="noopener">Trakt</a>: wat je hier kijkt of als gezien markeert gaat naar Trakt,
    en wat je op Trakt hebt gezien wordt hier overgenomen (elke 6 uur). Zonder TMDB-id van een titel gebeurt er niets met die titel.</p>`;
  window._trkPending=c.on&&c.profiles.some(p=>!p.linked&&p.device&&!p.device.err);
  if(!c.on)return head+'<p class="mut">Uit. Er wordt niets naar Trakt gestuurd of opgehaald.</p></div>';
  const steps=head+`<ol class="mut"><li>Maak een app op <a href="https://trakt.tv/oauth/applications" target="_blank" rel="noopener">trakt.tv/oauth/applications</a> met redirect-uri <code>urn:ietf:wg:oauth:2.0:oob</code>.</li>
    <li>Vul hieronder het Client-ID in (het Client-secret alleen als je app er een heeft; bij een PKCE-app laat je het leeg)${c.app_set?' (nu ingesteld; worden na opslaan nooit meer getoond)':''}.</li>
    <li>Koppel daarna elk profiel bij Profielen → Trakt.</li></ol>
    <div class="bar"><input type="password" autocomplete="new-password" id="tr-id" placeholder="${c.app_set?'Client-ID: ingesteld, leeg laten = ongewijzigd':'Client-ID'}" style="min-width:260px">
    <input type="password" autocomplete="new-password" id="tr-sec" placeholder="${c.app_set?'Client-secret: ingesteld, leeg laten = ongewijzigd':'Client-secret (leeg laten bij PKCE-app)'}" style="min-width:260px">
    <button id="tr-save">Opslaan</button>${c.app_set?'<button id="tr-clr">App wissen</button>':''} <span id="tr-m" class="mut"></span></div></div>`;
  const prof=c.app_set?c.profiles.map(card).join(''):'';
  const lg=c.log.length?`<div class="card" data-sec="koppelingen" data-ord="8"><h3>Trakt-logboek</h3>${fold('trakt',`${c.log.length} regels · laatste ${fmtTime(c.log[0].ts)}`,`<table>${c.log.map(l=>`<tr><td class="mut" style="white-space:nowrap">${fmtTime(l.ts)}</td><td>${esc(l.profile)}</td><td>${esc(l.text)}</td></tr>`).join('')}</table>`)}</div>`:'';
  return steps+prof+lg;
}

async function reload(){if($('#stabs'))vSet()}

function schedule(){
  clearTimeout(timer);
  if(!window._trkPending)return;
  timer=setTimeout(async()=>{
    if(S.view!=='set')return;
    let done=false;
    for(const c of document.querySelectorAll('[data-tp]')){try{const r=await post('/api/trakt/check',{profile_id:+c.dataset.tp});if(r.linked||r.err)done=true}catch(e){}}
    done?reload():schedule();
  },6000);
}

function bind(){
  const on=$('#tr-on');if(!on)return;
  on.onclick=async()=>{await post('/api/trakt/switch',{on:!on.classList.contains('on')});reload()};
  const sv=$('#tr-save');
  if(sv)sv.onclick=async()=>{const r=await post('/api/trakt/app',{client_id:$('#tr-id').value,client_secret:$('#tr-sec').value});
    $('#tr-m').innerHTML=r.ok?'<span class="okc">opgeslagen</span>':'<span class="err">Niet opgeslagen. Controleer het Client-ID.</span>';setTimeout(reload,500)};
  const cl=$('#tr-clr');if(cl)cl.onclick=async()=>{if(await sure('Trakt-app wissen?','Koppelingen werken dan niet meer.','Wissen')){await post('/api/trakt/app',{clear:true});reload()}};
  document.querySelectorAll('[data-tp]').forEach(c=>{
    const pid=+c.dataset.tp,m=c.querySelector('[data-m]');
    const say=h=>{if(m)m.innerHTML=h};
    c.querySelectorAll('[data-t]').forEach(i=>i.onchange=async()=>{await post('/api/trakt/profile',{profile_id:pid,[i.dataset.t]:i.checked});reload()});
    c.querySelectorAll('[data-a]').forEach(b=>b.onclick=async()=>{
      const a=b.dataset.a;say('bezig…');
      try{
        if(a==='on'){const r=await post('/api/trakt/connect',{profile_id:pid});if(!r.ok){say('<span class="err">'+esc(r.error||'Verbinden is niet gelukt. Controleer het Client-ID.')+'</span>');return}reload()}
        else if(a==='check'){const r=await post('/api/trakt/check',{profile_id:pid});if(!r.linked&&r.err)say('<span class="err">'+esc(r.err)+'</span>');else if(!r.linked)say('nog niet bevestigd op Trakt');else reload()}
        else if(a==='sync'){await post('/api/trakt/sync',{profile_id:pid});say('<span class="okc">gestart</span>');setTimeout(reload,4000)}
        else if(a==='off'){if(await sure('Trakt ontkoppelen?','De koppeling van dit profiel wordt verwijderd.','Ontkoppelen')){await post('/api/trakt/disconnect',{profile_id:pid});reload()}else say('')}
      }catch(e){say('<span class="err">Trakt is niet bereikbaar. Probeer het zo nog eens.</span>')}
    });
  });
  schedule();
}

EXT.settings.push(build);
EXT.bind.push(bind);
EXT.detail.push(d=>{
  if(!d||!d.tmdb_id||(d.kind!=='vod'&&d.kind!=='series'))return '';
  return `<div><a class="lbl" href="https://trakt.tv/search/tmdb/${encodeURIComponent(d.tmdb_id)}?id_type=${d.kind==='vod'?'movie':'show'}" target="_blank" rel="noopener">Op Trakt</a></div>`;
});
})();

// Eerste installatie: een paar stappen, daarna één aanroep naar /api/setup. Alleen zichtbaar bij een verse database.
window.runSetup=async()=>{
  let info;
  try{info=await fetch('/api/setup').then(r=>r.json())}catch(e){return false}
  if(!info.needed)return false;
  const $=s=>document.querySelector(s);
  const esc=s=>String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
  const post=(u,d)=>fetch(u,{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify(d)})
    .then(r=>r.json()).catch(()=>({ok:false,error:'De server gaf geen antwoord. Probeer het opnieuw.'}));
  const v={provider_name:'',url:'',user:'',pass:'',max_lines:1,name:'',tv_pass:info.tv_pass,require_code:false,tmdb:''};
  const box=document.createElement('main');box.id='setup';
  // De rest van de pagina verbergen in plaats van weghalen: andere scripts verwachten die elementen.
  [...document.body.children].forEach(e=>e.style.setProperty('display','none','important'));
  document.body.style.padding='0';document.body.append(box);
  const fld=(k,label,attr='')=>`<label class="fld">${label}<input data-k="${k}" value="${esc(v[k])}" ${attr}></label>`;
  const STEPS=[
    ['Welkom',()=>`<p>In vier stappen stel je de tracker in. Je hebt de gegevens van je IPTV-abonnement nodig (Xtream: server, gebruikersnaam en wachtwoord).</p>
      <label class="fld">Taal<select id="su-lang">${Object.entries(I18N.LANGS).map(([k,n])=>`<option value="${k}" ${k===I18N.lang?'selected':''}>${n}</option>`).join('')}</select></label>`],
    ['Abonnement',()=>`${fld('provider_name','Naam (mag leeg)')}${fld('url','Server-URL','placeholder="http://host:poort"')}
      ${fld('user','Gebruikersnaam','autocomplete="off"')}${fld('pass','Wachtwoord','type="password" autocomplete="new-password"')}
      ${fld('max_lines','Max. gelijktijdige lijnen','type="number" min="1" max="20"')}
      <p class="mut">De tracker houdt nooit een stream open en haalt de lijst alleen op als er een lijn vrij is.</p>
      <p><button type="button" class="chip" id="su-test">Verbinding testen</button></p>`,
      ()=>v.url&&v.user&&v.pass?'':'Vul server, gebruikersnaam en wachtwoord in.'],
    ['Profiel en beveiliging',()=>`${fld('name','Naam van het eerste profiel','placeholder="bv. Woonkamer" maxlength="30"')}
      ${fld('tv_pass','Wachtwoord voor de tv-app',info.tv_pass_fixed?'disabled':'maxlength="32"')}
      <label class="mut" style="display:flex;gap:8px;align-items:center;margin:8px 0"><input type="checkbox" data-k="require_code" ${v.require_code?'checked':''} style="width:auto;margin:0;flex:none"> Toegangscode verplicht voor de webpagina</label>
      <p class="mut">Zonder code kan iedereen op je netwerk de instellingen aanpassen. Zet de tracker nooit open op internet.</p>`,
      ()=>!v.name?'Geef het profiel een naam.':/^[A-Za-z0-9]{4,32}$/.test(v.tv_pass)||info.tv_pass_fixed?'':'Het tv-wachtwoord heeft 4 tot 32 letters of cijfers.'],
    ['Posters en beoordelingen (mag je overslaan)',()=>`<p class="mut">Met een gratis TMDB-sleutel vult de tracker jaar, poster en beoordeling aan, en werken aanbevelingen en leeftijdsgrenzen. Aanvragen kan op themoviedb.org bij Settings → API. Meldingen stel je later in bij Instellingen.</p>
      ${fld('tmdb','TMDB-token of -sleutel','type="password" autocomplete="off"')}`]];
  let step=0;
  const draw=()=>{
    const [title,body]=STEPS[step],last=step===STEPS.length-1;
    box.innerHTML=`<form class="login" novalidate><p class="mut">Stap ${step+1} van ${STEPS.length}</p><h1 style="font-size:22px;margin:0 0 10px">${title}</h1>${body()}
      <p id="su-msg" role="status"></p><div class="row">${step?'<button type="button" id="su-back">Terug</button>':''}<span class="sp"></span>
      <button id="su-next" style="background:var(--acc);color:#04111f;font-weight:600">${last?'Installeren':'Volgende'}</button></div></form>`;
    const msg=(t,c='err')=>{const m=$('#su-msg');m.className=c;m.textContent=t};
    const read=()=>box.querySelectorAll('[data-k]').forEach(i=>v[i.dataset.k]=i.type==='checkbox'?i.checked:i.dataset.k==='pass'?i.value:i.value.trim());
    const lang=$('#su-lang');if(lang)lang.onchange=()=>I18N.set(lang.value);
    const back=$('#su-back');if(back)back.onclick=()=>{read();step--;draw()};
    const test=$('#su-test');if(test)test.onclick=async()=>{read();const e=STEPS[step][2]();if(e)return msg(e);
      test.disabled=true;msg('testen…','mut');const r=await post('/api/providers/test',{url:v.url,user:v.user,pass:v.pass});test.disabled=false;
      r.ok?msg('Verbinding ok','okc'):msg(r.error||'mislukt')};
    box.querySelector('form').onsubmit=async ev=>{ev.preventDefault();read();
      const e=STEPS[step][2]?.();if(e)return msg(e);
      if(!last){step++;draw();return}
      $('#su-next').disabled=true;msg('Bezig met installeren…','mut');
      const r=await post('/api/setup',{...v,lang:(window.I18N||{}).lang});
      if(!r.ok){$('#su-next').disabled=false;return msg(r.error||'Installeren mislukt.')}
      let tmdbErr='';
      if(v.tmdb){const t=await post('/api/tmdb',v.tmdb.length>40?{token:v.tmdb}:{key:v.tmdb});if(!t.ok)tmdbErr=t.error||'De TMDB-sleutel is niet opgeslagen.'}
      done(r,tmdbErr)};
    box.querySelector('input,select')?.focus();
  };
  const done=(r,tmdbErr)=>{
    box.innerHTML=`<div class="login"><h1 style="font-size:22px;margin:0 0 10px">Klaar</h1>
      <p>Voeg in je tv-app een playlist toe → <b>Xtream Codes</b>:</p>
      <p>Server <code>http://${esc(r.host)}</code><br>Gebruikersnaam <code>${esc(r.user)}</code><br>Wachtwoord <code>${esc(r.tv_pass)}</code></p>
      ${r.code?`<p>Je toegangscode voor andere apparaten (bewaar hem):<br><code style="word-break:break-all">${esc(r.code)}</code></p>`:''}
      ${tmdbErr?`<p class="err">${esc(tmdbErr)}</p>`:''}
      <p class="mut">De eerste keer ophalen kan enkele minuten duren. Deze gegevens vind je later bij Instellingen → Mijn apparaat.</p>
      <button id="su-open" style="width:100%">Naar de tracker</button></div>`;
    $('#su-open').onclick=()=>{location.hash='';location.reload()};
  };
  draw();
  return true;
};

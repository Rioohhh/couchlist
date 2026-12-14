// WhatsApp-koppeling (Evolution API of eigen webhook) en de gezamenlijke groep
(function(){
EXT.settings.push(async()=>{
  const C=await api('/api/wa/config');
  const opt=(v,n)=>`<option value="${v}" ${C.mode===v?'selected':''}>${n}</option>`;
  const group=C.group_id?`<p>Gezamenlijke groep: <b>${esc(C.group_name||'(naam onbekend)')}</b> <code class="mut">${esc(C.group_id)}</code></p>`
    :'<p class="mut">Geen gezamenlijke groep. Iedereen krijgt berichten op het eigen nummer.</p>';
  return `<div class="card" data-sec="meldingen" data-ord="1"><h3>WhatsApp-koppeling</h3>
    <p class="mut">${C.ready?'<b class="okc">Ingesteld.</b>':'<b>Nog niet ingesteld.</b>'} Alleen nodig als iemand meldingen via WhatsApp wil. Telegram en ntfy werken zonder deze stap: kies ze bij Profielen → Meldingen.</p>
    <div class="bar"><label class="mut">Koppelen via <select id="wa-mode">${opt('evolution','Evolution API')}${opt('webhook','Eigen webhook (bv. n8n)')}${opt('off','Niet gebruiken')}</select></label></div>
    <div data-wa="evolution"><p class="mut">Je hebt een eigen Evolution API nodig met een instance waarin je WhatsApp gekoppeld is.</p>
      <label class="fld">Adres van Evolution API<input id="wa-url" value="${esc(C.url)}" placeholder="http://192.168.1.10:8080"></label>
      <label class="fld">Naam van de instance<input id="wa-inst" value="${esc(C.instance)}" placeholder="bv. thuis"></label>
      <label class="fld">API-sleutel<input id="wa-key" type="password" autocomplete="new-password" placeholder="${C.key_set?'ingesteld, leeg laten = ongewijzigd':'apikey van de instance'}"></label></div>
    <div data-wa="webhook"><p class="mut">De tracker stuurt <code>{"to": "nummer of groep", "text": "bericht"}</code> naar jouw adres. Jouw webhook verstuurt het bericht.</p>
      <label class="fld">Webhook-adres<input id="wa-hook" type="password" autocomplete="new-password" placeholder="${C.webhook_set?'ingesteld'+(C.webhook_env?' op de server':'')+', leeg laten = ongewijzigd':'https://…'}"></label></div>
    <div class="bar"><button id="wa-save">Opslaan</button><span id="wa-msg" class="mut"></span></div>
    <div data-wa="evolution webhook"><div class="bar"><input id="wa-num" placeholder="Nummer voor een test" inputmode="tel" style="width:180px"><button id="wa-test">Testbericht</button></div></div></div>
  <div class="card" data-sec="meldingen" data-ord="2"><h3>WhatsApp-groep</h3>
    <p class="mut">Optioneel. Met een groep kiest elk profiel bij Profielen → Meldingen: eigen nummer of de groep.</p>${group}
    <div data-wa="evolution"><div class="bar"><button id="ag-load">Groepen ophalen</button><select id="ag-sel" hidden aria-label="Groep"></select><button id="ag-pick" hidden>Deze groep gebruiken</button></div></div>
    <div data-wa="webhook"><div class="bar"><input id="ag-name" placeholder="Naam van de groep (voor jezelf)" style="min-width:220px"><input id="ag-in" placeholder="Groepscode, bv. 1203…@g.us" style="min-width:260px"><button id="ag-save">Opslaan</button></div></div>
    <div class="bar">${C.group_id?'<button id="ag-test">Testbericht naar groep</button><button id="ag-clr">Groep niet meer gebruiken</button>':''}<span id="ag-msg" class="mut"></span></div></div>`;
});
EXT.bind.push(()=>{
  const mode=$('#wa-mode');if(!mode)return;
  const show=()=>document.querySelectorAll('[data-wa]').forEach(x=>x.hidden=!x.dataset.wa.split(' ').includes(mode.value));
  mode.onchange=show;show();
  const say=(id,t)=>{const e=$(id);if(e)e.textContent=t};
  const sent=(id,r)=>say(id,r.ok?'Testbericht verstuurd.':'Versturen mislukt: '+(r.error||'onbekend'));
  $('#wa-save').onclick=async()=>{const r=await post('/api/wa/config',{mode:mode.value,url:$('#wa-url').value,instance:$('#wa-inst').value,key:$('#wa-key').value,webhook:$('#wa-hook').value});
    if(!r.ok)return say('#wa-msg',r.error||'Opslaan mislukt');toast('Opgeslagen.');vSet()};
  $('#wa-test').onclick=async()=>{say('#wa-msg','bezig…');sent('#wa-msg',await post('/api/wa/test',{phone:$('#wa-num').value}))};
  const setGroup=async(id,name)=>{await post('/api/alerts',{group:id,name});toast(id?'Groep opgeslagen.':'Groep wordt niet meer gebruikt.');vSet()};
  $('#ag-load').onclick=async()=>{say('#ag-msg','Groepen ophalen…');const r=await api('/api/wa/groups');
    if(!r.ok)return say('#ag-msg',r.error||'Ophalen mislukt');
    say('#ag-msg',r.groups.length?'':'Geen groepen gevonden.');
    const s=$('#ag-sel');s.innerHTML=r.groups.map(g=>`<option value="${esc(g.id)}">${esc(g.name)}</option>`).join('');s.hidden=$('#ag-pick').hidden=!r.groups.length};
  $('#ag-pick').onclick=()=>{const s=$('#ag-sel');setGroup(s.value,s.selectedOptions[0].textContent)};
  $('#ag-save').onclick=()=>{const v=$('#ag-in').value.trim();if(!/@g\.us$/.test(v))return say('#ag-msg','Een groepscode eindigt op @g.us');setGroup(v,$('#ag-name').value)};
  const t=$('#ag-test');if(t)t.onclick=async()=>sent('#ag-msg',await post('/api/wa/test',{group:true}));
  const c=$('#ag-clr');if(c)c.onclick=()=>setGroup('','');
});
})();

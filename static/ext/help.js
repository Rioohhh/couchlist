// Uitleg: helppagina, ? bij elk blok. De helppagina springt naar de pagina waar je vandaan komt. Teksten staan bovenaan, los van de code (handig voor vertalen).
(()=>{
const HELP={
 pages:{
  nieuw:{t:'Aanbod',b:['Films en series van je provider, nieuwste eerst. Met “Toegevoegd” kies je Altijd, Vandaag (sinds middernacht), 7 of 30 dagen. Zoeken kijkt altijd in het hele aanbod.','Tik op een titel voor details. Met Gezien, Mijn lijst, Bezig en Negeer markeer je wat je ermee wilt. Genegeerde titels verdwijnen uit de lijst.','De taalknoppen onder het zoekveld filteren op taal van de categorie (NL, EN, …). Met "gezien verbergen" zie je alleen wat nog nieuw voor je is.','Met Selecteren kies je meerdere titels en markeer je ze in één keer.']},
  vod:{t:'Films',b:['Het hele filmaanbod. Zoek op titel, filter op jaar, categorie, taal of status, en sorteer op nieuwste, naam, beoordeling of jaar.','Staat dezelfde film er meerdere keren in (4K, HD, andere taal), dan zie je er één (als “Eén versie per titel” aan staat); de status geldt voor alle versies.','Selecteren: tik op de tegels die je wilt en kies daarna onderin een actie voor allemaal tegelijk.']},
  series:{t:'Series',b:['Het hele serieaanbod, met dezelfde filters als bij Films.','Open een serie om per aflevering te markeren wat je zag. Zet je de hele serie op Gezien, dan gaan alle afleveringen mee. Bezig en Mijn lijst tellen als "volgen": die series komen in Verder kijken en Nieuwe afleveringen.']},
  verder:{t:'Verder kijken',b:['Verder kijken laat zien waar je gebleven bent. Met Wissen haal je een titel eruit en vergeet de tracker dat je hem keek; hij telt niet meer mee en komt terug als je hem later weer kijkt. Onder Nieuwe afleveringen staat wanneer er nieuwe afleveringen komen en welke series je volgt.','Per serie waar je mee bezig bent: de volgende aflevering die je nog niet zag, met een voortgangsbalk.','Tik op Deze aflevering gezien als je hem hebt gekeken; de volgende komt dan automatisch naar boven.','Een serie verschijnt hier zodra je een aflevering als gezien markeert of de serie op Bezig zet. Afleveringen die de tracker nog niet kent verschijnen nadat je de serie één keer opent.']},
  agenda:{t:'Nieuwe afleveringen',b:['Wanneer er nieuwe afleveringen komen van de series die je volgt (Mijn lijst of Bezig), de komende vier maanden. Onderaan staat wat de laatste drie weken is uitgekomen.','Onder Alle gevolgde series staat elke serie die je volgt, ook de afgelopen, met hoeveel je zag en wat de provider mist. Met Niet meer volgen haal je de markering weg; de serie blijft gewoon in het aanbod.','De data komt van TMDB, dus je hebt een TMDB-sleutel nodig (Instellingen → Koppelingen en onderhoud). Niet elke serie heeft een bekende datum.']},
  aanbevolen:{t:'Aanbevelingen',b:['Suggesties uit wat je provider heeft. Kies voor welke kijkers je zoekt, of neem de tv-lijst van het profiel als basis.','Duimpjes geef je bij een titel onder “Wie vond het leuk?”.']},
  kijkers:{t:'Kijkers',b:['De namen van de mensen in huis. Ze verschijnen bij een titel en bij Aanbevelingen.']},
  watch:{t:'Zoeklijst',b:['Zet hier een titel die je zoekt maar nog niet is toegevoegd. Zodra hij bij een volgende ophaalronde verschijnt, krijg je een bericht (WhatsApp of een ander kanaal dat je in Instellingen koppelde).','Wat er al is geeft geen melding; dat zie je meteen onder je zoekopdracht. Gezien, genegeerde en verborgen titels tellen niet mee.']},
  cats:{t:'Categorieën',b:['Hier bepaal je welke categorieën van de provider je ziet, per profiel. Verborgen categorieën verdwijnen uit de tracker én uit je tv-app.','Met de taalvolgorde (▲▼) bepaal je in welke volgorde de talen in je tv-app staan. Films en series kunnen een eigen volgorde hebben.']},
  playlists:{t:'Playlists',b:['Vooraan staat Mijn lijst, op de tv de categorie ★ Mijn lijst. Bij een titel zet je hem met “Mijn lijst” op die lijst; met “Playlists ▾” kies je in welke playlists hij staat.','Maak eigen lijsten die in je tv-app als aparte categorie verschijnen, bijvoorbeeld "Bo" voor kinderseries.','Gewone playlist: je kiest zelf de titels. Slimme playlist: je stelt een filter in (taal, jaar, beoordeling, categorie, zoekwoord) en de lijst vult zichzelf, ook met nieuwe titels. Trakt-lijst: volgt een lijst of je watchlist op Trakt.','Per profiel maximaal 10 playlists. Met "Kopiëren naar profiel" deel je een lijst met een ander profiel.']},
  overzicht:{t:'Mijn kijkgedrag',b:['Jouw kijkgedrag: hoeveel je zag, per maand, en uit welke categorieën. Daaronder staan titels op je lijst, in Bezig of in een playlist die de provider niet meer heeft.']},
  genegeerd:{t:'Genegeerd',b:['Titels die je met Negeer hebt verborgen. Ze staan niet in de lijsten en niet in je tv-app. Met Terugzetten staat een titel er weer in.']},
  gids:{t:'Gids (live-tv)',b:['De tv-gids van de live-kanalen van je provider: wat er nu en straks draait per kanaal. Favorieten kies je met ★.','Live-tv staat per abonnement standaard uit. Zet het aan bij Instellingen → Abonnementen.','Bij Lijsten & kanalen klik je door naar de losse kanalen van een lijst. Daar zet je kanalen aan of uit en geef je ze met ✎ een eigen naam; ↩ zet de originele naam terug. Dit geldt per profiel, ook in je tv-app.']},
  set:{t:'Instellingen',b:['Vijf tabbladen: Mijn apparaat (tv koppelen, taal, toegang), Profielen (per profiel: weergave, leeftijd, meldingen, Trakt), Abonnementen (abonnementen, versies, live-tv), Meldingen (WhatsApp koppelen en overzicht) en Koppelingen en onderhoud (TMDB, Trakt, Home Assistant, back-up en export, logboeken).','Achter de meeste blokken staat een ? met uitleg.']},
  help:{t:'Help',b:[]}
 },
 cards:[
  {m:['Menu'],t:'Het menu',b:['Het menu heeft vier onderdelen: Ontdekken, Mijn kijken, Gids en Beheer. De pagina’s daarbinnen kies je bovenaan. Op Beheer kun je een pincode zetten (Instellingen → Mijn apparaat). Met de punaise zet je het menu vast; op de telefoon staan de onderdelen onderin.']},
  {m:['Abonnementen'],t:'Abonnementen',b:['De IPTV-abonnementen waar de tracker de lijst van ophaalt. Met meer dan één abonnement worden dubbele titels samengevoegd, zodat je ze maar één keer ziet.','Let op: de meeste providers staan maar één gelijktijdige verbinding toe. De tracker haalt alleen op als er een lijn vrij is.']},
  {m:["Profiel toevoegen"],t:"Profielen",b:["Elk gezinslid of elke tv kan een eigen profiel hebben, met eigen gezien-lijst, categorieën, taalvolgorde en playlists.", "De profielnaam is ook de gebruikersnaam in je tv-app. Het wachtwoord staat bij Mijn apparaat → Spelerkoppeling."]},
  {m:['TMDB'],t:'TMDB',b:['TMDB is een gratis filmdatabase. Met een sleutel vult de tracker ontbrekende jaren, posters en beoordelingen aan en werken Nieuwe afleveringen, Aanbevelingen en leeftijdsgrenzen.','Maak gratis een account op themoviedb.org en kopieer de "API Read Access Token" naar dit blok.']},
  {m:['Spelerkoppeling'],t:'Spelerkoppeling',b:['Zo verbind je een tv-app met de tracker: kies Xtream-codes, vul het adres, de profielnaam als gebruikersnaam en het wachtwoord hier in.','De app krijgt dan jouw gefilterde lijst, met extra categorieën zoals Nieuw, Mijn lijst, Verder kijken en je playlists. Afspelen gaat via de provider.']},
  {m:['Ophaallog'],t:'Ophaallog',b:['Wat er bij elke ophaalronde is gebeurd: hoeveel titels erbij kwamen, weggingen of bijgewerkt zijn, en eventuele fouten.']},
  {m:['Trakt'],t:'Trakt',b:['Trakt houdt bij wat je kijkt. De tracker stuurt wat je als gezien markeert door en haalt je Trakt-geschiedenis binnen.','Verbind per profiel met de knop; je krijgt een code die je op trakt.tv invoert. In het blok staat ook de wachtrij: titels die nog geen TMDB-nummer hebben worden vanzelf opgezocht en dan alsnog verstuurd.']},
  {m:['Trakt-logboek'],t:'Trakt-logboek',b:['De laatste acties naar en van Trakt. Handig om te zien waarom een titel er niet (of dubbel) staat.']},
  {m:['Versies'],t:'Versies & kwaliteit',b:['Providers hebben dezelfde titel vaak in meerdere versies (4K, HD, andere taal). De tracker groepeert die en kiest de beste volgens jouw voorkeur.','Stel hier de volgorde van taal en kwaliteit in. Standaard: NL, dan 4K, dan 1080P. Je markeringen gelden voor alle versies samen.']},
  {m:['Providerprefixen'],t:'Providerprefixen en ruiswoorden',b:['Woorden en voorvoegsels die uit de titel worden gehaald voordat de titel bij TMDB wordt opgezocht en dubbelen worden herkend, bijvoorbeeld "NL |" of "4K". Eén per regel.']},
  {m:["WhatsApp-koppeling"],t:"WhatsApp koppelen",b:["Nodig als je meldingen via WhatsApp wilt. Geen zin in deze stap? Kies bij Profielen → Meldingen voor Telegram of ntfy: die werken direct.", "Stap 1: zet Evolution API op (een gratis, zelf te draaien programma), maak een instance en scan de QR-code met de telefoon die de berichten gaat versturen.", "Stap 2: kies hier \"Evolution API\" en vul het adres, de naam van de instance en de API-sleutel in. Klik op Opslaan.", "Stap 3: vul een nummer in en klik op Testbericht.", "Gebruik je al n8n of iets anders? Kies \"Eigen webhook\". De tracker stuurt dan een POST met JSON: to (nummer of groepscode) en text (het bericht).", "Kies je later een ander adres, vul dan ook de sleutel opnieuw in: een opgeslagen sleutel gaat nooit naar een nieuw adres."]},
  {m:["WhatsApp-groep"],t:"WhatsApp-groep",b:["Met een groep komen meldingen in een gezamenlijke chat. Elk profiel kiest zelf: eigen nummer of de groep (bij Profielen → Meldingen).", "Met Evolution API klik je op Groepen ophalen en kies je de groep uit de lijst. Bij een eigen webhook vul je de groepscode zelf in; die eindigt op @g.us."]},
  {m:["Meldingen per profiel"],t:"Meldingen per profiel",b:["Een overzicht van waar de meldingen van elk profiel heen gaan en wanneer het stil is."]},
  {m:["Meldingen"],t:"Meldingen",b:["Per profiel (bij Profielen) kies je het kanaal: WhatsApp, Telegram, ntfy of een eigen webhook, plus de stille uren en of je een dagelijkse samenvatting wilt.", "Telegram: maak bij @BotFather een bot, stuur die een bericht en vul het bot-token en je chat-id in. ntfy: installeer de ntfy-app, abonneer je op een zelfbedachte, moeilijk te raden topicnaam en vul die hier in.", "In de stille uren worden berichten bewaard en daarna in één keer verstuurd."]},
  {m:['Wijzigingsmeldingen'],t:'Wijzigingsmeldingen',b:['Na elke ophaalronde wordt het aanbod met de vorige vergeleken. Je krijgt per soort maximaal één melding per dag, naar het beheerprofiel.']},
  {m:['Back-up'],t:'Back-up & export',b:['Elke nacht wordt een volledige back-up gemaakt (laatste 7 bewaard). Die bevat alles, ook wachtwoorden van abonnementen: bewaar hem veilig.','De JSON-export bevat alleen je lijsten en geen wachtwoorden.']},
  {m:["Home Assistant"],t:"Home Assistant",b:["Zet de schakelaar aan om Home Assistant een samenvatting te laten ophalen (nieuwe titels, abonnement, lijnen in gebruik). Staat hij uit, dan geeft het adres niets terug.", "Maak een token aan, anders kan iedereen die de tracker kan bereiken de gegevens lezen."]},
  {m:['Live-tv','Live-tv'],t:'Live-tv & gids',b:['Live-tv staat per abonnement standaard uit. Aan = bij elke ophaalronde de kanaallijst ophalen (alleen als er een lijn vrij is) en eenmaal per dag de gids van de komende drie dagen.']},
  {m:['Gezondheidscontrole'],t:'Gezondheidscontrole',b:['Test \'s nachts (03:00–06:00) of je favoriete kanalen werken, en alleen als er niemand kijkt. De schakelaar hier zet alles aan of uit; per abonnement vink je aan waarvoor hij geldt.']},
  {m:['Filmavond','Filmavond'],t:'Filmavond-zender',b:['Een eigen live-kanaal dat op gekozen avonden films uit je lijst afspeelt, alsof het tv is.']},
  {m:['Kinderprofielen'],t:'Kinderprofielen',b:['Stel per profiel een maximale leeftijd in. Dan zie je alleen titels waarvan TMDB een leeftijdsclassificatie kent (Kijkwijzer NL, anders US) die daaronder valt. Onbekende titels kun je handmatig vrijgeven.']},
  {m:['Groei van het aanbod'],t:'Groei van het aanbod',b:['Hoeveel titels elk abonnement per ophaalronde had. Zo zie je of een provider groeit of krimpt.']},
  {m:['Toegang'],t:'Toegang & app',b:['Een toegangscode beschermt de tracker als hij van buiten je netwerk bereikbaar is, bijvoorbeeld via Tailscale of in de app. Elke code hoort bij één profiel.','Open de koppel-link op een nieuw apparaat om direct in te loggen. Je tv-app is niet afhankelijk van deze code.']},
  {m:['Mijn lijsten overzetten'],t:'Mijn lijsten overzetten',b:['Download je lijsten van dit profiel als bestand en lees ze op een ander moment of op een andere installatie weer in. Bestaande markeringen blijven staan.']},
  {m:['Op de zoeklijst zetten'],t:'Op de zoeklijst zetten',b:['Type een titel en kies of je een film of serie zoekt. Je krijgt een bericht zodra er iets bijkomt dat past. Optioneel met jaartal.']},
  {m:['Jouw kijkgedrag'],t:'Jouw kijkgedrag',b:['Samenvatting van wat je markeerde. "Series afgekeken" zijn series die je als geheel op Gezien zette; afleveringen tellen apart.']},
  {m:['Verdwenen titels'],t:'Verdwenen titels',b:['Titels die je wilde kijken maar die de provider niet meer heeft, zodat je niet voor niets zoekt.']}
 ]
};
window.HELP=HELP;

const norm=t=>String(t).replace(/^[^A-Za-z0-9ÀÿÀ-ÿ]+/,'').trim().toLowerCase();
const html=b=>b.map(x=>`<p>${esc(x)}</p>`).join('');
function sheet(title,body,pageId){
  $('#modal').innerHTML=`<div class="modal" id="hov"><div class="hsheet"><h2>${esc(title)}</h2>${body}
   <p class="row" style="justify-content:space-between"><button id="hall" data-v="help">Alle uitleg</button><button id="hx">Sluiten</button></p></div></div>`;
  const close=()=>{$('#modal').innerHTML=''};
  $('#hx').onclick=close;$('#hov').onclick=e=>{if(e.target.id==='hov'||e.target.id==='hall'||e.target.closest('[data-v]'))close()};
}
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&$('#hov'))$('#modal').innerHTML=''});

// ? achter de kop van elk blok
function addCardHelp(){
  document.querySelectorAll('#main h3:not([data-hq])').forEach(h=>{
    h.dataset.hq='1';
    const tx=norm(h.textContent);
    const c=HELP.cards.find(x=>x.m.some(m=>norm(m)&&tx.startsWith(norm(m))));
    if(!c)return;
    const b=document.createElement('button');b.type='button';b.className='hq';b.textContent='?';b.title='Uitleg';b.setAttribute('aria-label','Uitleg bij '+c.t);
    b.onclick=e=>{e.stopPropagation();sheet(c.t,html(c.b))};
    h.appendChild(b);
  });
}
new MutationObserver(addCardHelp).observe(document.body,{childList:true,subtree:true});

// Helppagina
EXT.views.push({id:'help',label:'Help',render(el){
  const intro=`<div class="card"><h3>Waar is dit voor?</h3>
   <p>Couchlist houdt het aanbod van je provider bij. Hij laat zien wat er nieuw is, laat je titels markeren (gezien, mijn lijst, bezig, negeren) en geeft je tv-app een eigen, opgeschoonde lijst met extra categorieën en playlists.</p>
   <p>Er wordt in de tracker zelf niets afgespeeld. Je beheert hier, en kijkt in je tv-app.</p></div>
   <div class="card"><h3>De vier markeringen</h3>
   <p><b>Mijn lijst</b>: wil ik kijken. <b>Bezig</b>: ben ik mee bezig (series). <b>Gezien</b>: klaar; bij een serie gaan alle afleveringen mee. <b>Negeer</b>: niet tonen, ook niet op de tv.</p>
   <p>Mijn lijst, Bezig en Gezien kunnen samen aan staan (bijvoorbeeld Gezien én Mijn lijst voor een favoriet). Negeer sluit de andere uit. De markering geldt voor alle versies van dezelfde titel.</p></div>
   <div class="card"><h3>Onderweg gebruiken</h3>
   <p>In de app of op afstand (bijvoorbeeld via Tailscale) log je in met je toegangscode. Zet die aan bij Instellingen → Mijn apparaat → Toegang &amp; app en gebruik de koppel-link op je telefoon.</p></div>`;
  const toc=`<div class="bar">${Object.entries(HELP.pages).filter(([k,p])=>k!=='help'&&p.b.length).map(([k,p])=>`<button class="chip" data-hjump="${k}">${esc(p.t)}</button>`).join('')}</div>
   <p class="mut">Sneltoetsen: <b>/</b> zoeken · <b>g</b> gezien en <b>l</b> Mijn lijst aan of uit bij een geopende titel · <b>Esc</b> sluiten.</p>`;
  const pages=Object.entries(HELP.pages).filter(([k,p])=>k!=='help'&&p.b.length).map(([k,p])=>`<div class="card" id="help-${k}" style="scroll-margin-top:calc(var(--hh,0px) + 10px)"><h3 data-hq="1">${esc(p.t)} <button class="chip" data-v="${k}" style="margin-left:8px">Openen</button></h3>${html(p.b)}</div>`).join('');
  const cards=HELP.cards.map(c=>`<details style="margin:6px 0"><summary style="cursor:pointer"><b>${esc(c.t)}</b></summary>${html(c.b)}</details>`).join('');
  el.innerHTML=`${intro}<h3 style="margin:18px 0 8px" data-hq="1">Per pagina</h3>${toc}${pages}
   <div class="card"><h3 data-hq="1">Instellingen per onderdeel</h3>${cards}</div>`;
  el.querySelectorAll('[data-hjump]').forEach(b=>b.onclick=()=>$('#help-'+b.dataset.hjump).scrollIntoView({behavior:'smooth',block:'start'}));
  const from=S.helpFrom&&$('#help-'+S.helpFrom);S.helpFrom=null;
  if(from){from.style.borderColor='var(--acc)';setTimeout(()=>from.scrollIntoView({block:'start'}),50)}
}});
})();

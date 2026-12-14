// Vertaallaag. Nederlands is de brontaal (teksten staan in de code); andere talen zijn woordenboeken in static/lang/<taal>.js
// (+ <taal>-help.js). Teksten in de pagina worden na het tekenen vertaald (tekstknopen en placeholder/title/aria-label).
(()=>{
const LANGS={nl:'Nederlands',en:'English'};
const stored=localStorage.getItem('ui_lang');
const guess=(navigator.language||'nl').toLowerCase().startsWith('nl')?'nl':'en';
const lang=LANGS[stored]?stored:guess;
window.I18N={lang,LANGS,set(l){localStorage.setItem('ui_lang',l);location.reload()},missing:new Set()};
window.LOC={nl:'nl-NL',en:'en-GB'}[lang]||'en-GB';
document.documentElement.lang=lang;
if(lang==='nl')return;
document.write(`<script src="/static/lang/${lang}.js"><\/script><script src="/static/lang/${lang}-help.js"><\/script>`);
const parts=s=>s.split('{}').map(x=>x.replace(/[.*+?^${}()|[\]\\]/g,'\\$&'));
const SKIP=new Set(['SCRIPT','STYLE','TEXTAREA','CODE','PRE']);
function start(){
  const D=(window.I18N_DICT||{})[lang];if(!D)return;
  const exact=new Map(),pats=[];
  for(const [k,v] of Object.entries(D)){
    if(k.includes('{}'))pats.push([new RegExp('^'+parts(k).join('(.*?)')+'$','s'),v,k.length]);else exact.set(k,v);
  }
  pats.sort((a,b)=>b[2]-a[2]);
  const cache=new Map(),outs=new Set();
  const fill=(v,m)=>{let i=0;return v.replace(/\{(\d*)\}/g,(_,n)=>m[n?+n:++i]??'')};
  const look=core=>{
    if(exact.has(core))return exact.get(core);
    for(const [re,v] of pats){const m=core.match(re);if(m)return fill(v,m)}
    return null;
  };
  const tr=s=>{
    if(!s)return s;
    const m=/^(\s*)([\s\S]*?)(\s*)$/.exec(s),core=m[2].replace(/\s+/g,' ');
    if(!core||!/[A-Za-zÀ-ÿ]/.test(core))return s;
    let out=cache.get(core);if(out===undefined){out=look(core);cache.set(core,out);if(out!==null)outs.add(out)}
    if(out===null){if(!outs.has(core))I18N.missing.add(core);return s}
    return m[1]+out+m[3];
  };
  window.I18N.tr=tr;
  const node=n=>{
    if(n.nodeType===3){const p=n.parentNode;if(p&&!SKIP.has(p.nodeName)&&!p.closest('[data-notr]')){const t=tr(n.nodeValue);if(t!==n.nodeValue)n.nodeValue=t}return}
    if(n.nodeType!==1||SKIP.has(n.nodeName)||n.closest('[data-notr]'))return;
    attrs(n);
    const w=document.createTreeWalker(n,NodeFilter.SHOW_TEXT|NodeFilter.SHOW_ELEMENT,{acceptNode:x=>x.nodeType===1&&(SKIP.has(x.nodeName)||x.hasAttribute('data-notr'))?NodeFilter.FILTER_REJECT:NodeFilter.FILTER_ACCEPT});
    let x;while((x=w.nextNode())){if(x.nodeType===3){const t=tr(x.nodeValue);if(t!==x.nodeValue)x.nodeValue=t}else attrs(x)}
  };
  const attrs=el=>{for(const a of ['placeholder','title','aria-label','alt']){const v=el.getAttribute&&el.getAttribute(a);if(v){const t=tr(v);if(t!==v)el.setAttribute(a,t)}}};
  new MutationObserver(ms=>{for(const m of ms){
    if(m.type==='childList')m.addedNodes.forEach(node);
    else if(m.type==='characterData')node(m.target);
    else if(m.type==='attributes')attrs(m.target);
  }}).observe(document.documentElement,{childList:true,subtree:true,characterData:true,attributes:true,attributeFilter:['placeholder','title','aria-label','alt']});
  node(document.body);document.title=tr(document.title);
  // melding-, bevestigings- en invoervensters
  const al=window.alert.bind(window),cf=window.confirm.bind(window),pr=window.prompt.bind(window);
  window.alert=m=>al(tr(String(m)));window.confirm=m=>cf(tr(String(m)));window.prompt=(m,d)=>pr(tr(String(m)),d);
}
if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',start);else start();
})();

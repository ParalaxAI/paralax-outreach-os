
/* =======================================================================
   0. CONFIG + DATA
   ======================================================================= */
/*__DATA__*/
const CFG = JSON.parse(document.getElementById('config').textContent);
const get = (o, path) => path.split('.').reduce((a,k)=> a==null?a:a[k], o);
// derived fields
CFG.buyer_msg = CFG.buyer_msg || `Hi! Saw your ${CFG.hero.beds}BR ${CFG.hero.type} in ${CFG.hero.area} on ${CFG.hero.source} 🌿 Still available? Budget around ${CFG.hero.budget_ask}, cash.`;
CFG.followup_msg = CFG.followup_msg || `Hi ${CFG.buyer.first}, the seller on ${CFG.hero.short} is open to offers this week. Want me to share the numbers?`;
const TERMS={
  realestate:{viewings:'Viewings',Viewing:'Viewing',f1:'Area',f3:'Property type',search:'Search name, number, area, budget…',closed:'office closed',slot:'for a viewing',offered:'viewing offered',within:'Within your budget ✅',tracked:'VIEWINGS TRACKED',chk2:'Lead profiles that fill themselves',chk3:'Follow-ups &amp; viewing reminders'},
  cars:{viewings:'Test drives',Viewing:'Test drive',f1:'Make',f3:'Model',search:'Search name, number, car, budget…',closed:'showroom closed',slot:'for a test drive',offered:'test drive offered',within:'Within your budget ✅',tracked:'TEST DRIVES TRACKED',chk2:'Buyer profiles that fill themselves',chk3:'Follow-ups &amp; test drive reminders'},
  export:{viewings:'Deals',Viewing:'Deal',f1:'Destination',f3:'Car',search:'Search name, number, car, destination…',closed:'office closed',slot:'',offered:'quote sent',within:'Ready to ship ✅',tracked:'DEALS TRACKED',chk2:'Buyer profiles that fill themselves',chk3:'Follow-ups that go out on time'} };
CFG.vertical = CFG.vertical || 'realestate';
CFG.dash_company = CFG.base ? 'Paralax AI' : CFG.company; CFG.dash_initials = CFG.base ? 'PA' : CFG.initials; CFG.profile.f1label = CFG.profile.f1label || 'Export destination';
CFG.company_upper = CFG.company.toUpperCase();
CFG.logo_html = CFG.base ? '' : (CFG.logo && CFG.logo.image ? `<img src="${CFG.logo.image}" style="max-width:100%;max-height:100%;object-fit:contain">` : CFG.initials);
if (CFG.hero) CFG.hero.chips_html = (CFG.hero.chips||[]).map(x=>`<span>${x}</span>`).join('');
CFG.ctype_chips = CFG.ctype_chips || ''; CFG.lost_from = CFG.lost_from || 'Another exporter'; CFG.lost_msg = CFG.lost_msg || `Thanks ${CFG.buyer.first}! Proforma for your order is attached 🚢`;
CFG.followup_msg_short = CFG.followup_msg_short || CFG.followup_msg;
CFG.t = Object.assign({}, TERMS[CFG.vertical]||TERMS.realestate, CFG.t||{});
CFG.first_comma = CFG.first ? ', '+CFG.first : '';
CFG.tagname = (CFG.logo&&CFG.logo.line1) || CFG.short.toUpperCase();
CFG.slotfill = CFG.base ? 'transparent' : CFG.brand;
const fill = s => String(s).replace(/\{\{([\w.]+)\}\}/g, (m,k) => { const v = get(CFG,k); return v==null ? m : v; });
document.getElementById('stage').innerHTML = fill(document.getElementById('stage').innerHTML);
document.getElementById('stage').classList.add('v-'+CFG.vertical); if (CFG.base) document.getElementById('stage').classList.add('base');

/* brand colours */
const hex = h => { h=h.replace('#',''); return [0,2,4].map(i=>parseInt(h.substr(i,2),16)); };
const mixc = (a,b,p) => '#'+a.map((v,i)=>Math.round(v+(b[i]-v)*p).toString(16).padStart(2,'0')).join('');
const B = hex(CFG.brand);
document.documentElement.style.setProperty('--brand', CFG.brand);
document.documentElement.style.setProperty('--brand-l', mixc(B,[255,255,255],.12));
document.documentElement.style.setProperty('--brand-d', mixc(B,[0,0,0],.7));

/* timeline: real (injected by make_video.py) or estimated for preview */
const ORDER = CFG.order || [["hook",0.5,0.7],["problem",0.3,0.75],["reply",1.15,0.45],["profile",0.3,0.5],["follow",0.3,0.5],["list",0.3,0.7],["cta",0.3,null]];
function estimateTimeline(){
  const scenes=[]; let t=0;
  for (const [key,lead,tail] of ORDER){
    const text = fill(CFG.vo[key]); let s=0.1; const words=[];
    for (const w of text.split(/\s+/)){ const d = 0.1 + 0.055*w.replace(/[^\w]/g,'').length; words.push({w, s, e:s+d}); s += d + (/[.,?!]$/.test(w) ? 0.28 : 0.04); }
    const vo=t+lead, end = tail==null ? 60 : vo+words[words.length-1].e+tail;
    scenes.push({key,start:t,vo,end,text,words}); t=end;
  }
  return {scenes,total:60,audio:''};
}
const D = window.DATA || estimateTimeline();
const RENDER = /render/.test(location.search);
const DEV = !RENDER && (/dev/.test(location.search) || !D.audio);

/* =======================================================================
   1. ENGINE (timing helpers, generic element animation, captions)
   ======================================================================= */
const stage = document.getElementById('stage');
function fit(){ const bh=DEV?(document.getElementById('dev').offsetHeight||56):0; const s=Math.min(innerWidth/1080,(innerHeight-bh)/1920); stage.style.transform=`translate(${(innerWidth-1080*s)/2}px,${((innerHeight-bh)-1920*s)/2}px) scale(${s})`; }
addEventListener('resize',fit); fit();
const S={}; D.scenes.forEach(s=>S[s.key]=s);
const clamp=x=>x<0?0:x>1?1:x, eo=t=>1-Math.pow(1-t,3), eio=t=>t<.5?4*t*t*t:1-Math.pow(-2*t+2,3)/2;
const back=t=>{const c1=1.5,c3=c1+1;return 1+c3*Math.pow(t-1,3)+c1*Math.pow(t-1,2)};
const prog=(t,a,d)=>clamp((t-a)/d), lerp=(a,b,p)=>a+(b-a)*p;
const $=id=>document.getElementById(id);
function wordT(scene,spec){ const m=spec.match(/^(.+?)(?:#(\d+))?([+-]\d*\.?\d+)?$/); const w=((CFG.anchors||{})[m[1]])||m[1], n=+(m[2]||1), off=+(m[3]||0);
  const norm=x=>x.toLowerCase().replace(/[^a-z0-9'-]/g,''); let c=0;
  for(const x of S[scene].words){ if(norm(x.w)===norm(w)&&++c===n) return S[scene].vo+x.s+off; }
  console.warn('[template] word not found:',scene,spec); return S[scene].vo+off; }
function resolve(spec,scene){ if(spec==null) return null; spec=String(spec).trim();
  if(spec.startsWith('w:')) return wordT(scene,spec.slice(2));
  if(spec.startsWith('@')){ const m=spec.slice(1).match(/^([a-z]+)([+-]\d*\.?\d+)?$/); return S[m[1]].start+ +(m[2]||0); }
  if(spec.startsWith('e')) return S[scene].end+ +(spec.slice(1)||0);
  return (scene?S[scene].start:0)+ +spec; }
const W=(spec,sc)=>resolve('w:'+spec,sc);

/* =======================================================================
   MOTION KIT — the animate skill's rules, made seekable for video frames
   (cubic-bezier curves, physical springs, stagger, exits ≈75% of enters)
   ======================================================================= */
function bez(x1,y1,x2,y2){ const cx=3*x1, bx=3*(x2-x1)-cx, ax=1-cx-bx, cy=3*y1, by=3*(y2-y1)-cy, ay=1-cy-by;
  const X=t=>((ax*t+bx)*t+cx)*t, Y=t=>((ay*t+by)*t+cy)*t, dX=t=>(3*ax*t+2*bx)*t+cx;
  return x=>{ if(x<=0) return 0; if(x>=1) return 1; let t=x; for(let i=0;i<6;i++){ const d=dX(t); if(Math.abs(d)<1e-6) break; t-= (X(t)-x)/d; }
    if(t<0||t>1||Math.abs(X(t)-x)>1e-4){ let a=0,b=1; t=x; for(let i=0;i<30;i++){ const v=X(t); if(Math.abs(v-x)<1e-5) break; if(v<x) a=t; else b=t; t=(a+b)/2; } } return Y(t); }; }
const EZ={ outQuint:bez(.23,1,.32,1), inOutCubic:bez(.645,.045,.355,1), outCubic:bez(.33,1,.68,1), inCubic:bez(.32,0,.67,0), outBack:bez(.34,1.56,.64,1), reveal:bez(.19,1,.22,1), ease:bez(.25,.1,.25,1) };
// damped spring 0→1 (mass 1). presets from the skill: snappy 400/30, gentle 200/20, bouncy 300/10
const SPR={ snappy:[400,30], gentle:[200,20], bouncy:[300,10], smooth:[170,26] };
function spring(t,[k,c]=SPR.snappy){ if(t<=0) return 0; const w0=Math.sqrt(k), z=c/(2*w0);
  if(z<1){ const wd=w0*Math.sqrt(1-z*z); return 1-Math.exp(-z*w0*t)*(Math.cos(wd*t)+(z*w0/wd)*Math.sin(wd*t)); }
  return 1-Math.exp(-w0*t)*(1+w0*t); }
// enter (ease-out) / exit (ease-in, 75% of the enter duration)
const enter=(t,a,d=.3)=>EZ.outQuint(prog(t,a,d)), leave=(t,a,d=.3)=>EZ.inCubic(prog(t,a,d*.75));
const press=(t,tc)=>{ const k=prog(t,tc,.16); return k>0&&k<1 ? 1-.03*Math.sin(k*Math.PI) : 1; };   // whileTap scale .97
// split a heading into per-character spans (text-reveal example), keeping inner spans like .teal
function splitChars(el){ let i=0; const walk=n=>{ [...n.childNodes].forEach(c=>{ if(c.nodeType===3){ const f=document.createDocumentFragment();
      c.textContent.split(/(\s+)/).forEach(w=>{ if(!w) return; if(/^\s+$/.test(w)){ f.appendChild(document.createTextNode(' ')); return; }
        const ww=document.createElement('span'); ww.className='rw'; [...w].forEach(ch=>{ const s=document.createElement('span'); s.className='rc'; s.textContent=ch; s.dataset.i=i++; ww.appendChild(s); }); f.appendChild(ww); });
      c.replaceWith(f); } else if(c.nodeType===1) walk(c); }); }; walk(el); return [...el.querySelectorAll('.rc')]; }

/* =======================================================================
   3. GENERIC ELEMENT ANIMATION  (data-in / data-a / data-out / data-sfx)
   ======================================================================= */
const ELS=[...document.querySelectorAll('.el')].map(el=>{ const sc=el.closest('[data-scene]'), scene=sc?sc.dataset.scene:null;
  return {el,scene,a:el.dataset.a||'none',tin:resolve(el.dataset.in??'0',scene),d:+(el.dataset.d||0.45),tout:resolve(el.dataset.out,scene),od:+(el.dataset.od||0.35),sfx:el.dataset.sfx}; });
function applyEl(o,t){ const {el,a,tin,d}=o; if(a==='none'||tin==null) return;
  const p=prog(t,tin,d), q=o.tout!=null?prog(t,o.tout,o.od):0; let op=1, tf='';
  switch(a){ case 'fade': op=eo(p); break; case 'up': op=eo(p); tf=`translateY(${(1-eo(p))*46}px)`; break;
    case 'down': op=eo(p); tf=`translateY(${-(1-eo(p))*46}px)`; break; case 'left': op=eo(p); tf=`translateX(${(1-eo(p))*70}px)`; break;
    case 'pop': op=clamp(p*3); tf=`scale(${p>=1?1:lerp(.6,1,back(p))})`; break;
    case 'stamp':{ const pp=prog(t,tin,.32); op=clamp(pp*2.5); tf=`rotate(-8deg) scale(${lerp(2.2,1,eo(pp))})`; break; } }
  if(q>0) op*=1-eo(q); el.style.opacity=op; el.style.transform=tf; el.style.visibility=op<=.001?'hidden':'visible'; }
const SCN=[...document.querySelectorAll('section[data-scene]')].map(el=>({el,s:S[el.dataset.scene]}));
function scenes(t){ SCN.forEach(({el,s})=>{ const on=t>=s.start-.001&&t<s.end+.35; el.style.display=on?'block':'none';
  if(on){ el.style.opacity=s.key==='hook'?1:eo(prog(t,s.start,.3)); el.style.zIndex=t>=s.end?1:2; } }); }

// captions (from the spoken script; display text uses the real name)
const CHUNKS=[]; D.scenes.forEach(s=>{ const toks=fill(CFG.vo[s.key]).split(/\s+/); let cur=[];
  s.words.forEach((w,i)=>{ cur.push({txt:toks[i]||w.w,s:s.vo+w.s,e:s.vo+w.e}); const tk=toks[i]||'';
    if(cur.length>=4||/[.,?!]$/.test(tk)&&cur.length>=2||/[.?!]$/.test(tk)){CHUNKS.push(cur);cur=[];} }); if(cur.length) CHUNKS.push(cur); });
CHUNKS.forEach(c=>{c.start=c[0].s-.08;c.end=c[c.length-1].e+.35;}); for(let i=0;i<CHUNKS.length-1;i++) CHUNKS[i].end=Math.min(CHUNKS[i].end,CHUNKS[i+1].start);
const capbox=$('capbox'); let lastC=-2;
function caps(t){ const i=CHUNKS.findIndex(c=>t>=c.start&&t<c.end); if(i<0){capbox.style.opacity=0;return;} const c=CHUNKS[i];
  if(i!==lastC){capbox.innerHTML=c.map(w=>`<span>${w.txt}</span>`).join(' ');lastC=i;}
  const sp=capbox.children; c.forEach((w,j)=>{sp[j].className=t>=w.s?(t<w.e+.05?'cur on':'on'):'';});
  const pi=prog(t,c.start,.12), po=prog(t,c.end-.1,.1); capbox.style.opacity=Math.min(eo(pi),1-po); capbox.style.transform=`translateY(${(1-eo(pi))*14}px)`; }

// car illustrations (side profile, any paint colour)
let CARN=0;
function carSVG(type,paint,w,h){ const id='cg'+(CARN++); const dk=mixc(hex(paint),[0,0,0],.35), lt=mixc(hex(paint),[255,255,255],.35);
  const B={ suv:{body:'M14 58 L14 40 Q15 33 23 32 L44 30 L58 10 Q61 6 68 6 L152 6 Q159 6 162 11 L174 30 L187 33 Q193 35 193 42 L193 58 Q193 63 188 63 L19 63 Q14 63 14 58 Z',
        win:'M66 11 L53 30 L104 30 L104 11 Z M110 11 L110 30 L168 30 L156 11 Z', w:[49,157], r:13, rail:'M64 3 L158 3'},
      pickup:{body:'M10 58 L10 41 Q11 34 19 33 L40 31 L55 15 Q58 12 64 12 L112 12 Q118 12 119 17 L121 32 L190 33 Q195 34 195 41 L195 58 Q195 63 190 63 L15 63 Q10 63 10 58 Z',
        win:'M61 17 L49 31 L84 31 L84 17 Z M89 17 L89 31 L115 31 L113 17 Z', w:[46,160], r:13, rail:''},
      sedan:{body:'M10 56 L12 45 Q14 39 22 38 L48 35 L70 21 Q74 18 80 18 L131 18 Q137 18 141 22 L161 35 L185 38 Q193 40 193 48 L193 56 Q193 61 188 61 L15 61 Q10 61 10 56 Z',
        win:'M77 23 L61 35 L104 35 L104 23 Z M110 23 L110 35 L154 35 L137 23 Z', w:[50,155], r:12, rail:''},
      coupe:{body:'M8 56 L10 46 Q12 40 22 39 L56 35 L82 22 Q88 19 96 19 L128 19 Q136 19 142 24 L162 36 L186 39 Q194 41 194 49 L194 56 Q194 61 189 61 L13 61 Q8 61 8 56 Z',
        win:'M92 24 L72 35 L112 35 L112 24 Z M117 24 L117 35 L152 35 L136 24 Z', w:[50,156], r:12, rail:''} };
  const g=B[type]||B.suv;
  return `<svg width="${w}" height="${h}" viewBox="0 0 204 78" style="display:block"><defs><linearGradient id="${id}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${lt}"/><stop offset=".45" stop-color="${paint}"/><stop offset="1" stop-color="${dk}"/></linearGradient></defs>
    <ellipse cx="103" cy="66" rx="92" ry="5" fill="#000" opacity=".28"/>
    ${g.rail?`<path d="${g.rail}" stroke="#2B2F36" stroke-width="2.4" stroke-linecap="round"/>`:''}
    <path d="${g.body}" fill="url(#${id})" stroke="${dk}" stroke-width=".8"/>
    <path d="${g.win}" fill="#1E2630" opacity=".92"/><path d="M20 44 L188 44" stroke="${dk}" stroke-width="1" opacity=".5"/>
    <rect x="183" y="38" width="9" height="5" rx="2" fill="#FFE7A3"/><rect x="14" y="40" width="6" height="5" rx="2" fill="#E5484D"/>
    ${g.w.map(x=>`<circle cx="${x}" cy="62" r="${g.r}" fill="#15181D"/><circle cx="${x}" cy="62" r="${g.r*.55}" fill="#A7AFB8"/><circle cx="${x}" cy="62" r="${g.r*.18}" fill="#4A5059"/>`).join('')}</svg>`; }
// property illustrations for the real estate edition
function propSVG(kind,w,h){ const sky='#E8F0FA';
  if(kind==='villa') return `<svg width="${w}" height="${h}" viewBox="0 0 204 78" style="display:block"><rect width="204" height="78" rx="6" fill="${sky}"/><rect x="0" y="62" width="204" height="16" fill="#CFE3B8"/><rect x="38" y="30" width="96" height="34" rx="2" fill="#F4EBDD"/><rect x="64" y="12" width="56" height="20" rx="2" fill="#FBF6EE"/><rect x="34" y="27" width="104" height="5" fill="#D9C6A6"/><rect x="60" y="9" width="64" height="5" fill="#D9C6A6"/><rect x="48" y="40" width="14" height="22" rx="1" fill="#3A3A48"/><rect x="72" y="40" width="14" height="22" rx="1" fill="#3A3A48"/><rect x="96" y="40" width="26" height="14" rx="1" fill="#3A3A48"/><rect x="140" y="58" width="44" height="8" rx="3" fill="#4FB3E8"/><circle cx="24" cy="50" r="10" fill="#3E9A63"/><rect x="23" y="56" width="3" height="8" fill="#7A5A3A"/></svg>`;
  if(kind==='apt') return `<svg width="${w}" height="${h}" viewBox="0 0 204 78" style="display:block"><rect width="204" height="78" rx="6" fill="${sky}"/><rect x="0" y="66" width="204" height="12" fill="#D7DCE6"/><rect x="52" y="14" width="100" height="54" rx="2" fill="#F1E9DC"/><rect x="48" y="10" width="108" height="6" fill="#C9B79A"/>${[0,1,2,3].map(r=>[0,1,2,3,4].map(c=>`<rect x="${60+c*18}" y="${20+r*11}" width="11" height="7" rx="1" fill="#3A4566"/>`).join('')).join('')}</svg>`;
  return `<svg width="${w}" height="${h}" viewBox="0 0 204 78" style="display:block"><rect width="204" height="78" rx="6" fill="${sky}"/><rect x="0" y="68" width="204" height="10" fill="#D7DCE6"/><rect x="40" y="30" width="30" height="40" fill="#B9CCE4"/><rect x="134" y="22" width="30" height="48" fill="#B9CCE4"/><rect x="82" y="4" width="40" height="66" rx="2" fill="#8FB8E8"/>${[0,1,2,3,4,5,6,7,8,9].map(r=>`<rect x="82" y="${10+r*6}" width="40" height="1.6" fill="#F4F6FA"/>`).join('')}<rect x="88" y="0" width="28" height="5" fill="#2B3350"/></svg>`; }
const RE_V=CFG.vertical==='realestate';
const thumbSVG=(r,w,h)=>RE_V?propSVG(r.body,w,h):carSVG(r.body||'suv',r.paint||'#C9CED6',w,h);
$('carBig').innerHTML = RE_V ? propSVG(CFG.hero.body,300,116) : carSVG(CFG.hero.body||'suv', CFG.hero.paint||'#F2F4F6', 300, 116);
$('dwCar').innerHTML  = RE_V ? propSVG(CFG.hero.body,500,192) : carSVG(CFG.hero.body||'suv', CFG.hero.paint||'#F2F4F6', 500, 192);

// conversation list
const BUYER_ROW = {james:true, folders:['all','needs','follow'], country:'NG'};
const CONVS = [BUYER_ROW, ...CFG.chats];
function buyerRow(q, sel){ const b=CFG.buyer;
  return `<div class="crow${sel?' on':''}" id="cJ"><span class="dav" data-v="init" data-va="c" style="width:54px;height:54px;background:#7C5CF0;font-size:20px">${b.initials}</span>
    <div style="flex:1;min-width:0"><div style="display:flex;align-items:baseline"><span class="nm" data-v="name">${b.name}</span><span class="num" data-v="phone">${b.phone}</span><span class="tm">${q?'Mon':'2:14 AM'}</span></div>
    <div class="pv">${q?'Paralax AI: CIF Lagos quote attached…':CFG.buyer_msg}</div>
    <div class="ch"><span class="dpill" data-v="chip">📍 ${b.country} (phone)</span>${q?'<span class="dpill">◷ Template only</span>':`<span class="dpill">${b.type||'End user'}</span>`}</div>
    <div class="na">↳ ${q?'<b>Send a template</b> · More than 24 hours since their last message':'<b>Paralax AI</b> replied in 4s · car from inventory + quote'}</div></div>${(!q&&!sel)?'<span class="ub">1</span>':''}</div>`; }
function otherRow(c){ return `<div class="crow"><span class="dav" style="width:54px;height:54px;background:${c.color};font-size:20px">${c.initials}</span>
  <div style="flex:1;min-width:0"><div style="display:flex;align-items:baseline"><span class="nm">${c.name}</span><span class="num">${c.phone}</span><span class="tm">${c.time}</span></div>
  <div class="pv">${c.preview}</div><div class="ch">${c.chips.map(x=>`<span class="dpill">${x}</span>`).join('')}</div><div class="na">↳ ${c.action}</div></div></div>`; }
let ckey=''; function renderList(folder,q,sel,cf){ const k=folder+q+sel+cf; if(k===ckey) return; ckey=k;
  let rows=CONVS.filter(c=>c.folders.includes(folder)); if(cf) rows=CONVS.filter(c=>c.country===cf);
  $('clist').innerHTML = rows.map(c=>c.james?buyerRow(q,sel):otherRow(c)).join('');
  $('ccount').textContent = cf ? `${rows.length} chats · 🇳🇬 Nigeria` : {all:'11 chats',needs:'4 need reply',follow:'5 to follow up'}[folder]; }
renderList('all',false,false,'');

// customer type chips
$('ctype').innerHTML = ((CFG.t&&CFG.t.ctype)||['End user','Broker','Trader','Showroom','Supplier','Delivery','Personal','Spam']).map(x=>`<span data-c="${x}">${x}</span>`).join('');

// inventory rows. modes: all | m1 (buyer's car) | m1hit | m2 (Ask Para query) | photo (missing photos)
const STC={ready:['#22A06B','Ready'],hold:['#F59E0B','On hold']};
function invRow(r,cls){ const s=STC[r.status]||STC.ready;
  return `<div class="irow ${cls}"><div class="th${r.photo===false?' np':''}">${r.photo===false?'NO<br>PHOTO':thumbSVG(r,82,32)}</div>
  <div class="car"><b>${r.car}</b> ${r.trim}<div class="sr">${r.sr}</div></div>
  <div class="spec">${r.spec.map(x=>`<span>${x}</span>`).join('')}</div><div>${r.engine}<div class="mute" style="font-size:15px">${r.drive}</div></div>
  <div><span class="st"><i style="background:${s[0]}"></i>${s[1]}</span></div><div class="pr">${r.price||'On request'}</div>
  <div style="font-size:15px">${r.online?`<span style="color:#3B82F6">●</span> Website<br><span class="mute">${(CFG.t&&CFG.t.portal)||'DubiCars'}</span>`:'<span class="mute">Offline</span>'}</div></div>`; }
let ikey=''; function renderInv(mode){ if(mode===ikey) return; ikey=mode; const I=CFG.inventory;
  const UN=(CFG.t&&CFG.t.unit)||'cars'; let rows=I, lab=(CFG.t&&CFG.t.inv_lab)||`cars · 14 brands · 62 models`, n=CFG.inv_counts.all;
  if(mode==='m1'||mode==='m1hit'){ rows=I.filter(r=>r.match); n=rows.length; lab=`${UN} match “${CFG.inv_query}”`; }
  if(mode==='m2'){ rows=I.filter(r=>r.match2); n=rows.length; lab=`${UN} match “${CFG.inv_query2}”`; }
  if(mode==='photo'){ rows=I.filter(r=>r.photo===false); n=rows.length; lab=`${UN} missing photos`; }
  $('irows').innerHTML = rows.map((r,i)=>invRow(r, (mode==='m1hit'&&i===0)?'hit':(mode==='photo'?'flag':''))).join('');
  $('invCount').textContent=n; $('invCountL').textContent=lab; }
renderInv('all');

// deals table
const STAGE = {'quote sent':['#E2ECFF','#2652B8'],'negotiating':['#ECE6FF','#5636C8'],'deposit paid':['#DDF5EC','#0B6B57'],'follow-up':['#FDEBD3','#9A5A08'],'new':['#EEF1F6','#4A5063'],'shipped':['#DDF5EC','#0B6B57'],'proforma sent':['#E2ECFF','#2652B8'],'test drive':['#E2ECFF','#2652B8'],'viewing':['#E2ECFF','#2652B8']};
$('drows').innerHTML = CFG.leads.map(r=>{ const c=STAGE[r.stage.toLowerCase()]||STAGE['new'];
  return `<div class="drow dr"><span style="display:flex;align-items:center;gap:14px"><span class="dav"${r.v?' data-v="init" data-va="c"':''} style="width:48px;height:48px;background:${r.color};font-size:18px">${r.initials}</span><b${r.v?' data-v="name"':''}>${r.name}</b></span>
  <span style="color:#50555D">${r.listing}</span><b${r.v?' data-v="city2"':''}>${r.budget}</b><span><span class="dpill" style="background:${c[0]};color:${c[1]}">${r.stage}</span></span><span class="mute" style="font-size:17px">${r.last}</span></div>`; }).join('');
const DR=[...document.querySelectorAll('.dr')];

function makeRoundedBox(THREE){ const {BoxGeometry,Vector3}=THREE;


const _tempNormal = new Vector3();

function getUv( faceDirVector, normal, uvAxis, projectionAxis, radius, sideLength ) {

	const totArcLength = 2 * Math.PI * radius / 4;

	// length of the planes between the arcs on each axis
	const centerLength = Math.max( sideLength - 2 * radius, 0 );
	const halfArc = Math.PI / 4;

	// Get the vector projected onto the Y plane
	_tempNormal.copy( normal );
	_tempNormal[ projectionAxis ] = 0;
	_tempNormal.normalize();

	// total amount of UV space alloted to a single arc
	const arcUvRatio = 0.5 * totArcLength / ( totArcLength + centerLength );

	// the distance along one arc the point is at
	const arcAngleRatio = 1.0 - ( _tempNormal.angleTo( faceDirVector ) / halfArc );

	if ( Math.sign( _tempNormal[ uvAxis ] ) === 1 ) {

		return arcAngleRatio * arcUvRatio;

	} else {

		// total amount of UV space alloted to the plane between the arcs
		const lenUv = centerLength / ( totArcLength + centerLength );
		return lenUv + arcUvRatio + arcUvRatio * ( 1.0 - arcAngleRatio );

	}

}

class RoundedBoxGeometry extends BoxGeometry {

	constructor( width = 1, height = 1, depth = 1, segments = 2, radius = 0.1 ) {

		// ensure segments is odd so we have a plane connecting the rounded corners
		segments = segments * 2 + 1;

		// ensure radius isn't bigger than shortest side
		radius = Math.min( width / 2, height / 2, depth / 2, radius );

		super( 1, 1, 1, segments, segments, segments );

		// if we just have one segment we're the same as a regular box
		if ( segments === 1 ) return;

		const geometry2 = this.toNonIndexed();

		this.index = null;
		this.attributes.position = geometry2.attributes.position;
		this.attributes.normal = geometry2.attributes.normal;
		this.attributes.uv = geometry2.attributes.uv;

		//

		const position = new Vector3();
		const normal = new Vector3();

		const box = new Vector3( width, height, depth ).divideScalar( 2 ).subScalar( radius );

		const positions = this.attributes.position.array;
		const normals = this.attributes.normal.array;
		const uvs = this.attributes.uv.array;

		const faceTris = positions.length / 6;
		const faceDirVector = new Vector3();
		const halfSegmentSize = 0.5 / segments;

		for ( let i = 0, j = 0; i < positions.length; i += 3, j += 2 ) {

			position.fromArray( positions, i );
			normal.copy( position );
			normal.x -= Math.sign( normal.x ) * halfSegmentSize;
			normal.y -= Math.sign( normal.y ) * halfSegmentSize;
			normal.z -= Math.sign( normal.z ) * halfSegmentSize;
			normal.normalize();

			positions[ i + 0 ] = box.x * Math.sign( position.x ) + normal.x * radius;
			positions[ i + 1 ] = box.y * Math.sign( position.y ) + normal.y * radius;
			positions[ i + 2 ] = box.z * Math.sign( position.z ) + normal.z * radius;

			normals[ i + 0 ] = normal.x;
			normals[ i + 1 ] = normal.y;
			normals[ i + 2 ] = normal.z;

			const side = Math.floor( i / faceTris );

			switch ( side ) {

				case 0: // right

					// generate UVs along Z then Y
					faceDirVector.set( 1, 0, 0 );
					uvs[ j + 0 ] = getUv( faceDirVector, normal, 'z', 'y', radius, depth );
					uvs[ j + 1 ] = 1.0 - getUv( faceDirVector, normal, 'y', 'z', radius, height );
					break;

				case 1: // left

					// generate UVs along Z then Y
					faceDirVector.set( - 1, 0, 0 );
					uvs[ j + 0 ] = 1.0 - getUv( faceDirVector, normal, 'z', 'y', radius, depth );
					uvs[ j + 1 ] = 1.0 - getUv( faceDirVector, normal, 'y', 'z', radius, height );
					break;

				case 2: // top

					// generate UVs along X then Z
					faceDirVector.set( 0, 1, 0 );
					uvs[ j + 0 ] = 1.0 - getUv( faceDirVector, normal, 'x', 'z', radius, width );
					uvs[ j + 1 ] = getUv( faceDirVector, normal, 'z', 'x', radius, depth );
					break;

				case 3: // bottom

					// generate UVs along X then Z
					faceDirVector.set( 0, - 1, 0 );
					uvs[ j + 0 ] = 1.0 - getUv( faceDirVector, normal, 'x', 'z', radius, width );
					uvs[ j + 1 ] = 1.0 - getUv( faceDirVector, normal, 'z', 'x', radius, depth );
					break;

				case 4: // front

					// generate UVs along X then Y
					faceDirVector.set( 0, 0, 1 );
					uvs[ j + 0 ] = 1.0 - getUv( faceDirVector, normal, 'x', 'y', radius, width );
					uvs[ j + 1 ] = 1.0 - getUv( faceDirVector, normal, 'y', 'x', radius, height );
					break;

				case 5: // back

					// generate UVs along X then Y
					faceDirVector.set( 0, 0, - 1 );
					uvs[ j + 0 ] = getUv( faceDirVector, normal, 'x', 'y', radius, width );
					uvs[ j + 1 ] = 1.0 - getUv( faceDirVector, normal, 'y', 'x', radius, height );
					break;

			}

		}

	}

}

return RoundedBoxGeometry;

}
/* =======================================================================
   TOY WORLD — three.js diorama, every frame a pure function of t
   look: soft studio light, rounded toy models, warm key + cool fill
   motion: anticipation, squash & stretch, follow-through, secondary motion
   ======================================================================= */
let TOY=null;
function buildToy(THREE, RoundedBoxGeometry){
  const canvas=$('gl');
  const R=new THREE.WebGLRenderer({canvas,antialias:true,alpha:true,preserveDrawingBuffer:true});
  R.setPixelRatio(1); R.setSize(720,1280,false);
  R.shadowMap.enabled=true; R.shadowMap.type=THREE.PCFSoftShadowMap;
  R.toneMapping=THREE.ACESFilmicToneMapping; R.toneMappingExposure=1.18; R.outputColorSpace=THREE.SRGBColorSpace;
  const scene=new THREE.Scene();
  const cam=new THREE.PerspectiveCamera(22,1080/1920,1,600);
  const V=(x,y,z)=>new THREE.Vector3(x,y,z);
  // ---------- materials ----------
  const MC={};
  const mat=(c,o={})=>{ const k=c+JSON.stringify(o); if(MC[k]) return MC[k]; const m=new THREE.MeshStandardMaterial(Object.assign({color:c,roughness:.6,metalness:0},o)); MC[k]=m; return m; };
  const paint=c=>new THREE.MeshStandardMaterial({color:c,roughness:.28,metalness:.35});
  const glassDark=mat('#1A2233',{roughness:.12,metalness:.55});
  const rubber=mat('#1B1D22',{roughness:.85}), rim=mat('#C9CED6',{roughness:.25,metalness:.8});
  const headM=new THREE.MeshStandardMaterial({color:'#FFF3D6',emissive:'#FFE7A3',emissiveIntensity:1.2,roughness:.3});
  const tailM=new THREE.MeshStandardMaterial({color:'#E5484D',emissive:'#E5484D',emissiveIntensity:.8,roughness:.3});
  const geoC={}; const RB=(w,h,d,r)=>{ const k=[w,h,d,r].join(); return geoC[k]||(geoC[k]=new RoundedBoxGeometry(w,h,d,3,Math.min(r,w/2-.001,h/2-.001,d/2-.001))); };
  const mesh=(g,m,x=0,y=0,z=0,cast=true)=>{ const o=new THREE.Mesh(g,m); o.position.set(x,y,z); o.castShadow=cast; o.receiveShadow=true; return o; };
  const rb=(w,h,d,r,m,x,y,z)=>mesh(RB(w,h,d,r),m,x,y,z);   // centred
  const grp=(...c)=>{ const g=new THREE.Group(); c.forEach(o=>g.add(o)); return g; };
  // ---------- lights ----------
  const hemi=new THREE.HemisphereLight('#BFD3FF','#3A3550',1.1); scene.add(hemi);
  const sun=new THREE.DirectionalLight('#FFE8C8',2.4); sun.castShadow=true; sun.shadow.mapSize.set(2048,2048);
  Object.assign(sun.shadow.camera,{left:-26,right:26,top:26,bottom:-26,near:1,far:140}); sun.shadow.bias=-.0004; sun.shadow.normalBias=.03; sun.shadow.radius=4;
  scene.add(sun); scene.add(sun.target);
  const fill=new THREE.DirectionalLight('#9DB8FF',.5); fill.position.set(-30,20,10); scene.add(fill);
  const deskLight=new THREE.PointLight('#5EE6C4',0,14,1.6); scene.add(deskLight);
  // ---------- water ----------
  const wg=new THREE.PlaneGeometry(260,260,90,90); wg.rotateX(-Math.PI/2);
  const water=mesh(wg,new THREE.MeshStandardMaterial({color:'#1C4C7A',roughness:.22,metalness:.25,flatShading:true}),0,-.75,0,false); scene.add(water);
  const WP=wg.attributes.position, W0=Float32Array.from(WP.array);
  // ---------- islands ----------
  function island(w,d,top,side,x,z){ const g=new THREE.Group(); g.add(rb(w,.34,d,.17,mat(top),0,-.17,0)); g.add(rb(w-.25,1.2,d-.25,.3,mat(side,{roughness:.9}),0,-.9,0));
    const foam=mesh(RB(w+.9,.04,d+.9,.45),new THREE.MeshStandardMaterial({color:'#FFFFFF',transparent:true,opacity:.35,roughness:.5}),0,-.74,0,false); g.add(foam); g.userData.foam=foam;
    g.position.set(x,0,z); scene.add(g); return g; }
  const MAIN=island(15,12,'#D7DCE6','#5A5F78',0,0);
  MAIN.add(rb(13.4,.06,3.0,.2,mat('#39446A',{roughness:.7}),0,.03,4.0));                    // parking lot
  for(let i=0;i<6;i++) MAIN.add(rb(.08,.07,1.6,.03,mat('#E9EDF5'),-5+i*2,.06,4.0));           // bay lines
  const MK=CFG.market||'wa', LOCAL=MK==='local', DESERT=MK==='ksa', GREEN=MK==='ea', KIND_SR=CFG.showroom||'glass';
  const DELIV=LOCAL?'drive':DESERT?'truck':'ship';
  const IST={local:['#C9CED8','#5A5F78'],ksa:['#E9CFA0','#A9845A'],ea:['#A9CF86','#7A5A3A'],wa:['#E6CF98','#8E6A45']}[MK]||['#E6CF98','#8E6A45'];
  const LAG=island(6.5,5,IST[0],IST[1],-5,15), RIV=island(5.5,4.5,'#C9CED8','#5A5F78',11,9), PORT=island(5,6.5,'#B9C0CC','#4A5068',-14,0);
  const MOM=island(5,4,IST[0],IST[1],13,20), DAR=island(5,4,IST[0],IST[1],22,7);
  // ---------- small props ----------
  function tree(x,z,s=1,par=MAIN){ const g=grp(mesh(new THREE.CylinderGeometry(.08,.11,.6,8),mat('#7A5A3A'),0,.3,0), mesh(new THREE.SphereGeometry(.42,16,12),mat('#3E9A63',{roughness:.8}),0,.85,0), mesh(new THREE.SphereGeometry(.3,14,10),mat('#4FB577',{roughness:.8}),.18,1.12,.08));
    g.position.set(x,0,z); g.scale.setScalar(s); par.add(g); return g; }
  function palm(x,z,par){ const g=new THREE.Group(); let px=0,py=0; for(let i=0;i<6;i++){ const s=mesh(new THREE.CylinderGeometry(.09-i*.008,.11-i*.008,.42,8),mat(i%2?'#8A6440':'#7A5636'),px,py+.21,0); g.add(s); px+=.05; py+=.4; }
    const crown=new THREE.Group(); crown.position.set(px,py,0); for(let i=0;i<7;i++){ const l=mesh(new THREE.SphereGeometry(.5,12,8),mat('#3E9A63',{roughness:.7}),.45,-.12,0); l.scale.set(1.25,.08,.32); const p=new THREE.Group(); p.add(l); p.rotation.y=i/7*Math.PI*2; p.rotation.z=-.35; crown.add(p); }
    g.add(crown); g.userData.crown=crown; g.position.set(x,0,z); par.add(g); return g; }
  // ---------- cars (refined toy) ----------
  function car(col,kind='suv'){ const g=new THREE.Group(), body=new THREE.Group(); g.add(body); const P=paint(col);
    const L=kind==='sedan'?1.95:1.85, H=kind==='sedan'?.42:.5;
    body.add(rb(L,H,.92,.17,P,0,.3+H/2,0));
    if(kind==='pickup'){ body.add(rb(.9,.48,.86,.15,P,.35,.3+H+.22,0)); body.add(rb(.92,.3,.88,.1,glassDark,.35,.3+H+.26,0)); body.add(rb(.85,.12,.86,.05,P,-.48,.3+H+.04,0)); }
    else { const cl=kind==='sedan'?1.05:1.2, ch=kind==='sedan'?.36:.44, cx=kind==='sedan'?-.05:-.1;
      body.add(rb(cl,ch,.86,.15,P,cx,.3+H+ch/2-.02,0)); body.add(rb(cl+.02,ch*.62,.875,.1,glassDark,cx,.3+H+ch*.52,0));
      if(kind==='suv'){ [-.3,.3].forEach(zz=>body.add(rb(cl*.85,.04,.05,.02,mat('#2B2F36'),cx,.3+H+ch+.01,zz))); } }
    [[-.12,.28],[-.12,-.28]].forEach(([a,b])=>{});
    body.add(rb(.05,.09,.22,.03,headM,L/2-.01,.3+H*.62,.27)); body.add(rb(.05,.09,.22,.03,headM,L/2-.01,.3+H*.62,-.27));
    body.add(rb(.04,.08,.2,.03,tailM,-L/2+.01,.3+H*.62,.28)); body.add(rb(.04,.08,.2,.03,tailM,-L/2+.01,.3+H*.62,-.28));
    const wheels=[]; [[L/2-.42,.43],[L/2-.42,-.43],[-L/2+.42,.43],[-L/2+.42,-.43]].forEach(([x,z])=>{ const w=new THREE.Group(); const tg=new THREE.CylinderGeometry(.24,.24,.2,22); tg.rotateX(Math.PI/2);
      const rg=new THREE.CylinderGeometry(.14,.14,.21,16); rg.rotateX(Math.PI/2); w.add(mesh(tg,rubber)); w.add(mesh(rg,rim)); w.position.set(x,.24,z); g.add(w); wheels.push(w); });
    g.userData={body,wheels,P}; return g; }
  const RE=CFG.vertical==='realestate';
  function model(i){ const g=new THREE.Group(), body=new THREE.Group(); g.add(body);
    body.add(rb(1.4,.4,1.1,.08,mat('#F7F9FC',{roughness:.35}),0,.2,0)); body.add(rb(1.46,.05,1.16,.02,mat('#5EE6C4',{roughness:.4}),0,.42,0));
    const S=CFG.sell||'ready', kind=S==='villa'?'villa':S==='offplan'?(i%3===2?'apt':'tower'):S==='rent'?['apt','tower','apt','villa'][i%4]:(i%3===1?'apt':'tower'), y0=.45;
    if(kind==='tower'){ const h=1.15+((i*37)%5)*.14, tm=mat('#8FB8E8',{roughness:.12,metalness:.55}); body.add(rb(.66,h,.66,.12,tm,0,y0+h/2,0));
      for(let y=y0+.2;y<y0+h-.08;y+=.2) body.add(rb(.69,.035,.69,.015,mat('#F4F6FA',{roughness:.4}),0,y,0)); body.add(rb(.42,.09,.42,.04,mat('#2B3350'),0,y0+h+.04,0)); }
    else if(kind==='apt'){ const h=.72+((i*13)%3)*.14; body.add(rb(1.04,h,.66,.06,mat('#F1E9DC',{roughness:.6}),0,y0+h/2,0));
      for(let y=y0+.16;y<y0+h-.08;y+=.2) for(let x=-.34;x<=.35;x+=.23) body.add(rb(.14,.1,.03,.02,mat('#3A4566',{roughness:.3}),x,y,.33)); body.add(rb(1.08,.05,.7,.02,mat('#C9B79A'),0,y0+h,0)); }
    else { body.add(rb(1.0,.42,.72,.06,mat('#F4EBDD',{roughness:.7}),-.08,y0+.21,-.1)); body.add(rb(.62,.34,.62,.06,mat('#FBF6EE',{roughness:.7}),-.25,y0+.59,-.14));
      body.add(rb(1.06,.05,.78,.02,mat('#D9C6A6'),-.08,y0+.44,-.1)); body.add(rb(.66,.05,.66,.02,mat('#D9C6A6'),-.25,y0+.78,-.14));
      for(let k=0;k<3;k++) body.add(rb(.16,.22,.03,.06,mat('#3A3A48',{roughness:.4}),-.4+k*.3,y0+.2,.27));
      body.add(rb(.42,.03,.3,.02,new THREE.MeshStandardMaterial({color:'#4FB3E8',roughness:.1,metalness:.2,emissive:'#4FB3E8',emissiveIntensity:.15}),.42,y0+.02,.33)); }
    g.userData={body,wheels:[],P:null}; return g; }
  // ---------- person (stylised, no face) ----------
  function person(shirt,skin='#C68A5E'){ const g=new THREE.Group(), torso=new THREE.Group(); g.add(torso);
    const legM=mat('#2A3046'); [-.09,.09].forEach(z=>g.add(mesh(new THREE.CapsuleGeometry(.075,.3,4,10),legM,0,.22,z)));
    torso.position.y=.45; torso.add(mesh(new THREE.CapsuleGeometry(.19,.32,6,14),mat(shirt,{roughness:.75}),0,.25,0));
    const head=grp(mesh(new THREE.SphereGeometry(.17,20,16),mat(skin,{roughness:.7})), mesh(new THREE.SphereGeometry(.175,20,16,0,Math.PI*2,0,Math.PI*.5),mat('#1E1A18',{roughness:.9}),0,.02,0)); head.position.y=.72; torso.add(head);
    const armL=new THREE.Group(), armR=new THREE.Group(); [armL,armR].forEach((a,i)=>{ a.position.set(0,.5,i?-.24:.24); a.add(mesh(new THREE.CapsuleGeometry(.06,.3,4,10),mat(shirt,{roughness:.75}),0,-.18,0)); torso.add(a); });
    const phone=rb(.04,.2,.11,.02,new THREE.MeshStandardMaterial({color:'#111',emissive:'#5EE6C4',emissiveIntensity:0,roughness:.3}),.07,-.36,0); armR.add(phone);
    g.userData={torso,head,armL,armR,phone}; return g; }
  // ---------- showroom ----------
  const SR=new THREE.Group(); MAIN.add(SR); SR.position.set(-.5,0,-.6);
  const floorCol={glass:'#EEF1F6',warehouse:'#C9CDD5',lot:'#3A4566',none:'#3A4566'}[KIND_SR]||'#EEF1F6';
  const floor=rb(9.2,.12,6.2,.06,mat(floorCol,{roughness:KIND_SR==='glass'?.25:.8,metalness:KIND_SR==='glass'?.05:0}),0,.06,0); SR.add(floor);
  const glassM=new THREE.MeshStandardMaterial({color:'#9FD8FF',transparent:true,opacity:.22,roughness:.05,metalness:.3});
  let walls, roof=new THREE.Group(), glassF=rb(.01,.01,.01,.004,glassM,0,-5,0), glassR=glassF, signParent=roof, signPos=[0,.95,3.0];
  const lamps=[];
  if(KIND_SR==='glass'){
    const wallM=mat('#F4F6FA',{roughness:.55});
    const wallBack=rb(9.2,3.2,.24,.08,wallM,0,1.6,-3.0), wallLeft=rb(.24,3.2,6.2,.08,wallM,-4.5,1.6,0);
    glassF=rb(9.0,3.0,.06,.02,glassM,0,1.6,3.0); glassR=rb(.06,3.0,6.0,.02,glassM,4.5,1.6,0); glassF.castShadow=glassR.castShadow=false;
    const mull=[]; for(let i=0;i<5;i++) mull.push(rb(.08,3.0,.1,.03,mat('#2B3350',{roughness:.4,metalness:.4}),-4.4+i*2.2,1.6,3.02));
    walls=grp(wallBack,wallLeft,glassF,glassR,...mull);
    roof.add(rb(10.0,.36,7.0,.14,mat('#1E2752',{roughness:.5}),0,0,0)); roof.add(rb(9.4,.06,6.4,.03,mat('#2A3566'),0,.2,0));
  } else if(KIND_SR==='warehouse'){
    const cm=mat('#B7BEC9',{roughness:.5,metalness:.35}), rib=mat('#A3AAB6',{roughness:.45,metalness:.4});
    walls=new THREE.Group(); walls.add(rb(9.2,3.6,.22,.06,cm,0,1.8,-3.0)); walls.add(rb(.22,3.6,6.2,.06,cm,-4.5,1.8,0)); walls.add(rb(.22,3.6,6.2,.06,cm,4.5,1.8,0));
    for(let i=0;i<22;i++) walls.add(rb(.08,3.6,.08,.03,rib,-4.3+i*.41,1.8,-2.86));
    for(let i=0;i<14;i++){ walls.add(rb(.08,3.6,.08,.03,rib,-4.36,1.8,-2.8+i*.42)); walls.add(rb(.08,3.6,.08,.03,rib,4.36,1.8,-2.8+i*.42)); }
    walls.add(rb(.06,.5,4.6,.02,glassM,4.62,2.9,0));                                   // high window strip
    [-4.3,4.3].forEach(x=>walls.add(rb(.4,3.6,.4,.06,mat('#2B3350',{roughness:.4,metalness:.4}),x,1.8,3.0)));
    walls.add(rb(9.0,.5,.5,.2,mat('#2B3350',{roughness:.4,metalness:.4}),0,3.45,3.0));      // rolled-up door housing
    walls.add(rb(8.4,.05,.6,.02,mat('#F2B233',{roughness:.6}),0,.13,2.7));                  // safety stripe
    const rm=mat('#5C6678',{roughness:.45,metalness:.4});
    const r1=rb(10.2,.28,3.9,.1,rm,0,.35,-1.6); r1.rotation.x=-.2; const r2=rb(10.2,.28,3.9,.1,rm,0,.35,1.6); r2.rotation.x=.2; roof.add(r1); roof.add(r2);
    roof.add(rb(10.3,.2,.3,.08,mat('#3A4252'),0,.72,0)); roof.position.y=.3; signPos=[0,.6,3.45];
  } else if(KIND_SR==='none'){   // no showroom: a small glass office pod with the AI desk, stock parked in the open
    walls=new THREE.Group(); const pf=mat('#2B3350',{roughness:.4,metalness:.4});
    walls.add(rb(3.7,.1,2.9,.05,mat('#EEF1F6',{roughness:.3}),-3.0,.17,-1.8));
    walls.add(rb(3.6,2.9,.06,.02,glassM,-3.0,1.6,-.4)); walls.add(rb(.06,2.9,2.8,.02,glassM,-1.2,1.6,-1.8)); walls.add(rb(3.6,2.9,.12,.04,mat('#F4F6FA'),-3.0,1.6,-3.2)); walls.add(rb(.12,2.9,2.8,.04,mat('#F4F6FA'),-4.8,1.6,-1.8));
    [[-4.8,-.4],[-1.2,-.4],[-1.2,-3.2]].forEach(([x,z])=>walls.add(rb(.1,2.95,.1,.04,pf,x,1.6,z)));
    for(let i=0;i<5;i++) walls.add(rb(.08,.07,1.4,.03,mat('#E9EDF5'),-.3+i*1.15,.13,-.4));
    for(let i=0;i<5;i++) walls.add(rb(.08,.07,1.4,.03,mat('#E9EDF5'),-.3+i*1.15,.13,1.5));
    roof.add(rb(3.9,.18,3.1,.08,mat('#1E2752',{roughness:.5}),0,0,0)); roof.add(rb(3.9,.08,.08,.04,mat('#5EE6C4'),0,-.02,1.55));
    const pylon=new THREE.Group(); pylon.add(rb(.3,4.6,.3,.08,pf,0,2.3,0)); pylon.position.set(3.6,0,3.6); pylon.rotation.y=-Math.PI/4; SR.add(pylon); signParent=pylon; signPos=[0,4.4,.2];
    [[4.2,-2.9],[-.2,3.3]].forEach(([x,z])=>{ const l=grp(rb(.1,2.6,.1,.04,pf,0,1.3,0),rb(.5,.12,.25,.05,new THREE.MeshStandardMaterial({color:'#FFF3D6',emissive:'#FFE7A3',emissiveIntensity:0}),.2,2.6,0)); l.position.set(x,0,z); SR.add(l); lamps.push(l.children[1].material); });
  } else {   // open lot: fence, bunting, cabin office + canopy over the AI desk
    walls=new THREE.Group(); const pm=mat('#E9EDF5',{roughness:.5});
    for(let i=0;i<=10;i++){ walls.add(rb(.12,.9,.12,.05,pm,-4.5+i*.9,.45,-3.0)); } for(let i=1;i<=6;i++){ walls.add(rb(.12,.9,.12,.05,pm,-4.5,.45,-3.0+i)); walls.add(rb(.12,.9,.12,.05,pm,4.5,.45,-3.0+i)); }
    walls.add(rb(9.1,.08,.06,.03,pm,0,.8,-3.0)); walls.add(rb(.06,.08,6.1,.03,pm,-4.5,.8,0)); walls.add(rb(.06,.08,6.1,.03,pm,4.5,.8,0));
    const flagCols=['#5EE6C4','#F2B233','#E5484D','#4C7DFF','#FFFFFF'];
    [[-4.5,-3.0],[4.5,-3.0],[4.5,3.0],[-4.5,3.0]].forEach(([x,z])=>walls.add(rb(.1,3.0,.1,.04,pm,x,1.5,z)));
    const bunt=(a,b)=>{ for(let i=1;i<12;i++){ const u=i/12, x=lerp(a[0],b[0],u), z=lerp(a[1],b[1],u), y=2.9-Math.sin(u*Math.PI)*.5; const tri=new THREE.Mesh(new THREE.ConeGeometry(.12,.3,3),mat(flagCols[i%5],{roughness:.6})); tri.rotation.x=Math.PI; tri.position.set(x,y-.15,z); walls.add(tri); } };
    bunt([-4.5,-3.0],[4.5,-3.0]); bunt([4.5,-3.0],[4.5,3.0]); bunt([-4.5,-3.0],[-4.5,3.0]);
    [[-4.6,-3.1],[-1.4,-3.1],[-4.6,-.5],[-1.4,-.5]].forEach(([x,z])=>walls.add(rb(.1,3.1,.1,.04,mat('#2B3350'),x+1.6,1.55,z+1.2-.0)));
    roof.add(rb(3.6,.14,2.8,.07,mat('#EAF7F3',{roughness:.6}),0,0,0)); roof.add(rb(3.7,.1,.1,.05,mat('#5EE6C4'),0,-.05,1.4)); roof.position.set(-3.0,3.1,-1.8);
    const pylon=new THREE.Group(); pylon.add(rb(.3,4.6,.3,.08,mat('#2B3350'),0,2.3,0)); pylon.position.set(3.6,0,3.6); pylon.rotation.y=-Math.PI/4; SR.add(pylon); signParent=pylon; signPos=[0,4.4,.2];
    for(let i=0;i<6;i++) walls.add(rb(.08,.07,1.4,.03,mat('#E9EDF5'),-3.4+i*1.6,.13,.55));
    [[4.2,3.4],[-4.2,3.4]].forEach(([x,z])=>{ const l=grp(rb(.1,2.6,.1,.04,mat('#2B3350'),0,1.3,0),rb(.5,.12,.25,.05,new THREE.MeshStandardMaterial({color:'#FFF3D6',emissive:'#FFE7A3',emissiveIntensity:0}),.2,2.6,0)); l.position.set(x,0,z); SR.add(l); lamps.push(l.children[1].material); });
  }
  SR.add(walls); SR.add(roof); roof.userData.b={glass:[0,3.38,0],warehouse:[0,3.78,0],lot:[-3.0,3.15,-1.8],none:[-3.0,3.15,-1.8]}[KIND_SR];
  // roof sign: logo + name on a canvas texture
  const sc=document.createElement('canvas'); sc.width=1024; sc.height=256; const sctx=sc.getContext('2d');
  const signTex=new THREE.CanvasTexture(sc); signTex.colorSpace=THREE.SRGBColorSpace; signTex.anisotropy=4;
  function drawSign(img){ sctx.fillStyle='#0E1638'; sctx.fillRect(0,0,1024,256); if(img){ const r=Math.min(200/img.width,200/img.height); sctx.drawImage(img,28,28+(200-img.height*r)/2,img.width*r,img.height*r); }
    const label=CFG.base?CFG.sign_generic:CFG.company_upper; sctx.fillStyle='#FFFFFF'; sctx.font='700 64px Inter, sans-serif'; let fs=64; while(sctx.measureText(label).width>(img?740:960) && fs>30){ fs-=2; sctx.font=`700 ${fs}px Inter, sans-serif`; }
    sctx.fillText(label, img?252:32, 150); sctx.fillStyle='#5EE6C4'; sctx.fillRect(img?252:32,180,90,8); signTex.needsUpdate=true; }
  drawSign(null);
  if(CFG.logo && CFG.logo.image && !CFG.base){ const im=new Image(); im.onload=()=>drawSign(im); im.src=CFG.logo.image; }
  const sign=new THREE.Group(); const sp=rb(4.6,1.15,.16,.08,mat('#0E1638',{roughness:.4}),0,0,0); sign.add(sp);
  const face=new THREE.Mesh(new THREE.PlaneGeometry(4.4,1.1),new THREE.MeshStandardMaterial({map:signTex,roughness:.5,emissive:'#ffffff',emissiveMap:signTex,emissiveIntensity:.35})); face.position.z=.085; sign.add(face);
  sign.position.set(...signPos); signParent.add(sign); if(KIND_SR==='lot'||KIND_SR==='none') sign.scale.setScalar(.8);
  // interior cars (10) — hero LC300 at index 4
  const CARC=['#F2F4F6','#25282E','#9C2A2A','#B9BEC6','#F2F4F6','#1F2A44','#5C6470','#E9E6DE','#2F6E4F','#C9CDD2'];
  const KIND=['suv','sedan','suv','pickup','suv','suv','sedan','pickup','suv','sedan'];
  const SLOT=[[.6,-2.1],[2.8,-2.1],[-3.2,-.4],[-1.0,-.4],[1.2,-.4],[3.3,-.4],[-3.2,1.5],[-1.0,1.5],[1.2,1.5],[3.3,1.5]];
  const HERO=4;
  const icars=SLOT.map(([x,z],i)=>{ const c=RE?model(i):car(CARC[i],KIND[i]); c.position.set(x,.12,z); c.scale.setScalar(.9); SR.add(c); return c; });
  // status pins above cars (stock beat)
  const STATUS=['ready','ready','hold','ready','ready','photo','ready','hold','photo','ready'];
  const pinCol={ready:'#22A06B',hold:'#F59E0B',photo:'#E5484D'};
  const pins=SLOT.map(([x,z],i)=>{ const m=new THREE.MeshStandardMaterial({color:pinCol[STATUS[i]],roughness:.35,emissive:pinCol[STATUS[i]],emissiveIntensity:.25});
    const cone=new THREE.ConeGeometry(.16,.34,16); cone.rotateX(Math.PI); const g=grp(mesh(new THREE.SphereGeometry(.2,18,14),m,0,.42,0),mesh(cone,m,0,.17,0)); g.position.set(x,RE?2.45:1.55,z); SR.add(g); return g; });
  const ringM=new THREE.MeshStandardMaterial({color:'#8B5CF6',emissive:'#8B5CF6',emissiveIntensity:1,transparent:true,opacity:.8});
  const rings=SLOT.map(([x,z],i)=>{ const r=mesh(new THREE.TorusGeometry(1.1,.04,8,48),ringM.clone(),x,.16,z,false); r.rotation.x=Math.PI/2; SR.add(r); return r; });
  // the AI desk + monitor (faces the camera diagonal)
  const desk=new THREE.Group(); desk.position.set(-3.2,.12,-2.0); desk.rotation.y=Math.PI/4; SR.add(desk);
  desk.add(rb(2.4,.12,1.0,.05,mat('#F7F9FC',{roughness:.3}),0,.86,0)); desk.add(rb(2.2,.8,.9,.1,mat('#5EE6C4',{roughness:.45}),0,.4,-.02));
  const monitor=new THREE.Group(); monitor.position.set(0,.92,-.25); desk.add(monitor);
  const MW=1.63, MH=1.10; const bez=rb(MW+.12,MH+.12,.08,.04,mat('#15192A',{roughness:.35,metalness:.3}),0,MH/2+.38,0); monitor.add(bez);
  const scrM=new THREE.MeshStandardMaterial({color:'#0E1638',emissive:'#5EE6C4',emissiveIntensity:.15,roughness:.2});
  const screen=new THREE.Mesh(new THREE.PlaneGeometry(MW,MH),scrM); screen.position.set(0,MH/2+.38,.045); monitor.add(screen);
  monitor.add(rb(.12,.34,.08,.03,mat('#15192A'),0,.18,0)); monitor.add(rb(.6,.04,.34,.02,mat('#15192A'),0,.02,0));
  monitor.rotation.x=-.08;
  // hologram Paralax mark above the desk
  const shp=(pts)=>{ const s=new THREE.Shape(); pts.forEach(([x,y],i)=>i?s.lineTo(x,-y):s.moveTo(x,-y)); return s; };
  const exo={depth:3,bevelEnabled:true,bevelSize:.6,bevelThickness:.6,bevelSegments:2};
  const markM1=new THREE.MeshStandardMaterial({color:'#FFFFFF',emissive:'#FFFFFF',emissiveIntensity:.6,roughness:.3}), markM2=new THREE.MeshStandardMaterial({color:'#5EE6C4',emissive:'#5EE6C4',emissiveIntensity:.9,roughness:.3});
  const mark=grp(new THREE.Mesh(new THREE.ExtrudeGeometry(shp([[14,0],[23,0],[9,22],[0,22]]),exo),markM1),new THREE.Mesh(new THREE.ExtrudeGeometry(shp([[27,10],[36,10],[22,32],[13,32]]),exo),markM2));
  mark.children.forEach(m=>m.position.set(-18,16,-1.5)); const holo=new THREE.Group(); holo.add(mark); mark.scale.setScalar(.013); holo.position.set(.9,2.9,-.25); desk.add(holo);
  // plants in the showroom
  tree(-4.0,2.5,.7,SR); tree(4.0,-2.6,.7,SR);
  // outside lot cars + trees
  const lot=[['#F2F4F6','suv',-3.6],['#9C2A2A','sedan',-1.2],['#25282E','suv',1.2],['#B9BEC6','pickup',3.6]].slice(LOCAL||DESERT?1:0).map(([c,k,x])=>{ const o=car(c,k); o.position.set(x,0,4.0); o.rotation.y=Math.PI/2; MAIN.add(o); return o; });
  tree(-6.6,-5,1.1); tree(-6.7,3,1); tree(6.6,-4.8,1.1); tree(6.5,2.2,.9); tree(-6.2,5.2,.8);
  // ---------- Lagos: buyer, house, palms ----------
  let house=new THREE.Group(), palms=[], towers=[], buyerCar=null;
  function towerSet(par,hs,xs){ hs.forEach((h,i)=>{ const g=new THREE.Group(); const tm=new THREE.MeshStandardMaterial({color:'#8FB8E8',roughness:.12,metalness:.6,emissive:'#FFE2A8',emissiveIntensity:0});
      g.add(rb(1.3,h,1.3,.25,tm,0,h/2,0)); for(let y=.6;y<h-.2;y+=.6) g.add(rb(1.34,.06,1.34,.03,mat('#E9EDF5',{roughness:.4}),0,y,0)); g.add(rb(1.0,.2,1.0,.1,mat('#2B3350'),0,h+.1,0));
      g.position.set(xs[i][0],0,xs[i][1]); par.add(g); towers.push(tm); }); }
  function villa(par,x,z,s=1){ const g=new THREE.Group(); g.add(rb(2.0,1.2,1.5,.1,mat('#F4EBDD',{roughness:.7}),0,.6,0)); g.add(rb(2.1,.14,1.6,.05,mat('#D9C6A6'),0,1.25,0));
    for(let i=0;i<3;i++) g.add(rb(.32,.62,.05,.14,mat('#3A3A48',{roughness:.4}),-.6+i*.6,.55,.76)); g.position.set(x,0,z); g.scale.setScalar(s); par.add(g); return g; }
  function dune(par,x,z,s){ const d=mesh(new THREE.SphereGeometry(1,20,12),mat(IST[0],{roughness:.95}),x,0,z); d.scale.set(1.3*s,.32*s,.9*s); par.add(d); }
  let bridgeOn=LOCAL||DESERT;
  if(DESERT){ villa(LAG,1.4,-.9); const tw=new THREE.Group(); tw.add(rb(.9,4.2,.9,.3,new THREE.MeshStandardMaterial({color:'#9FB8D6',roughness:.15,metalness:.55}),0,2.1,0)); tw.add(rb(.5,.6,.5,.2,mat('#2B3350'),0,4.5,0)); tw.position.set(2.5,0,1.2); LAG.add(tw);
    palms=[palm(-2.5,-1.5,LAG),palm(-2.3,1.6,LAG)]; dune(LAG,-1.6,.3,.9); villa(MOM,-.6,-.4,.8); dune(MOM,1.2,.6,.8); villa(DAR,.4,-.5,.8); dune(DAR,-1.2,.7,.8); }
  if(LOCAL){ towerSet(LAG,[4.6,3.3,2.4],[[1.8,-1.2],[.2,-1.5],[2.6,.6]]); palms=[palm(-2.5,-1.4,LAG),palm(-2.4,1.5,LAG)];
    towerSet(MOM,[3.6,2.6],[[-.8,-.6],[1.0,.2]]); towerSet(DAR,[5.2,2.2],[[0,-.4],[1.6,.6]]); }
  if(bridgeOn){
    // causeway to the showroom island
    const bridge=new THREE.Group(); bridge.add(rb(1.9,.22,6.6,.08,mat('#3A4566',{roughness:.7}),0,-.02,0)); [-1,1].forEach(x=>bridge.add(rb(.08,.3,6.6,.03,mat('#E9EDF5'),x*.95,.2,0)));
    for(let z=-2.6;z<=2.6;z+=1.3) bridge.add(rb(.4,1.0,.4,.08,mat('#5A5F78'),0,-.6,z)); bridge.position.set(-4,0,9.3); scene.add(bridge);
    if(LOCAL){ buyerCar=car('#2E6ADF','sedan'); buyerCar.position.set(1.0,0,1.4); buyerCar.rotation.y=Math.PI/2; LAG.add(buyerCar); } }
  if(!LOCAL&&!DESERT){ house.add(rb(1.8,1.3,1.5,.12,mat('#E9B07A'),0,.65,0)); const rf=new THREE.Mesh(new THREE.CylinderGeometry(1.25,1.25,1.7,3),mat('#A0482E',{roughness:.7})); rf.rotation.z=Math.PI/2; rf.rotation.y=Math.PI/2; rf.scale.set(1,1,.62); rf.position.y=1.62; house.add(rf); house.position.set(1.6,0,-.8); LAG.add(house);
    palms=[palm(-2.4,-1.4,LAG),palm(-2.0,1.6,LAG),palm(2.6,1.5,LAG)]; if(GREEN){ palms.push(palm(.4,-1.8,LAG)); tree(2.5,-1.9,.9,LAG); } }
  const buyer=person('#2E6ADF'); buyer.position.set(-.4,0,.6); buyer.rotation.y=Math.PI*.15; buyer.scale.setScalar(1.25); LAG.add(buyer);
  // ---------- rival dealer ----------
  const rival=new THREE.Group(); rival.add(rb(3.6,1.8,2.6,.14,mat('#6B4A3A'),0,.9,0)); rival.add(rb(3.9,.24,2.9,.1,mat('#3A2A22'),0,1.92,0)); rival.add(rb(2.2,.5,.1,.05,mat('#F59E0B',{emissive:'#F59E0B',emissiveIntensity:.5}),0,2.4,1.2));
  const rcar=car('#F2F4F6','suv'); rcar.position.set(-.6,0,1.9); rcar.rotation.y=Math.PI/2; rival.add(rcar); RIV.add(rival);
  // ---------- port + ship ----------
  PORT.add(rb(1.2,.2,6.4,.06,mat('#A7784A',{roughness:.8}),2.4,.1,0));
  const crane=new THREE.Group(); const cy=mat('#F2B233',{roughness:.5}); crane.add(rb(.3,3.6,.3,.06,cy,0,1.8,0)); crane.add(rb(3.2,.26,.26,.06,cy,1.2,3.6,0)); crane.add(rb(.5,.4,.5,.06,cy,-.2,3.6,0)); crane.position.set(.3,0,-1.4); PORT.add(crane);
  const ship=new THREE.Group(); ship.add(rb(5.2,.9,1.7,.3,mat('#1F2A44',{roughness:.45}),0,.15,0)); ship.add(rb(5.0,.18,1.6,.08,mat('#B4262B'),0,-.25,0));
  ship.add(rb(1.1,1.1,1.4,.12,mat('#F4F6FA'),-1.9,1.1,0)); ship.add(rb(.4,.5,.4,.08,mat('#1B2347'),-2.1,1.9,0));
  [['#2F6E4F',-.6],['#D97706',.2]].forEach(([c,x])=>ship.add(rb(.75,.55,1.3,.06,mat(c,{roughness:.6}),x,.9,0)));
  const shipCar=car('#F2F4F6','suv'); shipCar.scale.setScalar(.8); shipCar.position.set(1.5,.6,0); ship.add(shipCar);
  scene.add(ship);
  let truck=null; if(DESERT){ truck=new THREE.Group(); const tb=new THREE.Group(); truck.add(tb);
    tb.add(rb(1.1,1.0,1.0,.16,paint('#F4F6FA'),1.6,.75,0)); tb.add(rb(.5,.42,.96,.1,glassDark,1.95,.95,0)); tb.add(rb(3.4,.22,1.0,.06,mat('#2B3350',{roughness:.5}),-.7,.42,0));
    [[1.6,.45],[1.6,-.45],[-.2,.45],[-.2,-.45],[-1.6,.45],[-1.6,-.45]].forEach(([x,z])=>{ const tg=new THREE.CylinderGeometry(.24,.24,.2,18); tg.rotateX(Math.PI/2); tb.add(mesh(tg,rubber,x,.24,z)); });
    const tc=car('#F2F4F6','suv'); tc.scale.setScalar(.82); tc.position.set(-.7,.53,0); tb.add(tc); truck.userData.body=tb; truck.visible=false; scene.add(truck); }
  // ---------- far islands ----------
  if(!LOCAL&&!DESERT){ palm(-1.5,-.8,MOM); palm(1.5,.9,DAR); } const mb=person('#D97706'); mb.position.set(.4,0,.3); mb.scale.setScalar(1.2); MOM.add(mb); const db=person('#B4262B'); db.position.set(-.3,0,.2); db.scale.setScalar(1.2); DAR.add(db);
  // ---------- signal arcs ----------
  function arc(a,b,h){ const m=a.clone().add(b).multiplyScalar(.5); m.y+=h; return new THREE.QuadraticBezierCurve3(a,m,b); }
  function trail(curve,col,rad=.07){ const g=new THREE.TubeGeometry(curve,80,rad,8,false); const m=new THREE.MeshStandardMaterial({color:col,emissive:col,emissiveIntensity:1.4,transparent:true,opacity:.9}); const o=new THREE.Mesh(g,m); o.userData.n=g.index.count; g.setDrawRange(0,0); scene.add(o); return o; }
  const orbM=new THREE.MeshStandardMaterial({color:'#FFFFFF',emissive:'#5EE6C4',emissiveIntensity:2.2});
  const orb=new THREE.Mesh(new THREE.SphereGeometry(.28,20,16),orbM); scene.add(orb);
  const halo=new THREE.Sprite(new THREE.SpriteMaterial({map:(()=>{ const c=document.createElement('canvas'); c.width=c.height=128; const x=c.getContext('2d'); const g=x.createRadialGradient(64,64,0,64,64,64); g.addColorStop(0,'rgba(94,230,196,1)'); g.addColorStop(1,'rgba(94,230,196,0)'); x.fillStyle=g; x.fillRect(0,0,128,128); const t=new THREE.CanvasTexture(c); return t; })(),transparent:true,depthWrite:false})); halo.scale.set(2.2,2.2,1); scene.add(halo);
  const W2=(o,x,y,z)=>{ const v=V(x,y,z); return o.localToWorld(v); };
  scene.updateMatrixWorld(true);
  const pBuyer=W2(LAG,-.4,1.9,.6), pDesk=W2(desk,0,2.3,-.25), pRival=W2(RIV,0,2.4,0), pShowFront=W2(SR,0,2.0,3.0), pMom=W2(MOM,.4,1.8,.3), pDar=W2(DAR,-.3,1.8,.2);
  const A_msg=arc(pBuyer,pShowFront,6), A_rival=arc(pBuyer,pRival,4), A_desk=arc(pBuyer,pDesk,7), A_mom=arc(pMom,pDesk,8), A_dar=arc(pDar,pDesk,8);
  const tr_msg=trail(A_msg,'#5EE6C4'), tr_rival=trail(A_rival,'#F59E0B'), tr_desk=trail(A_desk,'#5EE6C4',.08), tr_mom=trail(A_mom,'#5EE6C4'), tr_dar=trail(A_dar,'#5EE6C4');
  const shipPath=new THREE.CatmullRomCurve3([W2(PORT,4.2,0,-.5),V(-8,0,4),V(-6,0,9),W2(LAG,1.5,0,-3.4)]);
  const drivePath=new THREE.CatmullRomCurve3([V(-4,0,16.4),V(-4,0,13.4),V(-4,.0,9.3),V(-4,0,6.2),V(-3.7,0,4.9),V(-3.6,0,4.0)]);
  const truckPath=new THREE.CatmullRomCurve3([V(-3.6,0,4.2),V(-4,0,6.2),V(-4,0,9.3),V(-4,0,12.6),V(-4.3,0,14.2)]);
  // monitor geometry in world space (for camera shots and the dashboard overlay)
  const monWorld=(u,v)=>screen.localToWorld(V((u-.5)*MW,(.5-v)*MH,0));          // u,v in 0..1 across the screen
  const monNormal=()=>{ const n=V(0,0,1).applyQuaternion(screen.getWorldQuaternion(new THREE.Quaternion())); return n.normalize(); };
  TOY={THREE,R,scene,cam,V,sun,hemi,fill,deskLight,water,WP,W0,MAIN,LAG,RIV,PORT,MOM,DAR,SR,walls,roof,sign,icars,lot,pins,rings,desk,monitor,holo,scrM,screen,house,palms,buyer,rival,ship,shipCar,
    crane,orb,halo,tr_msg,tr_rival,tr_desk,tr_mom,tr_dar,A_msg,A_rival,A_desk,A_mom,A_dar,shipPath,drivePath,truckPath,truck,DELIV,buyerCar,towers,lamps,LOCAL,RE,monWorld,monNormal,MW,MH,HERO,STATUS,glassF,glassR};
  return TOY;
}

/* ---------- timeline ---------- */
const T={};
T.tiles=.12; T.walls=Math.max(.5,W('your-0.1','hook')); T.roof=W(CFG.place||'showroom','hook'); T.cars=W('never-0.15','hook'); T.sign=W('misses-0.1','hook');
T.night=S.problem.start; T.clock=W('Two','problem'); T.lagos=W(((CFG.anch&&CFG.anch.lagos)||'buyer')+'-0.25','problem'); T.msg=W('wants-0.1','problem'); T.path=W(((CFG.anch&&CFG.anch.path)||'Land')+'-0.1','problem'); T.hit=T.path+1.1; T.zz=W((CFG.anch&&CFG.anch.dark||'dark')+'-0.05','problem');
T.sun=W('By-0.1','problem'); T.sun1=W(((CFG.anch&&CFG.anch.bought)||'bought')+'-0.05','problem'); T.rival=W(((CFG.anch&&CFG.anch.bought)||'bought')+'+0.05','problem'); T.lost=W('else-0.1','problem');
T.rew0=S.reply.start; T.rew1=S.reply.vo-.05; T.lift=W('Paralax','reply'); T.desk=W('desk-0.15','reply'); T.zIn=W('checks-0.55','reply'); T.dInv=W('real-0.1','reply'); T.find=W('finds','reply'); T.exact=W('exact-0.05','reply');
T.dBack=W('replies-0.25','reply'); T.rep=W('seconds-0.1','reply'); T.zOut=W('seconds+0.25','reply'); T.fly=T.zOut+.55; T.fly1=T.fly+1.15; T.quote=W((CFG.anch&&CFG.anch.quote||'quote')+'-0.1','reply');
T.stock=S.stock.start; T.count=W('Every','stock'); T.tagR=W('Ready-0.05','stock'); T.tagH=W('hold-0.05','stock'); T.tagP=W('missing-0.05','stock'); T.att=W('attention-0.1','stock');
T.zP=S.profile.start-.1; T.p1=W((CFG.anch&&CFG.anch.p1||'Port')+'-0.05','profile'); T.p2=W(((CFG.anch&&CFG.anch.p2)||'buyer')+'-0.05','profile'); T.p3=W('exact','profile'); T.sum=T.p3+.7; T.zPout=S.follow.start-.35;
T.day0=S.follow.start+.1; T.day1=W('follow-up-0.2','follow'); T.send=W('leaves-0.15','follow'); T.send1=T.send+1.0; T.sail=W((CFG.anch&&CFG.anch.sail||'sails')+'-0.4','follow');
T.out=S.list.start; T.mom=W('Every+0.15','list'); T.dar=W("every#2","list"); T.conv=W('one-0.1','list'); T.zDeals=W('pipeline-0.55','list');
T.end=S.cta.start;
/* camera shots: wide = world target + distance along the iso diagonal; mon = a region of the monitor */
const ISO=[1,.82,1];
const SHOTS=[
  [0,.01,{w:[0,1.0,.5],d:76}], [T.cars-.4,1.2,{w:[0,1.2,.6],d:66}],
  [T.night-.2,1.1,{w:[-2.5,0,7],d:92}], [T.rival-.5,1.0,{w:[2,0,9],d:96}],
  [T.rew0,.9,{w:[0,1,.3],d:70}], [T.lift-.1,1.2,{w:[-1,1.2,-.6],d:50}], [T.desk+.2,.9,{w:[-3.2,1.9,-2.4],d:26}],
  [T.zIn,1.0,{m:[.62,.5],mw:.5}], [T.dInv+.05,.55,{m:[.56,.35],mw:.62}], [T.dBack,.5,{m:[.62,.5],mw:.5}],
  [T.zOut,1.1,{w:[-2.5,0,7],d:80}],
  [T.stock-.1,1.2,{w:[-.2,.4,-.3],d:44}],
  [T.zP,1.1,{m:[.8,.45],mw:.42}], ...((CFG.market==='local'||CFG.market==='ksa')?[[T.zPout,1.0,{w:[-3,0,8],d:82}],[T.sail,1.6,{w:[-3.4,0,6.5],d:62}]]:[[T.zPout,1.0,{w:[-5,0,4],d:96}],[T.sail,1.6,{w:[-6,0,7],d:92}]]),
  [T.out-.1,1.3,{w:[5,0,9],d:132}], [T.zDeals,1.1,{m:[.5,.4],mw:.8}] ];
function shotState(s){ const {V}=TOY;
  if(s.m){ const p=TOY.monWorld(s.m[0],s.m[1]), n=TOY.monNormal(); n.y+=.05; n.normalize(); const wv=TOY.MW*s.mw; const d=(wv/2)/Math.tan(Math.atan(Math.tan(11*Math.PI/180)*1080/1920));
    return {t:p, dir:n, d}; }
  return {t:V(...s.w), dir:V(...ISO).normalize(), d:s.d}; }
function camAt(t){ let a=shotState(SHOTS[0][2]); for(const [t0,dur,s] of SHOTS){ if(t<t0) break; const b=shotState(s), p=EZ.inOutCubic(prog(t,t0,dur));
    a={t:a.t.clone().lerp(b.t,p), dir:a.dir.clone().lerp(b.dir,p).normalize(), d:Math.exp(lerp(Math.log(a.d),Math.log(b.d),p))}; } return a; }

/* ---------- animation helpers (Disney principles, mature timing) ---------- */
// drop-in with anticipation stretch, squash on impact, damped follow-through
function land(o,t,t0,h=6,base=0){ const fall=.42; if(t<t0-fall){ o.visible=false; return 0; } o.visible=true;
  if(t<t0){ const u=(t-(t0-fall))/fall; o.position.y=base+h*(1-u*u); const st=lerp(1,1.14,u); o.scale.set(1/Math.sqrt(st),st,1/Math.sqrt(st)); return 0; }
  const u=t-t0, a=Math.exp(-6.5*u)*Math.cos(15*u); o.position.y=base; o.scale.set(1+.1*a,1-.2*a,1+.1*a); return a; }
// a car lands: wheels touch first, the body keeps going and springs back (secondary motion)
function carLand(c,t,t0,base=0){ const a=land(c,t,t0,5,base); c.scale.set(1,1,1); if(!c.visible) return;
  const u=t-t0, b=c.userData.body; if(u<0){ b.position.y=.05; b.rotation.z=0; return; }
  b.position.y=-.12*Math.exp(-5*u)*Math.cos(12*u+.2); b.rotation.z=.05*Math.exp(-4*u)*Math.sin(10*u); }
function rise(o,t,t0,d=.7,base=-2){ if(t<t0){ o.visible=false; return; } o.visible=true; const s=spring(t-t0,[140,14]); o.position.y=lerp(base,0,s); }

/* ---------- sky ---------- */
const sk=$('sky'), skx=sk.getContext('2d'); let rs=11; const rnd2=()=>{ rs=(rs*9301+49297)%233280; return rs/233280; }; const STAR=[]; for(let i=0;i<120;i++) STAR.push([rnd2()*1080,rnd2()*1200,.8+rnd2()*2.2,rnd2()*6]);
function dayK(t){ if(t<T.night) return .55; if(t<T.sun) return EZ.inOutCubic(1-prog(t,T.night,1.0))*.55;
  if(t<T.rew0) return EZ.inOutCubic(prog(t,T.sun,T.sun1-T.sun)); if(t<T.rew1) return lerp(1,0,EZ.inOutCubic(prog(t,T.rew0,T.rew1-T.rew0)));
  if(t<T.stock) return 0; if(t<T.day0) return EZ.inOutCubic(prog(t,T.stock,3.2))*.8;
  if(t<T.send){ const u=prog(t,T.day0,T.send-T.day0); return .8-.75*Math.sin(u*Math.PI); }      // a day passes: dusk → night → dawn
  return .8+EZ.inOutCubic(prog(t,T.send,2))*.2; }
function drawSky(t,k){ const g=skx.createLinearGradient(0,0,0,1920), mx=(a,b)=>mixc(hex(a),hex(b),k);
  g.addColorStop(0,mx('#0A1030','#F6C08E')); g.addColorStop(.4,mx('#152052','#D6E3F5')); g.addColorStop(1,mx('#1E2A66','#EEF3FA')); skx.fillStyle=g; skx.fillRect(0,0,1080,1920);
  if(k<.6){ const a=1-k/.6; STAR.forEach(([x,y,r,tw])=>{ skx.globalAlpha=a*(.3+.55*Math.abs(Math.sin(t*1.2+tw))); skx.fillStyle='#fff'; skx.beginPath(); skx.arc(x,y,r,0,Math.PI*2); skx.fill(); }); skx.globalAlpha=1; } }

/* ---------- dashboard on the monitor (real Paralax UI, projected with a homography) ---------- */
function solve8(A,b){ const n=8; for(let i=0;i<n;i++){ let mx=i; for(let r=i+1;r<n;r++) if(Math.abs(A[r][i])>Math.abs(A[mx][i])) mx=r; [A[i],A[mx]]=[A[mx],A[i]]; [b[i],b[mx]]=[b[mx],b[i]];
  for(let r=i+1;r<n;r++){ const f=A[r][i]/A[i][i]; for(let c=i;c<n;c++) A[r][c]-=f*A[i][c]; b[r]-=f*b[i]; } } const x=new Array(n).fill(0); for(let i=n-1;i>=0;i--){ let s=b[i]; for(let c=i+1;c<n;c++) s-=A[i][c]*x[c]; x[i]=s/A[i][i]; } return x; }
function homo(from,to){ const A=[],b=[]; for(let i=0;i<4;i++){ const [x,y]=from[i],[X,Y]=to[i]; A.push([x,y,1,0,0,0,-x*X,-y*X]); b.push(X); A.push([0,0,0,x,y,1,-x*Y,-y*Y]); b.push(Y); }
  const h=solve8(A,b); return `matrix3d(${h[0]},${h[3]},0,${h[6]},${h[1]},${h[4]},0,${h[7]},0,0,1,0,${h[2]},${h[5]},0,1)`; }
const proj=v=>{ const p=v.clone().project(TOY.cam); return [(p.x+1)/2*1080,(1-p.y)/2*1920,p.z]; };
const SRC4=[[0,0],[1630,0],[1630,1100],[0,1100]];
const DVIEWS=[[-1,'msg'],[T.dInv,'inv'],[T.dBack,'msg'],[T.zDeals+.2,'deals']], DORD={msg:0,deals:1,inv:2};
const DEL={msg:$('vMsg'),inv:$('vInv'),deals:$('pDeals')};
function dashAt(t){ const mon=$('mon'); const on=t>=T.desk+.55 && t<T.end; mon.style.display=on?'block':'none'; if(!on) return;
  const q=[TOY.monWorld(0,0),TOY.monWorld(1,0),TOY.monWorld(1,1),TOY.monWorld(0,1)].map(proj); if(q.some(p=>p[2]>1)) { mon.style.display='none'; return; }
  mon.style.transform=homo(SRC4,q.map(p=>[p[0],p[1]])); mon.style.opacity=EZ.outQuint(prog(t,T.desk+.55,.5));
  // views with a directional slide
  let vi=0; DVIEWS.forEach((v,i)=>{ if(t>=v[0]) vi=i; }); const cur=DVIEWS[vi][1], ts=DVIEWS[vi][0], prev=vi?DVIEWS[vi-1][1]:null, dir=prev?Math.sign(DORD[cur]-DORD[prev])||1:1, pe=EZ.outQuint(prog(t,ts,.4)), px=EZ.inCubic(prog(t,ts,.3));
  for(const k in DEL){ const e=DEL[k]; if(k===cur){ e.style.display='block'; e.style.opacity=vi?pe:1; e.style.transform=vi?`translateX(${dir*80*(1-pe)}px)`:''; } else if(k===prev&&px<1){ e.style.display='block'; e.style.opacity=1-px; e.style.transform=`translateX(${-dir*60*px}px)`; } else e.style.display='none'; }
  $('nMsg').classList.toggle('on',cur==='msg'); $('nInv').classList.toggle('on',cur==='inv'); $('nDeals').classList.toggle('on',cur==='deals');
  $('dclock').textContent = t<T.stock ? '2:14 AM Dubai' : 'Mon 10:30 AM Dubai'; $('dwait').textContent = t<T.rep ? 11 : 0;
  // messages
  renderList('needs',false,true,''); document.querySelectorAll('#pFold .fi[data-fold]').forEach(f=>f.classList.toggle('on',f.dataset.fold==='needs'));
  $('cempty').style.display='none'; $('fCountryList').style.display='none';
  const pop=(el,a)=>{ if(t<a){ el.style.opacity=0; el.style.visibility='hidden'; return; } el.style.visibility='visible'; const s=spring(t-a,SPR.snappy); el.style.opacity=EZ.outQuint(prog(t,a,.2)); el.style.transform=`translateY(${(1-s)*12}px) scale(${lerp(.9,1,s)})`; el.style.transformOrigin=el.classList.contains('out')?'100% 100%':'0 100%'; };
  pop($('db1'),T.desk); const ck=t>=T.zIn-.3&&t<T.rep; $('dchk').style.display=ck?'flex':'none'; $('dchkT').textContent=t>=T.dBack?(CFG.t.found||'✓ Found it · ready to ship'):CFG.inv_query;
  document.querySelectorAll('.spin').forEach(s=>s.style.transform=`rotate(${t*540}deg)`); $('dtyp').style.display='none';
  pop($('db2'),T.rep); pop($('db3'),T.quote); $('dquiet').style.opacity=0; $('db4').style.visibility='hidden';
  $('cscroll').style.transform=`translateY(${-200*EZ.inOutCubic(prog(t,T.quote-.15,.45))}px)`;
  $('win24').style.display='none'; $('tplPill').style.display='none'; $('dsug').style.display='none';
  // inventory: Para types the buyer's request and the list narrows to the exact car
  const typed=(s,a,b)=>s.slice(0,Math.round(s.length*clamp((t-a)/(b-a))));
  $('invSearch').classList.toggle('on',t>=T.dInv); $('invQ').innerHTML = t>=T.dInv ? '✦ '+typed(CFG.inv_query,T.dInv+.15,T.find)+(t<T.find+.4&&Math.floor(t*2.5)%2===0?'<span class="caret"></span>':'') : 'Search or ask Para…';
  renderInv(t>=T.exact?'m1hit':t>=T.find?'m1':'all'); const rows=[...$('irows').children], r0=t>=T.find?T.find:T.dInv;
  rows.forEach((r,i)=>{ const p=EZ.outQuint(prog(t,r0+i*.08,.32)); r.style.opacity=p; r.style.transform=`translateY(${(1-p)*14}px)`; });
  const pb=$('paraBar'); pb.style.display=(t>=T.dInv&&t<T.dBack)?'flex':'none'; pb.style.left='390px'; pb.style.top='8px'; pb.style.transform='none';
  $('invDrawer').style.display='none'; $('paraFlag').style.display='none';
  // profile fields fill in
  $('df1').innerHTML = t>=T.p1 ? `${CFG.profile.destination}<span class="ai">AI</span>` : '— ▾';
  const eu=document.querySelector(`#ctype [data-c="${(CFG.buyer&&CFG.buyer.type)||'End user'}"]`)||document.querySelector('#ctype span'); eu.classList.toggle('on',t>=T.p2); eu.style.transform=`scale(${t>=T.p2?lerp(.8,1,spring(t-T.p2,SPR.bouncy)):1})`;
  $('df3').innerHTML = t>=T.p3 ? `${CFG.profile.car}<span class="ai">AI</span>` : '—';
  ['df1','df3'].forEach((id,i)=>{ const a=[T.p1,T.p3][i]; const k=prog(t,a,.9), v=k>0&&k<1?Math.sin(k*Math.PI):0; $(id).style.background=v?`rgba(94,230,196,${.5*v})`:''; });
  const sm=$('daisum'); if(t>=T.sum){ sm.style.color=''; sm.innerHTML=CFG.summary; } else { sm.style.color='#A9A3C4'; sm.textContent='Reading the conversation…'; }
  $('drec').style.opacity=EZ.outQuint(prog(t,T.sum+.4,.3));
  // deals
  if(cur==='deals'||prev==='deals'){ DR.forEach((r,i)=>{ const p=EZ.outQuint(prog(t,T.zDeals+.4+i*.07,.34)); r.style.opacity=p; r.style.transform=`translateY(${(1-p)*16}px)`; });
    const pc=EZ.outCubic(prog(t,T.zDeals+.3,1.0)); $('dd1').textContent=Math.round(CFG.stats.open_leads*pc); $('dd2').textContent=Math.round(CFG.stats.units*pc); }
  $('dcur').style.display='none'; $('drip').style.display='none';
}

/* ---------- HTML labels projected from the world ---------- */
const O={ sign:$('oSign'), clock:$('oClock'), msg:$('oMsg'), lost:$('oLost'), zz:$('oZz'), rivalL:$('oRival'), reply:$('oReply'), count:$('oCount'), tagL:$('oTags'), att:$('oAtt'), fu:$('oFu'), lagosL:$('oLagos'), momL:$('oMom'), darL:$('oDar'), pipe:$('oPipe'), rewind:$('rewind'), rwT:$('rwT') };
const fmt=m=>{ m=((Math.round(m)%1440)+1440)%1440; let h=Math.floor(m/60),mm=m%60; const ap=h<12?'AM':'PM'; h=h%12||12; return `${h}:${String(mm).padStart(2,'0')} ${ap}`; };
function at3(el,v,ax=.5,ay=1,dy=-24,op=1){ const [x,y,z]=proj(v); el.style.display=op>0&&z<1?(el.classList.contains('big')?'flex':'block'):'none'; el.style.left=Math.max(24,Math.min(1056-el.offsetWidth,x-el.offsetWidth*ax))+'px'; el.style.top=(y-el.offsetHeight*ay+dy)+'px'; el.style.opacity=op; }

/* ---------- the frame ---------- */
function world(t){
  Object.values(O).forEach(e=>{ if(e&&e.id!=='rewind') e.style.display='none'; });
  const off=t>=T.end-.05; ['gl','sky','ov','mon'].forEach(id=>{ if($(id)) $(id).style.visibility=off?'hidden':'visible'; }); if(window.WORLD_PLAYER&&off){ PLAYER_FRAME(t,0); return; } if(off||!TOY) return;
  const Z=TOY, {V}=Z, k=dayK(t); drawSky(t,k);
  // light rig follows the time of day; during "a day of silence" the sun sweeps across the sky
  const sweep = t>=T.day0&&t<T.send ? prog(t,T.day0,T.send-T.day0) : null;
  const ang = sweep!=null ? lerp(-.6,3.7,sweep) : (k>.5 ? .9 : 2.4);
  Z.sun.position.set(Math.cos(ang)*40,lerp(14,48,Math.max(.25,k)),Math.sin(ang)*40+20); Z.sun.target.position.set(0,0,4);
  Z.sun.color.set(mixc(hex('#9FB6FF'),hex('#FFE6C4'),k)); Z.sun.intensity=lerp(1.5,2.7,k);
  Z.hemi.color.set(mixc(hex('#7C8FD0'),hex('#D8E6FF'),k)); Z.hemi.groundColor.set(mixc(hex('#2A2E55'),hex('#7A6A60'),k)); Z.hemi.intensity=lerp(1.25,1.3,k);
  Z.water.material.color.set(mixc(hex('#16386A'),hex('#2E78B4'),k));
  // water waves (deterministic)
  const P=Z.WP.array, B=Z.W0; for(let i=0;i<P.length;i+=3){ const x=B[i], z=B[i+2]; P[i+1]=Math.sin(x*.35+t*1.4)*.08+Math.cos(z*.3+t*1.1)*.08; } Z.WP.needsUpdate=true;
  [Z.MAIN,Z.LAG,Z.RIV,Z.PORT,Z.MOM,Z.DAR].forEach(o=>{ const f=o.userData.foam; if(f){ const s=1+.025*Math.sin(t*2+o.position.x); f.scale.set(s,1,s); } });
  // ---- build the showroom island
  land(Z.MAIN,t,T.tiles+.3,8,0);
  Z.walls.visible=t>=T.walls; if(t>=T.walls){ const s=spring(t-T.walls,[180,13]); Z.walls.scale.set(1,Math.max(.01,s),1); }
  const lift=t>=T.lift?spring(t-T.lift-.12,[70,11]):0, ant=t>=T.lift&&t<T.lift+.12?Math.sin(prog(t,T.lift,.12)*Math.PI)*.25:0;
  Z.roof.visible=t>=T.roof-.42; if(Z.roof.visible){ const rbz=Z.roof.userData.b; land(Z.roof,t,T.roof,6,rbz[1]); const away=EZ.inOutCubic(prog(t,T.stock-.7,.9))*(1-EZ.inOutCubic(prog(t,T.day0-.2,1.0))); Z.roof.position.y+= lift*4.2 + away*12 - ant + (lift>0?Math.sin(t*1.6)*.08:0); Z.roof.position.x=rbz[0]+lift*1.6; Z.roof.position.z=rbz[2]-lift*1.0; Z.roof.rotation.z=lift*.08; Z.roof.rotation.x=-lift*.06; }
  Z.icars.forEach((c,i)=>{ carLand(c,t,T.walls+.35+i*.05,.12); c.scale.setScalar(.9); });
  Z.lot.forEach((c,i)=>{ carLand(c,t,T.cars+i*.14,0); });
  // windows glow (lit at dusk, dark at 2 AM, the desk glows once Paralax is in)
  const lit = t<T.night ? 1 : 0;
  Z.glassF.material.emissive=Z.glassF.material.emissive||new Z.THREE.Color(); Z.glassF.material.emissive.set('#FFD58A'); Z.glassF.material.emissiveIntensity=lit*.35*(1-k*.6);
  // desk + monitor + hologram
  Z.desk.visible=t>=T.desk-.42; if(Z.desk.visible){ land(Z.desk,t,T.desk,5,.12); }
  Z.monitor.rotation.x = t<T.desk+.15 ? -1.5 : lerp(-1.5,-.08,spring(t-T.desk-.15,[160,12]));
  Z.scrM.emissiveIntensity = t>=T.desk+.3 ? .25 : 0;
  const monShot=(t>=T.zIn-.1&&t<T.zOut+.4)||(t>=T.zP&&t<T.zPout+.3)||t>=T.zDeals;
  Z.holo.visible=t>=T.desk+.35&&!monShot; if(Z.holo.visible){ const s=spring(t-T.desk-.35,SPR.bouncy); Z.holo.scale.setScalar(Math.max(.01,s)); Z.holo.rotation.y=t*.9; Z.holo.position.y=2.9+Math.sin(t*2)*.08; }
  const dw=Z.desk.getWorldPosition(new Z.THREE.Vector3()); Z.deskLight.position.set(dw.x,dw.y+2.4,dw.z); Z.deskLight.intensity = t>=T.desk ? (k<.5?5:1.5) : 0;
  // status pins + flag rings (stock beat)
  Z.pins.forEach((p,i)=>{ const st=Z.STATUS[i], on= st==='ready'?T.tagR : st==='hold'?T.tagH : T.tagP; const t0=on+(i%5)*.05;
    if(t<T.stock || t>=T.zP+.6){ p.visible=false; return; } land(p,t,t0,3,Z.RE?2.35:1.45); p.rotation.y=t*1.5+i; });
  Z.rings.forEach((r,i)=>{ const fl=Z.STATUS[i]==='photo'; r.visible=fl&&t>=T.att&&t<T.zP+.6; if(r.visible){ const u=((t-T.att)*.9)%1; r.scale.setScalar(.6+u*.7); r.material.opacity=.85*(1-u); } });
  const hero=Z.icars[Z.HERO]; if(t>=T.exact&&t<T.stock){ const s=spring(t-T.exact,SPR.gentle); hero.position.y=.12+s*.25; hero.rotation.y=s*Math.PI*.12; } else if(t>=T.walls+.6){ hero.rotation.y=0; }
  // ---- Lagos + buyer
  land(Z.LAG,t,T.lagos,7,0);
  const bu=Z.buyer.userData, by=Z.buyer; const br=Math.sin(t*2.2)*.012;
  bu.torso.scale.set(1,1+br,1); Z.palms.forEach((p,i)=>{ p.userData.crown.rotation.x=Math.sin(t*1.3+i)*.06; p.userData.crown.rotation.z=Math.cos(t*1.1+i)*.05; });
  let armR=-.2, headX=0, hop=0, phoneG=0;
  if(t>=T.msg-.4) { armR=lerp(-.2,-2.1,EZ.outBack(prog(t,T.msg-.4,.5))); phoneG=.8; }
  if(t>=T.lost&&t<T.rew0){ const s=EZ.inOutCubic(prog(t,T.lost,.6)); armR=lerp(-2.1,-.4,s); headX=s*.35; phoneG=.15; }
  if(t>=T.rew0&&t<T.fly1){ armR=-2.1; phoneG=.8; headX=0; }
  if(t>=T.fly1){ const u=t-T.fly1; armR=-2.1; phoneG=2.2; hop=Math.max(0,Math.sin(Math.min(u,.6)/.6*Math.PI))*.25; headX=-.12*Math.exp(-3*u); }
  bu.armR.rotation.z=armR; bu.head.rotation.z=headX; bu.phone.material.emissiveIntensity=phoneG; by.position.y=hop;
  if(t>=T.lost&&t<T.rew0){ bu.torso.rotation.z=.12*EZ.inOutCubic(prog(t,T.lost,.6)); } else bu.torso.rotation.z=0;
  // ---- rival
  Z.RIV.visible=t>=T.rival-.42&&t<T.rew1; if(Z.RIV.visible) land(Z.RIV,t,T.rival,7,0);
  // ---- signals
  const draw=(tr,u)=>{ tr.geometry.setDrawRange(0,Math.floor(tr.userData.n*clamp(u)/6)*6); tr.visible=u>0; };
  const orbAt=(curve,u,col)=>{ if(u<=0||u>=1){ return false; } const p=curve.getPoint(u); Z.orb.position.copy(p); Z.halo.position.copy(p); Z.orb.material.emissive.set(col); return true; };
  let orbOn=false;
  draw(Z.tr_msg, t>=T.path&&t<T.rew1 ? prog(t,T.path,T.hit-T.path) : 0); if(t>=T.path&&t<T.hit) orbOn=orbAt(Z.A_msg,prog(t,T.path,T.hit-T.path),'#5EE6C4');
  Z.tr_msg.material.opacity = t<T.hit ? .9 : .9*(1-prog(t,T.hit,.8))+.15;
  draw(Z.tr_rival, t>=T.rival+.1&&t<T.rew1 ? prog(t,T.rival+.1,.9) : 0); if(t>=T.rival+.1&&t<T.rival+1) orbOn=orbAt(Z.A_rival,prog(t,T.rival+.1,.9),'#F59E0B')||orbOn;
  const inArr=t>=T.lift&&t<T.desk+.4 ? prog(t,T.lift,T.desk+.4-T.lift) : 0;
  draw(Z.tr_desk, t>=T.lift ? (t<T.stock?1:Math.max(0,1-prog(t,T.stock,.6))) * (t<T.desk+.4?inArr:1) : 0); if(inArr>0&&inArr<1) orbOn=orbAt(Z.A_desk,inArr,'#5EE6C4')||orbOn;
  if(t>=T.fly&&t<T.fly1) orbOn=orbAt(Z.A_desk,1-prog(t,T.fly,T.fly1-T.fly),'#5EE6C4')||orbOn;
  if(t>=T.send&&t<T.send1){ draw(Z.tr_desk,1); orbOn=orbAt(Z.A_desk,1-prog(t,T.send,T.send1-T.send),'#FFFFFF')||orbOn; } else if(t>=T.send1&&t<T.out) draw(Z.tr_desk,1-prog(t,T.send1,.6));
  draw(Z.tr_mom, t>=T.mom+.2 ? prog(t,T.mom+.2,.9) : 0); draw(Z.tr_dar, t>=T.dar+.2 ? prog(t,T.dar+.2,.9) : 0);
  if(t>=T.conv){ draw(Z.tr_desk,prog(t,T.conv,.8)); }
  Z.orb.visible=Z.halo.visible=orbOn; if(orbOn){ const s=1+.15*Math.sin(t*14); Z.orb.scale.setScalar(s); }
  // ---- port + ship
  Z.PORT.visible=Z.DELIV==='ship'&&t>=T.day0-.4; if(Z.PORT.visible) land(Z.PORT,t,T.day0,7,0);
  Z.ship.visible=Z.DELIV==='ship'&&t>=T.day0+.2; if(Z.ship.visible){ const u=EZ.inOutCubic(prog(t,T.sail,3.2)); const p=Z.shipPath.getPoint(u), tg=Z.shipPath.getTangent(Math.min(.999,u+.001));
    Z.ship.position.set(p.x,-.45+Math.sin(t*2)*.05,p.z); Z.ship.rotation.y=Math.atan2(-tg.z,tg.x); Z.ship.rotation.x=Math.sin(t*1.7)*.025; if(t<T.day0+.6){ const s=spring(t-T.day0-.2,SPR.bouncy); Z.ship.scale.setScalar(Math.max(.01,s)); } else Z.ship.scale.setScalar(1); }
  if(Z.buyerCar){ const bc=Z.buyerCar; if(t>=T.sail){ const u=EZ.inOutCubic(prog(t,T.sail,2.6)); if(bc.parent!==Z.scene) Z.scene.attach(bc); const p=Z.drivePath.getPoint(u), tg=Z.drivePath.getTangent(Math.min(.999,u+.001));
      bc.position.set(p.x,p.y,p.z); bc.rotation.set(0,Math.atan2(-tg.z,tg.x),0); bc.userData.wheels.forEach(w=>w.rotation.z=-u*40); const acc=Math.sin(u*Math.PI); bc.userData.body.rotation.z=(u<.5?.03:-.03)*acc; } }
  if(Z.truck){ const tr=Z.truck; tr.visible=t>=T.day0+.3; if(tr.visible){ const u=EZ.inOutCubic(prog(t,T.sail,2.8)); const p=Z.truckPath.getPoint(u), tg=Z.truckPath.getTangent(Math.min(.999,u+.001));
      tr.position.copy(p); tr.rotation.y=Math.atan2(-tg.z,tg.x); const acc=Math.sin(u*Math.PI); tr.userData.body.rotation.z=(u<.5?.025:-.025)*acc; if(t<T.day0+.8){ const s=spring(t-T.day0-.3,SPR.bouncy); tr.scale.setScalar(Math.max(.01,s)); } else tr.scale.setScalar(1); } }
  Z.towers.forEach((m,i)=>m.emissiveIntensity=(1-k)*(.12+.05*Math.sin(i*1.7)));
  Z.lamps.forEach(m=>m.emissiveIntensity=k<.5?1.6:0);
  Z.crane.rotation.y = t>=T.sail-1 ? lerp(0,.9,EZ.inOutCubic(prog(t,T.sail-1,1))) : 0;
  // ---- other markets
  Z.MOM.visible=t>=T.mom-.42; if(Z.MOM.visible) land(Z.MOM,t,T.mom,7,0); Z.DAR.visible=t>=T.dar-.42; if(Z.DAR.visible) land(Z.DAR,t,T.dar,7,0);
  // ---- camera (with a slow breathing orbit)
  const c=camAt(t); const orbit=.03*Math.sin(t*.35); const dir=c.dir.clone().applyAxisAngle(V(0,1,0),orbit);
  Z.cam.position.copy(c.t).addScaledVector(dir,c.d); Z.cam.lookAt(c.t); Z.cam.updateMatrixWorld();
  if(window.WORLD_PLAYER) PLAYER_MON(t);
  Z.R.render(Z.scene,Z.cam);
  if(window.WORLD_PLAYER){ PLAYER_FRAME(t,k); return; }
  dashAt(t);
  // ---- labels
  const ff=x=>EZ.outQuint(x);
  if(t>=T.sign&&t<T.night) at3(O.sign,Z.sign.localToWorld(V(0,.9,0)),.5,1,-10,ff(prog(t,T.sign,.5))*(1-prog(t,T.night-.4,.4)));
  if(t>=T.clock&&t<T.rew1){ const m=t<T.sun?134:lerp(134,581,EZ.inOutCubic(prog(t,T.sun,T.sun1-T.sun))); O.clock.style.display='block'; O.clock.style.opacity=ff(prog(t,T.clock,.5)); O.clock.querySelector('.n').textContent=fmt(m); O.clock.querySelector('.l').textContent=t<T.sun?`Dubai · ${CFG.t.closed}`:'Dubai · still no reply'; O.clock.classList.toggle('day',k>.55); }
  const bp=Z.buyer.localToWorld(V(0,2.1,0));
  if(t>=T.msg&&t<T.rew1){ at3(O.msg,bp,.15,1,-20,ff(prog(t,T.msg,.25))); O.msg.style.transform=`scale(${lerp(.85,1,spring(t-T.msg,SPR.snappy))})`; O.msg.classList.toggle('dead',t>=T.lost); }
  if(t>=T.zz&&t<T.sun) at3(O.zz,Z.SR.localToWorld(V(2.5,4.2,0)),.5,1,-40*(((t-T.zz)*.6)%1),ff(prog(t,T.zz,.3))*(1-prog(t,T.sun-.3,.3)));
  if(t>=T.rival&&t<T.rew1) at3(O.rivalL,Z.rival.localToWorld(V(0,2.8,0)),.5,1,-10,ff(prog(t,T.rival+.3,.5)));
  if(t>=T.lost&&t<T.rew1){ at3(O.lost,bp,0,0,-150,1); O.lost.style.transform=`rotate(-10deg) scale(${lerp(1.8,1,spring(t-T.lost,[500,22]))})`; }
  if(t>=T.rew0-.01&&t<T.rew1+.35){ O.rewind.style.display='flex'; O.rewind.style.opacity=1-EZ.outQuint(prog(t,T.rew1-.05,.35)); O.rwT.textContent=fmt(lerp(581,134,EZ.inOutCubic(prog(t,T.rew0,(T.rew1-T.rew0)*.85)))); O.rewind.querySelector('.scan').style.transform=`translateY(${(t*900)%14}px)`; } else O.rewind.style.display='none';
  if(t>=T.fly1-.1&&t<T.stock){ at3(O.reply,bp,.15,1,-20,ff(prog(t,T.fly1-.1,.25))); O.reply.classList.toggle('big',t>=T.quote); O.reply.style.transform=`scale(${lerp(.85,1,spring(t-T.fly1+.1,SPR.snappy))})`; }
  if(t>=T.count&&t<T.zP){ O.count.style.display='block'; O.count.style.opacity=ff(prog(t,T.count,.5))*(1-prog(t,T.zP-.3,.3)); O.count.querySelector('.n').textContent=Math.round(CFG.inv_counts.all*EZ.outCubic(prog(t,T.count,1.1))); }
  if(t>=T.tagR&&t<T.zP){ O.tagL.style.display='flex'; O.tagL.style.opacity=ff(prog(t,T.tagR,.4))*(1-prog(t,T.zP-.3,.3)); [...O.tagL.children].forEach((e,i)=>{ const on=[T.tagR,T.tagH,T.tagP][i]; e.style.opacity=t>=on?1:.25; e.style.transform=`translateY(${(1-EZ.outQuint(prog(t,on,.35)))*14}px)`; }); }
  if(t>=T.att&&t<T.zP) at3(O.att,Z.SR.localToWorld(V(1.0,1.6,1.5)),.5,1,-60,ff(prog(t,T.att,.4))*(1-prog(t,T.zP-.3,.3)));
  if(t>=T.send1-.1&&t<T.out) at3(O.fu,bp,.15,1,-20,ff(prog(t,T.send1-.1,.25)));
  if(t>=T.out&&t<T.zDeals+.3){ const fo=1-prog(t,T.zDeals,.3); at3(O.lagosL,Z.LAG.localToWorld(V(0,2.6,0)),.5,1,-10,ff(prog(t,T.out+.2,.4))*fo); if(t>=T.mom) at3(O.momL,Z.MOM.localToWorld(V(0,2.4,0)),.5,1,-10,ff(prog(t,T.mom+.35,.4))*fo); if(t>=T.dar) at3(O.darL,Z.DAR.localToWorld(V(0,2.4,0)),.5,1,-10,ff(prog(t,T.dar+.35,.4))*fo); }
  const dk=k<.55 || (t>=T.zIn&&t<T.zOut) || (t>=T.zP+.6&&t<T.zPout); capbox.style.background=dk?'rgba(8,10,26,.8)':'rgba(12,13,16,.86)'; capbox.style.borderColor=dk?'rgba(255,255,255,.18)':'transparent';
  $('tag').classList.toggle('dark',k<.55);
}

/* =======================================================================
   6. SEEK + EXPORTS (used by make_video.py) + PLAYERS
   ======================================================================= */
const SLOTS=[...document.querySelectorAll('.slot')];
window.slotMeta=()=>SLOTS.map(el=>({slot:el.dataset.slot,align:el.dataset.align||'left',maxw:+(el.dataset.maxw||0),grow:+(el.dataset.grow||1),weight:(el instanceof SVGElement?el.getAttribute('font-weight'):getComputedStyle(el).fontWeight)||'600',fs0:Math.round((el instanceof SVGElement?parseFloat(el.getAttribute('font-size')):parseFloat(getComputedStyle(el).fontSize))*100)/100}));
window.collectSlots=()=>{ const st=stage.getBoundingClientRect();
  return SLOTS.map(el=>{ const r=el.getBoundingClientRect(); if(r.width<1||r.height<1) return null;
    let op=1, a=el, clip=[st.left,st.top,st.right,st.bottom];
    while(a && a!==stage){ const cs=getComputedStyle(a); if(cs.display==='none'||cs.visibility==='hidden') return null; op*=parseFloat(cs.opacity);
      const bl=(cs.filter||'').match(/blur\(([\d.]+)px/); if(bl) op*=Math.max(0,1-parseFloat(bl[1])/2.5);
      if(!(a instanceof SVGElement) && cs.overflow!=='visible'){ const ar=a.getBoundingClientRect(); clip=[Math.max(clip[0],ar.left),Math.max(clip[1],ar.top),Math.min(clip[2],ar.right),Math.min(clip[3],ar.bottom)]; }
      a=a.parentElement; }
    if(op<0.02||clip[2]<=clip[0]||clip[3]<=clip[1]) return null;
    const cx=Math.min(Math.max(r.left+r.width/2,clip[0]+1),clip[2]-1), cy=Math.min(Math.max(r.top+r.height/2,clip[1]+1),clip[3]-1);
    const hit=document.elementFromPoint(cx,cy); if(hit && !(el.contains(hit)||hit.contains(el))) return null;
    const svg=el instanceof SVGElement, cs=getComputedStyle(el);
    const s = svg ? r.width/Math.max(1,el.getBBox().width) : r.width/Math.max(1,el.offsetWidth);
    const fs = (svg?parseFloat(el.getAttribute('font-size')):parseFloat(cs.fontSize))*s;
    const ls = (svg?parseFloat(el.getAttribute('letter-spacing')||0):(parseFloat(cs.letterSpacing)||0))*s;
    const col = el.dataset.fill || cs.color;
    const R1=v=>Math.round(v*10)/10;
    return [R1(r.left-st.left),R1(r.top-st.top),R1(r.width),R1(r.height),R1(fs),R1(ls),Math.round(op*100)/100,col,R1(clip[0]-st.left),R1(clip[1]-st.top),R1(clip[2]-st.left),R1(clip[3]-st.top)];
  }); };
function seek(t){ window.__lastT=t; scenes(t); ELS.forEach(o=>applyEl(o,t)); world(t); caps(t); }
window.seek=seek; window.TOTAL=D.total;
window.SFX=ELS.filter(o=>o.sfx&&o.tin!=null).map(o=>({t:o.tin,k:o.sfx}))
  .concat([T.tiles+.3,T.roof,T.walls+.35,T.cars,T.cars+.14,T.cars+.28,T.cars+.42,T.lagos,T.rival,T.desk,T.mom,T.dar,T.day0].map(t=>({t,k:'pop'})))
  .concat([{t:T.sign,k:'tick'},{t:T.msg,k:'sent'},{t:T.hit,k:'click'},{t:T.lost,k:'stamp'},{t:T.rival+.3,k:'notif'},{t:T.lift,k:'whoosh'},{t:T.zIn,k:'whoosh'},{t:T.dInv,k:'rise'},{t:T.find,k:'tick'},{t:T.exact,k:'ping'},{t:T.rep,k:'ping'},{t:T.zOut,k:'whoosh'},{t:T.fly1,k:'sent'},{t:T.quote,k:'tick'},
    {t:T.count,k:'rise'},{t:T.tagR,k:'tick'},{t:T.tagH,k:'tick'},{t:T.tagP,k:'tick'},{t:T.att,k:'notif'},{t:T.zP,k:'whoosh'},{t:T.p1,k:'pop'},{t:T.p2,k:'pop'},{t:T.p3,k:'pop'},{t:T.send,k:'whoosh'},{t:T.send1,k:'sent'},{t:T.sail,k:'whoosh'},{t:T.conv,k:'ping'},{t:T.zDeals,k:'whoosh'}]).sort((a,b)=>a.t-b.t);
seek(0);

if(!RENDER){
  if(DEV){ // preview player with scrubber (no audio needed)
    const dev=$('dev'), R=$('dvR'), bt=$('dvPlay'), tc=$('dvT'); dev.style.display='flex'; fit();
    $('dvScenes').innerHTML=D.scenes.map(s=>`<button data-t="${s.start}">${s.key}</button>`).join(' ');
    $('dvScenes').onclick=e=>{ if(e.target.dataset.t){ cur=+e.target.dataset.t+.01; draw(); } };
    let cur=Math.min(D.total, +(window.PREVIEW_T||0)), playing=false, last=0; const aud=$('aud'); if(D.audio) aud.src=D.audio;
    window.__getT=()=>cur;
    const draw=()=>{ seek(cur); R.value=cur; tc.textContent=cur.toFixed(1)+'s / '+D.total+'s'; };
    const loop=now=>{ if(!playing) return; if(D.audio){ cur=aud.currentTime; } else { cur+= (now-last)/1000; last=now; } if(cur>=D.total){ cur=D.total; playing=false; bt.textContent='▶ Play'; } draw(); requestAnimationFrame(loop); };
    bt.onclick=()=>{ playing=!playing; bt.textContent=playing?'❚❚ Pause':'▶ Play'; if(playing){ if(cur>=D.total) cur=0; last=performance.now(); if(D.audio){ aud.currentTime=cur; aud.play(); } requestAnimationFrame(loop); } else if(D.audio) aud.pause(); };
    R.oninput=()=>{ cur=+R.value; if(D.audio) aud.currentTime=cur; draw(); };
    addEventListener('keydown',e=>{ if(e.code==='Space'){ e.preventDefault(); bt.click(); } if(e.code==='ArrowRight'){ cur=Math.min(D.total,cur+1); draw(); } if(e.code==='ArrowLeft'){ cur=Math.max(0,cur-1); draw(); } });
    draw();
  } else { // client-facing player
    const aud=$('aud'); aud.src=D.audio; const play=$('play'); play.style.display='flex';
    const loop=()=>{ seek(aud.currentTime); if(!aud.paused) requestAnimationFrame(loop); };
    play.onclick=()=>{ if(aud.ended||aud.currentTime>=D.total-.05) aud.currentTime=0; aud.play(); play.style.display='none'; loop(); };
    aud.onended=()=>{ seek(D.total-.01); play.querySelector('.tx').textContent='Tap to replay'; play.style.display='flex'; };
    stage.onclick=()=>{ if(!aud.paused){ aud.pause(); play.querySelector('.tx').textContent='Paused · tap to resume'; play.style.display='flex'; } };
    seek(.6);
  }
}

/* =======================================================================
   BROWSER PLAYER LAYER — everything that was HTML is drawn on a canvas,
   so the whole frame can be exported from the viewer's own browser (GPU)
   ======================================================================= */
const OC=$('ovc'), ox=OC.getContext('2d');
const F=(w,s)=>`${w} ${s}px Inter, system-ui, sans-serif`;
const LS=px=>{ if('letterSpacing' in ox) ox.letterSpacing=px+'px'; };
function rr(x,y,w,h,r){ ox.beginPath(); if(ox.roundRect) ox.roundRect(x,y,w,h,r); else { ox.moveTo(x+r,y); ox.arcTo(x+w,y,x+w,y+h,r); ox.arcTo(x+w,y+h,x,y+h,r); ox.arcTo(x,y+h,x,y,r); ox.arcTo(x,y,x+w,y,r); ox.closePath(); } }
function tw(s,font,ls=0){ ox.font=font; LS(ls); const w=ox.measureText(s).width; LS(0); return w; }
function txt(s,x,y,font,col,{align='left',ls=0,base='alphabetic',a=1}={}){ ox.font=font; LS(ls); ox.textAlign=align; ox.textBaseline=base; ox.fillStyle=col; ox.globalAlpha*=a; ox.fillText(s,x,y); ox.globalAlpha/=a; LS(0); ox.textAlign='left'; ox.textBaseline='alphabetic'; }
function wrap(s,font,maxW){ ox.font=font; const out=[]; let line=''; for(const w of String(s).split(/\s+/)){ const t=line?line+' '+w:w; if(ox.measureText(t).width>maxW&&line){ out.push(line); line=w; } else line=t; } if(line) out.push(line); return out; }
const strip=s=>String(s).replace(/<[^>]+>/g,'').replace(/&amp;/g,'&').replace(/&nbsp;/g,' ');
function mark(x,y,h,c1='#fff',c2='#5EE6C4'){ const s=h/34; ox.save(); ox.translate(x,y); ox.scale(s,s); ox.fillStyle=c1; ox.beginPath(); ox.moveTo(14,0); ox.lineTo(23,0); ox.lineTo(9,22); ox.lineTo(0,22); ox.closePath(); ox.fill(); ox.fillStyle=c2; ox.beginPath(); ox.moveTo(27,10); ox.lineTo(36,10); ox.lineTo(22,32); ox.lineTo(13,32); ox.closePath(); ox.fill(); ox.restore(); }
function place(w,h,v3,ax,ay,dy){ const [x,y,z]=proj(v3); return [Math.max(24,Math.min(1056-w,x-w*ax)), y-h*ay+dy, z<1]; }
function withA(a,fn){ if(a<=0.001) return; ox.save(); ox.globalAlpha=a; fn(); ox.restore(); }
function shadow(on,blur=44,oy=18,a=.35){ ox.shadowColor=on?`rgba(0,0,0,${a})`:'transparent'; ox.shadowBlur=on?blur:0; ox.shadowOffsetY=on?oy:0; }

/* ---------- pieces ---------- */
function label(title,sub,v3,{ax=.5,ay=1,dy=-10,op=1,style='dark'}={}){ const tf=F(600,24), sf=F(500,19); const w=Math.max(tw(title,tf),sub?tw(sub,sf):0)+40, h=sub?78:54;
  const [x,y,ok]=place(w,h,v3,ax,ay,dy); if(!ok) return; withA(op,()=>{ shadow(true,40,16); rr(x,y,w,h,18); ox.fillStyle=style==='purple'?'rgba(40,26,90,.92)':'rgba(10,14,34,.88)'; ox.fill(); shadow(false);
    ox.lineWidth=style==='dark'?1.5:2; ox.strokeStyle=style==='warn'?'#F59E0B':style==='purple'?'#8B5CF6':'rgba(255,255,255,.18)'; ox.stroke();
    txt(title,x+20,y+36,tf,'#fff'); if(sub) txt(sub,x+20,y+63,sf,'#AFC0EA'); }); }
function bubble(v3,{head,headCol='#1F8A5B',paras,time,bg='#D9FDD3',fg='#0B2A20',pdf=null,op=1,sc=1,dead=false,ax=.15}){
  const W=420, inner=W-40, lines=[]; paras.forEach(p=>{ const bold=typeof p==='object'; const font=bold?F(700,23):F(400,23); wrap(bold?p.b:p,font,inner).forEach(l=>lines.push([l,font])); });
  const h=16+20+6+lines.length*30+(pdf?52:0)+28+10; const [x,y,ok]=place(W,h,v3,ax,1,-20); if(!ok) return;
  withA(op,()=>{ ox.translate(x,y+h); ox.scale(sc,sc); ox.translate(-x,-(y+h)); shadow(true); rr(x,y,W,h,22); ox.fillStyle=dead?'#D9DBE1':bg; ox.fill(); shadow(false);
    txt(head,x+20,y+32,F(700,16),dead?'#6B7178':headCol); let yy=y+42; lines.forEach(([l,f])=>{ txt(l,x+20,yy+23,f,dead?'#6B7178':fg); yy+=30; });
    if(pdf){ rr(x+20,yy+8,inner,40,12); ox.fillStyle='#fff'; ox.fill(); txt('📄 '+pdf,x+32,yy+35,F(600,18),'#2C3036'); yy+=52; }
    txt(time,x+W-20,yy+26,F(400,15),'#7C8A84',{align:'right'}); }); }
function signLabel(v3,op){ const nf=F(700,34), sf=F(500,19); const name=CFG.company_upper, sub=`${CFG.city} · ${CFG.place_label}`; const w=Math.min(1000,18+120+20+Math.max(tw(name,nf,5),tw(sub,sf))+28), h=156;
  const [x,y,ok]=place(w,h,v3,.5,1,-10); if(!ok) return; withA(op,()=>{ shadow(true,40,16); rr(x,y,w,h,26); ox.fillStyle='rgba(10,14,34,.88)'; ox.fill(); shadow(false); ox.lineWidth=1.5; ox.strokeStyle='rgba(255,255,255,.18)'; ox.stroke();
    rr(x+18,y+18,120,120,22); ox.fillStyle=(PLOGO&&CFG.logo_light===false)?'#FFFFFF':'rgba(255,255,255,.08)'; ox.fill();
    if(PLOGO){ const r=Math.min(100/PLOGO.width,100/PLOGO.height); ox.drawImage(PLOGO,x+78-PLOGO.width*r/2,y+78-PLOGO.height*r/2,PLOGO.width*r,PLOGO.height*r); } else txt(CFG.initials,x+78,y+96,F(800,46),'#fff',{align:'center'});
    ox.save(); ox.beginPath(); ox.rect(x+158,y,w-170,h); ox.clip(); txt(name,x+158,y+78,nf,'#fff',{ls:5}); txt(sub,x+158,y+108,sf,'#AFC0EA'); ox.restore(); }); }
function tagPill(t,dark){ const a0=S.problem.start+.2; if(t<a0) return; const op=EZ.outQuint(prog(t,a0,.45))*(1-EZ.inCubic(prog(t,S.cta.start,.35*.75))); if(op<=0) return;
  const nm=CFG.short.toUpperCase(), w=20+34+16+tw('Paralax AI',F(700,27),-.3)+16+2+16+tw(nm,F(600,22),4.5)+26, x=48, y=56, h=70;
  withA(op,()=>{ if(!dark){ shadow(true,30,10,.10); } rr(x,y,w,h,35); ox.fillStyle=dark?'rgba(255,255,255,.08)':'rgba(255,255,255,.92)'; ox.fill(); shadow(false); ox.lineWidth=1; ox.strokeStyle=dark?'rgba(255,255,255,.16)':'#E3E8F0'; ox.stroke();
    mark(x+20,y+20,30,dark?'#F1F3FA':'#0F1222','#9A9A9A'); let xx=x+20+34+16; txt('Paralax AI',xx,y+45,F(700,27),dark?'#F1F3FA':'#0F1222',{ls:-.3}); xx+=tw('Paralax AI',F(700,27),-.3)+16;
    ox.fillStyle=dark?'rgba(241,243,250,.18)':'rgba(15,18,34,.18)'; ox.fillRect(xx,y+21,2,28); xx+=18; txt(nm,xx,y+43,F(600,22),dark?'#fff':CFG.brand,{ls:4.5}); }); }
function captions(t,dk){ const i=CHUNKS.findIndex(c=>t>=c.start&&t<c.end); if(i<0) return; const c=CHUNKS[i]; const pi=prog(t,c.start,.12), po=prog(t,c.end-.1,.1); const op=Math.min(EZ.outCubic(pi),1-po); if(op<=0) return;
  const f=F(700,52), sp=tw(' ',f,-.8), maxW=892; const words=c.map(w=>({s:w.txt,w:tw(w.txt,f,-.8),st:t>=w.s?(t<w.e+.05?2:1):0})); const rows=[[]]; let rw=0;
  words.forEach(w=>{ if(rw+w.w>maxW&&rows[rows.length-1].length){ rows.push([]); rw=0; } rows[rows.length-1].push(w); rw+=w.w+sp; });
  const widths=rows.map(r=>r.reduce((s,w)=>s+w.w,0)+sp*(r.length-1)), bw=Math.max(...widths)+68, bh=rows.length*61+44, bx=540-bw/2, by=1612+(1-EZ.outCubic(pi))*14;
  withA(op,()=>{ shadow(true,50,18,.25); rr(bx,by,bw,bh,28); ox.fillStyle=dk?'rgba(8,10,26,.8)':'rgba(12,13,16,.86)'; ox.fill(); shadow(false); if(dk){ ox.lineWidth=1; ox.strokeStyle='rgba(255,255,255,.18)'; ox.stroke(); }
    rows.forEach((r,ri)=>{ let xx=540-widths[ri]/2; r.forEach(w=>{ txt(w.s,xx,by+22+ri*61+48,f,w.st===2?'#5EE6C4':'#fff',{ls:-.8,a:w.st?1:.55}); xx+=w.w+sp; }); }); }); }
function rewind(t){ if(!(t>=T.rew0-.01&&t<T.rew1+.35)) return; const op=1-EZ.outQuint(prog(t,T.rew1-.05,.35));
  withA(op,()=>{ ox.fillStyle='#05070F'; ox.fillRect(0,0,1080,1920); ox.fillStyle='rgba(255,255,255,.05)'; const off=(t*900)%7; for(let y=-7+off;y<1920;y+=7) ox.fillRect(0,y,1080,2);
    txt(fmt(lerp(581,134,EZ.inOutCubic(prog(t,T.rew0,(T.rew1-T.rew0)*.85)))),540,980,F(800,170),'#fff',{align:'center',ls:-6}); txt('◀◀ REWIND',540,1060,F(700,40),'#5EE6C4',{align:'center',ls:4}); }); }
function cta(t){ if(t<S.cta.start) return; const a=EZ.outCubic(prog(t,S.cta.start,.3));
  withA(a,()=>{ const g=ox.createRadialGradient(864,0,0,864,0,1100); g.addColorStop(0,'#173A33'); g.addColorStop(.45,'#0E1714'); g.addColorStop(1,'#0A0D0C'); ox.fillStyle=g; ox.fillRect(0,0,1080,1920);
    const up=(t0,d=.45)=>EZ.outQuint(prog(t,t0,d));
    withA(prog(t,S.cta.start,.45),()=>{ mark(70,150,54,'#fff','#5EE6C4'); txt('Paralax AI',152,196,F(700,44),'#F2F4F3',{ls:-1}); });
    const h=up(W('Worth-0.1','cta')); withA(h,()=>{ const y=310+(1-h)*40; const fh=F(800,84); txt('Worth a quick',70,y+80,fh,'#fff',{ls:-2.6}); txt('15-minute call',70,y+167,fh,'#5EE6C4',{ls:-2.6}); txt('?',70+tw('15-minute call',fh,-2.6),y+167,fh,'#fff',{ls:-2.6}); });
    ['WhatsApp replies in seconds, 24/7',strip(CFG.t.chk2),strip(CFG.t.chk3),'Your whole pipeline, live'].forEach((s,i)=>{ const p=up(W('call','cta')+i*.18); withA(p,()=>{ const x=74+(1-p)*60, y=646+i*78;
      ox.fillStyle='#5EE6C4'; ox.beginPath(); ox.arc(x+26,y+26,26,0,Math.PI*2); ox.fill(); txt('✓',x+26,y+37,F(800,30),'#0A2A22',{align:'center'}); txt(s,x+74,y+39,F(600,38),'#F2F4F3'); }); });
    const m=up(W('from-0.6','cta')); withA(m,()=>{ const y=1070+(1-m)*40; rr(70,y,940,164,36); ox.fillStyle='rgba(255,255,255,.06)'; ox.fill(); ox.lineWidth=1; ox.strokeStyle='rgba(255,255,255,.12)'; ox.stroke();
      ox.fillStyle='#5EE6C4'; ox.beginPath(); ox.arc(70+34+52,y+82,52,0,Math.PI*2); ox.fill(); txt(CFG.sender.initial,156,y+98,F(700,44),'#08231C',{align:'center'});
      txt(CFG.sender.name,234,y+78,F(800,40),'#F2F4F3'); txt(CFG.sender.role,234,y+116,F(400,28),'#A9B4B0'); txt(CFG.sender.site,976,y+92,F(400,26),'#A9B4B0',{align:'right'}); });
    withA(prog(t,W('Paralax+0.2','cta'),.45),()=>txt(`Built for ${CFG.company} · live in ${CFG.go_live}`,540,1314,F(600,27),'#7F8A86',{align:'center'})); }); }

/* ---------- monitor texture: the dashboard screens captured for this package ---------- */
let MONTEX=null, MONIDX=-1, MONMAT=null, MONDARK=null;
let DCV=null, DCX=null;
function dashFrame(i){ const im=DASHIMG[i], sl=DASH[i][2]; if(!sl||!sl.length||!window.SLOTV) return im;
  if(!DCV){ DCV=document.createElement('canvas'); DCV.width=im.width; DCV.height=im.height; DCX=DCV.getContext('2d'); }
  const c=DCX, k=DCV.width/1630; c.setTransform(1,0,0,1,0,0); c.clearRect(0,0,DCV.width,DCV.height); c.drawImage(im,0,0,DCV.width,DCV.height); c.setTransform(k,0,0,k,0,0);
  for(const [key,x,y,w,h,fw,fs,col,bg,rad,pad,al,c0,c1,c2,c3,op] of sl){ const v=SLOTV[key]; if(v==null) continue;
    c.save(); c.beginPath(); c.rect(c0,c1,c2-c0,c3-c1); c.clip(); c.globalAlpha=op; c.font=`${fw} ${fs}px Inter, system-ui, sans-serif`; c.textBaseline='middle';
    const tw2=c.measureText(v).width, hasBg=bg&&!/rgba\(0, 0, 0, 0\)|transparent/.test(bg);
    if(hasBg){ const bw=al==='c'?w:tw2+pad*2; c.fillStyle=bg; c.beginPath(); if(c.roundRect) c.roundRect(x,y,bw,h,Math.min(rad,h/2,bw/2)); else c.rect(x,y,bw,h); c.fill(); }
    c.fillStyle=col; if(al==='c'){ c.textAlign='center'; c.fillText(v,x+w/2,y+h/2+fs*.04); }
    else { c.textAlign='left'; const x0=x+(hasBg?pad:0);
      if(!hasBg && tw2>w+2 && h>=fs*1.8){ const ws=v.split(' '); let l1=''; while(ws.length && c.measureText((l1?l1+' ':'')+ws[0]).width<=w+2) l1+=(l1?' ':'')+ws.shift(); if(!l1) l1=ws.shift(); const lh=h/2;
        c.fillText(l1,x0,y+lh/2+fs*.04); c.fillText(ws.join(' '),x0,y+lh*1.5+fs*.04); }
      else c.fillText(v,x0,y+h/2+fs*.04); }
    c.restore(); }
  return DCV; }
function PLAYER_MON(t){ const Z=TOY; if(!MONTEX){ MONTEX=new Z.THREE.Texture(); MONTEX.colorSpace=Z.THREE.SRGBColorSpace; MONTEX.anisotropy=8; MONMAT=new Z.THREE.MeshBasicMaterial({map:MONTEX,toneMapped:false}); MONDARK=Z.screen.material; }
  const on=t>=T.desk+.55 && DASH.length; if(!on){ Z.screen.material=MONDARK; return; }
  let i=0; for(let j=0;j<DASH.length;j++){ if(DASH[j][0]<=t) i=j; else break; }
  if(i!==MONIDX){ MONTEX.image=dashFrame(i); MONTEX.needsUpdate=true; MONIDX=i; } const fo=EZ.outQuint(prog(t,T.desk+.55,.5)); MONMAT.transparent=fo<1; MONMAT.opacity=fo; Z.screen.material=MONMAT; }

/* ---------- the overlay frame ---------- */
function PLAYER_FRAME(t,k){
  ox.clearRect(0,0,1080,1920); ox.globalAlpha=1;
  if(t>=T.end-.05){ cta(t); captions(t,true); return; }
  const Z=TOY, {V}=Z;
  const ff=x=>EZ.outQuint(x), dark=k<.55;
  if(t>=T.sign&&t<T.night) signLabel(Z.sign.localToWorld(V(0,.9,0)),ff(prog(t,T.sign,.5))*(1-prog(t,T.night-.4,.4)));
  if(t>=T.clock&&t<T.rew1){ const m=t<T.sun?134:lerp(134,581,EZ.inOutCubic(prog(t,T.sun,T.sun1-T.sun))); const day=k>.55, op=ff(prog(t,T.clock,.5));
    withA(op,()=>{ if(!day){ ox.shadowColor='rgba(0,0,0,.4)'; ox.shadowBlur=60; ox.shadowOffsetY=20; } txt(fmt(m),540,300,F(800,200),day?'#1A1C22':'#fff',{align:'center',ls:-8}); shadow(false);
      txt((t<T.sun?`Dubai · ${CFG.t.closed}`:'Dubai · still no reply').toUpperCase(),540,350,F(600,27),day?'#1E2A4A':'#AFC0EA',{align:'center',ls:5}); }); }
  const bp=Z.buyer.localToWorld(V(0,2.1,0));
  if(t>=T.zz&&t<T.sun){ const [x,y,ok]=place(140,48,Z.SR.localToWorld(V(2.5,4.2,0)),.5,1,-40*(((t-T.zz)*.6)%1)); if(ok) withA(ff(prog(t,T.zz,.3))*(1-prog(t,T.sun-.3,.3)),()=>txt('z z z',x,y+40,F(800,40),'#AFC0EA',{ls:6})); }
  if(t>=T.rival&&t<T.rew1) label(CFG.lost_from,CFG.t.lost_sub||'replied 9:41 AM · sold',Z.rival.localToWorld(V(0,2.8,0)),{op:ff(prog(t,T.rival+.3,.5)),style:'warn'});
  if(t>=T.msg&&t<T.rew1) bubble(bp,{head:`${CFG.buyer.flag} · ${CFG.buyer.name}`,headCol:'#6B7178',paras:[CFG.buyer_msg],time:'2:14 AM ✓✓',bg:'#FFFFFF',fg:'#14161A',op:ff(prog(t,T.msg,.25)),sc:lerp(.85,1,spring(t-T.msg,SPR.snappy)),dead:t>=T.lost});
  if(t>=T.lost&&t<T.rew1){ const [x,y]=place(330,80,bp,0,0,-150); const s=lerp(1.8,1,spring(t-T.lost,[500,22])); ox.save(); ox.translate(x+165,y+40); ox.rotate(-10*Math.PI/180); ox.scale(s,s);
    rr(-165,-40,330,80,14); ox.fillStyle='rgba(255,255,255,.88)'; ox.fill(); ox.lineWidth=6; ox.strokeStyle='#E5484D'; ox.stroke(); txt('LEAD LOST',0,16,F(900,44),'#E5484D',{align:'center',ls:3}); ox.restore(); }
  if(t>=T.fly1-.1&&t<T.stock){ const big=t>=T.quote; const paras=[`Hi ${CFG.buyer.first}! Yes, it's in stock ✅`,{b:CFG.hero.title},CFG.hero.specs]; if(big){ paras.push({b:`${CFG.hero.price_short} · ${CFG.hero.price_note}`}); paras.push(CFG.quote_msg); }
    bubble(bp,{head:'✦ Paralax AI · 4s',paras,time:'2:14 AM ✓✓',pdf:big?CFG.quote_file:null,op:ff(prog(t,T.fly1-.1,.25)),sc:lerp(.85,1,spring(t-T.fly1+.1,SPR.snappy))}); }
  if(t>=T.count&&t<T.zP){ const op=ff(prog(t,T.count,.5))*(1-prog(t,T.zP-.3,.3)); withA(op,()=>{ ox.shadowColor='rgba(0,0,0,.35)'; ox.shadowBlur=60; ox.shadowOffsetY=20; txt(String(Math.round(CFG.inv_counts.all*EZ.outCubic(prog(t,T.count,1.1)))),540,370,F(800,260),'#fff',{align:'center',ls:-12}); shadow(false);
      const a=(CFG.t.inv_big||'CARS IN LIVE INVENTORY')+' · ', b='ILLUSTRATIVE', lf=F(600,28), wa=tw(a,lf,4), wb=tw(b,lf,4), x0=540-(wa+wb)/2; txt(a,x0,425,lf,'#AFC0EA',{ls:4}); txt(b,x0+wa,425,lf,'#F59E0B',{ls:4}); }); }
  if(t>=T.tagR&&t<T.zP){ const op=ff(prog(t,T.tagR,.4))*(1-prog(t,T.zP-.3,.3)); const TG=CFG.t.tags||['Ready','On hold','Missing photos']; const items=[['#22A06B',`${TG[0]} ${CFG.inv_counts.ready}`,T.tagR],['#F59E0B',`${TG[1]} ${CFG.inv_counts.hold}`,T.tagH],['#E5484D',`${TG[2]} ${CFG.inv_counts.photo}`,T.tagP]];
    const f=F(600,25), ws=items.map(i=>tw(i[1],f)+68), tot=ws.reduce((a,b)=>a+b,0)+14*2; let x=540-tot/2;
    withA(op,()=>items.forEach((it,i)=>{ const on=t>=it[2], dy=(1-EZ.outQuint(prog(t,it[2],.35)))*14; withA(on?1:.25,()=>{ rr(x,470+dy,ws[i],56,28); ox.fillStyle='rgba(10,14,34,.88)'; ox.fill(); ox.lineWidth=1.5; ox.strokeStyle='rgba(255,255,255,.18)'; ox.stroke();
      ox.fillStyle=it[0]; ox.beginPath(); ox.arc(x+29,498+dy,7,0,Math.PI*2); ox.fill(); txt(it[1],x+46,507+dy,f,'#fff'); }); x+=ws[i]+14; })); }
  if(t>=T.att&&t<T.zP) label(`✦ Para flagged ${CFG.inv_counts.att} ${CFG.t.unit||'cars'}`,`${CFG.inv_counts.photo} missing photos · 2 not on ${CFG.t.portal||'DubiCars'}`,Z.SR.localToWorld(V(1.0,1.6,1.5)),{dy:-60,op:ff(prog(t,T.att,.4))*(1-prog(t,T.zP-.3,.3)),style:'purple'});
  if(t>=T.send1-.1&&t<T.out) bubble(bp,{head:'↻ Follow-up · Paralax AI',paras:[CFG.followup_msg],time:'Mon 10:30 AM ✓✓',op:ff(prog(t,T.send1-.1,.25))});
  if(t>=T.out&&t<T.zDeals+.3){ const fo=1-prog(t,T.zDeals,.3), mk=CFG.markets||[];
    if(mk[0]) label(mk[0].name,mk[0].sub,Z.LAG.localToWorld(V(0,2.6,0)),{op:ff(prog(t,T.out+.2,.4))*fo});
    if(mk[1]&&t>=T.mom) label(mk[1].name,mk[1].sub,Z.MOM.localToWorld(V(0,2.4,0)),{op:ff(prog(t,T.mom+.35,.4))*fo});
    if(mk[2]&&t>=T.dar) label(mk[2].name,mk[2].sub,Z.DAR.localToWorld(V(0,2.4,0)),{op:ff(prog(t,T.dar+.35,.4))*fo}); }
  rewind(t);
  tagPill(t,dark);
  const dk=dark || (t>=T.zIn&&t<T.zOut) || (t>=T.zP+.6&&t<T.zPout); captions(t,dk);
}

/* ---------- player API ---------- */
window.renderFrame=(t,ctx,w,h)=>{ world(t); if(ctx){ ctx.drawImage($('sky'),0,0,w,h); ctx.drawImage($('gl'),0,0,w,h); ctx.drawImage(OC,0,0,w,h); } };

window.READY=false;
(async()=>{ try{ const THREE=await import(new URL('three.module.min.js',document.baseURI).href); buildToy(THREE, makeRoundedBox(THREE)); if(document.fonts) await document.fonts.ready; window.READY=true; seek(window.__lastT||0); }catch(e){ console.error(e); window.READY='error: '+e; } })();



{
const receipts=[
 ['Mar 23','$598M',"<strong>A facilities number priced mostly by the age of building parts</strong>, presented before the field surveys were finished. At least $24.5M of the same work is counted twice.",'Numbers That Aren\'t Real','/598-million/'],
 ['Jun 2026','2 closed',"<strong>Kingsley and Bessie Rhodes closed.</strong> The District is still assessing what that cost the children who moved, and the savings it promised have never been verified.",'D65',''],
 ['Aug 4','$22M',"<strong>The Board was told it was legally required to spend $128.8M on building repairs.</strong> The part with a legal deadline is about $22M. The rest is work the list itself calls \"recommended.\"",'Aug. 4 Board memo','/598-million/'],
 ['Oct 2026','0 votes',"<strong>A new way of counting seats</strong> made the closures look necessary. The Board never held a separate vote on it.",'D65 records response, Dec. 4','/letters/'],
 ['Nov 2026','$27M',"<strong>A forecasting error D65 acknowledged.</strong> Its own outside consultants then found another $7.3M.",'Meristem review','https://evanstonroundtable.com/2026/11/05/district-65-now-says-financial-projection-off-by-27-35-million-school-closure-savings-less-than-previously-forecasted/'],
 ['Nov 2026','~1%',"<strong>D65 first said $2.9 million a year. By November, its estimate of building savings was down to $2.3 million</strong>, or about $2 million after new busing. It gets to about $3 million only by adding staff cuts.",'District budget plans','https://evanstonroundtable.com/2026/11/05/district-65-now-says-financial-projection-off-by-27-35-million-school-closure-savings-less-than-previously-forecasted/'],
 ['Dec 1–3','+$23.4M',"<strong>Projected reserves rose after the plan was drawn up</strong>, including $8.4M from school sales. The plan never changed.",'District financial updates','/better-path/'],
 ['Dec 11','3 days',"<strong>The District's own segregation analysis, dated Dec. 3, wasn't released until about Dec. 11</strong>, three days before the vote. D65&rsquo;s own report shows the plan increases segregation for Black students and for low-income students.",'District boundary analysis','https://meetings.boardbook.org/Documents/FileViewerOrPublic/1247?file=14798335&isFromMeeting=True'],
];
(document.getElementById('receiptList')||{}).innerHTML=receipts.map(r=>`<li><span class="n" style="font-size:24px">${r[1]}<br><span style="font:800 13px Archivo;color:var(--steel);text-transform:uppercase;letter-spacing:.06em">${r[0]}</span></span><span class="t">${r[2]}</span>${r[4]?`<a class="src" href="${r[4]}"${/^http/.test(r[4])?' target="_blank" rel="noopener"':''}>${r[3]}</a>`:`<span class="src">${r[3]}</span>`}</li>`).join('');

const tl=[
 ['Jan 11','Board','Board votes on the rest of the plan, including cuts to early childhood. Show up for early childhood educators.','big','20270111','D65 Board votes on the rest of the plan (early childhood cuts)'],
 ['Jan 13','Court','1:30 p.m.: emergency hearing on the families\' request to pause the closures. Fill the courtroom.','big','20270113T133000/20270113T153000','Court hearing: families\' request to pause the D65 closures','Daley Center, Courtroom 2403, 50 W. Washington St., Chicago'],
 ['Jan 18','Superintendent','Interim Superintendent Kaine Osburn takes over from Dr. Witherspoon','','20270118','Kaine Osburn becomes D65 sole interim superintendent'],
 ['Jan 25','Board','Board meeting','','20270125','D65 Board meeting'],
 ['Week of Jan 26','Schools','School assignments go out to families','','20270126','D65 school assignments go out (week of Jan 26)'],
 ['January','Superintendent','The Board begins formal interviews for D65&rsquo;s next permanent superintendent. Dates not yet announced.','big','','D65 Board begins superintendent interviews (January, dates TBA)'],
 ['Week of Feb 8','Schools','District staff at Dewey and Lincolnwood answer questions about school assignments','','20270208','D65 staff Q&A at Dewey and Lincolnwood (week of Feb 8)'],
 ['Feb 13','Schools','11:59 p.m.: permissive transfer requests due for 2027&ndash;28','','20270213','D65 permissive transfer requests due, 11:59 p.m.'],
 ['Feb 25','Vote','Vote-by-mail ballots go out','','20270225','Vote-by-mail ballots go out (D65 Board election)'],
 ['Feb 26','Schools','Transfer decisions go to families who applied, including TWI decisions','','20270226','D65 transfer and TWI decisions sent to families'],
 ['Mar 22','Vote','Early voting starts','','20270322','Early voting starts (D65 Board election)'],
 ['Apr 6','Vote','Election Day: three Board seats','big','20270406','Election Day: three D65 Board seats'],
 ['Apr 15','Teachers','Layoff notices deadline for teachers','','20270415','D65 teacher layoff notice deadline'],
 ['Apr 27','Vote','Results certified. The new Board is seated after that.','','20270427','D65 election results certified'],
 ['Jul 1','Schools','Closures and new boundaries take effect. The new superintendent starts.','','20270701','D65 closures take effect; new superintendent starts'],
];
const calBtn=(d,title,loc)=>!d?'':`<span class="cal"><button type="button" class="calb" aria-label="Add to calendar: ${title}"><svg viewBox="0 0 24 24"><rect x="3.5" y="5" width="17" height="15.5"/><path d="M3.5 10h17M8 3v4M16 3v4M12 13v5M9.5 15.5h5"/></svg><span>Add to calendar</span></button><span class="calm" hidden><a data-k="g" data-d="${d}" data-t="${title}" data-l="${loc||''}">Google Calendar</a><a data-k="i" data-d="${d}" data-t="${title}" data-l="${loc||''}">Apple / Outlook (.ics)</a></span></span>`;
(document.getElementById('tl')||{}).innerHTML=tl.map(t=>`<li class="${t[3]||''}"><span class="dt"><span>${t[0]}</span></span><span class="dot"></span><span><span class="tag">${t[1]}</span><strong>${t[2]}</strong>${calBtn(t[4],t[5],t[6])}</span></li>`).join('');
document.querySelectorAll('[data-cal]').forEach(el=>{el.outerHTML=calBtn(el.dataset.cal,el.dataset.title,el.dataset.loc)});
const nextDay=d=>{const x=new Date(+d.slice(0,4),+d.slice(4,6)-1,+d.slice(6,8)+1);return ''+x.getFullYear()+String(x.getMonth()+1).padStart(2,'0')+String(x.getDate()).padStart(2,'0')};
document.addEventListener('click',e=>{const b=e.target.closest('.calb');document.querySelectorAll('.calm').forEach(m=>{if(!b||m!==b.nextElementSibling)m.hidden=true});if(b){b.nextElementSibling.hidden=!b.nextElementSibling.hidden;return}
 const a=e.target.closest('.calm a');if(!a)return;e.preventDefault();const d=a.dataset.d,t=a.dataset.t,l=a.dataset.l;const timed=d.includes('T');const dates=timed?d:d+'/'+nextDay(d);
 if(a.dataset.k==='g'){window.open('https://calendar.google.com/calendar/render?action=TEMPLATE&text='+encodeURIComponent(t)+'&dates='+dates+'&ctz=America/Chicago&details='+encodeURIComponent('From For a Brighter Evanston: forabrighterevanston.org')+(l?'&location='+encodeURIComponent(l):''),'_blank','noopener');}
 else{const [st,en]=dates.split('/');const P=timed?';TZID=America/Chicago:':';VALUE=DATE:';const ics=['BEGIN:VCALENDAR','VERSION:2.0','PRODID:-//FABE//EN','BEGIN:VEVENT','UID:'+st+'-'+Math.random().toString(36).slice(2)+'@forabrighterevanston.org','DTSTAMP:20261222T000000Z','DTSTART'+P+st,'DTEND'+P+en,'SUMMARY:'+t,l?'LOCATION:'+l:'','DESCRIPTION:From For a Brighter Evanston: forabrighterevanston.org','END:VEVENT','END:VCALENDAR'].filter(Boolean).join('\r\n');
  const u=URL.createObjectURL(new Blob([ics],{type:'text/calendar'}));const x=document.createElement('a');x.href=u;x.download='fabe-'+st.slice(0,8)+'.ics';document.body.appendChild(x);x.click();x.remove();}
 a.parentElement.hidden=true;});

const ladder=[
 ['5 minutes','Send "Why we need to rebuild trust" to one family at another D65 school.'],
 ['An hour','Bring your school\'s one-pager to a PTA meeting, write a letter to the editor, or <a href="#ask" class="inl">file a FOIA request</a>.'],
 ['An evening','Show up at the courthouse or the next Board meeting. <a href="#dates" class="inl">See the dates.</a>'],
 ['This spring','Help with the April 6 voter guide, door-knocking and early-vote reminders.'],
 ['Ongoing','Support Dewey and Lincolnwood families and teachers through the move.'],
];
if(document.getElementById('ladder'))document.getElementById('ladder').innerHTML=ladder.map(l=>`<div><b>${l[0]}</b><span>${l[1]}</span></div>`).join('');

const vids=[
 ['v1','10 reasons, in Evanston\'s own words','Dec 13','7:22','voices','Sixteen voices from the public hearings, one reason at a time.'],
 ['v2','The 645 kids behind the vote','Dec 13','0:58','kids','Every dot is a Dewey or Lincolnwood student. The gold ones are the 355+ with the most to lose.'],
 ['v3','The promise vs. the numbers','Dec 11','2:24','numbers','What the District said the plan would fix, next to its own updated projections.'],
 ['v4','He led D65\'s last winning referendum','Dec 10','3:47','voices','Eamon Kelly, who chaired the 2017 campaign, speaks at the Dewey hearing.'],
 ['r4','Two doors down','Dec 6','','kids','Why speech therapy close to home matters.'],
 ['v10','TWI families, in their words','Nov 16','2:44','kids','Dewey Two-Way Immersion families speak at the Nov. 16 Board meeting.'],
 ['v11','Speaking up for STEP, IEP and 504 students','Nov 16','3:00','kids','Families and advocates speak for students with special education plans at the Nov. 16 Board meeting.'],
 ['r2','The math isn\'t mathing','Nov 12','','numbers','The District\'s own numbers don\'t add up.'],
 ['r1','Why closing schools won\'t fix the budget','Nov 10','','kids','A D65 second grader explains it in their own words.'],
 ['r3','Demand transparency','Nov 10','','voices','Remarks to the D65 Board.'],
 [null,'We Can Keep the Lights On','Before the vote','','voices','Our message of hope to the D65 Board.'],
];
const THUMBS={"v1": "/assets/redesign-static/assets/img/45fceefb3f8b.jpg", "v2": "/assets/redesign-static/assets/img/5eb74cd166e5.jpg", "v3": "/assets/redesign-static/assets/img/baa3d9eeb5b3.jpg", "v4": "/assets/redesign-static/assets/img/24c93a9935e5.jpg"};
const T2={"v1": "/assets/redesign-static/assets/img/bf2486d291a8.jpg", "v4": "/assets/redesign-static/assets/img/231126ea4eb5.jpg", "x": "/assets/redesign-static/assets/img/61c38a90ca92.jpg"};
const GT={"v2":"g-dots","v3":"g-num","r2":"g-num"};
const TT={"v1": ["10 reasons,", "in Evanston's words"], "v2": ["645 kids.", "355+ need support."], "v3": ["The promise", "vs. the numbers"], "v4": ["He led the last", "winning referendum"], "r4": ["Two doors", "down"], "v10": ["TWI families,", "in their words"], "v11": ["Speaking up for", "STEP, IEP and 504"], "r2": ["The math", "isn't mathing"], "r1": ["Closing\u00a0schools", "won't\u00a0fix the\u00a0budget"], "r3": ["Demand", "transparency"], "x": ["We Can Keep", "the Lights On"]};
const YT={"v1":["https://youtu.be/vOQoABJ8ekY","https://youtu.be/71OCTkMKqZI"],"v2":["https://youtu.be/Pi2cuOZhe2Y","https://youtu.be/C3ZrbIBs83o"],"v3":["https://youtu.be/JGkYc9OXQIU","https://www.instagram.com/reel/Dg3YeytB6PD/"],"v4":["https://youtu.be/hTfg_XLChqE","https://www.instagram.com/reel/DgyD8xjB1jb/"],"r4":["https://www.instagram.com/reel/DgnQ-8ehMIC/","https://www.instagram.com/reel/DgnRbfaBut9/"],"v10":["https://youtu.be/KFrxeqjY6_g","https://youtu.be/jYESDWWnhYI"],"v11":["https://youtu.be/RYvil-tdI3s",""],"r2":["https://www.instagram.com/reel/DfpWDc0q4Gn/","https://www.instagram.com/reel/DfpYXPSKmmS/"],"r1":["https://www.instagram.com/reel/DfkRDHKKlgF/","https://www.instagram.com/reel/DfkRrgNKl9m/"],"r3":["https://www.instagram.com/reel/DfllM5dKHFc/","https://www.instagram.com/reel/DflmWZAqob_/"],"x":["https://youtu.be/EMAzDgqHdYI",""]};
const yt=v=>YT[v[0]||'x']||['',''];
const cats=[['all','All'],['voices','Hearing voices'],['numbers','The numbers'],['kids','The kids']];
const ch=document.getElementById('chips'),vb=document.getElementById('vids');
const play='<svg width="18" height="18" viewBox="0 0 24 24"><path d="M8 5v14l11-7z" fill="#1F4F78"/></svg>';
const draw=c=>{
 ch.innerHTML=cats.map(([k,l])=>`<button type="button" data-k="${k}" aria-pressed="${k===c}">${l}</button>`).join('');
 const list=vids.filter(v=>c==='all'||v[4]===c);
 vb.innerHTML=list.map((v,i)=>`<article class="vid${i===0&&c==='all'?' feature':''}"><div class="th tt ${GT[v[0]]||''}">${T2[v[0]||'x']?`<img src="${T2[v[0]||'x']}" alt="">`:''}<span class="tth">${TT[v[0]||'x'][0]} <mark>${TT[v[0]||'x'][1]}</mark></span>${yt(v)[0]?`<span class="play">${play}</span>`:''}${v[3]?`<span class="len">${v[3]}</span>`:''}</div><div class="bd"><span class="meta">${v[2]} · ${cats.find(x=>x[0]===v[4])[1]}</span><h3>${v[1]}</h3><p>${v[5]}</p>${yt(v)[0]?`<div class="links"><a href="${yt(v)[0]}" target="_blank" rel="noopener">Watch in English</a>${yt(v)[1]?`<a href="${yt(v)[1]}" target="_blank" rel="noopener">En español</a>`:''}</div>`:'<div class="links soon">Link coming soon</div>'}</div></article>`).join('');
};
ch&&ch.addEventListener('click',e=>{const b=e.target.closest('button');if(b)draw(b.dataset.k)});
if(ch)draw('all');

const views=['home','trust','next','news','videos','resources','poll','homes','tracker','enrollment','kids','m598','ask','seg','path','court','elect','letters'];
/* One page per file: the mock's hash router is removed. */

document.querySelectorAll('form.join:not(.rolesform)').forEach(f=>f.addEventListener('submit',e=>{e.preventDefault();}));

}

;

(()=>{const P={
chart:'<path d="M3 19h18"/><path d="M4 15l5-5 4 3 7-7"/><path d="M15 6h5v5"/>',
building:'<path d="M3 21h18"/><path d="M5 21V10l7-5 7 5v11"/><path d="M10 21v-5h4v5"/><path d="M9 11h.01M15 11h.01"/>',
clipboard:'<rect x="5" y="4" width="14" height="17" rx="2"/><path d="M9 3h6v3H9z"/><path d="M9 12l2 2 4-4"/><path d="M9 17h6"/>',
coins:'<ellipse cx="12" cy="6" rx="7" ry="3"/><path d="M5 6v4c0 1.7 3.1 3 7 3s7-1.3 7-3V6"/><path d="M5 10v4c0 1.7 3.1 3 7 3s7-1.3 7-3v-4"/><path d="M5 14v4c0 1.7 3.1 3 7 3s7-1.3 7-3v-4"/>',
ballot:'<rect x="4" y="11" width="16" height="10" rx="1.5"/><path d="M8 11V4h8v7"/><path d="M10.5 7.5l3 3M13.5 7.5l-3 3"/>',
school:'<path d="M4 21V9l8-5 8 5v12"/><path d="M2 21h20"/><path d="M9.5 12.5l5 5M14.5 12.5l-5 5"/>',
pie:'<circle cx="12" cy="12" r="9"/><path d="M12 3v9h9"/>',
drop:'<path d="M12 3c3 4.5 6 8 6 11a6 6 0 0 1-12 0c0-3 3-6.5 6-11z"/><path d="M9.5 15a2.5 2.5 0 0 0 2.5 2.5"/>',
calendar:'<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4"/><path d="M12 13v4M10 15h4" transform="rotate(45 12 15)"/>',
calc:'<rect x="5" y="3" width="14" height="18" rx="2"/><path d="M8 7h8"/><path d="M8.5 12h.01M12 12h.01M15.5 12h.01M8.5 16h.01M12 16h.01M15.5 16h.01"/>',
steps:'<path d="M3 20h5v-5h5v-5h5V5h3"/><path d="M7 9l3-3M7 6h3v3"/>',
lock:'<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>'};
const svg=k=>`<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${P[k]}</svg>`;
const pick=t=>/forecast/i.test(t)?'chart':/598|building/i.test(t)?'building':/mandated|safety/i.test(t)?'clipboard':/reserves/i.test(t)?'coins':/counting seats|seat count|never voted/i.test(t)?'ballot':/Kingsley|closed/i.test(t)?'school':/Savings|1%/i.test(t)?'pie':/lead/i.test(t)?'drop':/segregation/i.test(t)?'calendar':'calc';
document.querySelectorAll('.receipts li').forEach(li=>{if(li.querySelector('.rico'))return;const t=li.querySelector('.t')?.textContent||'';li.insertAdjacentHTML('afterbegin',`<span class="rico">${svg(pick(t))}</span>`)});
const cards=[...document.querySelectorAll('.card h3')].filter(h=>/numbers were wrong|skipped steps|never moved/.test(h.textContent));
cards.forEach(h=>h.insertAdjacentHTML('beforebegin',`<span class="cico">${svg(/wrong/.test(h.textContent)?'calc':/skipped/.test(h.textContent)?'steps':'lock')}</span>`));
})();

;

document.querySelectorAll('.hsw button').forEach(b=>b.addEventListener('click',()=>{document.body.classList.remove('h-muted','h-bw','h-duo');document.body.classList.add(b.dataset.h);document.querySelectorAll('.hsw button').forEach(x=>x.setAttribute('aria-pressed',x===b))}));

;
document.querySelectorAll('form.join.simple').forEach(f=>{const c=f.querySelector('.vol input'),b=f.querySelector('.volbox');if(!c)return;c.addEventListener('change',()=>{b.hidden=!c.checked})});
;

document.querySelectorAll('.ssw button').forEach(b=>b.addEventListener('click',()=>{document.body.classList.remove('s-ed','s-bold','s-warm');if(b.dataset.s)document.body.classList.add(b.dataset.s);document.querySelectorAll('.ssw button').forEach(x=>x.setAttribute('aria-pressed',x===b));const u=new URL(location);u.searchParams.set('style',b.dataset.s||'clean');history.replaceState(null,'',u)}));
{const q=new URLSearchParams(location.search).get('style');if(q){const wanted=q==='clean'?'':q;const b=[...document.querySelectorAll('.ssw button')].find(x=>x.dataset.s===wanted);b&&b.click()}}

;

document.getElementById('prchips')?.addEventListener('click',e=>{const b=e.target.closest('button');if(!b)return;document.querySelectorAll('#prchips button').forEach(x=>x.setAttribute('aria-pressed',x===b));document.querySelectorAll('.pr').forEach(p=>p.hidden=!(b.dataset.f==='all'||p.dataset.st===b.dataset.f))});

;
{const d=document.getElementById('kidsDots');if(d){let h='';for(let k=0;k<645;k++){h+=`<i class="${k<355?'g':''}"></i>`}d.innerHTML=h}}
;

document.querySelectorAll('.carf').forEach(f=>{const c=f.querySelector('.car'),d=[...f.querySelectorAll('.cdots button')];
const go=i=>c.scrollTo({left:c.clientWidth*i,behavior:'smooth'});
const cur=()=>Math.round(c.scrollLeft/c.clientWidth);
f.querySelector('.prev').addEventListener('click',()=>go((cur()-1+d.length)%d.length));
f.querySelector('.next').addEventListener('click',()=>go((cur()+1)%d.length));
d.forEach((b,i)=>b.addEventListener('click',()=>go(i)));
c.addEventListener('scroll',()=>{const n=cur();d.forEach((b,i)=>b.toggleAttribute('aria-current',i===n))});});

;

(()=>{const bs=document.querySelectorAll('#nchips button');bs.forEach(b=>b.addEventListener('click',()=>{const g=b.dataset.g;bs.forEach(x=>x.setAttribute('aria-pressed',x===b));document.querySelectorAll('#v-news .nlist li').forEach(li=>{li.hidden=!!g&&li.dataset.g!==g});document.querySelectorAll('#v-news .nmonth').forEach(sec=>{const any=[...sec.querySelectorAll('.nlist li')].some(li=>!li.hidden);sec.querySelector('.nmo').hidden=!any;sec.querySelector('.nlist').hidden=!any;})}))})();

;



;


;
document.addEventListener('click',e=>{const c=e.target.closest('.schip');if(!c)return;e.preventDefault();c.setAttribute('aria-pressed',c.getAttribute('aria-pressed')!=='true')});
;
/* The final signup uses the native provider form submission. */


(function () {
  'use strict';
  const es=document.documentElement.lang.toLowerCase().startsWith('es');
  const w=es?{
    success:'¡Listo! Pronto recibirás nuestras novedades.',
    error:'No se pudo enviar. Revisa tu dirección de correo e inténtalo de nuevo, o escribe a forabrighterevanston@gmail.com.',
    sending:'Enviando a Mailchimp…',
    unknown:'No podemos confirmar el resultado. Mailchimp podría haber recibido tus datos. Revisa tu correo o contacta al equipo antes de decidir si quieres volver a enviar.',
    challenge:'Mailchimp solicita una verificación. La solicitud no está confirmada. Continúa en Mailchimp; esta página no puede confirmar que terminaste la verificación.',
    challengeBlocked:'Mailchimp solicita una verificación, pero no pudimos preparar un enlace seguro. Contacta al equipo; la solicitud no está confirmada.',
    link:'Continuar la verificación en Mailchimp (abre otra pestaña)', contact:'Escribir al equipo por correo', edit:'Revisar datos y opciones para volver a intentar',
    warning:'Es posible que Mailchimp haya recibido la solicitud anterior. Revisa tus datos y decide si quieres intentar de nuevo.'
  }:{
    success:"You're in. Watch your inbox for our next update.",
    error:"That didn't go through. Please check your email address and try again, or write to forabrighterevanston@gmail.com.",
    sending:'Sending to Mailchimp…',
    unknown:'We cannot confirm the result. Mailchimp may have received your data. Check your email or contact the team before deciding whether to submit again.',
    challenge:'Mailchimp requests verification. This request is unconfirmed. Continue at Mailchimp; this page cannot confirm that you completed verification.',
    challengeBlocked:'Mailchimp requests verification, but we could not prepare a safe link. Contact the team; this request is unconfirmed.',
    link:'Continue verification at Mailchimp (opens a new tab)', contact:'Email the team', edit:'Review details and retry options',
    warning:'Mailchimp may have received the previous request. Review your details and decide whether to try again.'
  };
  function serializeParameters(data) {
    const parts=[];
    function add(k,v){parts.push(encodeURIComponent(k)+'='+encodeURIComponent(v==null?'':v));}
    function walk(k,v){
      if(Array.isArray(v))v.forEach((x,i)=>{if(/\[\]$/.test(k))add(k,x);else walk(k+'['+(typeof x==='object'?i:'')+']',x);});
      else if(v!==null && typeof v==='object')Object.keys(v).forEach(key=>walk(k+'['+key+']',v[key]));
      else add(k,v);
    }
    Object.keys(data).forEach(k=>walk(k,data[k]));
    return parts.join('&').replace(/%20/g,'+');
  }
  /* Accept only bounded JSON using exact field names and values that were
     actually sent. Unknown challenge fields are held, not guessed. */
  function challengeQuery(data,submitted) {
    const seen=new WeakSet();let count=0,total=0;
    const badKey=/(?:redir|return|dest|next|url|uri|callback|forward|continue|location|link|target|goto|success|failure|path)|^(?:to|out|ref|back|exit|r)$/i;
    const badValue=/(?:[a-z][a-z0-9+.-]*\s*:|[\/\\%\u0000-\u001f\u007f]|(?:^|\s)www\.)/i;
    const plain=o=>o!==null && typeof o==='object' && Object.getPrototypeOf(o)===Object.prototype;
    function check(v,depth){
      if(++count>200 || depth>8)throw Error('invalid');
      if(v===null || typeof v==='boolean')return;
      if(typeof v==='number'){if(!Number.isFinite(v))throw Error('invalid');return;}
      if(typeof v==='string'){
        total+=v.length;if(v.length>2048 || total>8192 || badValue.test(v))throw Error('invalid');
        encodeURIComponent(v);return;
      }
      const array=Array.isArray(v);
      if(!array && !plain(v))throw Error('invalid');
      if(array && Object.getPrototypeOf(v)!==Array.prototype)throw Error('invalid');
      if(seen.has(v))throw Error('invalid');seen.add(v);
      if(Object.getOwnPropertySymbols(v).length)throw Error('invalid');
      const keys=Object.keys(v), names=Object.getOwnPropertyNames(v);
      if(array){
        if(v.length>100 || names.length!==keys.length+1 || keys.length!==v.length || keys.some((k,i)=>k!==String(i)))throw Error('invalid');
      }else if(names.length!==keys.length)throw Error('invalid');
      keys.forEach(k=>{
        const d=Object.getOwnPropertyDescriptor(v,k);
        if(!d || !Object.prototype.hasOwnProperty.call(d,'value'))throw Error('invalid');
        if(!array){
          const key=k.normalize('NFKC');
          if(!k || k.length>128 || badValue.test(key) || badKey.test(key) || /^(?:__proto__|prototype|constructor|toString|valueOf)$/i.test(key))throw Error('invalid');
          encodeURIComponent(k);
        }
        check(d.value,depth+1);
      });
    }
    try {
      if(!plain(data) || !Object.keys(data).length) return null;
      check(data,0);
      if(data.u!=='a29ce2936bee1dac08509481b' || data.id!=='891518ce66')return null;
      if(Object.prototype.hasOwnProperty.call(data,'f_id') && data.f_id!=='00abeee3f0')return null;
      if(Object.keys(data).some(k=>k==='c' || typeof data[k]!=='string' || submitted.getAll(k).length!==1 || submitted.get(k)!==data[k]))return null;
      const query=serializeParameters(data);
      return query.length<=12000 ? query : null;
    } catch(_){return null;}
  }
  let counter=0;
  document.querySelectorAll('form.join.rolesform').forEach(form=>{
    const submit=form.querySelector('button[type="submit"]');
    const action='https://forabrighterevanston.us9.list-manage.com/subscribe/post?u=a29ce2936bee1dac08509481b&id=891518ce66&f_id=00abeee3f0';
    if(!submit || form.action!==action)return;
    const cards=[...document.querySelectorAll('.role[data-r]')];
    const boxes=[...form.querySelectorAll('[data-role]')];
    const cardOK=cards.every(c=>boxes.filter(b=>b.dataset.role===c.dataset.r).length===1);
    const sync=(key,on)=>{boxes.filter(b=>b.dataset.role===key).forEach(b=>b.checked=on);cards.filter(c=>c.dataset.r===key).forEach(c=>c.setAttribute('aria-pressed',String(on)));};
    if(cardOK){
      cards.forEach(c=>{const box=boxes.find(b=>b.dataset.role===c.dataset.r);c.setAttribute('aria-pressed',String(box.checked));c.disabled=false;c.addEventListener('click',()=>{if(!c.disabled)sync(c.dataset.r,!box.checked)});});
      boxes.forEach(b=>b.addEventListener('change',()=>sync(b.dataset.role,b.checked)));
      document.querySelectorAll('[data-role-instruction]').forEach(e=>e.hidden=false);
      document.querySelectorAll('[data-role-fallback]').forEach(e=>e.hidden=true);
    }
    const fallback=form.querySelector('[data-signup-fallback]');if(fallback)fallback.hidden=true;
    const status=document.createElement('p');status.dataset.signupStatus='';status.setAttribute('role','status');status.setAttribute('aria-live','polite');status.tabIndex=-1;status.hidden=true;
    const challenge=document.createElement('a');challenge.dataset.signupCaptcha='';challenge.className='btn';challenge.target='_blank';challenge.rel='noopener noreferrer';challenge.textContent=w.link;challenge.hidden=true;
    const contact=document.createElement('a');contact.dataset.signupContact='';contact.className='btn';contact.href='mailto:forabrighterevanston@gmail.com';contact.textContent=w.contact;contact.hidden=true;
    const edit=document.createElement('button');edit.type='button';edit.className='btn';edit.dataset.signupEdit='';edit.textContent=w.edit;edit.hidden=true;
    submit.before(status,challenge,contact,edit);
    let state='ready';
    let controls=[];
    function lock(on){if(on)controls=[...form.querySelectorAll('input,button,select,textarea'),...cards].filter(e=>e!==edit).map(e=>[e,e.disabled]);controls.forEach(([e,was])=>{e.disabled=on||was;});}
    function say(text){status.textContent=text;status.hidden=false;status.focus();}
    edit.addEventListener('click',()=>{if(!['error','unknown','challenge'].includes(state))return;state='ready';lock(false);edit.hidden=true;challenge.hidden=true;contact.hidden=true;say(w.warning);});
    form.addEventListener('submit',event=>{
      event.preventDefault();if(state!=='ready'||!form.reportValidity())return;
      const values=new URLSearchParams('u=a29ce2936bee1dac08509481b&id=891518ce66&f_id=00abeee3f0');
      for(const [key,value] of new FormData(form))if(typeof value==='string')values.append(key,value);
      const cb='fabeSignup_'+Date.now()+'_'+(++counter);values.append('c',cb);
      state='pending';lock(true);say(w.sending);const script=document.createElement('script');let settled=false;
      function finish(){if(settled)return false;settled=true;clearTimeout(timer);script.remove();window[cb]=function(){};return true;}
      window[cb]=function(response){
        if(!finish())return;
        let result,msg;
        try {
          if(!response || typeof response!=='object')throw Error('invalid');
          const r=Object.getOwnPropertyDescriptor(response,'result'), m=Object.getOwnPropertyDescriptor(response,'msg');
          if(!r||!m||!Object.prototype.hasOwnProperty.call(r,'value')||!Object.prototype.hasOwnProperty.call(m,'value')||typeof r.value!=='string'||typeof m.value!=='string')throw Error('invalid');
          result=r.value;msg=m.value;
        } catch(_){state='unknown';edit.hidden=false;say(w.unknown);return;}
        if(msg==='captcha'){
          state='challenge';edit.hidden=false;contact.hidden=false;let query=null;
          try{const d=Object.getOwnPropertyDescriptor(response,'params');if(d&&Object.prototype.hasOwnProperty.call(d,'value'))query=challengeQuery(d.value,values);}catch(_){}
          if(query){challenge.href='https://forabrighterevanston.us9.list-manage.com/subscribe/post?'+query;challenge.hidden=false;say(w.challenge);}else say(w.challengeBlocked);return;
        }
        if(result==='success'){state='complete';say(w.success);}
        else if(result==='error'){state='error';edit.hidden=false;say(w.error);}
        else{state='unknown';edit.hidden=false;say(w.unknown);}
      };
      script.onerror=()=>{if(finish()){state='unknown';edit.hidden=false;say(w.unknown);}};
      const timer=setTimeout(()=>{if(finish()){state='unknown';edit.hidden=false;say(w.unknown);}},10000);
      script.src='https://forabrighterevanston.us9.list-manage.com/subscribe/post-json?'+values.toString();document.head.append(script);
    });
  });
})();

/* Dec 27 mobile step 9: accessible menu disclosure for the redesigned site. */
(() => {
  const header = document.querySelector('header.site');
  if (!header || header.classList.contains('has-mobile-menu')) return;
  const nav = header.querySelector('nav');
  const brand = header.querySelector('.brand');
  if (!nav || !brand) return;
  const isSpanish = (document.documentElement.lang || '').toLowerCase().startsWith('es');
  if (!nav.id) nav.id = 'site-primary-navigation';
  const menuButton = document.createElement('button');
  menuButton.type = 'button';
  menuButton.className = 'mobile-menu-button';
  menuButton.textContent = '☰';
  menuButton.setAttribute('aria-label', isSpanish ? 'Menú' : 'Menu');
  menuButton.setAttribute('aria-expanded', 'false');
  menuButton.setAttribute('aria-controls', nav.id);
  brand.insertAdjacentElement('afterend', menuButton);
  header.classList.add('has-mobile-menu');

  const closeMenu = () => {
    header.classList.remove('menu-open');
    menuButton.setAttribute('aria-expanded', 'false');
    header.querySelectorAll('li.submenu-open').forEach((item) => {
      item.classList.remove('submenu-open');
      const disclosure = item.querySelector('.mobile-submenu-toggle');
      if (disclosure) disclosure.setAttribute('aria-expanded', 'false');
    });
  };

  nav.querySelectorAll(':scope > ul > li.has-sub').forEach((item, index) => {
    const parentLink = item.querySelector(':scope > a.top');
    const submenu = item.querySelector(':scope > ul.sub');
    if (!parentLink || !submenu) return;
    const submenuId = `site-mobile-submenu-${index + 1}`;
    submenu.id = submenuId;
    const disclosure = document.createElement('button');
    disclosure.type = 'button';
    disclosure.className = 'mobile-submenu-toggle';
    disclosure.textContent = '⌄';
    disclosure.setAttribute('aria-controls', submenuId);
    disclosure.setAttribute('aria-expanded', 'false');
    const label = parentLink.textContent.trim();
    disclosure.setAttribute('aria-label', isSpanish ? `Abrir subenlaces de ${label}` : `Open ${label} links`);
    parentLink.insertAdjacentElement('afterend', disclosure);
    disclosure.addEventListener('click', () => {
      const open = !item.classList.contains('submenu-open');
      item.classList.toggle('submenu-open', open);
      disclosure.setAttribute('aria-expanded', String(open));
    });
  });

  const languageLink = nav.querySelector('a[lang]');
  if (languageLink) languageLink.setAttribute('aria-label', isSpanish ? 'Cambiar idioma a inglés o español' : 'Switch language to English or Spanish');
  menuButton.addEventListener('click', () => {
    const open = !header.classList.contains('menu-open');
    if (open) {
      header.classList.add('menu-open');
      menuButton.setAttribute('aria-expanded', 'true');
    } else closeMenu();
  });
  nav.addEventListener('click', (event) => {
    if (event.target.closest('.mobile-submenu-toggle')) return;
    if (event.target.closest('a')) closeMenu();
  });
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && header.classList.contains('menu-open')) {
      event.preventDefault();
      closeMenu();
      menuButton.focus();
    }
  });
})();

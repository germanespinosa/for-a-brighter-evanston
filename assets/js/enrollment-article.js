(() => {
'use strict';
const root=document.querySelector('.enrollment-article');
if(!root)return;
{
const NAVY='#13224F',GOLD='#D9B96E',MIST='#C9D1E6',RED='#B4472B',INK='#2B3A5F';
const E=[[1996,6786],[1997,6922],[1998,6887],[1999,6905],[2000,6873],[2001,6755],[2002,6630],[2003,6622],[2004,6386],[2005,6217],[2006,6098],[2007,6106],[2008,6158],[2009,6346],[2010,6642],[2011,6876],[2012,7082],[2013,7191],[2014,7296],[2015,7460],[2016,7546],[2017,7493],[2018,7410],[2019,7314],[2020,6904],[2021,6416],[2022,6064],[2023,5956],[2024,5772],[2025,5645],[2026,5406]];
const fmt=n=>n.toLocaleString('en-US');
  const sch=(c,lab)=>`<span class="s ${c}"><svg><use href="#sch"/></svg>${lab?`<small>${lab}</small>`:''}</span>`;
  {
    const now=['Dawes','Dewey','Foster','Lincoln','Lincolnwood','Oakton','Orrington','Walker','Washington','Willard','King Arts','Chute','Haven','Nichols'];
    const el=root.querySelector("#" + 'bldgs');
    if(el)el.innerHTML=now.map(n=>sch(n==='Dewey'||n==='Lincolnwood'?'out':'',n)).join('');
    const a=root.querySelector("#" + 'b1967');if(a)a.innerHTML=Array.from({length:20},(_,i)=>sch(i>=13?'gone':'','')).join('');
    const b=root.querySelector("#" + 'b2026');if(b)b.innerHTML=Array.from({length:14},()=>sch('','')).join('');
  }


function tipFor(box){let t=box.querySelector('.tip');if(!t){t=document.createElement('div');t.className='tip';box.appendChild(t)}return t}

const wave=root.querySelector("#" + 'wave');
const hint=document.createElement('p'); hint.className='chart-keyboard-hint'; hint.textContent='Focus the chart and use the left and right arrow keys to explore each year.'; wave.before(hint);
function drawWave(){
  const W=wave.clientWidth,H=wave.clientHeight,narrow=W<520;
  const m={l:narrow?40:52,r:narrow?10:16,t:28,b:30};
  const x0=1996,x1=2026,y0=5000,y1=8000;
  const X=v=>m.l+(v-x0)/(x1-x0)*(W-m.l-m.r),Y=v=>m.t+(1-(v-y0)/(y1-y0))*(H-m.t-m.b);
  let s='';
  for(let v=5000;v<=8000;v+=1000){s+=`<line x1="${m.l}" x2="${W-m.r}" y1="${Y(v)}" y2="${Y(v)}" stroke="#E3E6EE"/><text x="${m.l-8}" y="${Y(v)+4}" text-anchor="end" font-size="12" fill="${INK}">${narrow?v/1000+'k':fmt(v)}</text>`}
  const step=narrow?10:5;
  for(let v=2000;v<=2025;v+=step){s+=`<text x="${X(v)}" y="${H-8}" text-anchor="middle" font-size="12" fill="${INK}">${v}</text>`}
  s+=`<rect x="${X(2009)}" y="${m.t}" width="${X(2013)-X(2009)}" height="${H-m.t-m.b}" fill="${GOLD}" opacity=".22"/>`;
  s+=`<text class="additions-label" x="${X(2009)+4}" y="${m.t-10}" font-size="12" font-weight="700" fill="${INK}">${narrow?'Additions built':'2009-13: additions built'}</text>`;
  s+=`<rect x="${X(2019)}" y="${m.t}" width="${X(2022)-X(2019)}" height="${H-m.t-m.b}" fill="${MIST}" opacity=".6"/>`;
  s+=`<text class="covid-label" x="${X(2019)+4}" y="${m.t-10}" font-size="12" font-weight="700" fill="${INK}">${narrow?'COVID':'2019-22: COVID'}</text>`;
  const area=E.map(([a,b])=>`${X(a)},${Y(b)}`).join(' ');
  s+=`<polygon points="${X(1996)},${Y(5000)} ${area} ${X(2026)},${Y(5000)}" fill="${NAVY}" opacity=".08"/>`;
  s+=`<polyline points="${area}" fill="none" stroke="${NAVY}" stroke-width="2.5" stroke-linejoin="round"/>`;
  const pts=[[2006,6098,'2006: 6,098','below'],[2016,7546,'2016 peak: 7,546','above'],[2026,5406,'2026: 5,406','below']];
  for(const [a,b,lab,pos] of pts){
    const cx=X(a),cy=Y(b);
    s+=`<circle cx="${cx}" cy="${cy}" r="5" fill="${GOLD}" stroke="#fff" stroke-width="2"/>`;
    const anchor=a===2026?'end':'middle';
    s+=`<text x="${cx}" y="${pos==='above'?cy-12:cy+20}" text-anchor="${anchor}" font-size="13" font-weight="800" fill="${NAVY}" font-family="Archivo,sans-serif">${lab}</text>`;
  }
  s+=`<rect class="hit" x="${m.l}" y="${m.t}" width="${W-m.l-m.r}" height="${H-m.t-m.b}" fill="transparent"/><line class="cross" y1="${m.t}" y2="${H-m.b}" stroke="${INK}" stroke-width="1" opacity="0"/>`;
  wave.innerHTML=`<svg role="img" aria-label="Line chart of D65 K-8 enrollment from 1996 to 2026, falling to 6,098 in 2006, rising to a peak of 7,546 in 2016, then falling to 5,406 in 2026. Shaded bands mark the building additions of 2009 to 2013 and the COVID years, 2019 to 2022, when enrollment fell fastest.">${s}</svg>`;
  const svg=wave.querySelector('svg'),cross=svg.querySelector('.cross'),tip=tipFor(wave);
  const placeBandLabels=()=>{
    if(!wave.contains(svg))return;
    const a=svg.querySelector('.additions-label'),c=svg.querySelector('.covid-label');
    a.setAttribute('x',X(2009)+4);
    const ab=a.getBBox(),cb=c.getBBox(),overlap=ab.x+ab.width+6-cb.x;
    if(overlap>0)a.setAttribute('x',X(2009)+4-overlap);
  };
  placeBandLabels();
  if(document.fonts)document.fonts.ready.then(placeBandLabels);
  const showYear=yr=>{
    const d=E.find(p=>p[0]===yr);if(!d)return;
    cross.setAttribute('x1',X(yr));cross.setAttribute('x2',X(yr));cross.setAttribute('opacity',.4);
    tip.replaceChildren(); const strong=document.createElement('b'); strong.textContent='Fall '+yr; tip.append(strong, document.createElement('br'), document.createTextNode(fmt(d[1])+' students')); svg.setAttribute('aria-label', 'Fall '+yr+': '+fmt(d[1])+' students. Use left and right arrow keys to explore the chart.');
    tip.style.opacity=1;tip.style.left=Math.min(W-130,Math.max(0,X(yr)+10))+'px';tip.style.top=(Y(d[1])-50)+'px';
  };
  let year=2026; svg.setAttribute('tabindex','0');
  svg.addEventListener('focus',()=>showYear(year));
  svg.addEventListener('blur',()=>{tip.style.opacity=0;cross.setAttribute('opacity',0)});
  svg.addEventListener('keydown',e=>{if(e.key==='ArrowLeft'||e.key==='ArrowRight'||e.key==='Home'||e.key==='End'){e.preventDefault(); year=e.key==='Home'?x0:e.key==='End'?x1:Math.max(x0,Math.min(x1,year+(e.key==='ArrowLeft'?-1:1)));showYear(year)}});
  function pointer(e){const r=svg.getBoundingClientRect(),px=e.clientX-r.left; year=Math.max(x0,Math.min(x1,Math.round(x0+(px-m.l)/(W-m.l-m.r)*(x1-x0)))); showYear(year)}
  svg.addEventListener('pointermove',pointer); svg.addEventListener('pointerdown',pointer);
  svg.addEventListener('pointerleave',e=>{if(e.pointerType==='touch')return;tip.style.opacity=0;cross.setAttribute('opacity',0)});
}
const roWave=new ResizeObserver(drawWave);roWave.observe(wave);

function bars(id,rows,max){
  root.querySelector("#" + id).innerHTML=rows.map(([l,v,c])=>`<div class="bar"><span class="l">${l}</span><div class="t"><div class="f ${c}" style="width:${v/max*100}%"></div><span class="v" style="left:${v/max*100}%">${v}%</span></div></div>`).join('');
}
bars('neighbors',[['District 65',25.3,'hi'],['Chicago Public Schools',15.6,''],['Median of 20 nearby districts',5.1,'']],34);




root.querySelector("#" + 'dotsA').innerHTML='<span></span>'.repeat(8);
root.querySelector("#" + 'dotsB').innerHTML='<span></span>'.repeat(6)+'<span class="gone" title="Lost"></span>'.repeat(2);

const pop=root.querySelector("#" + 'pop');
{
  const lo=75000,hi=115000,P=v=>(v-lo)/(hi-lo)*100;
  pop.innerHTML=`<div class="axis"></div><div class="band" style="left:${P(84000)}%;width:${P(112000)-P(84000)}%"></div><div class="pt" style="left:${P(79700)}%"></div>
  <span class="tag" style="left:${P(79700)}%;top:-6px;transform:translateX(-50%)"><b>79,700</b> today</span>
  <span class="tag" style="left:${P(84000)}%;top:48px"><b>84,000</b></span>
  <span class="tag" style="right:${100-P(112000)}%;top:48px;text-align:right"><b>112,000</b> by 2045</span>`;
}
}
})();

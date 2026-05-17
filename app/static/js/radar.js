const filterEl = document.getElementById('filter');
const bodyEl   = document.getElementById('signalsBody');
const emptyEl  = document.getElementById('emptyState');
const pauseBtn = document.getElementById('pauseButton');

let paused = false;
let lastSignals = [];

// ── Milk Coin ────────────────────────────────────────────
const milkListEl  = document.getElementById('milkCoinList');
const milkMuteBtn = document.getElementById('milkMuteBtn');
const clearBtn    = document.getElementById('clearMilkBtn');
const bipSelect   = document.getElementById('milkBipCount');

let milkMuted = false;
const milkSeen  = new Set();
const milkCoins = [];

let _audioCtx = null;
function getAudio() {
  if (!_audioCtx) _audioCtx = new (window.AudioContext||window.webkitAudioContext)();
  return _audioCtx;
}
function playBip(offset=0) {
  const ctx=getAudio(),osc=ctx.createOscillator(),gain=ctx.createGain();
  osc.connect(gain);gain.connect(ctx.destination);
  osc.type='sine';osc.frequency.value=880;
  const t=ctx.currentTime+offset;
  gain.gain.setValueAtTime(0,t);
  gain.gain.linearRampToValueAtTime(0.45,t+0.01);
  gain.gain.linearRampToValueAtTime(0,t+0.12);
  osc.start(t);osc.stop(t+0.14);
}
function playBeeps(n){if(!milkMuted)for(let i=0;i<n;i++)playBip(i*0.22);}

milkMuteBtn.addEventListener('click',()=>{
  milkMuted=!milkMuted;
  milkMuteBtn.textContent=milkMuted?'🔇':'🔊';
  milkMuteBtn.style.color=milkMuted?'var(--r)':'';
  if(!milkMuted)getAudio();
});
clearBtn.addEventListener('click',()=>{ milkCoins.length=0;milkSeen.clear();renderMilk(); });

function renderMilk(){
  if(!milkListEl)return;
  if(!milkCoins.length){ milkListEl.innerHTML='<div class="mk-empty">Bekleniyor…</div>'; return; }
  milkListEl.innerHTML=milkCoins.map(e=>`
    <div class="mk" onclick="openCoin('${e.symbol}')">
      <span class="mk-sym">${e.symbol}</span>
      <div class="mk-row">
        <span class="mk-tag ${e.mode==='FLASH'?'f':'c'}">${e.mode}</span>
        <span class="mk-p">$${e.price}</span>
        <span class="mk-p" style="margin-left:2px">${e.time}</span>
      </div>
    </div>`).join('');
}

function checkMilk(signals){
  let changed=false;
  for(const s of signals){
    if(s.type==='PUMP'&&Number(s.snap_p)===1&&!milkSeen.has(s.symbol)){
      milkSeen.add(s.symbol);
      milkCoins.unshift({symbol:s.symbol,price:s.price,time:s.time,mode:s.mode});
      playBeeps(parseInt(bipSelect?.value||'2',10));
      changed=true;
    }
  }
  if(changed)renderMilk();
}

// ── Top Activity ─────────────────────────────────────────
function renderTopActivity(items){
  const el=document.getElementById('topActivity');
  if(!el)return;
  if(!items.length){ el.innerHTML='<div class="empty-state" style="padding:10px 0">Bekleniyor…</div>'; return; }
  el.innerHTML=items.map(i=>`
    <div class="act-item" onclick="openCoin('${i.symbol}')">
      <span class="act-sym">${i.symbol}</span>
      <div class="act-nums"><span class="act-p">↑${i.pump}</span><span class="act-d">↓${i.dump}</span></div>
    </div>`).join('');
}

// ── Signals ──────────────────────────────────────────────
function rowClass(item){
  if(item.mode==='FLASH') return item.type==='PUMP'?'flash-pump':'flash-dump';
  return item.type==='PUMP'?'conf-pump':'conf-dump';
}

function renderSignals(items){
  const q=filterEl.value.trim().toUpperCase();
  const list=q?items.filter(i=>i.symbol.includes(q)):items;
  bodyEl.innerHTML='';
  emptyEl.style.display=list.length?'none':'block';
  for(const row of list){
    const tr=document.createElement('tr');
    tr.className=rowClass(row);
    tr.onclick=()=>openCoin(row.symbol);
    tr.innerHTML=
      `<td style="color:var(--m)">${row.time}</td>`+
      `<td class="sig-symbol">${row.symbol} <span class="sig-snap" style="color:var(--g)">↑${row.snap_p}</span> <span class="sig-snap" style="color:var(--r)">↓${row.snap_d}</span></td>`+
      `<td>${row.price}</td>`+
      `<td>${formatPercent(row.chg,2)}</td>`+
      `<td>${formatPercent(row.ref,2)}</td>`+
      `<td style="color:var(--m)">${(Number(row.vol||0)/1000).toFixed(0)}k</td>`+
      `<td><span class="mode">${row.mode}</span></td>`+
      `<td><span class="badge ${row.type==='PUMP'?'pump':'dump'}">${row.type}</span></td>`;
    bodyEl.appendChild(tr);
  }
}

// ── Refresh ───────────────────────────────────────────────
async function refresh(){
  if(paused)return;
  try{
    const data=await fetch('/api/radar',{cache:'no-store'}).then(r=>{ if(!r.ok)throw new Error(r.status); return r.json(); });
    setLiveStatus(data.live);
    document.getElementById('pairsVal').textContent=data.total_pairs||0;
    const errEl=document.getElementById('radarError');
    if(errEl)errEl.textContent=data.last_error||'';
    lastSignals=data.signals||[];
    renderTopActivity(data.top_activity||[]);
    renderSignals(lastSignals);
    checkMilk(lastSignals);
  } catch(err){
    setLiveStatus(false);
  }
}

filterEl.addEventListener('input',()=>renderSignals(lastSignals));
pauseBtn.addEventListener('click',()=>{
  paused=!paused;
  pauseBtn.textContent=paused?'▶ Devam':'⏸ Duraklat';
});

refresh();
setInterval(refresh,1000);

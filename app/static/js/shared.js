function showToast(msg) {
  const el = document.getElementById('copyToast');
  if (!el) return;
  el.textContent = msg; el.style.display = 'block';
  clearTimeout(el._t);
  el._t = setTimeout(() => { el.style.display = 'none'; }, 2000);
}

function copyText(text) {
  if (navigator.clipboard && window.isSecureContext) {
    return navigator.clipboard.writeText(text).catch(()=>{});
  }
  const ta = document.createElement('textarea');
  ta.value = text;
  ta.style.position = 'fixed';
  ta.style.opacity = '0';
  document.body.appendChild(ta);
  ta.focus();
  ta.select();
  try { document.execCommand('copy'); } catch {}
  document.body.removeChild(ta);
}

function openCoin(symbol) {
  const copySymbol = String(symbol || '').trim().toUpperCase();
  const pair = copySymbol
    .replace(/^BINANCE:/, '')
    .replace(/\.P$/, '')
    .replace(/[^A-Z0-9]/g, '');
  const futuresSymbol = pair.endsWith('USDT') ? pair : `${pair}USDT`;

  copyText(futuresSymbol);
  showToast(futuresSymbol + ' kopyalandı');
  window.open(`https://www.tradingview.com/chart/rsEEPbkd/?symbol=BINANCE%3A${futuresSymbol}.P`,'_blank');
  setTimeout(()=>window.open(`https://www.coinglass.com/tv/Binance_${futuresSymbol}`,'_blank'),200);
}

function formatPercent(val, d=2) {
  const n = parseFloat(val);
  if (isNaN(n)) return '<span style="color:var(--m)">—</span>';
  const s = (n>=0?'+':'')+n.toFixed(d)+'%';
  const c = n>0?'var(--g)':n<0?'var(--r)':'var(--m)';
  return `<span style="color:${c};font-weight:700">${s}</span>`;
}

function setLiveStatus(live) {
  const dot = document.getElementById('liveDot');
  const val = document.getElementById('statusVal');
  if (dot) { dot.className = 'ldot' + (live?'':' offline'); }
  if (val) { val.textContent = live?'LIVE':'OFFLINE'; val.style.color = live?'var(--g)':'var(--r)'; }
}

function fmtLiq(usd) {
  if (!usd && usd !== 0) return '--';
  const n = Number(usd);
  if (n>=1e9) return `$${(n/1e9).toFixed(2)}B`;
  if (n>=1e6) return `$${(n/1e6).toFixed(2)}M`;
  if (n>=1e3) return `$${(n/1e3).toFixed(1)}K`;
  return `$${n.toFixed(0)}`;
}

function fmtPct(v) {
  if (v===null||v===undefined) return '--';
  const n = Number(v);
  const s = (n>=0?'+':'')+n.toFixed(2)+'%';
  const c = n>0?'var(--g)':n<0?'var(--r)':'var(--m)';
  return `<span style="color:${c};font-weight:700">${s}</span>`;
}

async function refreshBtcChange() {
  try {
    const d = await fetch('/api/btc-change',{cache:'no-store'}).then(r=>r.json());
    const el5  = document.getElementById('btcChange5m');
    const el15 = document.getElementById('btcChange15m');
    const c5   = document.getElementById('btcCard5m');
    const c15  = document.getElementById('btcCard15m');
    const cp   = document.getElementById('btcPrice');
    if (el5)  el5.innerHTML  = fmtPct(d.change_5m);
    if (el15) el15.innerHTML = fmtPct(d.change_15m);
    if (c5)   c5.innerHTML   = fmtPct(d.change_5m);
    if (c15)  c15.innerHTML  = fmtPct(d.change_15m);
    if (cp && d.price) cp.textContent = '$'+Number(d.price).toLocaleString();
    document.getElementById('btcChangeBar')?.classList.remove('btc-error');
  } catch {
    document.getElementById('btcChangeBar')?.classList.add('btc-error');
  }
}

async function refreshLiquidations() {
  try {
    const d = await fetch('/api/liquidations',{cache:'no-store'}).then(r=>r.json());
    const ids = ['liqTotal','liqLong','liqShort','liqTotalCard','liqLongCard','liqShortCard'];
    const vals = [d.total_1h, d.long_1h, d.short_1h, d.total_1h, d.long_1h, d.short_1h];
    ids.forEach((id,i) => { const el=document.getElementById(id); if(el) el.textContent=fmtLiq(vals[i]); });
    const dot = document.getElementById('liqDot');
    if (dot) dot.className = 'liq-dot'+(d.live?' live':' offline');
  } catch {}
}

document.addEventListener('DOMContentLoaded', ()=>{
  refreshBtcChange();
  refreshLiquidations();
  setInterval(refreshBtcChange,  10000);
  setInterval(refreshLiquidations, 5000);
});

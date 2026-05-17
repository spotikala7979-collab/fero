const statusNode = document.getElementById('w-status');
const btcNode = document.getElementById('btcMove');
const bodyNode = document.getElementById('whaleBody');
const emptyNode = document.getElementById('whaleEmpty');
const errorNode = document.getElementById('whaleError');
const pauseButton = document.getElementById('pauseButton');
let paused = false;

function renderEvents(items) {
  bodyNode.innerHTML = '';
  emptyNode.style.display = items.length ? 'none' : 'block';
  for (const row of items) {
    const tr = document.createElement('tr');
    tr.className = row.side === 'BUY' ? 'buy-row' : 'sell-row';
    tr.style.cursor = 'pointer';
    tr.onclick = () => openCoin(row.symbol);
    tr.innerHTML = `
      <td>${row.time}</td>
      <td><span style="color:#f2c94c;font-weight:800">${row.symbol}</span></td>
      <td><span class="badge ${row.side === 'BUY' ? 'buy' : 'sell'}">${row.side}</span></td>
      <td>${row.hits}</td>
      <td>${formatPercent(row.impact, 3)}</td>
      <td>$${Number(row.vol_usdt || 0).toLocaleString(undefined, { maximumFractionDigits: 0 })}</td>
      <td>${row.event_type}</td>`;
    bodyNode.appendChild(tr);
  }
}

async function refresh() {
  if (paused) return;
  try {
    const response = await fetch('/api/whale', { cache: 'no-store' });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const data = await response.json();
    setLiveStatus(statusNode, data.live, 'LIVE', 'RECONNECTING');
    errorNode.textContent = data.last_error ? data.last_error : '';
    btcNode.textContent = formatPercent(data.btc_move, 3);
    renderEvents(data.events || []);
  } catch (err) {
    statusNode.textContent = 'ERROR';
    statusNode.style.color = '#ff5d5d';
    errorNode.textContent = err.message || 'API error';
  }
}

pauseButton.addEventListener('click', () => {
  paused = !paused;
  pauseButton.textContent = paused ? 'Devam Et' : 'Duraklat';
});
refresh();
setInterval(refresh, 1000);

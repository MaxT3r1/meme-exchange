const tg = window.Telegram && window.Telegram.WebApp ? window.Telegram.WebApp : null;
if (tg) {
  tg.ready();
  tg.expand();
  if (tg.setHeaderColor) tg.setHeaderColor('#070a07');
  if (tg.setBackgroundColor) tg.setBackgroundColor('#070a07');
}

document.getElementById('expand')?.addEventListener('click', () => {
  try {
    if (tg && typeof tg.requestFullscreen === 'function') tg.requestFullscreen();
    else if (tg && tg.expand) tg.expand();
  } catch (e) { /* старые клиенты */ }
});

const view = document.getElementById('view');
const THEMES = { tech: 'техно', anime: 'аниме', memes: 'мемы', money: 'деньги', games: 'игры', user: 'свои' };
const RARITY = { common: 'обычный', uncommon: 'редкий', rare: 'легендарный', custom: 'авторский' };

let me = null;
let tab = 'market';
let hypeCost = 10;
let currencyStars = 250;
let currencyDross = 5000;
let ownerFree = false;
let drossPerStar = 100;
let detailId = null;
let refreshing = false;
let period = '24h';
let lastDetail = null;

const fmt = (n) => Math.round(n).toLocaleString('ru-RU');
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

async function api(path, opts = {}) {
  const headers = { 'Content-Type': 'application/json' };
  if (tg && tg.initData) headers['X-Telegram-Init-Data'] = tg.initData;
  const res = await fetch('/api' + path, { ...opts, headers: { ...headers, ...(opts.headers || {}) } });
  let data = null;
  try { data = await res.json(); } catch (e) { /* empty body */ }
  if (!res.ok) throw new Error((data && data.detail) || 'Ошибка сети');
  return data;
}

function toast(msg, bad = false) {
  const el = document.getElementById('toast');
  el.textContent = msg;
  el.className = 'toast show' + (bad ? ' bad' : '');
  clearTimeout(el._timer);
  el._timer = setTimeout(() => { el.className = 'toast'; }, 2000);
}

async function loadMe() {
  me = await api('/me');
  hypeCost = me.hype_cost;
  currencyStars = me.currency_stars || 250;
  currencyDross = me.currency_dross_price || 5000;
  ownerFree = !!me.owner_free;
  drossPerStar = me.dross_per_star || 100;
  document.getElementById('balance').textContent = fmt(me.balance);
  document.getElementById('streak').textContent = me.streak;
  document.getElementById('level').textContent = me.level;
}

/* ---------- market ---------- */

function claimBlock() {
  if (!me || !me.can_claim) return '';
  return `<button class="claim" onclick="doClaim()">🎁 Забрать ${fmt(me.claim_amount)} DROSS за вход</button>`;
}

function memeCard(m) {
  const up = m.change >= 0;
  return `<div class="card r-${m.rarity}">
    <div class="row card-head" onclick="openMeme(${m.id})">
      <div class="emoji">${m.emoji}</div>
      <div class="grow">
        <div class="title">${esc(m.title)}</div>
        <div class="sub">${THEMES[m.theme] || m.theme} · ${RARITY[m.rarity] || m.rarity}</div>
      </div>
      <div class="pricebox">
        <div class="price">${fmt(m.price)}</div>
        <div class="change ${up ? 'up' : 'down'}">${up ? '▲' : '▼'} ${Math.abs(m.change).toFixed(1)}%</div>
      </div>
    </div>
    <div class="row bottom">
      <div class="owned">в портфеле: <b>${m.owned}</b> · 🔥 ${m.hype}</div>
      <div class="actions">
        <button class="btn buy" onclick="doBuy(${m.id})">Купить</button>
        <button class="btn sell" onclick="doSell(${m.id})">Продать</button>
        <button class="btn hype" onclick="doHype(${m.id})" title="Поднять в рекомендациях за ${hypeCost} DROSS">🔥</button>
      </div>
    </div>
  </div>`;
}

function marketHTML(memes, marketCap, trending) {
  const trend = trending && trending.length
    ? `<div class="section-title">В тренде <span>по хайпу</span></div>
       <div class="trend-row">${trending.map((t) => `
         <button class="trend-chip" onclick="openMeme(${t.id})">${t.emoji} ${esc(t.title)} <b>🔥${t.hype}</b></button>`).join('')}</div>`
    : '';

  return `${claimBlock()}
    <div class="market-bar">
      <span>Капитализация рынка</span>
      <b>${fmt(marketCap)} DROSS</b>
    </div>
    <div class="rate-line">💱 1 ⭐ = ${fmt(drossPerStar)} DROSS · пополнить: /buy</div>
    ${trend}
    <div class="section-title">Рынок <span>цены двигаются сами</span></div>
    ${memes.length
      ? `<div class="cards">${memes.map(memeCard).join('')}</div>`
      : '<div class="empty">Пока ни одной валюты. Создай свою во вкладке «Создать».</div>'}`;
}

/* ---------- portfolio / top / style ---------- */

function portfolioHTML(d) {
  const items = d.items.length
    ? d.items.map((it) => `<div class="card">
        <div class="row card-head" onclick="openMeme(${it.id})">
          <div class="emoji">${it.emoji}</div>
          <div class="grow">
            <div class="title">${esc(it.title)}</div>
            <div class="sub">${it.amount} шт · средняя ${fmt(it.avg_price)}</div>
          </div>
          <div class="pricebox">
            <div class="price">${fmt(it.value)}</div>
            <div class="sub">сейчас ${fmt(it.price)}</div>
          </div>
        </div>
      </div>`).join('')
    : '<div class="empty">Пока пусто. Купи первый мем на рынке.</div>';

  const profitUp = d.profit >= 0;
  return `<div class="summary">
      <div><span>Баланс</span><b>${fmt(d.balance)}</b></div>
      <div><span>Мемы</span><b>${fmt(d.total_value)}</b></div>
      <div><span>Всего</span><b>${fmt(d.net_worth)}</b></div>
      <div><span>P/L</span><b class="${profitUp ? 'up' : 'down'}">${profitUp ? '+' : ''}${fmt(d.profit)}</b></div>
    </div>
    <div class="section-title">Портфель</div>
    <div class="cards">${items}</div>`;
}

function topHTML(d) {
  return `<div class="section-title">Топ трейдеров</div>
    <div class="board">${d.rows.map((r) => `
      <div class="board-row ${r.me ? 'me' : ''}">
        <div class="rank">${r.rank}</div>
        <div class="grow name">${esc(r.name)}${r.me ? '<span class="you">ты</span>' : ''}</div>
        <div class="net">${fmt(r.net_worth)}</div>
      </div>`).join('')}</div>`;
}

function styleHTML(d) {
  return `<div class="section-title">Стиль</div>
    <div class="cards">${d.items.map((c) => `
      <div class="card">
        <div class="row">
          <div class="grow">
            <div class="title">${esc(c.title)}</div>
            <div class="sub">${esc(c.description)}</div>
          </div>
          <button class="btn buy" ${c.owned ? 'disabled' : ''} onclick="doCosmetic('${c.code}')">
            ${c.owned ? 'есть' : c.price_stars + ' ⭐'}
          </button>
        </div>
      </div>`).join('')}</div>
    <div class="note">${esc(d.note)}</div>`;
}

/* ---------- meme detail ---------- */

function detailHTML(d) {
  const up = d.change >= 0;
  const hist = d.history || [];
  const growth = hist.length > 1 ? ((hist[hist.length - 1].p - hist[0].p) / hist[0].p) * 100 : 0;
  const growthUp = growth >= 0;

  return `<button class="back" onclick="closeMeme()">← Назад к рынку</button>

    <div class="detail-head">
      <div class="emoji big">${d.emoji}</div>
      <div class="grow">
        <div class="detail-title">${esc(d.title)}</div>
        <div class="sub">${THEMES[d.theme] || d.theme} · ${RARITY[d.rarity] || d.rarity} · 🔥 ${d.hype}</div>
      </div>
    </div>

    <div class="detail-price">
      <div class="price big">${fmt(d.price)} <span class="unit">DROSS</span></div>
      <div class="change ${up ? 'up' : 'down'}">${up ? '▲' : '▼'} ${Math.abs(d.change).toFixed(1)}%</div>
    </div>
    <div class="growth">за период: <span class="${growthUp ? 'up' : 'down'}">${growthUp ? '+' : ''}${growth.toFixed(1)}%</span></div>

    <div class="chart-tabs">
      <button class="${period === '1h' ? 'active' : ''}" onclick="setPeriod('1h')">1ч</button>
      <button class="${period === '6h' ? 'active' : ''}" onclick="setPeriod('6h')">6ч</button>
      <button class="${period === '24h' ? 'active' : ''}" onclick="setPeriod('24h')">24ч</button>
    </div>
    <canvas id="chart" class="chart"></canvas>

    <div class="summary">
      <div><span>Капитализация</span><b>${fmt(d.market_cap)}</b></div>
      <div><span>Всего DROSS</span><b>${fmt(d.supply)}</b></div>
      <div><span>В обороте</span><b>${fmt(d.circulating)}</b></div>
      <div><span>У тебя</span><b>${d.owned} шт</b></div>
    </div>

    <div class="actions wide">
      <button class="btn buy" onclick="doBuy(${d.id})">Купить</button>
      <button class="btn sell" onclick="doSell(${d.id})">Продать</button>
      <button class="btn hype" onclick="doHype(${d.id})">🔥 Хайп · ${hypeCost}</button>
    </div>`;
}

function timeLabel(ts) {
  const d = new Date(ts * 1000);
  return d.toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' });
}

function drawChart() {
  const canvas = document.getElementById('chart');
  if (!canvas || !lastDetail) return;

  const pts = lastDetail.history || [];
  const dpr = window.devicePixelRatio || 1;
  const w = canvas.clientWidth || 320;
  const h = canvas.clientHeight || 220;
  canvas.width = Math.round(w * dpr);
  canvas.height = Math.round(h * dpr);

  const ctx = canvas.getContext('2d');
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);
  ctx.font = '10px monospace';

  if (pts.length < 2) {
    ctx.fillStyle = '#6f8f6f';
    ctx.font = '12px monospace';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText('Мало данных — график появится после первых сделок', w / 2, h / 2);
    return;
  }

  const padL = 46;
  const padR = 10;
  const padT = 12;
  const padB = 22;
  const plotW = w - padL - padR;
  const plotH = h - padT - padB;

  const prices = pts.map((p) => p.p);
  let min = Math.min(...prices);
  let max = Math.max(...prices);
  if (max === min) { max += 1; min -= 1; }
  const span = max - min;
  min -= span * 0.12;
  max += span * 0.12;

  const x = (i) => padL + (i / (pts.length - 1)) * plotW;
  const y = (v) => padT + (1 - (v - min) / (max - min)) * plotH;

  const up = prices[prices.length - 1] >= prices[0];
  const color = up ? '#6bff6b' : '#ff5d5d';

  // горизонтальная сетка + цены
  ctx.textAlign = 'right';
  ctx.textBaseline = 'middle';
  for (let g = 0; g <= 4; g++) {
    const value = max - (g / 4) * (max - min);
    const yy = y(value);
    ctx.strokeStyle = '#1a261a';
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(padL, yy);
    ctx.lineTo(w - padR, yy);
    ctx.stroke();
    ctx.fillStyle = '#6f8f6f';
    ctx.fillText(fmt(value), padL - 6, yy);
  }

  // вертикальная сетка + время
  ctx.textBaseline = 'top';
  for (let g = 0; g < 4; g++) {
    const index = Math.round((g / 3) * (pts.length - 1));
    const xx = x(index);
    ctx.strokeStyle = '#141d14';
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(xx, padT);
    ctx.lineTo(xx, h - padB);
    ctx.stroke();
    ctx.fillStyle = '#6f8f6f';
    ctx.textAlign = g === 0 ? 'left' : g === 3 ? 'right' : 'center';
    ctx.fillText(timeLabel(pts[index].t), xx, h - padB + 6);
  }

  // заливка под графиком
  const grad = ctx.createLinearGradient(0, padT, 0, h - padB);
  grad.addColorStop(0, up ? 'rgba(107,255,107,.28)' : 'rgba(255,93,93,.25)');
  grad.addColorStop(1, 'rgba(0,0,0,0)');
  ctx.beginPath();
  ctx.moveTo(x(0), y(prices[0]));
  for (let i = 1; i < pts.length; i++) ctx.lineTo(x(i), y(prices[i]));
  ctx.lineTo(x(pts.length - 1), h - padB);
  ctx.lineTo(x(0), h - padB);
  ctx.closePath();
  ctx.fillStyle = grad;
  ctx.fill();

  // линия
  ctx.beginPath();
  ctx.moveTo(x(0), y(prices[0]));
  for (let i = 1; i < pts.length; i++) ctx.lineTo(x(i), y(prices[i]));
  ctx.strokeStyle = color;
  ctx.lineWidth = 2;
  ctx.lineJoin = 'round';
  ctx.stroke();

  // пунктир текущей цены
  const lastY = y(prices[prices.length - 1]);
  ctx.setLineDash([4, 4]);
  ctx.globalAlpha = 0.5;
  ctx.strokeStyle = color;
  ctx.beginPath();
  ctx.moveTo(padL, lastY);
  ctx.lineTo(w - padR, lastY);
  ctx.stroke();
  ctx.setLineDash([]);
  ctx.globalAlpha = 1;

  // точка текущей цены
  ctx.beginPath();
  ctx.arc(x(pts.length - 1), lastY, 3, 0, Math.PI * 2);
  ctx.fillStyle = color;
  ctx.fill();
}

/* ---------- create currency ---------- */

function createHTML() {
  const priceLabel = ownerFree ? 'бесплатно' : `${currencyStars} ⭐ или ${fmt(currencyDross)} DROSS`;
  const payButton = ownerFree
    ? `<button class="claim" onclick="submitCurrencyDross()">Создать бесплатно (владелец)</button>`
    : `<button class="claim" onclick="submitCurrency()">Создать за ${currencyStars} ⭐</button>
       <button class="claim" onclick="submitCurrencyDross()">Создать за ${fmt(currencyDross)} DROSS</button>`;

  return `<div class="section-title">Своя валюта <span>${priceLabel}</span></div>
    <div class="form">
      <label>Тикер (3–6, латиница или цифры)
        <input id="f-ticker" maxlength="6" placeholder="KEK" autocapitalize="characters" autocomplete="off">
      </label>
      <label>Название
        <input id="f-title" maxlength="24" placeholder="Мой мемкоин" autocomplete="off">
      </label>
      <label>Эмодзи
        <input id="f-emoji" maxlength="4" value="🪙">
      </label>
      <label>Описание
        <textarea id="f-desc" maxlength="80" rows="2" placeholder="Пара слов о валюте"></textarea>
      </label>
      ${payButton}
    </div>
    <div class="note">Валюта сразу появится на рынке. 10% сразу получишь ты. Stars покупаются в мобильном Telegram.</div>`;
}

function readCurrencyForm() {
  const ticker = document.getElementById('f-ticker').value.trim().toUpperCase();
  const title = document.getElementById('f-title').value.trim();
  const emoji = document.getElementById('f-emoji').value.trim() || '🪙';
  const description = document.getElementById('f-desc').value.trim();

  if (!/^[A-Z0-9]{3,6}$/.test(ticker)) { toast('Тикер: 3–6 латиницей или цифрами', true); return null; }
  if (title.length < 2) { toast('Название минимум 2 символа', true); return null; }
  return { ticker, title, emoji, description };
}

async function submitCurrency() {
  const form = readCurrencyForm();
  if (!form) return;

  try {
    const d = await api('/currency/draft', { method: 'POST', body: JSON.stringify(form) });

    if (tg && typeof tg.openInvoice === 'function') {
      tg.openInvoice(d.invoice_url, (status) => {
        if (status === 'paid') {
          toast('Оплачено, создаём…');
          waitDraft(d.draft_id);
        } else if (status === 'cancelled' || status === 'failed') {
          toast('Оплата не прошла', true);
        }
      });
    } else {
      window.open(d.invoice_url, '_blank');
      toast('Открой счёт для оплаты');
      waitDraft(d.draft_id);
    }
  } catch (e) { toast(e.message, true); }
}

async function submitCurrencyDross() {
  const form = readCurrencyForm();
  if (!form) return;

  try {
    const r = await api('/currency/create-dross', { method: 'POST', body: JSON.stringify(form) });
    toast('Валюта создана!');
    await loadMe();
    detailId = r.meme_id;
    period = '24h';
    await render();
  } catch (e) { toast(e.message, true); }
}

async function waitDraft(id) {
  for (let i = 0; i < 20; i++) {
    try {
      const s = await api(`/currency/draft/${id}`);
      if (s.status === 'paid' && s.meme_id) {
        toast('Валюта создана!');
        detailId = s.meme_id;
        period = '24h';
        await render();
        return;
      }
      if (s.status === 'cancelled') { toast('Создание отменено', true); return; }
    } catch (e) { /* retry */ }
    await new Promise((resolve) => setTimeout(resolve, 1500));
  }
  toast('Платёж обрабатывается, проверь позже', false);
}

/* ---------- navigation ---------- */

function openMeme(id) {
  detailId = id;
  period = '24h';
  render().catch((e) => toast(e.message, true));
  window.scrollTo(0, 0);
}

function closeMeme() {
  detailId = null;
  render().catch((e) => toast(e.message, true));
}

function setPeriod(p) {
  period = p;
  render().catch((e) => toast(e.message, true));
}

async function render() {
  if (detailId !== null) {
    lastDetail = await api(`/meme/${detailId}?period=${period}`);
    view.innerHTML = detailHTML(lastDetail);
    requestAnimationFrame(drawChart);
    return;
  }
  if (tab === 'market') {
    const d = await api('/market');
    view.innerHTML = marketHTML(d.memes, d.market_cap, d.trending);
  } else if (tab === 'portfolio') {
    view.innerHTML = portfolioHTML(await api('/portfolio'));
  } else if (tab === 'top') {
    view.innerHTML = topHTML(await api('/leaderboard'));
  } else if (tab === 'create') {
    view.innerHTML = createHTML();
  } else {
    view.innerHTML = styleHTML(await api('/cosmetics'));
  }
}

/* ---------- actions ---------- */

async function doClaim() {
  try {
    const r = await api('/claim', { method: 'POST' });
    toast(`+${fmt(r.amount)} DROSS · стрик ${r.streak}`);
    await loadMe();
    await render();
  } catch (e) { toast(e.message, true); }
}

async function doBuy(id) {
  try {
    const r = await api('/buy', { method: 'POST', body: JSON.stringify({ meme_id: id, amount: 1 }) });
    toast(`Куплено за ${fmt(r.cost)} DROSS`);
    await loadMe();
    await render();
  } catch (e) { toast(e.message, true); }
}

async function doSell(id) {
  try {
    const r = await api('/sell', { method: 'POST', body: JSON.stringify({ meme_id: id, amount: 1 }) });
    toast(`Продано за ${fmt(r.revenue)} DROSS`);
    await loadMe();
    await render();
  } catch (e) { toast(e.message, true); }
}

async function doHype(id) {
  try {
    await api('/hype', { method: 'POST', body: JSON.stringify({ meme_id: id }) });
    toast('Популярность +1 🔥');
    await loadMe();
    await render();
  } catch (e) { toast(e.message, true); }
}

async function doCosmetic(code) {
  try {
    await api('/cosmetics/buy', { method: 'POST', body: JSON.stringify({ code }) });
  } catch (e) { toast(e.message, true); }
}

document.querySelectorAll('.tabs button').forEach((btn) => {
  btn.addEventListener('click', () => {
    detailId = null;
    tab = btn.dataset.tab;
    document.querySelectorAll('.tabs button').forEach((b) => b.classList.toggle('active', b === btn));
    render().catch((e) => toast(e.message, true));
  });
});

async function silentRefresh() {
  if (refreshing) return;
  refreshing = true;
  try {
    await loadMe();
    await render();
  } catch (e) { /* тихо */ }
  refreshing = false;
}

(async function init() {
  try {
    await loadMe();
    await render();
  } catch (e) {
    view.innerHTML = `<div class="empty">${esc(e.message)}</div>`;
  }

  // страница мема обновляется быстро, рынок — пореже
  setInterval(() => { if (detailId !== null) silentRefresh(); }, 3000);
  setInterval(() => { if (detailId === null && tab === 'market') silentRefresh(); }, 6000);
})();

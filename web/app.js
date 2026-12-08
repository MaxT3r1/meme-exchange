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
const THEMES = { tech: 'техно', anime: 'аниме', memes: 'мемы', money: 'деньги', games: 'игры' };
const RARITY = { common: 'обычный', uncommon: 'редкий', rare: 'легендарный' };

let me = null;
let tab = 'market';
let hypeCost = 10;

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
  document.getElementById('balance').textContent = fmt(me.balance);
  document.getElementById('streak').textContent = me.streak;
  document.getElementById('level').textContent = me.level;
}

function claimBlock() {
  if (!me || !me.can_claim) return '';
  return `<button class="claim" onclick="doClaim()">🎁 Забрать ${fmt(me.claim_amount)} монет за вход</button>`;
}

function memeCard(m) {
  const up = m.change >= 0;
  return `<div class="card r-${m.rarity}">
    <div class="row">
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
      <div class="owned">в портфеле: <b>${m.owned}</b></div>
      <div class="actions">
        <button class="btn buy" onclick="doBuy(${m.id})">Купить</button>
        <button class="btn sell" onclick="doSell(${m.id})">Продать</button>
        <button class="btn hype" onclick="doHype(${m.id})" title="Хайпануть за ${hypeCost}">🔥</button>
      </div>
    </div>
  </div>`;
}

function marketHTML(memes) {
  return `${claimBlock()}
    <div class="section-title">Рынок <span>цены двигаются сами</span></div>
    <div class="cards">${memes.map(memeCard).join('')}</div>`;
}

function portfolioHTML(d) {
  const items = d.items.length
    ? d.items.map((it) => `<div class="card">
        <div class="row">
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

async function render() {
  if (tab === 'market') {
    const d = await api('/market');
    view.innerHTML = marketHTML(d.memes);
  } else if (tab === 'portfolio') {
    view.innerHTML = portfolioHTML(await api('/portfolio'));
  } else if (tab === 'top') {
    view.innerHTML = topHTML(await api('/leaderboard'));
  } else {
    view.innerHTML = styleHTML(await api('/cosmetics'));
  }
}

async function doClaim() {
  try {
    const r = await api('/claim', { method: 'POST' });
    toast(`+${fmt(r.amount)} монет · стрик ${r.streak}`);
    await loadMe();
    await render();
  } catch (e) { toast(e.message, true); }
}

async function doBuy(id) {
  try {
    const r = await api('/buy', { method: 'POST', body: JSON.stringify({ meme_id: id, amount: 1 }) });
    toast(`Куплено за ${fmt(r.cost)}`);
    await loadMe();
    await render();
  } catch (e) { toast(e.message, true); }
}

async function doSell(id) {
  try {
    const r = await api('/sell', { method: 'POST', body: JSON.stringify({ meme_id: id, amount: 1 }) });
    toast(`Продано за ${fmt(r.revenue)}`);
    await loadMe();
    await render();
  } catch (e) { toast(e.message, true); }
}

async function doHype(id) {
  try {
    await api('/hype', { method: 'POST', body: JSON.stringify({ meme_id: id }) });
    toast('Хайп +1 🔥');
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
    tab = btn.dataset.tab;
    document.querySelectorAll('.tabs button').forEach((b) => b.classList.toggle('active', b === btn));
    render().catch((e) => toast(e.message, true));
  });
});

(async function init() {
  try {
    await loadMe();
    await render();
  } catch (e) {
    view.innerHTML = `<div class="empty">${esc(e.message)}</div>`;
  }
  setInterval(async () => {
    if (tab !== 'market') return;
    try { await loadMe(); await render(); } catch (e) { /* тихо */ }
  }, 8000);
})();

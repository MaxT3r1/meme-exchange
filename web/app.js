const tg = window.Telegram && window.Telegram.WebApp ? window.Telegram.WebApp : null;
if (tg) {
  tg.ready();
  tg.expand();
  if (tg.setHeaderColor) tg.setHeaderColor('#070a07');
  if (tg.setBackgroundColor) tg.setBackgroundColor('#070a07');
  if (tg.disableVerticalSwipes) tg.disableVerticalSwipes();

  const goFullscreen = () => {
    if (!tg || typeof tg.requestFullscreen !== 'function' || tg.isFullscreen) return;
    try {
      const result = tg.requestFullscreen();
      if (result && typeof result.catch === 'function') result.catch(() => {});
    } catch (e) { /* старые клиенты */ }
  };

  goFullscreen();
  document.addEventListener('pointerdown', goFullscreen, { once: true });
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
let tab = 'clicker';
let hypeCost = 10;
let currencyStars = 99;
let createCap = 20000;
let createPrice = 0.002;
let createUnlocked = 0.2;
let vestingDays = 30;
let ownerFree = false;
let drossPerStar = 1000;
let withdrawRate = 1500;
let withdrawalsEnabled = false;
let supportContact = '@MaxT3r1';
let sellFee = 0.002;
let withdrawMin = 100;
let paidBalance = 0;
let withdrawFee = 0.02;
let unlimited = false;
let createIconData = '';
let clickCount = 0;
let clickEarned = 0;
let clickReward = 0.001;
let tradeDepth = 10000;
let maxTradeImpact = 0.9;
let minPrice = 0.0001;
let clickerState = null;
let lastClickAt = 0;
let priceHistoryLocal = {};
let detailId = null;
let refreshing = false;
let trade = null;
let period = '1d';
let lastDetail = null;

const fmt = (n) => {
  const v = Number(n) || 0;
  const abs = Math.abs(v);
  if (abs === 0) return '0';
  if (abs >= 1000) return Math.round(v).toLocaleString('ru-RU');
  if (abs >= 1) return Number(v.toFixed(2)).toLocaleString('ru-RU');
  return v.toFixed(6).replace(/0+$/, '').replace(/\.$/, '');
};

function coinIcon(item, big = false) {
  if (item && item.has_icon) {
    return `<img class="coin-icon${big ? ' big' : ''}" src="/api/meme/${item.id}/icon" alt="">`;
  }
  return `<div class="emoji${big ? ' big' : ''}">${(item && item.emoji) || '🪙'}</div>`;
}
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
  currencyStars = me.currency_stars || 99;
  createCap = me.create_cap || 20000;
  createPrice = me.create_price || 0.002;
  createUnlocked = me.create_unlocked ?? 0.2;
  vestingDays = me.vesting_days || 30;
  ownerFree = !!me.owner_free;
  drossPerStar = me.dross_per_star || 1000;
  withdrawRate = me.withdraw_rate || 1500;
  withdrawalsEnabled = !!me.withdrawals_enabled;
  supportContact = me.support_contact || '@MaxT3r1';
  sellFee = me.sell_fee ?? 0.002;
  withdrawMin = me.withdraw_min_stars || 100;
  paidBalance = me.paid_balance || 0;
  withdrawFee = me.withdraw_fee ?? 0.02;
  unlimited = !!me.unlimited;
  clickReward = me.click_reward || 0.001;
  tradeDepth = me.trade_depth || 10000;
  maxTradeImpact = me.max_trade_impact || 0.9;
  minPrice = me.min_price || 0.0001;
  document.getElementById('balance').textContent = unlimited ? '∞' : fmt(me.balance);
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
      ${coinIcon(m)}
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
        <button class="btn buy" onclick="openTrade(${m.id}, 'buy')">Купить</button>
        <button class="btn sell" onclick="openTrade(${m.id}, 'sell')">Продать</button>
        <button class="btn hype" onclick="openHype(${m.id})" title="Хайп за ${hypeCost} DROSS">🔥</button>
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
      <span>Объём рынка</span>
      <b>${fmt(marketCap)} DROSS</b>
    </div>
    <div class="rate-line">💱 1 ⭐ = ${fmt(drossPerStar)} DROSS · /buy</div>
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
          ${coinIcon(it)}
          <div class="grow">
            <div class="title">${esc(it.title)}</div>
            <div class="sub">${it.amount} шт · средняя ${fmt(it.avg_price)}${it.locked ? ` · 🔒 ${fmt(it.locked)} в вестинге` : ''}${it.hidden ? ' · <span class="down">скрыто модерацией</span>' : ''}</div>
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
      <div><span>Баланс</span><b>${unlimited ? '∞' : fmt(d.balance)}</b></div>
      <div><span>Мемы</span><b>${fmt(d.total_value)}</b></div>
      <div><span>Всего</span><b>${fmt(d.net_worth)}</b></div>
      <div><span>P/L</span><b class="${profitUp ? 'up' : 'down'}">${profitUp ? '+' : ''}${fmt(d.profit)}</b></div>
    </div>
    <div class="section-title">Портфель</div>
    <div class="cards">${items}</div>
    ${withdrawalsEnabled ? withdrawHTML(d) : complianceNote()}
    ${walletHTML(d)}
    ${cosmeticsHTML(d.cosmetics)}`;
}

function complianceNote() {
  return `<div class="note">DROSS и мем-коины — внутриигровые предметы без денежной стоимости.
    Это не криптовалюта и не инвестиция. Вывод в звёзды или деньги не предусмотрен.
    <a href="/terms" target="_blank">Условия</a> · <a href="/privacy" target="_blank">Конфиденциальность</a>
    <div style="margin-top:10px"><button class="danger-link" onclick="deleteAccount()">Удалить аккаунт</button></div></div>`;
}

async function reportMeme(id) {
  const reason = prompt('Причина жалобы (до 200 символов)');
  if (!reason) return;
  try {
    await api('/report', { method: 'POST', body: JSON.stringify({ meme_id: id, reason }) });
    toast('Жалоба отправлена');
  } catch (e) { toast(e.message, true); }
}

async function deleteAccount() {
  if (!confirm('Удалить аккаунт и весь игровой прогресс?')) return;
  if (!confirm('Точно удалить? Это необратимо.')) return;
  try {
    await api('/account/delete', { method: 'POST', body: JSON.stringify({ confirm: true }) });
    toast('Аккаунт удалён');
    setTimeout(() => { if (tg && tg.close) tg.close(); }, 1200);
  } catch (e) { toast(e.message, true); }
}

function cosmeticsHTML(items) {
  if (!items || !items.length) return '';
  const cards = items.map((c) => `<div class="card">
      <div class="row">
        <div class="grow">
          <div class="title">${esc(c.title)}</div>
          <div class="sub">${esc(c.description || '')}</div>
        </div>
        <b>${fmt(c.price_dross)} DROSS</b>
      </div>
      <button class="claim" onclick="buyCosmetic('${esc(c.code)}')" ${c.owned ? 'disabled' : ''}>
        ${c.owned ? 'Куплено' : `Купить за ${fmt(c.price_dross)} DROSS`}
      </button>
    </div>`).join('');
  return `<div class="section-title">Стиль <span>сток DROSS</span></div>
    <div class="cards">${cards}</div>`;
}

async function buyCosmetic(code) {
  try {
    await api('/cosmetics/buy', { method: 'POST', body: JSON.stringify({ code }) });
    toast('Куплено');
    await loadMe();
    await render();
  } catch (e) { toast(e.message, true); }
}

function walletHTML(d) {
  const options = (d.items || []).map((it) =>
    `<option value="${it.id}">${it.emoji} ${esc(it.title)} (${it.amount})</option>`).join('');

  const rows = (d.transfers || []).map((t) => {
    const incoming = t.to_user === d.user_id;
    const amount = t.kind === 'dross'
      ? `${fmt(t.amount)} DROSS`
      : `${fmt(t.amount)} ${esc(t.meme_title || 'монет')}`;
    const who = incoming ? (t.from_name || 'игрок') : (t.to_name || 'игрок');
    return `<div class="board-row">
      <div class="grow"><span class="${incoming ? 'up' : 'down'}">${incoming ? '+' : '−'}${amount}</span> · ${esc(who)}</div>
      <div class="sub">${esc((t.created_at || '').slice(0, 16))}</div>
    </div>`;
  }).join('');

  return `<div class="section-title">Пополнить DROSS <span>1 ⭐ = ${fmt(drossPerStar)} DROSS</span></div>
    <div class="form">
      <label>Сумма DROSS (мин. 1000)
        <input id="topup-dross" type="number" min="1000" step="1000" value="1000" oninput="updateTopupHint()">
      </label>
      <div class="trade-total"><span>К оплате</span><b id="topup-stars">—</b></div>
      <label class="check"><input id="topup-terms" type="checkbox">
        Мне 18+ (или есть согласие родителей). Я принимаю <a href="/terms" target="_blank">условия</a>: DROSS — внутриигровой предмет без денежной стоимости</label>
      <button class="claim" id="topup-btn" onclick="submitTopup()">Пополнить</button>
    </div>

    <div class="section-title">Перевод DROSS</div>
    <div class="form">
      <label>Кому (@username или ID)
        <input id="tr-to" placeholder="@username" autocomplete="off">
      </label>
      <label>Сумма DROSS
        <input id="tr-amount" type="number" min="0.000001" step="0.001" placeholder="1000">
      </label>
      <button class="claim" id="tr-btn" onclick="submitTransfer()">Перевести DROSS</button>
    </div>

    <div class="section-title">Перевод монет</div>
    <div class="form">
      <label>Монета
        <select id="ct-meme">${options || '<option value="">Нет монет</option>'}</select>
      </label>
      <label>Кому (@username или ID)
        <input id="ct-to" placeholder="@username" autocomplete="off">
      </label>
      <label>Количество
        <input id="ct-amount" type="number" min="1" step="1" placeholder="100">
      </label>
      <button class="claim" id="ct-btn" onclick="submitCoinTransfer()" ${options ? '' : 'disabled'}>Перевести монеты</button>
    </div>

    <div class="section-title">История переводов</div>
    ${rows ? `<div class="board">${rows}</div>` : '<div class="empty">Переводов пока не было.</div>'}`;
}

function updateTopupHint() {
  const input = document.getElementById('topup-dross');
  const starsEl = document.getElementById('topup-stars');
  const btn = document.getElementById('topup-btn');
  if (!input || !starsEl || !btn) return;

  const dross = Math.max(0, parseInt(input.value, 10) || 0);
  const stars = Math.max(1, Math.ceil(dross / drossPerStar));
  starsEl.textContent = `${fmt(stars)} ⭐`;
  btn.textContent = `Пополнить за ${fmt(stars)} ⭐`;
}

async function submitTopup() {
  const input = document.getElementById('topup-dross');
  if (!input) return;
  const dross = parseInt(input.value, 10);
  if (!dross || dross < 1000) return toast('Минимум 1000 DROSS', true);
  const terms = !!document.getElementById('topup-terms')?.checked;
  if (!terms) return toast('Прими условия использования', true);

  try {
    const d = await api('/wallet/topup', { method: 'POST', body: JSON.stringify({ dross, terms }) });

    if (tg && typeof tg.openInvoice === 'function') {
      tg.openInvoice(d.invoice_url, (status) => {
        if (status === 'paid') {
          toast('Оплачено, зачисляем…');
          setTimeout(async () => {
            await loadMe();
            await render();
          }, 1500);
        } else if (status === 'cancelled' || status === 'failed') {
          toast('Оплата отменена', true);
        }
      });
    } else {
      window.open(d.invoice_url, '_blank');
      toast('Открой счёт для оплаты');
    }
  } catch (e) { toast(e.message, true); }
}

async function submitTransfer() {  const to = document.getElementById('tr-to').value.trim();
  const amount = parseFloat(document.getElementById('tr-amount').value);

  if (!to) return toast('Укажи получателя', true);
  if (!amount || amount <= 0) return toast('Сумма должна быть больше нуля', true);

  try {
    const r = await api('/wallet/transfer', { method: 'POST', body: JSON.stringify({ to, amount }) });
    toast(`Переведено ${fmt(amount)} DROSS → ${r.to || to}`);
    await loadMe();
    await render();
  } catch (e) { toast(e.message, true); }
}

async function submitCoinTransfer() {
  const to = document.getElementById('ct-to').value.trim();
  const memeId = parseInt(document.getElementById('ct-meme').value, 10);
  const amount = parseInt(document.getElementById('ct-amount').value, 10);

  if (!to) return toast('Укажи получателя', true);
  if (!memeId) return toast('Нет монет для перевода', true);
  if (!amount || amount <= 0) return toast('Количество больше нуля', true);

  try {
    const r = await api('/wallet/transfer-coin', {
      method: 'POST',
      body: JSON.stringify({ to, meme_id: memeId, amount }),
    });
    toast(`Монеты переведены → ${r.to || to}`);
    await loadMe();
    await render();
  } catch (e) { toast(e.message, true); }
}

function withdrawStatus(status) {
  if (status === 'paid') return '✅ выплачено';
  if (status === 'rejected') return '❌ отклонено, DROSS возвращены';
  return '⏳ в обработке';
}

function withdrawHTML(d) {
  const rows = (d.withdrawals || []).map((w) => `
    <div class="board-row">
      <div class="grow">${w.stars} ⭐ · ${fmt(w.dross)} DROSS</div>
      <div class="sub">${withdrawStatus(w.status)}</div>
    </div>`).join('');

  return `<div class="section-title">Вывод в ⭐ <span>от ${withdrawMin} · ${fmt(withdrawRate)} DROSS/⭐</span></div>
    <div class="form">
      <label>Сколько звёзд вывести
        <input id="w-stars" type="number" min="${withdrawMin}" value="${withdrawMin}" oninput="updateWithdrawHint()">
      </label>
      <div class="trade-total"><span>Спишется</span><b id="w-total">—</b></div>
      <div class="sub" id="w-hint">Доступно к выводу: ${fmt(d.paid_balance)} DROSS — только купленные за звёзды. Заявку выплачивает владелец вручную.</div>
      <button class="claim" id="withdraw-btn" onclick="submitWithdraw()">Вывести</button>
    </div>
    ${rows ? `<div class="board">${rows}</div>` : ''}`;
}

function updateWithdrawHint() {
  const input = document.getElementById('w-stars');
  const totalEl = document.getElementById('w-total');
  if (!input || !totalEl) return;
  const stars = Math.max(0, parseInt(input.value, 10) || 0);
  const total = Math.ceil(stars * withdrawRate * (1 + withdrawFee));
  totalEl.textContent = `${fmt(total)} DROSS`;
  const btn = document.getElementById('withdraw-btn');
  if (btn) btn.disabled = total > paidBalance;
}

async function submitWithdraw() {
  const input = document.getElementById('w-stars');
  if (!input) return;
  const stars = parseInt(input.value, 10);
  if (!stars || stars < withdrawMin) return toast(`Минимум ${withdrawMin} ⭐`, true);

  try {
    const r = await api('/withdraw', { method: 'POST', body: JSON.stringify({ stars }) });
    toast(`Заявка на ${r.stars} ⭐ создана`);
    await loadMe();
    await render();
  } catch (e) { toast(e.message, true); }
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

function clickerHTML(d) {
  return `<div class="section-title">Кликер <span>${fmt(d.click_reward)} DROSS за клик</span></div>
    <div class="clicker">
      <button class="click-btn" onclick="doClick(event)">КЛИК</button>
      <div class="click-stats">
        <div><span>За сессию</span><b id="click-earned">${fmt(clickEarned)}</b></div>
        <div><span>Кликов</span><b id="click-count">${clickCount}</b></div>
        <div><span>Авто/сек</span><b>${fmt(d.auto_rate)}</b></div>
      </div>
    </div>

    <div class="section-title center">Улучшения</div>
    <div class="cards upgrades">
      <div class="card">
        <div class="row">
          <div class="grow">
            <div class="title">Сила клика</div>
            <div class="sub">ур. ${d.power} · +${fmt(d.click_reward)} за клик</div>
          </div>
          <button class="btn buy" onclick="upgradeClicker('power')" ${d.power >= d.max_power ? 'disabled' : ''}>
            ${d.power >= d.max_power ? 'макс' : fmt(d.power_cost) + ' DROSS'}
          </button>
        </div>
      </div>
      <div class="card">
        <div class="row">
          <div class="grow">
            <div class="title">Автокликер</div>
            <div class="sub">ур. ${d.auto} · ${fmt(d.auto_rate)} DROSS/сек</div>
          </div>
          <button class="btn buy" onclick="upgradeClicker('auto')" ${d.auto >= d.max_auto ? 'disabled' : ''}>
            ${d.auto >= d.max_auto ? 'макс' : fmt(d.auto_cost) + ' DROSS'}
          </button>
        </div>
      </div>
    </div>
    <div class="note" id="click-remaining">Осталось сегодня: ${fmt(d.remaining_today)} из ${fmt(d.daily_max)} кликов</div>
    <div class="note">Автокликер капает до 8 часов отсутствия. Улучшения покупаются за DROSS.</div>`;
}

async function doClick(event) {
  const now = Date.now();
  if (now - lastClickAt < 80) return;
  lastClickAt = now;

  const btn = event.currentTarget;
  btn.classList.add('pressed');
  setTimeout(() => btn.classList.remove('pressed'), 80);

  try {
    const r = await api('/click', { method: 'POST' });
    clickCount += 1;
    clickEarned = Math.round((clickEarned + r.reward) * 1e6) / 1e6;

    const earnedEl = document.getElementById('click-earned');
    const countEl = document.getElementById('click-count');
    const remainingEl = document.getElementById('click-remaining');
    if (earnedEl) earnedEl.textContent = fmt(clickEarned);
    if (countEl) countEl.textContent = clickCount;
    if (remainingEl) remainingEl.textContent = `Осталось сегодня: ${fmt(r.remaining_today)} из ${fmt(clickerState ? clickerState.daily_max : 10000)} кликов`;

    if (me) me.balance = r.balance;
    document.getElementById('balance').textContent = unlimited ? '∞' : fmt(r.balance);
    floatPlus(btn, r.reward);
  } catch (e) { toast(e.message, true); }
}

async function upgradeClicker(kind) {
  try {
    const d = await api('/clicker/upgrade', { method: 'POST', body: JSON.stringify({ kind }) });
    clickerState = d;
    view.innerHTML = clickerHTML(d);
    await loadMe();
    toast('Улучшено');
  } catch (e) { toast(e.message, true); }
}

function floatPlus(btn, reward) {
  const el = document.createElement('span');
  el.className = 'click-plus';
  el.textContent = '+' + fmt(reward);
  btn.appendChild(el);
  setTimeout(() => el.remove(), 650);
}

/* ---------- meme detail ---------- */

function detailHTML(d) {
  const up = d.change >= 0;
  const hist = d.candles || [];
  const growth = hist.length > 1 ? ((hist[hist.length - 1].c - hist[0].o) / hist[0].o) * 100 : 0;
  const growthUp = growth >= 0;

  return `<button class="back" onclick="closeMeme()">← Назад к рынку</button>

    <div class="detail-head">
      ${coinIcon(d, true)}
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
      <button class="${period === '1m' ? 'active' : ''}" onclick="setPeriod('1m')">1м</button>
      <button class="${period === '1h' ? 'active' : ''}" onclick="setPeriod('1h')">1ч</button>
      <button class="${period === '1d' ? 'active' : ''}" onclick="setPeriod('1d')">1д</button>
      <button class="${period === '1w' ? 'active' : ''}" onclick="setPeriod('1w')">1н</button>
      <button class="${period === '1M' ? 'active' : ''}" onclick="setPeriod('1M')">1мес</button>
    </div>
    <canvas id="chart" class="chart"></canvas>

    <div class="summary">
      <div><span>Объём рынка</span><b>${fmt(d.market_cap)}</b></div>
      <div><span>В обороте</span><b>${fmt(d.circulating)}</b></div>
      <div><span>У тебя</span><b>${d.owned} шт</b></div>
      <div><span>В вестинге</span><b>${fmt(d.locked || 0)} шт</b></div>
      <div><span>Хайп</span><b>🔥 ${d.hype}</b></div>
    </div>

    ${d.hidden ? '<div class="note">Валюта скрыта модерацией: покупка недоступна, продать свою долю можно.</div>' : ''}
    <div class="actions wide">
      ${d.hidden ? '' : `<button class="btn buy" onclick="openTrade(${d.id}, 'buy')">Купить</button>`}
      <button class="btn sell" onclick="openTrade(${d.id}, 'sell')">Продать</button>
      ${d.hidden ? '' : `<button class="btn hype" onclick="openHype(${d.id})">🔥 Хайп · ${hypeCost}</button>`}
    </div>
    <button class="report-link" onclick="reportMeme(${d.id})">⚠️ Пожаловаться на валюту</button>`;
}

function timeLabel(ts) {
  const d = new Date(ts * 1000);
  const p = lastDetail && lastDetail.period;
  if (p === '1m') {
    return d.toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit', second: '2-digit' });
  }
  if (p === '1w' || p === '1M') {
    return d.toLocaleDateString('ru-RU', { day: '2-digit', month: '2-digit' });
  }
  return d.toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' });
}

function drawChart() {
  const canvas = document.getElementById('chart');
  if (!canvas || !lastDetail) return;

  const candles = lastDetail.candles || [];
  const dpr = window.devicePixelRatio || 1;
  const w = canvas.clientWidth || 320;
  const h = canvas.clientHeight || 220;
  canvas.width = Math.round(w * dpr);
  canvas.height = Math.round(h * dpr);

  const ctx = canvas.getContext('2d');
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);
  ctx.font = '10px monospace';

  if (candles.length < 1) {
    ctx.fillStyle = '#6f8f6f';
    ctx.font = '12px monospace';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText('Мало данных — свечи появятся после первых сделок', w / 2, h / 2);
    return;
  }

  const padL = 46;
  const padR = 10;
  const padT = 12;
  const padB = 22;
  const plotW = w - padL - padR;
  const plotH = h - padT - padB;

  let min = Math.min(...candles.map((c) => c.l));
  let max = Math.max(...candles.map((c) => c.h));
  if (max === min) { max += 1; min -= 1; }
  const span = max - min;
  min -= span * 0.1;
  max += span * 0.1;

  const slot = plotW / candles.length;
  const bodyW = Math.max(2, slot * 0.85);
  const xCenter = (i) => padL + slot * (i + 0.5);
  const y = (v) => padT + (1 - (v - min) / (max - min)) * plotH;

  // горизонтальная сетка + цены
  const spanForLabels = max - min;
  const decimals = spanForLabels >= 1 ? 2 : spanForLabels >= 0.01 ? 4 : spanForLabels >= 0.0001 ? 6 : 8;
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
    ctx.fillText(value.toFixed(decimals), padL - 6, yy);
  }

  // вертикальная сетка + время
  ctx.textBaseline = 'top';
  for (let g = 0; g < 4; g++) {
    const index = Math.round((g / 3) * (candles.length - 1));
    const xx = xCenter(index);
    ctx.strokeStyle = '#141d14';
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(xx, padT);
    ctx.lineTo(xx, h - padB);
    ctx.stroke();
    ctx.fillStyle = '#6f8f6f';
    ctx.textAlign = g === 0 ? 'left' : g === 3 ? 'right' : 'center';
    ctx.fillText(timeLabel(candles[index].t), xx, h - padB + 6);
  }

  // свечи
  candles.forEach((c, i) => {
    const cx = xCenter(i);
    const up = c.c >= c.o;
    const color = up ? '#6bff6b' : '#ff5d5d';
    const yH = y(c.h);
    const yL = y(c.l);
    const yO = y(c.o);
    const yC = y(c.c);

    // фитиль
    ctx.strokeStyle = color;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(cx, yH);
    ctx.lineTo(cx, yL);
    ctx.stroke();

    // тело
    const top = Math.min(yO, yC);
    const height = Math.max(1, Math.abs(yC - yO));
    ctx.fillStyle = color;
    ctx.fillRect(cx - bodyW / 2, top, bodyW, height);
  });

  // пунктир текущей цены
  const last = candles[candles.length - 1];
  const lastY = y(last.c);
  const lastColor = last.c >= last.o ? '#6bff6b' : '#ff5d5d';
  ctx.setLineDash([4, 4]);
  ctx.globalAlpha = 0.5;
  ctx.strokeStyle = lastColor;
  ctx.beginPath();
  ctx.moveTo(padL, lastY);
  ctx.lineTo(w - padR, lastY);
  ctx.stroke();
  ctx.setLineDash([]);
  ctx.globalAlpha = 1;
}

/* ---------- create currency ---------- */

function onIconSelected(input) {
  createIconData = '';
  const preview = document.getElementById('icon-preview');
  if (preview) preview.innerHTML = '';

  const file = input.files && input.files[0];
  if (!file) return;

  const objectUrl = URL.createObjectURL(file);
  const image = new Image();
  image.onload = () => {
    try {
      const canvas = document.createElement('canvas');
      canvas.width = 512;
      canvas.height = 512;
      const ctx = canvas.getContext('2d');
      const scale = Math.max(512 / image.width, 512 / image.height);
      const width = image.width * scale;
      const height = image.height * scale;
      ctx.drawImage(image, (512 - width) / 2, (512 - height) / 2, width, height);
      createIconData = canvas.toDataURL('image/jpeg', 0.85);
      if (preview) preview.innerHTML = `<img class="icon-preview" src="${createIconData}" alt="">`;
    } finally {
      URL.revokeObjectURL(objectUrl);
    }
  };
  image.onerror = () => {
    URL.revokeObjectURL(objectUrl);
    toast('Не удалось прочитать картинку', true);
  };
  image.src = objectUrl;
}

function createHTML() {
  const price = createPrice;
  const action = ownerFree
    ? '<button class="claim" id="create-free-btn" onclick="submitFreeCurrency()">Создать бесплатно (владелец)</button>'
    : `<button class="claim" id="create-stars-btn" onclick="submitCurrency()">Создать за ${currencyStars} ⭐</button>`;
  const note = ownerFree
    ? `Ты владелец — создание бесплатное. ${Math.round(createUnlocked * 100)}% тиража сразу, остальное — за ${vestingDays} дней. Мем-коины — внутриигровые предметы, не криптовалюта и не инвестиция.`
    : `Создание стоит ${currencyStars} ⭐. ${Math.round(createUnlocked * 100)}% тиража сразу, остальное — за ${vestingDays} дней. Мем-коины — внутриигровые предметы, не криптовалюта и не инвестиция.`;

  return `<div class="section-title">Своя валюта <span>${ownerFree ? 'бесплатно' : `${currencyStars} ⭐`}</span></div>
    <div class="form">
      <label>Тикер (3–6, латиница или цифры)
        <input id="f-ticker" maxlength="6" placeholder="KEK" autocapitalize="characters" autocomplete="off">
      </label>
      <label>Название
        <input id="f-title" maxlength="24" placeholder="Мой мемкоин" autocomplete="off">
      </label>
      <label>Иконка 512×512 (необязательно)
        <input id="f-icon" type="file" accept="image/*" onchange="onIconSelected(this)">
      </label>
      <div id="icon-preview"></div>
      <label>Описание
        <textarea id="f-desc" maxlength="80" rows="2" placeholder="Пара слов о валюте"></textarea>
      </label>
      <div class="trade-total"><span>Оценка при создании</span><b>${fmt(createCap)} DROSS</b></div>
      <div class="sub">Цена ${fmt(price)} DROSS · сразу ${Math.round(createUnlocked * 100)}% монет · остальное разблокируется за ${vestingDays} дней</div>
      <label class="check"><input id="f-terms" type="checkbox">
        Мне 18+ (или есть согласие родителей). Я принимаю <a href="/terms" target="_blank">условия</a>: мем-коины не имеют денежной стоимости</label>
      ${action}
    </div>
    <div class="note">${note}</div>`;
}

function readCurrencyForm() {
  const ticker = document.getElementById('f-ticker').value.trim().toUpperCase();
  const title = document.getElementById('f-title').value.trim();
  const emoji = '🪙';
  const description = document.getElementById('f-desc').value.trim();

  if (!/^[A-Z0-9]{3,6}$/.test(ticker)) { toast('Тикер: 3–6 латиницей или цифрами', true); return null; }
  if (title.length < 2) { toast('Название минимум 2 символа', true); return null; }
  const terms = !!document.getElementById('f-terms')?.checked;
  return { ticker, title, emoji, description, icon: createIconData, terms };
}

async function submitCurrency() {
  const form = readCurrencyForm();
  if (!form) return;
  if (!form.terms) return toast('Прими условия использования', true);

  try {
    const d = await api('/currency/draft', { method: 'POST', body: JSON.stringify(form) });

    const cancelDraft = () => {
      api(`/currency/draft/${d.draft_id}/cancel`, { method: 'POST' }).catch(() => {});
    };

    if (tg && typeof tg.openInvoice === 'function') {
      tg.openInvoice(d.invoice_url, (status) => {
        if (status === 'paid') {
          toast('Оплачено, создаём…');
          waitDraft(d.draft_id);
        } else if (status === 'cancelled' || status === 'failed') {
          cancelDraft();
          toast('Оплата отменена', true);
        }
      });
    } else {
      window.open(d.invoice_url, '_blank');
      toast('Открой счёт для оплаты');
      waitDraft(d.draft_id);
    }
  } catch (e) { toast(e.message, true); }
}

async function submitFreeCurrency() {
  const form = readCurrencyForm();
  if (!form) return;

  try {
    const r = await api('/currency/create-free', { method: 'POST', body: JSON.stringify(form) });
    toast('Валюта создана!');
    await loadMe();
    detailId = r.meme_id;
    period = '1d';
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
        period = '1d';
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
  period = '1d';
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
    updateWithdrawHint();
    updateTopupHint();
  } else if (tab === 'top') {
    view.innerHTML = topHTML(await api('/leaderboard'));
  } else if (tab === 'create') {
    createIconData = '';
    view.innerHTML = createHTML();
  } else if (tab === 'clicker') {
    clickerState = await api('/clicker');
    view.innerHTML = clickerHTML(clickerState);
  }
}

/* ---------- trade modal ---------- */

function tradeFill(price, amount, side) {
  const impact = Math.min(amount / (amount + tradeDepth), maxTradeImpact);
  const next = side === 'buy'
    ? price * (1 + impact)
    : Math.max(price * (1 - impact), minPrice);
  return (price + next) / 2;
}

function buyCost(price, amount) {
  return tradeFill(price, amount, 'buy') * amount;
}

function sellGross(price, amount) {
  return tradeFill(price, amount, 'sell') * amount;
}

function sellRevenue(price, amount) {
  return sellGross(price, amount) * (1 - sellFee);
}

function maxSellAmount(price, owned, liquidity) {
  let lo = 0;
  let hi = Math.max(0, Math.min(1000000000, owned));
  while (lo < hi) {
    const mid = Math.ceil((lo + hi) / 2);
    if (sellGross(price, mid) <= liquidity) lo = mid; else hi = mid - 1;
  }
  return lo;
}

function maxBuyAmount(price, remaining) {
  const balance = (me ? me.balance : 0) * 0.995;
  let lo = 0;
  let hi = Math.max(0, Math.min(1000000000, remaining));
  while (lo < hi) {
    const mid = Math.ceil((lo + hi) / 2);
    if (buyCost(price, mid) <= balance) lo = mid; else hi = mid - 1;
  }
  return lo;
}

async function openTrade(id, side) {
  try {
    const d = await api(`/meme/${id}?period=1h`);
    const max = side === 'buy'
      ? maxBuyAmount(d.price, 1000000000)
      : maxSellAmount(d.price, d.owned, d.liquidity || 0);

    trade = {
      id,
      side,
      price: d.price,
      owned: d.owned,
      emoji: d.emoji,
      title: d.title,
      amount: max > 0 ? 1 : 0,
      max,
      liquidity: d.liquidity || 0,
    };
    renderTrade();
  } catch (e) { toast(e.message, true); }
}

function closeTrade() {
  trade = null;
  const el = document.getElementById('modal');
  if (el) el.innerHTML = '';
}

function renderTrade() {
  const el = document.getElementById('modal');
  if (!el) return;
  if (!trade) { el.innerHTML = ''; return; }
  const t = trade;

  el.innerHTML = `<div class="modal-backdrop" onclick="closeTrade()">
    <div class="modal" onclick="event.stopPropagation()">
      <div class="modal-head">
        <div class="emoji">${t.emoji}</div>
        <div class="grow">
          <div class="title">${esc(t.title)}</div>
          <div class="sub">${t.side === 'buy' ? 'Покупка' : 'Продажа'} · ${fmt(t.price)} DROSS/шт</div>
        </div>
        <button class="icon-btn" onclick="closeTrade()">✕</button>
      </div>

      <div class="qty">
        <button class="qty-btn" onclick="stepQty(-1)">−</button>
        <input id="qty" type="number" min="1" max="${Math.max(1, t.max)}" value="${t.amount}" oninput="updateTrade()">
        <button class="qty-btn" onclick="stepQty(1)">+</button>
      </div>

      <div class="quick">
        <button onclick="setQty(1)">1</button>
        <button onclick="setQty(1000)">1к</button>
        <button onclick="setQty(100000)">100к</button>
        <button onclick="setQty(1000000)">1М</button>
        <button onclick="setQty(${t.max})" ${t.max === 0 ? 'disabled' : ''}>Макс</button>
      </div>

      <div class="trade-total">
        <span>${t.side === 'buy' ? 'Итого' : 'Получишь'}</span>
        <b id="trade-total">—</b>
      </div>
      <div class="sub" id="trade-hint"></div>
      <button class="claim" id="trade-btn" onclick="confirmTrade()">—</button>
    </div>
  </div>`;

  updateTrade();
}

function updateTrade() {
  const t = trade;
  const input = document.getElementById('qty');
  const totalEl = document.getElementById('trade-total');
  const btn = document.getElementById('trade-btn');
  const hint = document.getElementById('trade-hint');
  if (!t || !input || !totalEl || !btn || !hint) return;

  if (t.max <= 0) {
    t.amount = 0;
    input.value = 0;
    input.disabled = true;
    totalEl.textContent = '0 DROSS';
    const noLiquidity = t.side === 'sell' && (t.liquidity || 0) <= 0;
    btn.textContent = noLiquidity
      ? 'Нет ликвидности'
      : (t.side === 'buy' ? 'Недостаточно DROSS' : 'Нет валюты');
    btn.disabled = true;
    hint.textContent = noLiquidity
      ? 'Резерв пуст — сначала кто-то должен купить эту валюту'
      : (t.side === 'buy'
        ? `Баланс: ${fmt(me ? me.balance : 0)} DROSS`
        : 'Купи немного, чтобы продавать');
    return;
  }

  input.disabled = false;
  let amount = parseInt(input.value, 10);
  if (isNaN(amount)) amount = 1;
  amount = Math.max(1, Math.min(amount, t.max));
  t.amount = amount;
  input.value = amount;

  const total = t.side === 'buy'
    ? buyCost(t.price, amount)
    : sellRevenue(t.price, amount);

  totalEl.textContent = `${fmt(total)} DROSS`;
  btn.disabled = false;
  btn.textContent = `${t.side === 'buy' ? 'Купить' : 'Продать'} ${amount}`;
  hint.textContent = t.side === 'buy'
    ? `Баланс: ${unlimited ? '∞' : fmt(me ? me.balance : 0)} DROSS`
    : `У тебя: ${t.owned} шт · комиссия ${(sellFee * 100).toFixed(1)}% владельцу`;
}

function stepQty(delta) {
  if (!trade || trade.max <= 0) return;
  trade.amount = Math.max(1, Math.min(trade.amount + delta, trade.max));
  const input = document.getElementById('qty');
  if (input) input.value = trade.amount;
  updateTrade();
}

function setQty(value) {
  if (!trade || trade.max <= 0) return;
  const input = document.getElementById('qty');
  if (input) input.value = value;
  updateTrade();
}

async function confirmTrade() {
  const t = trade;
  if (!t || t.max <= 0) return;

  try {
    const r = await api(t.side === 'buy' ? '/buy' : '/sell', {
      method: 'POST',
      body: JSON.stringify({ meme_id: t.id, amount: t.amount }),
    });
    if (t.side === 'buy') toast(`Куплено ${t.amount} за ${fmt(r.cost)} DROSS`);
    else toast(`Продано ${t.amount} за ${fmt(r.revenue)} DROSS`);
    closeTrade();
    await loadMe();
    await render();
  } catch (e) { toast(e.message, true); }
}

/* ---------- hype modal ---------- */

let hype = null;

async function openHype(id) {
  closeTrade();
  try {
    const d = await api(`/meme/${id}?period=1m`);
    const max = unlimited
      ? 1000000
      : Math.min(1000000, Math.floor((me ? me.balance : 0) / hypeCost));

    hype = {
      id,
      emoji: d.emoji,
      has_icon: d.has_icon,
      title: d.title,
      current: d.hype,
      amount: max > 0 ? 1 : 0,
      max,
    };
    renderHype();
  } catch (e) { toast(e.message, true); }
}

function closeHype() {
  hype = null;
  const el = document.getElementById('modal');
  if (el) el.innerHTML = '';
}

function renderHype() {
  const el = document.getElementById('modal');
  if (!el) return;
  if (!hype) { el.innerHTML = ''; return; }
  const t = hype;

  el.innerHTML = `<div class="modal-backdrop" onclick="closeHype()">
    <div class="modal" onclick="event.stopPropagation()">
      <div class="modal-head">
        ${coinIcon({ id: t.id, emoji: t.emoji, has_icon: t.has_icon })}
        <div class="grow">
          <div class="title">${esc(t.title)}</div>
          <div class="sub">Хайп · ${fmt(hypeCost)} DROSS/шт · сейчас ${fmt(t.current)}</div>
        </div>
        <button class="icon-btn" onclick="closeHype()">✕</button>
      </div>

      <div class="qty">
        <button class="qty-btn" onclick="stepHype(-1)">−</button>
        <input id="hype-qty" type="number" min="1" max="${Math.max(1, t.max)}" value="${t.amount}" oninput="updateHype()">
        <button class="qty-btn" onclick="stepHype(1)">+</button>
      </div>

      <div class="quick">
        <button onclick="setHypeQty(1)">1</button>
        <button onclick="setHypeQty(10)">10</button>
        <button onclick="setHypeQty(100)">100</button>
        <button onclick="setHypeQty(${t.max})" ${t.max === 0 ? 'disabled' : ''}>Макс</button>
      </div>

      <div class="trade-total"><span>Итого</span><b id="hype-total">—</b></div>
      <div class="sub" id="hype-hint"></div>
      <button class="claim" id="hype-btn" onclick="confirmHype()">—</button>
    </div>
  </div>`;

  updateHype();
}

function updateHype() {
  const t = hype;
  const input = document.getElementById('hype-qty');
  const totalEl = document.getElementById('hype-total');
  const btn = document.getElementById('hype-btn');
  const hint = document.getElementById('hype-hint');
  if (!t || !input || !totalEl || !btn || !hint) return;

  if (t.max <= 0) {
    t.amount = 0;
    input.value = 0;
    input.disabled = true;
    totalEl.textContent = '0 DROSS';
    btn.textContent = 'Недостаточно DROSS';
    btn.disabled = true;
    hint.textContent = `Баланс: ${unlimited ? '∞' : fmt(me ? me.balance : 0)} DROSS`;
    return;
  }

  input.disabled = false;
  let amount = parseInt(input.value, 10);
  if (isNaN(amount)) amount = 1;
  amount = Math.max(1, Math.min(amount, t.max));
  t.amount = amount;
  input.value = amount;

  totalEl.textContent = `${fmt(hypeCost * amount)} DROSS`;
  btn.disabled = false;
  btn.textContent = `Хайпануть ${amount}`;
  hint.textContent = `Баланс: ${unlimited ? '∞' : fmt(me ? me.balance : 0)} DROSS`;
}

function stepHype(delta) {
  if (!hype || hype.max <= 0) return;
  hype.amount = Math.max(1, Math.min(hype.amount + delta, hype.max));
  const input = document.getElementById('hype-qty');
  if (input) input.value = hype.amount;
  updateHype();
}

function setHypeQty(value) {
  if (!hype || hype.max <= 0) return;
  const input = document.getElementById('hype-qty');
  if (input) input.value = value;
  updateHype();
}

async function confirmHype() {
  const t = hype;
  if (!t || t.max <= 0) return;

  try {
    const r = await api('/hype', { method: 'POST', body: JSON.stringify({ meme_id: t.id, amount: t.amount }) });
    toast(`Хайп +${r.amount} 🔥`);
    closeHype();
    await loadMe();
    await render();
  } catch (e) { toast(e.message, true); }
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
  setInterval(() => { if (detailId === null && tab === 'clicker') silentRefresh(); }, 5000);
})();

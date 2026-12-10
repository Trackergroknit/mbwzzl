// mt5_bridge_server.mjs — JS【动作翻译层】
// 把 Python EA 的 MT5 API 调用（order_send/positions_get/...）翻译成直连协议动作
// 用法: node mt5_bridge_server.mjs [--port 8955]
import '/tmp/mt5js/domshim.mjs';
process.on('unhandledRejection',()=>{});
process.on('uncaughtException',e=>console.log('[bridge] 忽略异常:',e.message));
import http from 'node:http';
import fs from 'node:fs';

const PORT = Number((process.argv.find(a => a.startsWith('--port=')) || '').split('=')[1] || 8955);
const vm = (await import('/tmp/mt5js/chunks/BMwCVz0-.js')).default;
const SYMBOL_DEFAULT = 'XAUUSDc';

// ---------- 直连会话 ----------
let api = null, loggedIn = false, lastTick = {};
let _loginBusy = null, _lastLoginFail = 0, _loginFails = 0;

async function login() {
  if (_loginBusy) return _loginBusy;              // 单飞：并发调用共用一次
  _loginBusy = (async () => {
    try {
      let s = await vm.login(0, '165070095', 0, process.env.MT5_WEB_PASS, 'Exness-MT5Real23', '', false, '', null);
      for (let i = 0; typeof s === 'function' && i < 5; i++) s = await s();
      // ★ 必须验证登录真的成功（s[2] 是 api 对象）
      if (!s || !s[2]) {
        _loginFails++;
        loggedIn = false;
        console.log('[bridge] 登录被拒 (' + _loginFails + ' 次): ' + JSON.stringify(s && s[0]).slice(0, 40));
        // ★ 关键：vm 模块内部状态在会话断开后会损坏，重试无效
        //   连续失败 2 次 → 退出进程，让看门狗拉起全新实例（干净状态）
        // ★ 登录失败用指数退避（服务器会限流频繁登录）
        //   60s → 120s → 240s → … 最多 15 分钟，不再让看门狗疯狂重启
        const wait = Math.min(900000, 60000 * Math.pow(2, Math.min(_loginFails - 1, 4)));
        console.log('[bridge] 登录失败 ' + _loginFails + ' 次 → ' + Math.round(wait/1000) + 's 后重试');
        // 写冷却标记，告诉看门狗"别重启我，是服务器在限流"
        try {
          const until = Math.floor((Date.now() + wait) / 1000);
          fs.writeFileSync('/tmp/mt5-login-cooldown', String(until));
        } catch(e) {}
        setTimeout(() => { try { login().catch(()=>{}); } catch(e){} }, wait);
        throw new Error('登录被拒: ' + JSON.stringify(s && s[0]).slice(0, 40));
      }
      api = s[2];
      loggedIn = true;
      _loginFails = 0;
      try { fs.unlinkSync('/tmp/mt5-login-cooldown'); } catch(e) {}
      console.log('[bridge] 已连接 MT5');
      return api;
    } finally {
      _loginBusy = null;
    }
  })();
  return _loginBusy;
}

let _reloginBusy = false;
async function tryRelogin(symbol) {
  if (_reloginBusy) return false;          // ★ 同一时间只允许一次重连
  const now = Date.now();
  const backoff = Math.min(1800000, 120000 * Math.pow(2, Math.min(_loginFails, 4)));  // 2→4→8→16→30分钟
  if (now - _lastLoginFail < backoff) return false;
  _reloginBusy = true;
  _lastLoginFail = now;
  try {
    await login();
    await api.ticks.subscribe(symbol);
    await sleep(2000);
    _loginFails = 0;
    console.log('[bridge] 重连成功');
    return true;
  } catch (e) {
    _loginFails++;
    console.log('[bridge] 重连失败(' + _loginFails + '): ' + String(e).slice(0, 60));
    try { fs.writeFileSync('/tmp/mt5-login-cooldown', String(Math.floor((Date.now()+600000)/1000))); } catch(x) {}
    return false;
  } finally {
    _reloginBusy = false;
  }
}
const sleep = ms => new Promise(r => setTimeout(r, ms));

// 订阅并缓存 tick（服务器只对已订阅品种接受交易）
async function ensureSymbol(sym) {
  if (!lastTick[sym]) {
    await api.ticks.subscribe(sym);
    lastTick[sym] = {};
    // 等第一个真实 tick 到达（否则下单会 10021）
    for (let i = 0; i < 30; i++) {
      await sleep(300);
      const t = api.ticks.getTick(sym, false);
      if (t && t.bid) { lastTick[sym] = t; break; }
    }
  }
  return lastTick[sym];
}

let subTime = {};   // 每个品种的订阅时刻
const num = v => (v === undefined || v === null || v === '') ? 0 : Number(v);

// ---------- 动作翻译 ----------
const OPS = {
  async initialize() { if (!loggedIn) await login(); return true; },
  async shutdown() { return true; },
  last_error() { return [0, 'ok']; },

  async symbol_info(symbol) {
    await ensureSymbol(symbol);
    const t = lastTick[symbol] || {};
    const digits = (symbol.includes('XAU')) ? 3 : (symbol.includes('BTC') ? 2 : 5);
    const point = Math.pow(10, -digits);
    return {
      name: symbol, digits, point, spread: t.spread || 0, visible: true, trade_mode: 4,
      trade_stops_level: 0, volume_min: 0.01, volume_max: 200.0, volume_step: 0.01,
      trade_tick_value: 0.1, trade_contract_size: 1.0, currency_profit: 'USD',
      // 实测: XAUUSDc filling_mode=3(IOC+FOK), BTCUSDc=3
      filling_mode: 3, description: symbol,
    };
  },

  async symbol_info_tick(symbol) {
    await ensureSymbol(symbol);
    let t = api.ticks.getTick(symbol, false);
    // ★ 新鲜度检测：tick 超过 120 秒没更新 → 会话可能死了，重连
    if (t && t.time) {
      const age = Date.now() - t.time;
      if (age > 1800000) {  // 30 分钟无 tick 才判死（避免凌晨清淡时段误判）
        console.log('[bridge] ' + symbol + ' tick 过期 ' + Math.round(age/60000) + 'min → 触发后台重连');
        tryRelogin(symbol).catch(() => {});   // ★ 后台重连，不阻塞本次请求
      }
    }
    if (t && t.bid) lastTick[symbol] = t;
    t = lastTick[symbol] || {};
    return { time: t.time ? Math.floor(t.time / 1000) : Math.floor(Date.now() / 1000),
             time_msc: t.time || Date.now(), bid: num(t.bid), ask: num(t.ask), last: 0, volume: 0 };
  },

  async symbol_select(symbol, enable) { await ensureSymbol(symbol); return true; },

  async account_info() {
    // 直连没有直接的 account_info；用持仓+已知余额近似
    const p = await api.trade.getPositions();
    const items = (p && p.items) || [];
    const profit = items.reduce((a, x) => a + num(x.profit), 0);
    return { login: 165070095, server: 'Exness-MT5Real23', name: 'phone',
             balance: BE.checked ? BE.balance : 0, equity: 0, margin: 0, margin_free: 0,
             margin_level: 0, profit, currency: 'USC', leverage: 2000,
             trade_allowed: BE.checked, trade_mode: 2, margin_mode: 2 };
  },

  async positions_get(symbol, ticket) {
    const p = await api.trade.getPositions();
    let items = (p && p.items) || [];
    if (symbol) items = items.filter(x => x.symbol === symbol);
    if (ticket) items = items.filter(x => String(x.id || x.ticket) === String(ticket));
    return items.map(x => ({
      ticket: Number(x.id || x.ticket), time: Math.floor((x.timeCreate || 0) / 1000),
      time_msc: x.timeCreate || 0, time_update: Math.floor((x.timeUpdate || 0) / 1000),
      type: (x.typeName === 'buy') ? 0 : 1, magic: num(x.magic), identifier: Number(x.id || x.ticket),
      reason: 0, volume: num(x.volumeValue), price_open: num(x.priceOpen),
      sl: num(x.sl), tp: num(x.tp), price_current: num(x.priceClose),
      swap: num(x.storage), profit: num(x.profit), symbol: x.symbol,
      comment: x.comment || '', external_id: '',
    }));
  },

  async orders_get(symbol, ticket) {
    const o = await api.trade.getOrders();
    let items = Array.isArray(o) ? o : ((o && o.items) || []);
    if (symbol) items = items.filter(x => x.symbol === symbol);
    if (ticket) items = items.filter(x => String(x.order) === String(ticket));
    return items.map(x => ({
      ticket: Number(x.order), time_setup: Math.floor((x.timeSetup || 0) / 1000),
      time_setup_msc: x.timeSetup || 0, time_done: 0, time_expiration: 0,
      type: num(x.type), state: num(x.state), magic: num(x.magic), position_id: 0,
      volume_initial: num(x.volumeValue), volume_current: num(x.volumeValue),
      price_open: num(x.price), sl: num(x.sl), tp: num(x.tp),
      price_current: num(x.priceCurrent), symbol: x.symbol, comment: x.comment || '', external_id: '',
    }));
  },

  async history_deals_get(from, to) { return []; },

  // ★ K 线：供 EA 判断"新 K 线"（返回最近 N 根的 time/open/high/low/close）
  async rates(symbol, period, count) {
    await ensureSymbol(symbol);
    // rates 需要会话完全就绪（订阅后等几个 tick），否则 [11,1]
    for (let i = 0; i < 12; i++) {
      const t = api.ticks.getTick(symbol, false);
      if (t && t.bid) break;
      await sleep(500);
    }
    await sleep(1000);
    try {
      const now = Date.now();
      const days = 30;
      const buf = Buffer.from(await api.rates.getRates(symbol, period || 240, now - days*86400000, now));
      const rec = 36;   // [int32 time][double o][double h][double l][double c]
      const n = Math.floor(buf.length / rec);
      const out = [];
      for (let i = Math.max(0, n - (count || 3)); i < n; i++) {
        const off = i * rec;
        out.push({
          time: buf.readInt32LE(off),
          open: buf.readDoubleLE(off + 4),
          high: buf.readDoubleLE(off + 12),
          low: buf.readDoubleLE(off + 20),
          close: buf.readDoubleLE(off + 28),
        });
      }
      return out;
    } catch (e) { return []; }
  },

  async order_check(request) {
    return { retcode: 10009, deal: 0, order: 0, volume: num(request.volume),
             price: num(request.price), bid: 0, ask: 0, comment: 'Done',
             request_id: 0, retcode_external: 0, request };
  },

  // ★ 核心：订单动作翻译
  async order_send(request) {
    const sym = request.symbol || SYMBOL_DEFAULT;
    await ensureSymbol(sym);
    const action = num(request.action);
    const vol = num(request.volume);
    const sl = num(request.sl), tp = num(request.tp);
    const comment = request.comment || '';
    const t = lastTick[sym] || {};
    const mk = (retcode, order, price, extra = {}) => ({
      retcode, deal: 0, order: order || 0, volume: vol, price: num(price),
      bid: num(t.bid), ask: num(t.ask), comment: extra.comment || '',
      request_id: 0, retcode_external: 0, request });

    try {
      // 1=市价单 → positionOpen（已验证的唯一正解）
      if (action === 1) {
        const type = num(request.type);              // 0=buy 1=sell
        const r = await api.request.positionOpen(type, sym, vol, 0, sl, tp, 0, comment);
        const res = (r && r.result) ? r.result : r;
        const code = num(res && res.code);
        if (code !== 0) return mk(code, 0, 0, { comment: String(res && res.comment || '') });
        // 异步确认：轮询持仓拿真实结果
        await sleep(1200);
        const p = await api.trade.getPositions();
        const mine = ((p && p.items) || []).filter(x => x.symbol === sym &&
          String(x.comment || '').endsWith(comment.slice(-18)));
        if (mine.length) return mk(10009, Number(mine[0].id || mine[0].ticket), mine[0].priceOpen);
        // 没找到就再等一轮（服务器可能慢）
        await sleep(1500);
        const p2 = await api.trade.getPositions();
        const mine2 = ((p2 && p2.items) || []).filter(x => x.symbol === sym &&
          String(x.comment || '').endsWith(comment.slice(-18)));
        if (mine2.length) return mk(10009, Number(mine2[0].id || mine2[0].ticket), mine2[0].priceOpen);
        return mk(10006, 0, 0, { comment: 'no position confirmed' });
      }

      // 5=挂单 → orderOpen
      if (action === 5) {
        const type = num(request.type);
        const price = num(request.price);
        const r = await api.request.orderOpen(type, sym, vol, price, sl, tp, 1, 0, comment, 0, 2);
        const res = (r && r.result) ? r.result : r;
        const code = num(res && res.code);
        if (code !== 0) return mk(code, 0, 0, { comment: String(res && res.comment || '') });
        await sleep(1200);
        const o = await api.trade.getOrders();
        const items = Array.isArray(o) ? o : ((o && o.items) || []);
        const mine = items.filter(x => String(x.comment || '').endsWith(comment.slice(-18)));
        return mk(10008, mine.length ? Number(mine[0].order) : 0, price);
      }

      // 6=改 SL/TP → positionModify
      if (action === 6) {
        const tk = request.position;
        const r = await api.request.positionModify(String(tk), sl, tp || Number.MAX_VALUE);
        const res = (r && r.result) ? r.result : r;
        const code = num(res && res.code);
        return mk(code === 0 ? 10009 : code, 0, 0);
      }

      // 7=改挂单 → orderModify
      if (action === 7) {
        const tk = request.order;
        const r = await api.request.orderModify(String(tk), num(request.price), sl);
        const res = (r && r.result) ? r.result : r;
        const code = num(res && res.code);
        return mk(code === 0 ? 10009 : code, 0, 0);
      }

      // 8=删挂单 → orderDelete
      if (action === 8) {
        const r = await api.request.orderDelete(String(request.order));
        const res = (r && r.result) ? r.result : r;
        const code = num(res && res.code);
        return mk(code === 0 ? 10009 : code, 0, 0);
      }
    } catch (e) {
      return mk(10013, 0, 0, { comment: String(e).slice(0, 80) });
    }
    // 平仓（TRADE_ACTION_DEAL + position 字段）
    if (action === 1 && request.position) {
      const r = await api.request.positionClose(String(request.position));
      const res = (r && r.result) ? r.result : r;
      return mk(num(res && res.code) === 0 ? 10009 : num(res && res.code), 0, 0);
    }
    return mk(10013, 0, 0, { comment: 'unsupported action ' + action });
  },
};

// ---------- HTTP 服务 ----------
const BE = { checked: false, balance: 0 };

const server = http.createServer(async (req, res) => {
  if (req.method === 'POST') {
    let body = '';
    req.on('data', c => body += c);
    req.on('end', async () => {
      let payload = {};
      try { payload = JSON.parse(body || '{}'); } catch (e) {}
      const { op, args = [] } = payload;
      // ★ api 为 null 时先补一次登录（而不是直接 500）
      if (!api && op !== 'initialize') {
        try { await login(); } catch (e) {
          res.writeHead(503, { 'Content-Type': 'application/json' });
          return res.end(JSON.stringify({ ok: false, error: '未连接: ' + String(e).slice(0, 60) }));
        }
      }
      if (op === 'set_balance') { BE.balance = Number(args[0]) || 0; }
      const fn = OPS[op];
      if (!fn) { res.writeHead(404); return res.end(JSON.stringify({ error: 'unknown op ' + op })); }
      try {
        const result = await Promise.race([
          fn(...args),
          new Promise((_, rej) => setTimeout(() => rej(new Error('op timeout')), 20000)),
        ]);
        if (!res.headersSent) { res.writeHead(200, { 'Content-Type': 'application/json' }); res.end(JSON.stringify({ ok: true, result })); }
      } catch (e) {
        res.writeHead(500, { 'Content-Type': 'application/json' });
        res.end(JSON.stringify({ ok: false, error: String(e) }));
      }
    });
    return;
  }
  res.writeHead(200, { 'Content-Type': 'application/json' });
  res.end(JSON.stringify({ ok: true, service: 'mt5-bridge', loggedIn }));
});

try{ await login(); }catch(e){ console.log('[bridge] 登录失败:', e.message); }
server.listen(PORT, '127.0.0.1', () => console.log('[bridge] 监听 http://127.0.0.1:' + PORT));

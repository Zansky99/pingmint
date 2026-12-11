"""The consumer dashboard: one friendly page, no jargon, no ten tabs.

Server-rendered from the store, with small fetch() actions for add / check /
import-wallet / copy-post. The CoinGecko key never reaches the browser —
every data call happens server-side in ping.py.
"""
from __future__ import annotations

import html
import time

from .card import post_text
from .engine import fmt_pct, fmt_price, short_mint

CSS = """
*{box-sizing:border-box}body{margin:0;font-family:Inter,system-ui,-apple-system,'Segoe UI',Roboto,sans-serif;background:#0b1020;color:#eef1fa}
.wrap{max-width:1120px;margin:0 auto;padding:28px 20px 64px}
header{display:flex;justify-content:space-between;align-items:center;gap:16px;flex-wrap:wrap}
.logo{font-size:30px;font-weight:800}.logo span{background:linear-gradient(90deg,#9945FF,#14F195);-webkit-background-clip:text;background-clip:text;color:transparent}
.tag{color:#9aa7c7;margin-top:4px;max-width:620px;line-height:1.5}
.btn{background:linear-gradient(90deg,#9945FF,#14F195);border:0;color:#08130d;font-weight:800;padding:13px 20px;border-radius:999px;cursor:pointer;font-size:15px}
.btn.secondary{background:#1a2342;color:#eef1fa;border:1px solid #2c3a66}
.btn:disabled{opacity:.55;cursor:wait}
.panel{background:#121a33;border:1px solid #22305a;border-radius:20px;padding:22px;margin-top:22px}
.panel h2{margin:0 0 6px;font-size:20px}.panel p{color:#9aa7c7;margin:0 0 16px;line-height:1.55}
form.row{display:flex;gap:10px;flex-wrap:wrap}
input,select{background:#0d1430;border:1px solid #2c3a66;color:#eef1fa;border-radius:12px;padding:12px 14px;font-size:15px}
input.mint{flex:1 1 340px}input.small{width:150px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:16px;margin-top:18px}
.card{background:linear-gradient(160deg,#16204a,#101735);border:1px solid #27366a;border-radius:18px;padding:18px}
.card .sym{font-size:26px;font-weight:800}.card .name{color:#9aa7c7;font-size:14px}
.price{font-size:30px;font-weight:800;margin:12px 0 2px}
.move{font-weight:700}.up{color:#2ee6a8}.down{color:#ff6b81}.flat{color:#9aa7c7}
.meta{color:#8b98bd;font-size:13px;line-height:1.6;margin-top:10px;word-break:break-all}
.card .actions{display:flex;gap:8px;margin-top:14px;flex-wrap:wrap}
.chip{background:#0d1430;border:1px solid #2c3a66;color:#c7d2fe;border-radius:999px;padding:7px 12px;font-size:13px;cursor:pointer;text-decoration:none}
.alert{display:flex;justify-content:space-between;gap:14px;flex-wrap:wrap;border-top:1px solid #22305a;padding:16px 0}
.alert:first-of-type{border-top:0}
.alert b{font-size:17px}.alert .when{color:#8b98bd;font-size:13px}
pre.post{white-space:pre-wrap;background:#0d1430;border:1px solid #22305a;border-radius:12px;padding:12px;color:#c7d2fe;font-size:13px;max-width:520px}
.empty{color:#8b98bd;padding:10px 0}
#toast{position:fixed;left:50%;bottom:24px;transform:translateX(-50%);background:#16204a;border:1px solid #2ee6a8;color:#eef1fa;padding:13px 20px;border-radius:999px;display:none;max-width:92vw;text-align:center;z-index:9}
footer{color:#72809f;font-size:13px;margin-top:34px;line-height:1.7}
@media(max-width:640px){.price{font-size:25px}input.small{width:calc(50% - 5px)}}
"""

JS = """
const toast=(m)=>{const t=document.getElementById('toast');t.textContent=m;t.style.display='block';setTimeout(()=>t.style.display='none',4200)};
async function post(path,body,btn){
  if(btn)btn.disabled=true;
  try{
    const r=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body||{})});
    const d=await r.json();
    if(!r.ok)throw new Error(d.error||('HTTP '+r.status));
    return d;
  }finally{if(btn)btn.disabled=false}
}
document.getElementById('checkBtn').onclick=async(e)=>{
  try{const d=await post('/api/check',{},e.target);
    toast(d.alerts.length?('🔔 '+d.alerts.length+' new alert(s)! Reloading…'):('Checked '+d.checked+' token(s) — no alerts yet.'));
    setTimeout(()=>location.reload(),900);
  }catch(err){toast('⚠️ '+err.message)}
};
document.getElementById('addForm').onsubmit=async(e)=>{
  e.preventDefault();const f=new FormData(e.target);
  try{const d=await post('/api/watch',{mint:f.get('mint'),alert_pct:parseFloat(f.get('alert_pct')),handle:f.get('handle')},e.target.querySelector('button'));
    toast('✅ Watching '+d.item.symbol+' at '+d.item.baseline_price);setTimeout(()=>location.reload(),900);
  }catch(err){toast('⚠️ '+err.message)}
};
document.getElementById('walletForm').onsubmit=async(e)=>{
  e.preventDefault();const f=new FormData(e.target);
  try{const d=await post('/api/wallet',{wallet:f.get('wallet')},e.target.querySelector('button'));
    toast('✅ Added '+d.added.length+' token(s) from that wallet');setTimeout(()=>location.reload(),900);
  }catch(err){toast('⚠️ '+err.message)}
};
document.querySelectorAll('[data-copy]').forEach(b=>b.onclick=async()=>{
  await navigator.clipboard.writeText(b.dataset.copy);toast('📋 Post copied — paste it anywhere');
});
document.querySelectorAll('[data-remove]').forEach(b=>b.onclick=async()=>{
  if(!confirm('Stop watching '+b.dataset.symbol+'?'))return;
  await post('/api/remove',{mint:b.dataset.remove});location.reload();
});
"""


def _move_class(pct: float | None) -> str:
    if pct is None or abs(pct) < 0.005:
        return "flat"
    return "up" if pct > 0 else "down"


def _card(item: dict) -> str:
    price = item.get("last_price")
    baseline = item.get("baseline_price")
    change = None
    if price and baseline:
        change = (price - baseline) / baseline * 100.0
    rules = []
    if item.get("alert_pct"):
        rules.append(f"ping on ±{item['alert_pct']:g}% move")
    if item.get("price_above"):
        rules.append(f"ping above {fmt_price(item['price_above'])}")
    if item.get("price_below"):
        rules.append(f"ping below {fmt_price(item['price_below'])}")
    safety = []
    if item.get("mint_authority_active"):
        safety.append("⚠️ mint authority still active")
    if item.get("freeze_authority_active"):
        safety.append("⚠️ freeze authority still active")
    if item.get("program"):
        safety.append(f"{item['program']} mint verified on Solana")
    checked = (
        time.strftime("%H:%M:%S UTC", time.gmtime(item["last_checked_at"]))
        if item.get("last_checked_at")
        else "not checked yet"
    )
    return f"""
    <div class="card">
      <div class="sym">{html.escape(item['symbol'])}</div>
      <div class="name">{html.escape(item.get('name') or '')}</div>
      <div class="price">{fmt_price(price)}</div>
      <div class="move {_move_class(change)}">{fmt_pct(change)} since last ping</div>
      <div class="move {_move_class(item.get('change_h24_pct'))}">{fmt_pct(item.get('change_h24_pct'))} in the last 24h</div>
      <div class="meta">{' · '.join(rules) or 'no rules set'}<br>
      mint {short_mint(item['mint'])} · checked {checked}<br>
      {' · '.join(safety)}</div>
      <div class="actions">
        <a class="chip" href="/card/{item['mint']}.svg" target="_blank" rel="noopener">🖼 Share card</a>
        <button class="chip" data-remove="{item['mint']}" data-symbol="{html.escape(item['symbol'])}">Remove</button>
      </div>
    </div>"""


def _alert_row(alert: dict) -> str:
    when = time.strftime("%d %b %H:%M UTC", time.gmtime(alert["created_at"]))
    slot = f" · slot {alert['slot']:,}" if alert.get("slot") else ""
    post = html.escape(post_text(alert), quote=True)
    return f"""
    <div class="alert">
      <div>
        <b>🔔 {html.escape(alert['headline'])}</b>
        <div class="when">{when}{slot} · now {fmt_price(alert['price'])} ({fmt_pct(alert.get('change_pct'))})</div>
        <pre class="post">{html.escape(post_text(alert))}</pre>
      </div>
      <div>
        <a class="chip" href="/card/{alert['mint']}.svg?alert={alert['id']}" target="_blank" rel="noopener">🖼 Card</a>
        <button class="chip" data-copy="{post}">📋 Copy post</button>
      </div>
    </div>"""


def dashboard(store, slot: int | None = None) -> str:
    watchlist = store.data["watchlist"]
    alerts = store.data["alerts"]
    cards = "".join(_card(i) for i in watchlist) or (
        '<div class="empty">Nothing watched yet — paste a mint below, or '
        "import a wallet to start from what you already hold.</div>"
    )
    alert_rows = "".join(_alert_row(a) for a in alerts[:12]) or (
        '<div class="empty">No alerts yet. Set a threshold, press '
        "<b>Check prices now</b>, and PingMint pings you here when a token "
        "makes its move — with a shareable card and a ready-to-post text.</div>"
    )
    slot_text = f"Solana slot {slot:,}" if slot else "Solana mainnet"
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>PingMint — Solana creator price alerts</title><style>{CSS}</style></head>
<body><div class="wrap">
<header>
  <div>
    <div class="logo">◎ <span>PingMint</span></div>
    <div class="tag">Price alerts for Solana creators. Watch the tokens you
    post about, get pinged when they move, and share the card — no charts,
    no jargon, no ten-tab dashboards.</div>
  </div>
  <button class="btn" id="checkBtn">🔔 Check prices now</button>
</header>

<section class="panel">
  <h2>👀 Your watchlist</h2>
  <p>Live USD prices from the CoinGecko API. “Since last ping” is measured
  from the price at your last alert (or when you added the token).</p>
  <div class="grid">{cards}</div>
</section>

<section class="panel">
  <h2>➕ Watch a token</h2>
  <p>Paste any Solana token mint address. PingMint first checks on Solana
  mainnet that it really is a token mint, then starts watching its price.</p>
  <form class="row" id="addForm">
    <input class="mint" name="mint" placeholder="Token mint address, e.g. DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263" required>
    <select name="alert_pct" aria-label="Alert threshold">
      <option value="3">Ping on ±3%</option>
      <option value="5" selected>Ping on ±5%</option>
      <option value="10">Ping on ±10%</option>
      <option value="25">Ping on ±25%</option>
    </select>
    <input class="small" name="handle" placeholder="@yourhandle (optional)">
    <button class="btn" type="submit">Watch it</button>
  </form>
</section>

<section class="panel">
  <h2>👛 Start from your wallet</h2>
  <p>Paste a Solana wallet address and PingMint adds its biggest holdings
  to your watchlist automatically. Read-only — no connection, no signing.</p>
  <form class="row" id="walletForm">
    <input class="mint" name="wallet" placeholder="Solana wallet address" required>
    <button class="btn secondary" type="submit">Import holdings</button>
  </form>
</section>

<section class="panel">
  <h2>🔔 Alert feed</h2>
  <p>Every ping comes with a 1200×675 share card and a copy-ready post.</p>
  {alert_rows}
</section>

<footer>{slot_text} · Prices &amp; token data by <b>CoinGecko API</b> ·
Mint verification via Solana mainnet RPC · Alerts are your own thresholds,
not financial advice. Your watchlist is stored locally in
<code>pingmint-data.json</code>.</footer>
</div><div id="toast"></div><script>{JS}</script></body></html>"""

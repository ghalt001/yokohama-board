from __future__ import annotations

import html
import json
import re
from datetime import date, datetime

WDJ = "月火水木金土日"

VENUE_ORDER = [
    "横浜アリーナ",
    "日産スタジアム",
    "横浜スタジアム",
    "横浜武道館",
    "横浜BUNTAI",
    "ぴあアリーナMM",
    "Kアリーナ横浜",
    "パシフィコ横浜",
    "Zepp Yokohama",
    "横浜赤レンガ倉庫",
]


def esc(s) -> str:
    return html.escape(s or "")


def fmt_day(d: date) -> str:
    return f"{d.month}/{d.day}({WDJ[d.weekday()]})"


ROKUYO = ["大安", "赤口", "先勝", "友引", "先負", "仏滅"]


def rokuyo(d: date) -> str | None:
    """六曜。旧暦の(月+日)を6で割った余りで決まる。計算できなければ None(表示しないだけで止めない)。"""
    try:
        from lunardate import LunarDate

        conv = getattr(LunarDate, "from_solar_date", None) or LunarDate.fromSolarDate
        l = conv(d.year, d.month, d.day)
        return ROKUYO[(l.month + l.day) % 6]
    except Exception:  # noqa: BLE001
        return None


def _mins(t: str) -> int:
    h, m = t.split(":")
    return int(h) * 60 + int(m)


def _hhmm(mins: int) -> str:
    mins %= 1440
    return f"{mins // 60:02d}:{mins % 60:02d}"


def est_end(e):
    """終演時刻。公式に載っていればそのまま、なければ開演から推定(推定は True)。"""
    if e.end:
        return e.end, False
    base = e.start or (_hhmm(_mins(e.open) + 60) if e.open else None)
    if not base:
        return None, True
    dur = 120  # コンサート・スポーツとも開演から2時間で見込む
    return _hhmm(_mins(base) + dur), True


def events_on(results, day):
    evs = [e for r in results for e in r.events if e.on(day)]
    evs.sort(key=lambda e: (e.start or e.open or "99:99", e.venue))
    return evs


def ships_on(results, day):
    out = []
    for r in results:
        for s in r.ships:
            d = s.describe_on(day)
            if d:
                out.append((s, d))
    out.sort(key=lambda x: x[0].sort_key(day))
    return out


def event_id(e) -> str:
    return f"{e.venue}|{e.title}"


def event_card(e) -> str:
    tbd = not (e.start or e.open)  # 時刻がまったく分からないものは、手入力できるようにする
    main = e.start or e.open or "終日/未定"
    end, est = est_end(e)
    bits = []
    if e.open:
        bits.append(f"開場 {e.open}")
    if e.start:
        bits.append(f"開演 {e.start}")
    if end:
        bits.append(f"<b>終演{'目安' if est else ''} {end}</b>")
    note = e.note
    if e.span_end and e.span_end != e.day:
        note = f"{fmt_day(e.day)}〜{fmt_day(e.span_end)} " + note
    title = esc(e.title)
    if e.url:
        title = f'<a href="{esc(e.url)}" target="_blank" rel="noopener">{title}</a>'
    key = e.start or e.open or "99:99"
    if tbd:
        time_html = f'<button type="button" class="time tbd" data-act="edit" title="タップして開始・終了時刻を入力">{esc(main)}</button>'
        editor = (
            '<div class="editor" hidden>'
            '<label>開始 <input type="time" class="in-s"></label> '
            '<label>終了 <input type="time" class="in-e"></label>'
            '<div class="btns"><button type="button" data-act="apply">反映</button>'
            '<button type="button" data-act="clear">クリア</button>'
            '<button type="button" data-act="close">閉じる</button></div>'
            '<div class="hint">この日だけ有効<span class="hint-local">・この端末だけに保存</span>。開始のみなら終了は目安(開演+2時間)で計算します。</div></div>'
        )
    else:
        time_html = f'<div class="time">{esc(main)}</div>'
        editor = ""
    attrs = f' data-key="{key}" data-venue="{esc(e.venue)}"'
    if tbd:
        attrs += f' data-id="{esc(event_id(e))}" data-tbd="1"'
    return (
        f'<li class="card"{attrs}>'
        f"{time_html}"
        '<div class="body">'
        f'<span class="venue">{esc(e.venue)}</span>'
        f'<div class="title">{title}</div>'
        f'<div class="sub">{" / ".join(bits)}</div>'
        + (f'<div class="note">{esc(note.strip())}</div>' if note.strip() else "")
        + "</div>"
        + editor
        + "</li>"
    )


def _ship_row(s, d) -> str:
    note = f" <small>{esc(s.note)}</small>" if s.note else ""
    return f"<li><span class='venue'>{esc(s.berth)}</span> <b>{esc(s.name)}</b>{note}<div class='sub'>{esc(d)}</div></li>"


def day_section(results, day) -> str:
    evs = events_on(results, day)
    ships = ships_on(results, day)
    out = [f"<section class='day' data-day='{day.isoformat()}'>"]

    # 終演・入港の時刻の近い順(タクシー需要の目安。入港時刻=人が動き出す時刻として並べる)
    ends = []
    for e in evs:
        end, est = est_end(e)
        if end:  # 開演が無くても、開場からの推定があればカードと同じく載せる
            ends.append((end, f"<li data-t=\"{end}\"><b>{end}</b>{'<small>推定</small>' if est else ''} {esc(e.venue)} — {esc(e.title)}</li>"))
    for s, _ in ships:
        if s.arrive_day == day and s.arrive_time:
            ends.append((s.arrive_time, f"<li class='shiprow' data-t=\"{s.arrive_time}\"><b>{s.arrive_time}</b><small>入港</small> 🚢 {esc(s.berth)} — {esc(s.name)}</li>"))
    ends.sort(key=lambda x: x[0])
    # 手入力の時刻を差し込めるよう、空でも枠は出しておく(空なら非表示)
    hid = "" if ends else " hidden"
    out.append(f"<div class='endsbox'{hid}><h3>終演・入港の目安(早い順)</h3><ul class='ends'>" + "".join(x[1] for x in ends) + "</ul></div>")

    # 客船(目安一覧の下、イベントの上)
    out.append("<h3>客船</h3>")
    if ships:
        out.append("<ul class='ships'>" + "".join(_ship_row(s, d) for s, d in ships) + "</ul>")
    else:
        out.append("<p class='empty'>入港・出港の予定なし</p>")

    out.append("<h3>イベント(開始順)</h3>")
    if evs:
        out.append("<ul class='cards'>" + "".join(event_card(e) for e in evs) + "</ul>")
    else:
        out.append("<p class='empty'>取得できたイベントはありません</p>")
    out.append("</section>")
    return "".join(out)


def status_chips(results, day) -> str:
    chips = []
    by_name = {r.name: r for r in results}
    names = [n for n in VENUE_ORDER if n in by_name]
    for n in names:
        r = by_name[n]
        link = f' <a href="{esc(r.url)}" target="_blank" rel="noopener">公式</a>'
        if r.manual:
            chips.append(f'<li class="chip warn">{esc(n)}: 自動取得未対応{link}</li>')
        elif r.error:
            chips.append(f'<li class="chip bad">{esc(n)}: ⚠取得失敗{link}</li>')
        else:
            cnt = sum(1 for e in r.events if e.on(day))
            if cnt:
                chips.append(f'<li class="chip ok">{esc(n)}: {cnt}件{link}</li>')
            elif r.warnings:
                chips.append(f'<li class="chip warn">{esc(n)}: ⚠要確認(取りこぼしの可能性){link}</li>')
            else:
                chips.append(f'<li class="chip none">{esc(n)}: なし{link}</li>')
    ship = by_name.get("客船入港")
    if ship:
        if ship.error:
            chips.append('<li class="chip bad">客船入港: ⚠取得失敗</li>')
        elif ship.warnings:
            chips.append('<li class="chip warn">客船入港: ⚠要確認</li>')
    return "<ul class='chips'>" + "".join(chips) + "</ul>"


CSS = """
:root{--bg:#f6f7f9;--fg:#1a1d21;--card:#fff;--line:#dde1e6;--mut:#667085;--acc:#0b5fff;--ok:#0a7d3b;--warn:#a15c00;--bad:#b42318}
@media (prefers-color-scheme:dark){:root{--bg:#101215;--fg:#e8eaed;--card:#1a1d22;--line:#2c3138;--mut:#9aa3ad;--acc:#6ea0ff;--ok:#4cc77a;--warn:#f0b24a;--bad:#ff7b72}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.5 system-ui,-apple-system,"Hiragino Sans","Yu Gothic",sans-serif}
main{max-width:760px;margin:0 auto;padding:16px}
h1{font-size:1.35rem;margin:.2em 0}h2{font-size:1.15rem;margin:1.6em 0 .4em;border-bottom:2px solid var(--line);padding-bottom:.2em}
h3{font-size:.95rem;color:var(--mut);margin:1.2em 0 .4em}
.meta{color:var(--mut);font-size:.85rem;margin:0}
ul{list-style:none;margin:0;padding:0}a{color:var(--acc)}
.cards .card{display:flex;flex-wrap:wrap;gap:12px;background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px 12px;margin-bottom:8px}
.time{min-width:64px;font-weight:700;font-size:1.1rem;font-variant-numeric:tabular-nums}
.body{flex:1;min-width:0}.venue{display:inline-block;font-size:.75rem;background:var(--line);border-radius:4px;padding:0 6px;margin-right:4px}
.title{font-weight:600;word-break:break-word}.sub{color:var(--mut);font-size:.85rem}.sub b{color:var(--fg)}.note{font-size:.8rem;color:var(--mut)}
.sync{margin-left:8px;font-size:.75rem}
.synced .hint-local{display:none}
.rokuyo{font-size:.7em;font-weight:400;color:var(--mut);margin-left:6px}
.ends li{padding:3px 0;border-bottom:1px dashed var(--line)}.ends small{color:var(--mut);margin:0 4px}
.ships li{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:8px 12px;margin-bottom:8px}
.empty{color:var(--mut);margin:.3em 0}
.chips{display:flex;flex-wrap:wrap;gap:6px}.chip{font-size:.8rem;border:1px solid var(--line);border-radius:999px;padding:2px 10px;background:var(--card)}
.chip.ok{border-color:var(--ok)}.chip.warn{border-color:var(--warn);color:var(--warn)}.chip.bad{border-color:var(--bad);color:var(--bad)}.chip.none{color:var(--mut)}
.alert{background:var(--card);border-left:4px solid var(--bad);padding:8px 12px;border-radius:6px;font-size:.85rem;margin:12px 0}
details{margin-top:1.5em}summary{cursor:pointer;font-weight:700;font-size:1.05rem}
button.time{font:inherit;font-weight:700;font-size:1.1rem;color:var(--acc);background:none;border:2px dashed var(--acc);border-radius:10px;padding:8px 8px;min-width:76px;min-height:48px;height:fit-content;cursor:pointer}
.card.manual button.time{border-style:solid;background:var(--line);color:var(--fg)}
.editor{flex:0 0 100%;margin-top:2px;padding:12px;border:1px solid var(--line);border-radius:10px;background:var(--bg)}
.editor label{display:block;margin:0 0 12px;font-size:1rem;font-weight:600}
.editor input{display:block;width:100%;margin-top:4px;min-height:52px;font:inherit;font-size:1.25rem;padding:8px 12px;background:var(--card);color:var(--fg);border:1px solid var(--line);border-radius:10px}
.editor .btns{display:flex;gap:10px;margin-top:4px}
.editor button{flex:1;min-height:52px;font:inherit;font-size:1.05rem;font-weight:600;white-space:nowrap;padding:8px 6px;border:1px solid var(--line);border-radius:10px;background:var(--card);color:var(--fg);cursor:pointer}
.editor button[data-act=apply]{flex:1.4;background:var(--acc);color:#fff;border-color:var(--acc)}
.hint{font-size:.8rem;color:var(--mut);margin-top:10px}.tag{font-size:.7rem;color:var(--warn);margin-left:6px}
[hidden]{display:none!important}
footer{margin-top:2em;color:var(--mut);font-size:.8rem}footer li{margin:2px 0}
"""


JS = """
(function(){
var KEY='board_times',CFG=window.BOARD_SYNC||null;
function load(){try{return JSON.parse(localStorage.getItem(KEY)||'{}')||{};}catch(e){return {};}}
function save(o){try{localStorage.setItem(KEY,JSON.stringify(o));}catch(e){}}
function mins(t){var a=t.split(':');return (+a[0])*60+(+a[1]);}
function hhmm(m){m=((m%1440)+1440)%1440;return ('0'+Math.floor(m/60)).slice(-2)+':'+('0'+(m%60)).slice(-2);}
var stEl=document.getElementById('sync');
function status(t){if(stEl)stEl.textContent=t;document.body.classList.toggle('synced',t==='同期: OK');}
function call(method,path,body){
  return fetch(CFG.url.replace(/\\/$/,'')+path,{method:method,headers:{'Authorization':'Bearer '+CFG.token,'Content-Type':'application/json'},body:body?JSON.stringify(body):undefined})
    .then(function(r){if(!r.ok)throw new Error('HTTP '+r.status);return r.json();});
}
function api(method,day,body){return call(method,'/times?day='+encodeURIComponent(day),body);}
/* 自動実行(Cloudflare)の状態: 失敗していたり、GitHubトークンの期限が近いときに警告を出す */
function health(){
  var box=document.getElementById('healthalert');if(!CFG||!box)return;
  call('GET','/status').then(function(j){
    var msg=[];
    if(j.lastDispatch&&j.lastDispatch.status!==204)msg.push('自動更新の起動に失敗しています(状態 '+j.lastDispatch.status+')。GitHubトークンの設定を確認してください。');
    if(j.tokenExpiry){
      var left=Math.ceil((Date.parse(j.tokenExpiry)-Date.now())/864e5);
      if(left<=14)msg.push(left>0?'自動更新用のGitHubトークンの期限が近づいています(あと'+left+'日)。作り直してください。':'自動更新用のGitHubトークンの期限が切れています。作り直してください。');
    }
    box.textContent=msg.join(' ');box.hidden=!msg.length;
  },function(){});
}
var secs=[].slice.call(document.querySelectorAll('section.day'));
var days={};secs.forEach(function(s){days[s.getAttribute('data-day')]=1;});
var store=load(),clean={};
Object.keys(store).forEach(function(d){if(days[d])clean[d]=store[d];});  /* 他の日の入力は破棄(その日限り) */
store=clean;save(store);
if(CFG){status('同期: 確認中…');health();}
secs.forEach(function(sec){
  var day=sec.getAttribute('data-day');
  var ul=sec.querySelector('ul.cards');
  var cards=[].slice.call(sec.querySelectorAll('li.card[data-tbd]'));
  if(!cards.length)return;
  var box=sec.querySelector('.endsbox'),ends=box.querySelector('ul.ends');
  var orig=new Map();
  cards.forEach(function(c){orig.set(c,{sub:c.querySelector('.sub').innerHTML,label:c.querySelector('button.time').textContent});});
  function render(){
    var mine=store[day]||{};
    [].slice.call(ends.querySelectorAll('li[data-dyn]')).forEach(function(li){li.remove();});
    cards.forEach(function(c){
      var id=c.getAttribute('data-id'),v=mine[id]||{},o=orig.get(c);
      var btn=c.querySelector('button.time'),sub=c.querySelector('.sub'),old=c.querySelector('.tag');
      if(old)old.remove();
      var s=v.s||'',e=v.e||'';
      if(!s&&!e){c.classList.remove('manual');btn.textContent=o.label;sub.innerHTML=o.sub;c.setAttribute('data-key','99:99');return;}
      c.classList.add('manual');
      var est=false,end=e;
      if(s&&!e){end=hhmm(mins(s)+120);est=true;}
      btn.textContent=s||o.label;
      sub.innerHTML='';
      var txt=[];if(s)txt.push('開演 '+s);
      sub.appendChild(document.createTextNode(txt.join(' / ')+(txt.length?' / ':'')));
      var b=document.createElement('b');b.textContent='終演'+(est?'目安':'')+' '+end;sub.appendChild(b);
      var tag=document.createElement('span');tag.className='tag';tag.textContent='手入力';c.querySelector('.venue').after(tag);
      c.setAttribute('data-key',s||'99:99');
      var li=document.createElement('li');li.setAttribute('data-dyn','1');li.setAttribute('data-t',end);
      var bb=document.createElement('b');bb.textContent=end;li.appendChild(bb);
      if(est){var sm=document.createElement('small');sm.textContent='推定';li.appendChild(sm);}
      li.appendChild(document.createTextNode(' '+c.getAttribute('data-venue')+' — '+c.querySelector('.title').textContent));
      var at=null,items=[].slice.call(ends.children);
      for(var i=0;i<items.length;i++){if(items[i].getAttribute('data-t')>end){at=items[i];break;}}
      ends.insertBefore(li,at);
    });
    box.hidden=!ends.children.length;
    var all=[].slice.call(ul.children);
    all.sort(function(a,b){var ka=a.getAttribute('data-key'),kb=b.getAttribute('data-key');if(ka!==kb)return ka<kb?-1:1;var va=a.getAttribute('data-venue'),vb=b.getAttribute('data-venue');return va<vb?-1:va>vb?1:0;});
    all.forEach(function(c){ul.appendChild(c);});
  }
  /* 端末間の同期: 新しい更新が勝つ。送れなかった分は次回の同期で再送する */
  function sync(){
    if(!CFG)return Promise.resolve();
    return api('GET',day).then(function(remote){
      var ri=remote.items||{},mine=store[day]=store[day]||{},changed=false,jobs=[];
      Object.keys(ri).forEach(function(id){
        if(!mine[id]||(ri[id].t||0)>(mine[id].t||0)){mine[id]=ri[id];changed=true;}
      });
      Object.keys(mine).forEach(function(id){
        if(!ri[id]||(mine[id].t||0)>(ri[id].t||0))jobs.push(api('PUT',day,{id:id,s:mine[id].s||'',e:mine[id].e||'',t:mine[id].t||0}));
      });
      if(changed){save(store);render();}
      return Promise.all(jobs);
    }).then(function(){status('同期: OK');},function(e){status('同期: できませんでした('+((e&&e.message)||'通信エラー')+'。この端末には保存済み)');});
  }
  sec.addEventListener('click',function(ev){
    var t=ev.target.closest('[data-act]');if(!t)return;
    var c=t.closest('li.card');if(!c)return;
    var ed=c.querySelector('.editor'),id=c.getAttribute('data-id'),act=t.getAttribute('data-act');
    if(act==='edit'){
      var v=(store[day]||{})[id]||{};
      c.querySelector('.in-s').value=v.s||'';c.querySelector('.in-e').value=v.e||'';
      ed.hidden=!ed.hidden;
    }else if(act==='close'){ed.hidden=true;}
    else if(act==='clear'||act==='apply'){
      var s=act==='apply'?c.querySelector('.in-s').value:'',e=act==='apply'?c.querySelector('.in-e').value:'';
      store[day]=store[day]||{};
      store[day][id]={s:s,e:e,t:Date.now()};  /* 空も記録(クリアも他の端末へ伝えるため) */
      save(store);ed.hidden=true;render();
      if(CFG)api('PUT',day,{id:id,s:s,e:e,t:store[day][id].t}).then(function(){status('同期: OK');},function(e){status('同期: できませんでした('+((e&&e.message)||'通信エラー')+'。この端末には保存済み)');});
    }
  });
  render();
  sync();
  document.addEventListener('visibilitychange',function(){if(!document.hidden)sync();});
});
if(CFG&&!secs.some(function(s){return s.querySelector('li.card[data-tbd]');}))status('');
})();
"""


# 表示の切り替え(必要になったら True にする)
SHOW_CHIPS = False      # 施設ごとの件数・公式リンクの一覧(下部のリンク集と重複するため非表示)
SHOW_TOMORROW = False   # 「明日」の折りたたみ表示


def render(results, now: datetime, targets: list[date], sync: dict | None = None, sync_problem: str | None = None) -> str:
    today = targets[0]
    problems = []
    for r in results:
        if r.error:
            problems.append(f"{r.name}: 取得に失敗しました({r.error})")
        for w in r.warnings:
            problems.append(f"{r.name}: {w}")

    if sync_problem:
        problems.append(sync_problem)
    parts = [
        "<!doctype html><html lang='ja'><head><meta charset='utf-8'>",
        "<meta name='viewport' content='width=device-width,initial-scale=1'>",
        "<meta name='robots' content='noindex,nofollow'><meta name='color-scheme' content='light dark'>",
        "<title>横浜 イベント・入港ボード</title>",
        f"<style>{CSS}</style></head><body><main>",
        f"<h1>横浜 イベント・入港ボード</h1>",
        f"<p class='meta'>{fmt_day(today)} 版 / 更新 {now:%H:%M} JST(毎朝自動更新)<span id='sync' class='sync'></span></p>",
        "<div class='alert' id='healthalert' hidden></div>",
    ]
    if problems:
        parts.append("<div class='alert'><b>取得できなかった/要確認の項目</b><ul>")
        parts += [f"<li>{esc(p)}</li>" for p in problems]
        parts.append("</ul></div>")

    rk = rokuyo(today)
    parts.append(f"<h2>今日 {fmt_day(today)}{' <small class=\'rokuyo\'>' + rk + '</small>' if rk else ''}</h2>")
    if SHOW_CHIPS:
        parts.append(status_chips(results, today))
    parts.append(day_section(results, today))

    if SHOW_TOMORROW and len(targets) > 1:
        t = targets[1]
        parts.append(f"<details><summary>明日 {fmt_day(t)}</summary>")
        if SHOW_CHIPS:
            parts.append(status_chips(results, t))
        parts.append(day_section(results, t))
        parts.append("</details>")

    parts.append("<footer><p>※公式サイトの情報を自動で集めたものです。時刻の変更・中止は各公式サイトで確認してください。「終演目安」と書かれたものは開演から2時間後の推定です。</p><ul>")
    for r in results:
        parts.append(f"<li><a href='{esc(r.url)}' target='_blank' rel='noopener'>{esc(r.name)}</a>")
        for n in r.notes:
            parts.append(f" — {esc(n)}")
        parts.append("</li>")
    parts.append("</ul></footer></main>")
    cfg = ""
    if sync and sync.get("url") and sync.get("token"):
        cfg = f"window.BOARD_SYNC={json.dumps({'url': sync['url'], 'token': sync['token']})};".replace("</", "<\\/")
    parts.append(f"<script>{cfg}{JS}</script></body></html>")
    return "".join(parts)

"""端末間同期のテスト: 実際の worker.mjs を手元で動かし、2つの「端末」(別のブラウザ環境)で確認。
node と playwright が無ければスキップ。実行: python tests/test_sync.py"""
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from datetime import date, datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from board.render import render  # noqa: E402
from test_ui import build  # noqa: E402,F401
from board.models import Event, Result  # noqa: E402

TOKEN = "t" * 40


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def page_html(day, port, token=TOKEN):
    r = Result("z", "Zepp Yokohama", "u")
    r.events = [Event("横浜武道館", "朝のイベント", day, start="10:00", end="12:00"), Event("パシフィコ横浜", "未定の学会", day)]
    now = datetime.combine(day, datetime.min.time(), tzinfo=timezone(timedelta(hours=9)))
    return render([r], now, [day, day + timedelta(days=1)], sync={"url": f"http://127.0.0.1:{port}", "token": token})


def titles(pg):
    return pg.eval_on_selector_all("ul.cards li.card .title", "els=>els.map(e=>e.textContent)")


def test_sync():
    if not shutil.which("node"):
        print("SKIP node なし")
        return
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("SKIP playwright なし")
        return
    port = free_port()
    srv = subprocess.Popen(["node", os.path.join(ROOT, "worker", "dev_server.mjs"), str(port), TOKEN], stdout=subprocess.PIPE, text=True)
    d = tempfile.mkdtemp()
    try:
        assert srv.stdout.readline().strip() == "ready"
        day = date(2026, 11, 28)
        f = os.path.join(d, "a.html")
        open(f, "w", encoding="utf-8").write(page_html(day, port))
        bad = os.path.join(d, "bad.html")
        open(bad, "w", encoding="utf-8").write(page_html(day, port, token="z" * 40))
        with sync_playwright() as p:
            b = p.chromium.launch()
            pc = b.new_context().new_page()  # 端末A
            ph = b.new_context().new_page()  # 端末B(保存領域が別)
            pc.goto("file://" + f)
            ph.goto("file://" + f)
            pc.wait_for_function("document.getElementById('sync').textContent.includes('OK')")
            assert titles(ph) == ["朝のイベント", "未定の学会"]
            pc.click("button.time.tbd")
            assert not pc.is_visible(".hint-local") and "この日だけ有効。開始のみなら" in pc.inner_text(".hint")
            pc.click("[data-act=close]")
            # Aで入力 → Bを開き直すと反映されている
            pc.click("button.time.tbd")
            pc.fill(".in-s", "08:00")
            pc.click("[data-act=apply]")
            pc.wait_for_function("document.getElementById('sync').textContent.includes('OK')")
            ph.reload()
            ph.wait_for_function("document.querySelector('li.card.manual')!==null", timeout=5000)
            assert titles(ph) == ["未定の学会", "朝のイベント"], titles(ph)
            assert "手入力" in ph.inner_text("li.card.manual")
            # Bで変更 → さらにAで新しい変更が勝つ(最後の更新が有効)
            ph.click("button.time.tbd")
            ph.fill(".in-s", "13:00")
            ph.click("[data-act=apply]")
            ph.wait_for_function("document.getElementById('sync').textContent.includes('OK')")
            time.sleep(0.05)
            pc.reload()
            pc.wait_for_function("document.querySelector('li.card.manual button.time').textContent==='13:00'", timeout=5000)
            # Bでクリア → Aにも伝わる
            ph.click("button.time.tbd")
            ph.click("[data-act=clear]")
            ph.wait_for_function("document.getElementById('sync').textContent.includes('OK')")
            pc.reload()
            pc.wait_for_function("document.querySelector('li.card.manual')===null", timeout=5000)
            assert titles(pc) == ["朝のイベント", "未定の学会"]
            # 自動実行の状態: 正常なら警告なし、トークン期限が近い/起動失敗なら警告が出る
            import json as _j

            def status_page(body):
                pg = b.new_context().new_page()
                pg.route("**/status", lambda route: route.fulfill(
                    status=200, content_type="application/json", headers={"Access-Control-Allow-Origin": "*"}, body=_j.dumps(body)))
                pg.goto("file://" + f)
                pg.wait_for_function("document.getElementById('sync').textContent.includes('OK')")
                time.sleep(0.3)
                return pg

            soon = (datetime.now(timezone.utc) + timedelta(days=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
            far = (datetime.now(timezone.utc) + timedelta(days=200)).strftime("%Y-%m-%dT%H:%M:%SZ")
            past = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
            ok = {"status": 204, "at": "x"}
            assert not status_page({"lastDispatch": ok, "tokenExpiry": far}).is_visible("#healthalert")
            t = status_page({"lastDispatch": ok, "tokenExpiry": soon}).inner_text("#healthalert")
            assert "期限が近づいています" in t and "あと5日" in t or "あと6日" in t, t
            assert "期限が切れています" in status_page({"lastDispatch": ok, "tokenExpiry": past}).inner_text("#healthalert")
            assert "起動に失敗" in status_page({"lastDispatch": {"status": 401, "at": "x"}, "tokenExpiry": far}).inner_text("#healthalert")
            # 合言葉(トークン)が違うページは同期できず、端末内の保存で動き続ける
            px = b.new_context().new_page()
            px.goto("file://" + bad)
            px.wait_for_function("document.getElementById('sync').textContent.includes('できませんでした')", timeout=5000)
            px.click("button.time.tbd")
            assert px.is_visible(".hint-local")  # 同期できていないときは従来の文言
            px.fill(".in-s", "09:00")
            px.click("[data-act=apply]")
            assert titles(px)[0] == "未定の学会"
            # 他の日付のデータは混ざらない
            r = px.request.get(f"http://127.0.0.1:{port}/times?day=2026-11-29", headers={"Authorization": "Bearer " + TOKEN})
            assert r.json() == {"items": {}}, r.text()
            assert px.request.get(f"http://127.0.0.1:{port}/times?day=2026-11-28").status == 401
            b.close()
    finally:
        srv.terminate()
        shutil.rmtree(d)


if __name__ == "__main__":
    test_sync()
    print("PASS test_sync")

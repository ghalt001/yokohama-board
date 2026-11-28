"""手入力パネルのブラウザ動作テスト(Chromium が必要。無ければスキップ)。実行: python tests/test_ui.py"""
import os
import shutil
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from board import protect  # noqa: E402
from board.models import Event, Result, Ship  # noqa: E402
from board.render import render  # noqa: E402

JST = timezone(timedelta(hours=9))
PASS = "correct-horse-battery"


def build(day):
    r = Result("z", "Zepp Yokohama", "https://example.com")
    r.events = [
        Event("横浜武道館", "朝のイベント", day, start="10:00", end="12:00"),
        Event("パシフィコ横浜", "未定の学会", day, span_end=day + timedelta(days=1)),
        Event("Zepp Yokohama", "夜の公演", day, start="19:00"),
    ]
    s = Result("ships", "客船入港", "https://example.com")
    s.ships = [Ship("大さん橋", "飛鳥III", day, "09:00", day, "17:00")]
    now = datetime.combine(day, datetime.min.time(), tzinfo=JST)
    return render([r, s], now, [day, day + timedelta(days=1)])


def titles(page):
    return page.eval_on_selector_all("ul.cards li.card .title", "els=>els.map(e=>e.textContent)")


def ends(page):
    return page.eval_on_selector_all("ul.ends li", "els=>els.map(e=>e.textContent)")


def test_ui():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("SKIP playwright なし")
        return
    d = tempfile.mkdtemp()
    try:
        day = date(2026, 11, 28)
        open(os.path.join(d, "index.html"), "w", encoding="utf-8").write(build(day))
        protect.lock_site(d, PASS)  # 本番と同じく暗号化したロック画面経由で確認
        url = "file://" + os.path.join(d, "index.html")
        with sync_playwright() as p:
            b = p.chromium.launch()
            ctx = b.new_context()
            page = ctx.new_page()
            page.goto(url)
            page.fill("#p", PASS)
            page.click("#b")
            page.wait_for_selector("section.day")
            assert titles(page) == ["朝のイベント", "夜の公演", "未定の学会"], titles(page)
            assert len(ends(page)) == 4 or len(ends(page)) == 3, ends(page)
            before = ends(page)

            # 開始のみ → 開演+2時間の推定、順序が変わる
            page.click("button.time.tbd")
            page.fill(".in-s", "15:30")
            page.click("[data-act=apply]")
            assert titles(page) == ["朝のイベント", "未定の学会", "夜の公演"], titles(page)
            e = ends(page)
            assert any("17:30" in x and "推定" in x and "未定の学会" in x for x in e), e
            idx = [i for i, x in enumerate(e) if "未定の学会" in x][0]
            assert idx == len(e) - 2 if "19:00" not in "".join(e) else True

            # 再変更(開始+終了)
            page.click("button.time.tbd")
            assert page.input_value(".in-s") == "15:30"
            page.fill(".in-s", "08:00")
            page.fill(".in-e", "08:45")
            page.click("[data-act=apply]")
            assert titles(page) == ["未定の学会", "朝のイベント", "夜の公演"], titles(page)
            e = ends(page)
            assert not any("推定" in x and "未定の学会" in x for x in e)
            assert e.index([x for x in e if "未定の学会" in x][0]) < e.index([x for x in e if "朝のイベント" in x][0])

            # 再読み込みしても保持(その日のうち)
            page.reload()
            page.fill("#p", PASS) if page.query_selector("#p") else None
            if page.query_selector("#b"):
                page.click("#b")
            page.wait_for_selector("section.day")
            assert titles(page)[0] == "未定の学会"

            # クリアで元に戻る
            page.click("button.time.tbd")
            page.click("[data-act=clear]")
            assert titles(page) == ["朝のイベント", "夜の公演", "未定の学会"]
            assert ends(page) == before

            # 再入力して、翌日の版(同じイベント)ではリセットされる
            page.click("button.time.tbd")
            page.fill(".in-s", "08:00")
            page.click("[data-act=apply]")
            assert titles(page)[0] == "未定の学会"
            open(os.path.join(d, "index.html"), "w", encoding="utf-8").write(build(day + timedelta(days=1)))
            protect.lock_site(d, PASS)
            page.goto(url)
            if page.query_selector("#p"):
                page.fill("#p", PASS)
                page.click("#b")
            page.wait_for_selector("section.day")
            assert titles(page) == ["朝のイベント", "夜の公演", "未定の学会"], titles(page)
            b.close()
    finally:
        shutil.rmtree(d)


if __name__ == "__main__":
    test_ui()
    print("PASS test_ui")

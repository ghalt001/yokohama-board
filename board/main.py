from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import asdict
from datetime import date, datetime, time, timedelta, timezone

from . import sources as S
from .models import Result
from .protect import PasscodeError, check_passcode, lock_site
from .render import render
from .util import Ctx, Fetcher

JST = timezone(timedelta(hours=9))

# (key, 表示名, 代表URL, 取得関数)
SOURCES = [
    ("ships", "客船入港", "https://www.city.yokohama.lg.jp/kanko-bunka/minato/kyakusen/nyuko/2026.html", S.ships),
    ("arena", "横浜アリーナ", "https://www.yokohama-arena.co.jp/event/", S.arena),
    ("nissan", "日産スタジアム", "https://www.nissan-stadium.jp/calendar/", S.nissan),
    ("hamasta", "横浜スタジアム", "https://www.yokohama-stadium.co.jp/events/", S.hamasta),
    ("budokan", "横浜武道館", "https://www.yokohama-budokan.com/event/", S.budokan),
    ("buntai", "横浜BUNTAI", "https://yokohama-buntai.jp/event/", S.buntai),
    ("pia", "ぴあアリーナMM", "https://pia-arena-mm.jp/event/index.html", S.pia),
    ("karena", "Kアリーナ横浜", "https://k-arena.com/schedule/", S.karena),
    ("pacifico", "パシフィコ横浜", "https://www.pacifico.co.jp/eventInfo", S.pacifico),
    ("zepp", "Zepp Yokohama", "https://www.zepp.co.jp/hall/yokohama/schedule/", S.zepp),
    ("akarenga", "横浜赤レンガ倉庫", "https://www.yokohama-akarenga.jp/event/", S.akarenga),
]


def _sync_config():
    """端末間同期の保存先(Cloudflare)。戻り値: (設定 or None, 問題の説明 or None)。
    どちらも未設定なら (None, None)。片方だけ・形式不正なら画面に警告を出す(黙って無効にしない)。"""
    url, token = os.environ.get("SYNC_URL", "").strip(), os.environ.get("SYNC_TOKEN", "").strip()
    if not url and not token:
        return None, None
    url = url.rstrip("/")
    if url.endswith("/times"):
        url = url[: -len("/times")]
    if not url.startswith("https://") or len(token) < 32:
        return None, "端末間同期の設定が正しくありません(SYNC_URL は https:// で始まるURL、SYNC_TOKEN は32文字以上)。同期なしで表示しています"
    return {"url": url, "token": token}, None


def run(out_dir: str, raw_dir: str | None, fetcher=None, now: datetime | None = None) -> list[Result]:
    now = now or datetime.now(JST)
    today = now.date()
    sync, sync_problem = _sync_config()
    ctx = Ctx(today=today, targets=[today, today + timedelta(days=1)], fetch=fetcher or Fetcher(raw_dir, relay=sync))
    results: list[Result] = []
    for key, name, url, fn in SOURCES:
        res = Result(key=key, name=name, url=url)
        try:
            fn(ctx, res)
        except Exception as e:  # 1か所の失敗で全体を止めない
            res.error = f"{type(e).__name__}: {e}"[:200]
            print(f"[NG] {name}: {res.error}", file=sys.stderr)
        else:
            print(f"[OK] {name}: events={len(res.events)} ships={len(res.ships)} warn={len(res.warnings)}")
        results.append(res)

    print("[OK] 端末間同期: " + ("有効" if sync else (sync_problem or "未設定(端末内の保存のみ)")))
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "index.html"), "w", encoding="utf-8") as f:
        f.write(render(results, now, ctx.targets, sync=sync, sync_problem=sync_problem))
    with open(os.path.join(out_dir, "data.json"), "w", encoding="utf-8") as f:
        json.dump([asdict(r) for r in results], f, ensure_ascii=False, indent=1, default=str)
    return results


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="site")
    ap.add_argument("--raw", default=None, help="取得した生HTMLの保存先(デバッグ用)")
    ap.add_argument(
        "--require-passcode",
        action="store_true",
        help="環境変数 BOARD_PASSCODE が無い/短い場合は公開せずに失敗する(本番用)",
    )
    ap.add_argument("--date", default=None, help="テスト用: この日付(YYYY-MM-DD)を「今日」として表示する")
    a = ap.parse_args()

    now = None
    if a.date:
        try:
            now = datetime.combine(date.fromisoformat(a.date), time(4, 0), tzinfo=JST)
        except ValueError:
            print(f"[STOP] --date は YYYY-MM-DD の形式で指定してください: {a.date!r}", file=sys.stderr)
            sys.exit(2)

    passcode = os.environ.get("BOARD_PASSCODE")
    if a.require_passcode or passcode:
        try:
            passcode = check_passcode(passcode)
        except PasscodeError as e:
            print(f"[STOP] {e}。保護なしでは公開しません。", file=sys.stderr)
            sys.exit(2)

    results = run(a.out, a.raw, now=now)
    if passcode:
        lock_site(a.out, passcode)
        print("[OK] ページをパスコードで暗号化しました")
    auto = [r for r in results if not r.manual]
    if auto and all(r.error for r in auto):
        sys.exit(1)  # 全滅したときだけ失敗扱い(GitHubからメールが届く)


if __name__ == "__main__":
    main()

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import time
from dataclasses import dataclass
from datetime import date
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import requests
from bs4 import BeautifulSoup

UA = "Mozilla/5.0 (compatible; yokohama-taxi-board/1.0; personal use)"

BROWSER_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ja,en-US;q=0.7,en;q=0.3",
}

TIME_PAT = r"(\d{1,2}\s*(?:[:：]|時)\s*\d{2})"


class FetchError(Exception):
    pass


def clean(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").replace("　", " ")).strip()


def lines_of(soup) -> list[str]:
    """ページ全体を1行ずつのテキストに分解する(HTML構造に依存しない解析用)。"""
    for t in soup(["script", "style", "noscript"]):
        t.decompose()
    out = []
    for ln in soup.get_text("\n").splitlines():
        ln = clean(ln)
        if ln:
            out.append(ln)
    return out


def dedupe_repeat(s: str) -> str:
    """「A A B」のように同じ語句が連続して重複しているものを1つにまとめる。"""
    toks = s.split(" ")
    changed = True
    while changed:
        changed = False
        n = len(toks)
        for k in range(1, n // 2 + 1):
            for i in range(0, n - 2 * k + 1):
                if toks[i : i + k] == toks[i + k : i + 2 * k]:
                    toks = toks[: i + k] + toks[i + 2 * k :]
                    changed = True
                    break
            if changed:
                break
    return " ".join(toks)


def norm_time(s: str | None) -> str | None:
    """「17:00」「17時」「10時30分」などを HH:MM にそろえる。読めなければ None。"""
    if not s:
        return None
    m = re.search(r"(\d{1,2})\s*[:：]\s*(\d{2})", s)
    if m:
        return f"{int(m.group(1)):02d}:{m.group(2)}"
    m = re.search(r"(\d{1,2})\s*時\s*(?:(\d{1,2})\s*分?)?", s)
    if m:
        return f"{int(m.group(1)):02d}:{int(m.group(2) or 0):02d}"
    return None


def infer_date(month: int, day: int, today: date) -> date:
    """年が書かれていない月日から、今日に最も近い年を選ぶ。"""
    cands = []
    for y in (today.year - 1, today.year, today.year + 1):
        try:
            cands.append(date(y, month, day))
        except ValueError:
            pass
    return min(cands, key=lambda x: abs((x - today).days))


_OPEN = r"(?:開場|OPEN|Open|open)\s*[:：/／]?\s*" + TIME_PAT
_START = r"(?<![付売場])(?:開演|開始|キックオフ|KICK\s*OFF|試合開始|START|Start|start)\s*[:：/／]?\s*" + TIME_PAT
_END = r"(?:終演|終了|END)\s*(?:予定)?\s*[:：/／]?\s*" + TIME_PAT


def times_from_text(text: str):
    def first(pat):
        m = re.search(pat, text)
        return norm_time(m.group(1)) if m else None

    return first(_OPEN), first(_START), first(_END)


@dataclass
class Ctx:
    today: date
    targets: list
    fetch: object
    detail_budget: int = 25

    @property
    def months(self):
        return sorted({(d.year, d.month) for d in self.targets})


def enrich(ctx: Ctx, event, tag: str) -> None:
    """一覧に時刻がない場合、詳細ページから開場・開演・終演を補う。"""
    if not event.url or ctx.detail_budget <= 0:
        return
    ctx.detail_budget -= 1
    try:
        soup = ctx.fetch.get_soup(event.url, tag)
    except FetchError:
        return
    o, s, e = times_from_text(" ".join(lines_of(soup)))
    event.open = event.open or o
    event.start = event.start or s
    event.end = event.end or e


# GitHub のIPを断るサイト。ここは直接取れなければ Cloudflare Worker(/proxy)に代行させ、
# それも駄目なら前回取得した控え(/cache)を「前回分」として使う
RELAY_HOSTS = ("www.yokohama-budokan.com",)


class Page:
    """取得したページ。stale_at があれば「前回取得分」(取得できなかった日の代わり)。"""

    def __init__(self, content: bytes, stale_at: float | None = None):
        self.status_code = 200
        self.content = content
        self.stale_at = stale_at

    @property
    def text(self) -> str:
        return self.content.decode("utf-8", errors="replace")


class Fetcher:
    def __init__(self, raw_dir: str | None = None, delay: float = 1.0, relay: dict | None = None):
        self.relay = relay  # {"url": WorkerのURL, "token": 合言葉}。None なら代行・控えは使わない
        self.stale: dict[str, float] = {}  # 前回分で代用したURL → 取得時刻(epoch秒)
        self.relayed: set[str] = set()  # Worker経由で取れたURL
        self.s = requests.Session()
        self.s.headers.update({"User-Agent": UA, "Accept-Language": "ja,en;q=0.5"})
        self.raw_dir = raw_dir
        self.delay = delay
        self._last = 0.0
        self._robots: dict[str, RobotFileParser] = {}
        if raw_dir:
            os.makedirs(raw_dir, exist_ok=True)

    def _allowed(self, url: str) -> bool:
        p = urlparse(url)
        base = f"{p.scheme}://{p.netloc}"
        rp = self._robots.get(base)
        if rp is None:
            rp = RobotFileParser()
            try:
                r = self.s.get(base + "/robots.txt", timeout=15)
                rp.parse(r.text.splitlines() if r.status_code == 200 else [])
            except requests.RequestException:
                rp.parse([])
            self._robots[base] = rp
        return rp.can_fetch(UA, url)


    def _relay_call(self, method: str, path: str, **kw):
        r = self.s.request(
            method, self.relay["url"] + path, timeout=40,
            headers={"Authorization": "Bearer " + self.relay["token"], **kw.pop("headers", {})}, **kw,
        )
        return r

    def _key(self, url: str) -> str:
        # tools/push_budokan.ps1 も同じ方法でキーを作る(URLのSHA1の先頭20文字)
        return "page-" + hashlib.sha1(url.encode()).hexdigest()[:20]

    def _request_relayed(self, url: str):
        """直接 → Worker代行 → 前回の控え の順に試す(RELAY_HOSTS 用)。"""
        try:
            r = self._request(url, attempts=2)
            page = Page(r.content)
        except FetchError as direct_err:
            page = None
            if not self.relay:
                print("[DIAG] Cloudflare代行は未設定です(SYNC_URL / SYNC_TOKEN)")
            if self.relay:
                try:
                    pr = self._relay_call("GET", "/proxy", params={"url": url})
                    if pr.status_code != 200:
                        print(f"[DIAG] /proxy -> {pr.status_code} {re.sub(chr(10), ' ', (pr.text or '')[:200])!r}")
                    if pr.status_code == 200 and pr.content:
                        page = Page(pr.content)
                        self.relayed.add(url)
                        print(f"[INFO] {url} は直接は取れず、Cloudflare経由で取得しました")
                except requests.RequestException as e:
                    print(f"[DIAG] /proxy 通信エラー: {str(e)[:120]}")
                if page is None:
                    try:
                        cr = self._relay_call("GET", "/cache", params={"key": self._key(url)})
                        if cr.status_code != 200:
                            print(f"[DIAG] /cache -> {cr.status_code}(前回分なし)")
                        if cr.status_code == 200:
                            j = cr.json()
                            raw = base64.b64decode(j["b64"]) if "b64" in j else j["html"].encode("utf-8")
                            page = Page(raw, stale_at=float(j["t"]))
                            self.stale[url] = float(j["t"])
                            print(f"[INFO] {url} は取得できず、前回取得分を使います")
                    except (requests.RequestException, ValueError, KeyError):
                        pass
            if page is None:
                raise direct_err
        if self.relay and page.stale_at is None and len(page.content) < 850_000:
            try:  # 取れたら控えを更新(失敗しても取得自体は成功扱い)
                self._relay_call(
                    "PUT", "/cache", params={"key": self._key(url)},
                    data=json.dumps({"b64": base64.b64encode(page.content).decode(), "t": time.time()}),
                    headers={"Content-Type": "application/json"},
                )
            except requests.RequestException:
                pass
        return page

    def _request(self, url: str, ok_404: bool = False, attempts: int = 4):
        """最大4回試す。失敗したら待ってから、2回目以降の403/429ははブラウザ相当のヘッダーで再試行。"""
        last: Exception | None = None
        for attempt in range(attempts):
            try:
                if attempt >= 1 and isinstance(last, FetchError) and str(last) in ("HTTP 403", "HTTP 429"):
                    r = self.s.get(url, timeout=30, headers={**BROWSER_HEADERS, "Referer": url.split("?")[0]})
                else:
                    r = self.s.get(url, timeout=30)
                self._last = time.time()
                if r.status_code == 200:
                    return r
                if r.status_code == 404 and ok_404:
                    return None
                last = FetchError(f"HTTP {r.status_code}")
                if r.status_code in (403, 429):
                    # 原因調べ用: 拒否した側の情報を実行ログに残す(本文は先頭だけ)
                    hd = {k: v for k, v in r.headers.items() if k.lower() in ("server", "via", "cf-ray", "x-cache", "x-amz-cf-id", "x-akamai-transform", "retry-after")}
                    body = re.sub(r"\s+", " ", r.text or "")[:200]
                    print(f"[DIAG] {url} -> {r.status_code} attempt={attempt + 1} headers={hd} body={body!r}")
            except requests.RequestException as e:
                last = FetchError(str(e)[:120])
            time.sleep(3 * (attempt + 1))
        raise last or FetchError("取得失敗")

    def get_text(self, url: str, tag: str, ext: str = "txt", robots: bool = True, ok_404: bool = False):
        """テキスト(JSON/ICSなど)を取得。ok_404=True のとき 404 は None を返す。"""
        if robots and not self._allowed(url):
            raise FetchError("robots.txt により取得が許可されていません")
        wait = self.delay - (time.time() - self._last)
        if wait > 0:
            time.sleep(wait)
        r = self._request(url, ok_404=ok_404)
        if r is None:
            return None
        if self.raw_dir:
            fn = re.sub(r"[^\w.-]", "_", tag) + "." + ext
            with open(os.path.join(self.raw_dir, fn), "wb") as f:
                f.write(r.content)
        r.encoding = "utf-8"
        return r.text

    def get_json(self, url: str, tag: str, ok_404: bool = False):
        t = self.get_text(url, tag, ext="json", ok_404=ok_404)
        if t is None:
            return None
        try:
            return json.loads(t)
        except ValueError as e:
            raise FetchError("JSONとして読めません") from e

    def get_soup(self, url: str, tag: str) -> BeautifulSoup:
        if not self._allowed(url):
            raise FetchError("robots.txt により取得が許可されていません")
        wait = self.delay - (time.time() - self._last)
        if wait > 0:
            time.sleep(wait)
        r = self._request_relayed(url) if urlparse(url).netloc in RELAY_HOSTS else self._request(url)
        if self.raw_dir:
            fn = re.sub(r"[^\w.-]", "_", tag) + ".html"
            with open(os.path.join(self.raw_dir, fn), "wb") as f:
                f.write(r.content)
        return BeautifulSoup(r.content, "lxml")

// 横浜ボード: 「終日/未定」の手入力時刻を端末間で共有するための小さな保存先(Cloudflare Workers + KV)。
// 設定: KV の紐づけ名 BOARD_KV / 秘密の変数 API_TOKEN(32文字以上のランダムな文字列)
// 毎朝の自動実行: Cron Trigger で scheduled() が動き、GitHub Actions を workflow_dispatch で起動する。
//   GitHub の「予約実行」は数時間遅れることがあるため、時刻どおりに動く Cloudflare から起動する。
//   秘密の変数 GH_TOKEN(このリポジトリの Actions 実行権限だけを持つ fine-grained トークン)を使う。
// 保存するのは「イベント名キー → 開始・終了時刻・更新時刻」だけ。日付ごとに保存し、3日で自動的に消える。

const ALLOWED_ORIGIN = "https://ghalt001.github.io"; // ページを置いているサイト(env.ALLOWED_ORIGIN があればそちらを優先)
const REPO = "ghalt001/yokohama-board"; // env.GH_REPO で上書き可
const WORKFLOW = "daily.yml"; // env.GH_WORKFLOW で上書き可
const REF = "main";
const TTL = 3 * 24 * 3600;
// 取得代行(/proxy): GitHub のIPを断るサイト向け。許可するのはここに書いたサイトだけ
const PROXY_HOSTS = ["www.yokohama-budokan.com"];
const CACHE_TTL = 21 * 24 * 3600; // 取得済みページの控え(/cache)。取得に失敗した日に「前回分」として使う
const CACHE_KEY = /^[a-z0-9_-]{1,64}$/;
const CACHE_MAX = 1200 * 1024;
const BROWSER_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36";
const TIME = /^(\d{2}:\d{2})?$/;
const DAY = /^\d{4}-\d{2}-\d{2}$/;

function cors(env) {
  return {
    "Access-Control-Allow-Origin": env.ALLOWED_ORIGIN || ALLOWED_ORIGIN,
    "Access-Control-Allow-Methods": "GET,PUT,OPTIONS",
    "Access-Control-Allow-Headers": "Authorization,Content-Type",
    "Access-Control-Max-Age": "86400",
    Vary: "Origin",
  };
}

function json(env, body, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", "Cache-Control": "no-store", ...cors(env) },
  });
}

// 文字列を一定時間で比較する(トークンの推測対策)
function same(a, b) {
  if (typeof a !== "string" || typeof b !== "string" || a.length !== b.length) return false;
  let d = 0;
  for (let i = 0; i < a.length; i++) d |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return d === 0;
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// GitHub の "2027-12-05 01:23:45 UTC" 形式を ISO にそろえる
function toIso(s) {
  const m = /^(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}:\d{2}) UTC$/.exec(s || "");
  return m ? `${m[1]}T${m[2]}Z` : null;
}

// GitHub Actions の daily.yml を今すぐ実行させる。結果とトークン期限を KV に記録(ボードの警告表示に使う)
async function dispatch(env, wait = 5000) {
  let status = -1; // -1: トークン未設定 / 0: 通信できず
  let expiry = null;
  if (env.GH_TOKEN) {
    const url = `https://api.github.com/repos/${env.GH_REPO || REPO}/actions/workflows/${env.GH_WORKFLOW || WORKFLOW}/dispatches`;
    for (let i = 0; i < 3; i++) {
      try {
        const r = await fetch(url, {
          method: "POST",
          headers: {
            Authorization: `Bearer ${env.GH_TOKEN}`,
            Accept: "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "yokohama-board-worker",
            "Content-Type": "application/json",
          },
          body: JSON.stringify({ ref: REF }),
        });
        status = r.status;
        expiry = toIso(r.headers.get("github-authentication-token-expiration")) || expiry;
      } catch {
        status = 0;
      }
      if (status !== 0 && status < 500) break; // 成功・設定ミスは再試行しない
      if (i < 2) await sleep(wait);
    }
  }
  const meta = (await env.BOARD_KV.get("meta", "json")) || {};
  meta.lastDispatch = { at: new Date().toISOString(), status };
  if (expiry) meta.tokenExpiry = expiry;
  await env.BOARD_KV.put("meta", JSON.stringify(meta));
  return status;
}

// 許可したサイトのページを、Cloudflare 側から取ってそのまま返す
async function proxy(env, request, url) {
  if (request.method !== "GET") return json(env, { error: "method not allowed" }, 405);
  let target;
  try {
    target = new URL(url.searchParams.get("url") || "");
  } catch {
    return json(env, { error: "bad url" }, 400);
  }
  if (target.protocol !== "https:" || !(env.PROXY_HOSTS ? env.PROXY_HOSTS.split(",") : PROXY_HOSTS).includes(target.hostname)) {
    return json(env, { error: "host not allowed" }, 403);
  }
  let r;
  try {
    r = await fetch(target.toString(), {
      headers: { "User-Agent": BROWSER_UA, "Accept-Language": "ja,en-US;q=0.7,en;q=0.3", Accept: "text/html,application/xhtml+xml,*/*;q=0.8" },
      redirect: "manual", // 他サイトへ飛ばされても追いかけない
    });
  } catch {
    return json(env, { error: "upstream unreachable" }, 502);
  }
  // colo: この Worker が動いたデータセンター(NRT/KIX なら日本)。取得失敗の切り分け用
  if (r.status !== 200) return json(env, { error: "upstream", status: r.status, colo: request.cf?.colo || null }, 502);
  const buf = await r.arrayBuffer();
  return new Response(buf, { status: 200, headers: { "Content-Type": r.headers.get("Content-Type") || "text/html", "Cache-Control": "no-store" } });
}

// 取得済みページの控え。GET=読み出し / PUT=保存(本文と取得時刻)
async function cache(env, request, url) {
  const key = url.searchParams.get("key") || "";
  if (!CACHE_KEY.test(key)) return json(env, { error: "bad key" }, 400);
  if (request.method === "GET") {
    const v = await env.BOARD_KV.get("page:" + key, "json");
    return v ? json(env, v) : json(env, { error: "none" }, 404);
  }
  if (request.method === "PUT") {
    const text = await request.text();
    if (text.length > CACHE_MAX) return json(env, { error: "too large" }, 413);
    let b;
    try {
      b = JSON.parse(text);
    } catch {
      return json(env, { error: "bad json" }, 400);
    }
    // 本文は b64(バイト列そのまま。文字コードを問わない)か html(文字列)のどちらか
    const body = b && (typeof b.b64 === "string" ? { b64: b.b64 } : typeof b.html === "string" ? { html: b.html } : null);
    if (!body || !Number.isFinite(b.t)) return json(env, { error: "bad item" }, 400);
    if (body.b64 !== undefined && !/^[A-Za-z0-9+/=]+$/.test(body.b64)) return json(env, { error: "bad item" }, 400);
    await env.BOARD_KV.put("page:" + key, JSON.stringify({ ...body, t: b.t }), { expirationTtl: CACHE_TTL });
    return json(env, { ok: true });
  }
  return json(env, { error: "method not allowed" }, 405);
}

export default {
  async fetch(request, env) {
    if (request.method === "OPTIONS") return new Response(null, { status: 204, headers: cors(env) });
    const url = new URL(request.url);
    if (!["/times", "/status", "/proxy", "/cache", "/dispatch"].includes(url.pathname)) return json(env, { error: "not found" }, 404);

    const token = (request.headers.get("Authorization") || "").replace(/^Bearer /, "");
    if (!env.API_TOKEN || env.API_TOKEN.length < 32 || !same(token, env.API_TOKEN)) {
      return json(env, { error: "unauthorized" }, 401);
    }
    if (url.pathname === "/status") {
      // 自動実行の状態(ボードの警告表示用)。トークンそのものは返さない
      if (request.method !== "GET") return json(env, { error: "method not allowed" }, 405);
      const meta = (await env.BOARD_KV.get("meta", "json")) || {};
      return json(env, { lastDispatch: meta.lastDispatch || null, tokenExpiry: meta.tokenExpiry || null });
    }
    if (url.pathname === "/dispatch") {
      // PC から控えを送ったあと、ボードをすぐ作り直させる
      if (request.method !== "POST") return json(env, { error: "method not allowed" }, 405);
      return json(env, { status: await dispatch(env) });
    }
    if (url.pathname === "/proxy") return proxy(env, request, url);
    if (url.pathname === "/cache") return cache(env, request, url);
    const day = url.searchParams.get("day") || "";
    if (!DAY.test(day)) return json(env, { error: "bad day" }, 400);
    const key = "day:" + day;
    const cur = (await env.BOARD_KV.get(key, "json")) || { items: {} };

    if (request.method === "GET") return json(env, cur);

    if (request.method === "PUT") {
      let b;
      try {
        b = await request.json();
      } catch {
        return json(env, { error: "bad json" }, 400);
      }
      const ok =
        b && typeof b.id === "string" && b.id.length > 0 && b.id.length <= 200 &&
        typeof b.s === "string" && TIME.test(b.s) && typeof b.e === "string" && TIME.test(b.e) &&
        Number.isFinite(b.t);
      if (!ok) return json(env, { error: "bad item" }, 400);
      const old = cur.items[b.id];
      if (!old || b.t > old.t) {
        if (!old && Object.keys(cur.items).length >= 300) return json(env, { error: "too many" }, 400);
        cur.items[b.id] = { s: b.s, e: b.e, t: b.t }; // 新しい更新が勝つ
        await env.BOARD_KV.put(key, JSON.stringify(cur), { expirationTtl: TTL });
      }
      return json(env, cur);
    }
    return json(env, { error: "method not allowed" }, 405);
  },
  async scheduled(event, env, ctx) {
    ctx.waitUntil(dispatch(env));
  },
};

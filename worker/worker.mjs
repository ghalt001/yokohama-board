// 横浜ボード: 「終日/未定」の手入力時刻を端末間で共有するための小さな保存先(Cloudflare Workers + KV)。
// 設定: KV の紐づけ名 BOARD_KV / 秘密の変数 API_TOKEN(32文字以上のランダムな文字列)
// 保存するのは「イベント名キー → 開始・終了時刻・更新時刻」だけ。日付ごとに保存し、3日で自動的に消える。

const ALLOWED_ORIGIN = "https://ghalt001.github.io"; // ページを置いているサイト(env.ALLOWED_ORIGIN があればそちらを優先)
const TTL = 3 * 24 * 3600;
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

export default {
  async fetch(request, env) {
    if (request.method === "OPTIONS") return new Response(null, { status: 204, headers: cors(env) });
    const url = new URL(request.url);
    if (url.pathname !== "/times") return json(env, { error: "not found" }, 404);

    const token = (request.headers.get("Authorization") || "").replace(/^Bearer /, "");
    if (!env.API_TOKEN || env.API_TOKEN.length < 32 || !same(token, env.API_TOKEN)) {
      return json(env, { error: "unauthorized" }, 401);
    }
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
};

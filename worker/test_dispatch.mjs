// worker.mjs の自動実行(scheduled)と /status の確認。実行: node worker/test_dispatch.mjs
import assert from "node:assert";
import worker from "./worker.mjs";

const mem = new Map();
const env = {
  API_TOKEN: "t".repeat(40),
  GH_TOKEN: "github_pat_dummy",
  BOARD_KV: {
    async get(k, type) { const v = mem.get(k); return v === undefined ? null : type === "json" ? JSON.parse(v) : v; },
    async put(k, v) { mem.set(k, v); },
  },
};
const calls = [];
let plan = [];
globalThis.fetch = async (url, init) => {
  calls.push({ url, init });
  const p = plan.shift() || { status: 204 };
  if (p.throw) throw new Error("net");
  return new Response(null, { status: p.status, headers: p.headers || {} });
};
const run = async () => {
  const pending = [];
  await worker.scheduled({}, env, { waitUntil: (p) => pending.push(p) });
  await Promise.all(pending);
};
const status = async (token = env.API_TOKEN) =>
  worker.fetch(new Request("https://w.example/status", { headers: { Authorization: "Bearer " + token } }), env);

// 1. 成功: 正しい宛先・認証・ref、トークン期限を記録
plan = [{ status: 204, headers: { "github-authentication-token-expiration": "2027-12-05 01:23:45 UTC" } }];
await run();
assert.equal(calls.length, 1);
assert.equal(calls[0].url, "https://api.github.com/repos/ghalt001/yokohama-board/actions/workflows/daily.yml/dispatches");
assert.equal(calls[0].init.method, "POST");
assert.equal(calls[0].init.headers.Authorization, "Bearer github_pat_dummy");
assert.equal(JSON.parse(calls[0].init.body).ref, "main");
let j = await (await status()).json();
assert.equal(j.lastDispatch.status, 204);
assert.equal(j.tokenExpiry, "2027-12-05T01:23:45Z");
assert.ok(!JSON.stringify(j).includes("github_pat"), "トークンを返さない");

// 2. 認証エラー(期限切れ等)は再試行せず、状態に記録
calls.length = 0;
plan = [{ status: 401 }];
await run();
assert.equal(calls.length, 1);
j = await (await status()).json();
assert.equal(j.lastDispatch.status, 401);
assert.equal(j.tokenExpiry, "2027-12-05T01:23:45Z", "前回の期限は保持");

// 3. 一時的な失敗(500/通信エラー)は再試行して成功
calls.length = 0;
plan = [{ status: 502 }, { throw: true }, { status: 204 }];
const realSleep = globalThis.setTimeout;
globalThis.setTimeout = (f) => realSleep(f, 0); // 待ち時間を短縮
await run();
globalThis.setTimeout = realSleep;
assert.equal(calls.length, 3);
assert.equal((await (await status()).json()).lastDispatch.status, 204);

// 4. トークン未設定は -1 として記録(送信しない)
calls.length = 0;
const env2 = { ...env, GH_TOKEN: undefined };
const pend = [];
await worker.scheduled({}, env2, { waitUntil: (p) => pend.push(p) });
await Promise.all(pend);
assert.equal(calls.length, 0);
assert.equal((await (await status()).json()).lastDispatch.status, -1);

// 5. /status は合言葉なしでは見られない
assert.equal((await status("wrong")).status, 401);

// 6. /proxy: 許可サイトだけ代行。認証必須・他サイト/他スキームは拒否・取得失敗は502
const auth = { Authorization: "Bearer " + env.API_TOKEN };
const px = (u, headers = auth) => worker.fetch(new Request("https://w.example/proxy?url=" + encodeURIComponent(u), { headers }), env);
calls.length = 0;
plan = [{ status: 200 }];
let r = await px("https://www.yokohama-budokan.com/event/?year=2026&month=12");
assert.equal(r.status, 200);
assert.equal(calls[0].url, "https://www.yokohama-budokan.com/event/?year=2026&month=12");
assert.equal((await px("https://www.yokohama-budokan.com/", {})).status, 401);
assert.equal((await px("https://evil.example/x")).status, 403);
assert.equal((await px("http://www.yokohama-budokan.com/x")).status, 403);
assert.equal((await px("https://api.github.com/user")).status, 403);
plan = [{ status: 403 }];
assert.equal((await px("https://www.yokohama-budokan.com/x")).status, 502);
plan = [{ throw: true }];
assert.equal((await px("https://www.yokohama-budokan.com/x")).status, 502);

// 7. /cache: 保存→読み出し。不正なキー・形式・大きすぎる本文は拒否
const cc = (key, method = "GET", body) =>
  worker.fetch(new Request("https://w.example/cache?key=" + key, { method, headers: auth, body }), env);
assert.equal((await cc("page-abc")).status, 404);
assert.equal((await cc("page-abc", "PUT", JSON.stringify({ html: "<p>x</p>", t: 123 }))).status, 200);
j = await (await cc("page-abc")).json();
assert.deepEqual(j, { html: "<p>x</p>", t: 123 });
assert.equal((await cc("../x")).status, 400);
assert.equal((await cc("page-abc", "PUT", "not json")).status, 400);
assert.equal((await cc("page-abc", "PUT", JSON.stringify({ html: 1, t: 1 }))).status, 400);
assert.equal((await cc("page-abc", "PUT", JSON.stringify({ html: "a".repeat(1300 * 1024), t: 1 }))).status, 413);
assert.equal((await worker.fetch(new Request("https://w.example/cache?key=page-abc"), env)).status, 401);

// 8. /cache は b64(バイト列そのまま)も保存でき、不正なb64は拒否
assert.equal((await cc("page-b", "PUT", JSON.stringify({ b64: "PHA+eDwvcD4=", t: 5 }))).status, 200);
assert.deepEqual(await (await cc("page-b")).json(), { b64: "PHA+eDwvcD4=", t: 5 });
assert.equal((await cc("page-b", "PUT", JSON.stringify({ b64: "<script>", t: 5 }))).status, 400);

// 9. /dispatch: 認証必須・POSTのみ。PCから控えを送ったあとの「ボード作り直し」依頼
calls.length = 0;
plan = [{ status: 204 }];
const dp = (method, headers = auth) => worker.fetch(new Request("https://w.example/dispatch", { method, headers }), env);
r = await dp("POST");
assert.equal(r.status, 200);
assert.equal((await r.json()).status, 204);
assert.equal(calls.length, 1);
assert.equal((await dp("GET")).status, 405);
assert.equal((await dp("POST", {})).status, 401);
console.log("PASS dispatch");

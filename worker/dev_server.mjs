// テスト用: worker.mjs を手元で動かす(KV はメモリ)。使い方: node worker/dev_server.mjs <port> <token>
import http from "node:http";
import worker from "./worker.mjs";

const [port, token] = [Number(process.argv[2] || 8787), process.argv[3] || "x".repeat(32)];
const mem = new Map();
const env = {
  API_TOKEN: token,
  ALLOWED_ORIGIN: "*",
  BOARD_KV: {
    async get(k, type) {
      const v = mem.get(k);
      return v === undefined ? null : type === "json" ? JSON.parse(v) : v;
    },
    async put(k, v) {
      mem.set(k, v);
    },
  },
};

http
  .createServer(async (req, res) => {
    const chunks = [];
    for await (const c of req) chunks.push(c);
    const body = chunks.length ? Buffer.concat(chunks) : undefined;
    const r = new Request(`http://localhost:${port}${req.url}`, { method: req.method, headers: req.headers, body: ["GET", "HEAD"].includes(req.method) ? undefined : body });
    const out = await worker.fetch(r, env);
    res.writeHead(out.status, Object.fromEntries(out.headers));
    res.end(Buffer.from(await out.arrayBuffer()));
  })
  .listen(port, () => console.log("ready"));

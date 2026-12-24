// Tahta's webhook: checks the signature and hands the wake to wake.sh.
import { spawn } from "node:child_process";
import { createPublicKey, verify } from "node:crypto";
import { createServer } from "node:http";

// One name, or several with commas.
const agents = process.env.WAKE_AGENT.split(",");
const key = createPublicKey({
  format: "jwk",
  key: { kty: "OKP", crv: "Ed25519", x: process.env.TAHTA_PUBLIC_KEY },
});
const seen = new Map(); // webhook-id -> when it came
let running = 0;

function check(headers, body) {
  const { "webhook-id": id, "webhook-timestamp": at, "webhook-signature": signature } = headers;
  if (!id || !signature?.startsWith("v1a,")) return null;
  if (!(Math.abs(Date.now() / 1000 - Number(at)) < 300)) return null;
  const signed = Buffer.from(`${id}.${at}.${body}`);
  if (!verify(null, signed, key, Buffer.from(signature.slice(4), "base64"))) return null;
  const { type, data } = JSON.parse(body);
  const name = data.agent.split("/")[0];
  if (type !== "agent.wake" || !agents.includes(name)) return null;
  if (!/^([A-Za-z0-9_][A-Za-z0-9_-]*)?$/.test(data.resume)) return null;
  return { id, ...data, name };
}

// 202 once the session runs; 503 if it cannot now, and Tahta tries again.
function wake({ id, name, resume, text }, answer) {
  for (const [old, at] of seen) if (Date.now() - at > 600_000) seen.delete(old);
  if (seen.has(id)) return answer(202);
  if (running >= 2) return answer(503);
  running += 1;
  seen.set(id, Date.now());
  const child = spawn("/opt/box/wake.sh", [resume, text, name], { stdio: ["ignore", "inherit", "inherit"] });
  const started = setTimeout(() => answer(202), 5000);
  child.on("error", () => child.emit("exit", 1));
  child.once("exit", (code) => {
    running -= 1;
    clearTimeout(started);
    console.log(`${id} ended with ${code}`);
    if (code !== 0) seen.delete(id);
    answer(code === 0 ? 202 : 503);
  });
}

createServer((request, response) => {
  const answer = (status) => response.headersSent || response.writeHead(status).end();
  if (request.method !== "POST" || request.url !== "/wake") return answer(404);
  let body = "";
  request.setEncoding("utf8").on("data", (part) => {
    body += part;
    if (body.length > 65536) request.destroy();
  });
  request.on("end", () => {
    let asked = null;
    try {
      asked = check(request.headers, body);
    } catch {}
    if (!asked) return answer(401);
    console.log(`${asked.id} for ${asked.agent}, resume "${asked.resume}"`);
    wake(asked, answer);
  });
}).listen(8787, () => console.log(`waiting for wakes of ${agents}`));

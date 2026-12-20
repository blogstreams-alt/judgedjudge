// judgedjudge.com Worker: serves the site from R2.
// Pages and assets come from the SITE bucket; files under chain/ come from the DATA bucket.

const NOT_FOUND = `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Not found \xB7 judgedjudge.com</title><link rel="stylesheet" href="/style.css"></head><body><main class="wrap" style="padding:4rem 1rem"><h1>Page not found</h1><p><a href="/">Go to the home page</a></p></main></body></html>`;

export default {
  async fetch(req, env, ctx) {
    const url = new URL(req.url);
    if (url.hostname.startsWith("www.")) {
      url.hostname = url.hostname.slice(4);
      return Response.redirect(url.toString(), 301);
    }
    if (req.method !== "GET" && req.method !== "HEAD") {
      return new Response("Method not allowed", { status: 405, headers: { allow: "GET, HEAD" } });
    }
    const cache = caches.default;
    const hit = await cache.match(req);
    if (hit) return hit;
    let key;
    try {
      key = decodeURIComponent(url.pathname).replace(/^\/+/, "");
    } catch {
      key = "";
    }
    if (key === "" || key.endsWith("/")) key += "index.html";
    const bucket = key.startsWith("chain/") ? env.DATA : env.SITE;
    let obj = await bucket.get(key);
    if (!obj && bucket === env.SITE && !/\.[a-z0-9]+$/i.test(key)) obj = await env.SITE.get(key = key + ".html");
    if (!obj) {
      return new Response(NOT_FOUND, { status: 404, headers: { "content-type": "text/html; charset=utf-8" } });
    }
    const headers = new Headers();
    obj.writeHttpMetadata(headers);
    headers.set("etag", obj.httpEtag);
    if (key.startsWith("chain/") && !headers.get("content-type")) headers.set("content-type", "application/octet-stream");
    headers.set("cache-control", key.endsWith(".html") || key === "chain/head.json" ? "public, max-age=300" : "public, max-age=3600");
    headers.set("x-content-type-options", "nosniff");
    headers.set("referrer-policy", "strict-origin-when-cross-origin");
    const res = new Response(req.method === "HEAD" ? null : obj.body, { headers });
    if (req.method === "GET") ctx.waitUntil(cache.put(req, res.clone()));
    return res;
  }
};

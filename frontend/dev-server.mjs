import { createReadStream, existsSync } from "node:fs";
import { stat } from "node:fs/promises";
import { createServer } from "node:http";
import { extname, join, normalize, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = fileURLToPath(new URL(".", import.meta.url));
const FRONTEND_DIR = resolve(__dirname);
const PORT = Number(process.env.FRONTEND_PORT || 5173);
const BACKEND_ORIGIN = process.env.BACKEND_ORIGIN || "http://127.0.0.1:3000";

const contentTypes = new Map([
  [".html", "text/html; charset=utf-8"],
  [".css", "text/css; charset=utf-8"],
  [".js", "text/javascript; charset=utf-8"],
  [".json", "application/json; charset=utf-8"],
  [".jpeg", "image/jpeg"],
  [".jpg", "image/jpeg"],
  [".png", "image/png"],
  [".webp", "image/webp"],
  [".svg", "image/svg+xml"],
]);

function send(res, statusCode, body, headers = {}) {
  res.writeHead(statusCode, headers);
  res.end(body);
}

function frontendPath(urlPath) {
  const cleanPath = decodeURIComponent(urlPath.split("?")[0]);
  const routeMap = new Map([
    ["/", "index.html"],
    ["/login", "login.html"],
    ["/user.html", "index.html"],
  ]);
  const relativePath = routeMap.get(cleanPath) || cleanPath.replace(/^\/+/, "");
  const targetPath = resolve(FRONTEND_DIR, normalize(relativePath));
  return targetPath.startsWith(FRONTEND_DIR) ? targetPath : null;
}

async function serveStatic(req, res) {
  const targetPath = frontendPath(req.url || "/");
  if (!targetPath || !existsSync(targetPath)) {
    send(res, 404, "Not found", { "content-type": "text/plain; charset=utf-8" });
    return;
  }

  const fileStat = await stat(targetPath);
  if (!fileStat.isFile()) {
    send(res, 404, "Not found", { "content-type": "text/plain; charset=utf-8" });
    return;
  }

  res.writeHead(200, {
    "content-length": fileStat.size,
    "content-type": contentTypes.get(extname(targetPath).toLowerCase()) || "application/octet-stream",
  });
  createReadStream(targetPath).pipe(res);
}

function proxyToBackend(req, res) {
  const targetUrl = new URL(req.url || "/", BACKEND_ORIGIN);
  const headers = { ...req.headers, host: targetUrl.host };

  const proxyReq = fetch(targetUrl, {
    method: req.method,
    headers,
    body: ["GET", "HEAD"].includes(req.method || "GET") ? undefined : req,
    duplex: "half",
    redirect: "manual",
  });

  proxyReq
    .then(async (proxyRes) => {
      const responseHeaders = Object.fromEntries(proxyRes.headers.entries());
      res.writeHead(proxyRes.status, responseHeaders);
      if (proxyRes.body) {
        for await (const chunk of proxyRes.body) {
          res.write(chunk);
        }
      }
      res.end();
    })
    .catch((error) => {
      send(res, 502, `Backend unavailable: ${error.message}`, {
        "content-type": "text/plain; charset=utf-8",
      });
    });
}

createServer((req, res) => {
  const urlPath = req.url || "/";
  if (urlPath.startsWith("/api/") || urlPath.startsWith("/uploads/")) {
    proxyToBackend(req, res);
    return;
  }
  serveStatic(req, res).catch((error) => {
    send(res, 500, error.message, { "content-type": "text/plain; charset=utf-8" });
  });
}).listen(PORT, "127.0.0.1", () => {
  console.log(`Frontend: http://127.0.0.1:${PORT}`);
  console.log(`Backend proxy: ${BACKEND_ORIGIN}`);
});

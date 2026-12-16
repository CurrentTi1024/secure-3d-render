/** Build the original editor with isolated React 18 dependencies and embed it in React 17.
 * Only a loopback API on a disposable LOCAL_DEMO database may be used.
 */
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { createServer } from "node:http";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { writeFileSync } from "node:fs";
const root = fileURLToPath(new URL("../", import.meta.url));
const frontend = path.resolve(root, "../secure-3d-render-frontend");
const local = process.env.WORKSHOP_HOST_DEPS || path.join(root, ".local");
const require = createRequire(path.join(frontend, "package.json"));
const { build } = require("esbuild");
const { chromium } = require("playwright-core");
const api = Number(process.env.DEMO_API_PORT);
assert(
  process.env.LOCAL_DEMO === "1" &&
    Number.isInteger(api) &&
    api > 1024 &&
    api < 65536,
);
const deps = path.join(local, "react18", "node_modules");
const types = path.join(deps, "@types");
writeFileSync(
  path.join(local, "tsconfig18.json"),
  JSON.stringify({
    extends: path.join(frontend, "tsconfig.json"),
    compilerOptions: {
      typeRoots: [types],
      paths: {
        react: [path.join(types, "react")],
        "react/*": [path.join(types, "react", "*")],
        "react-dom/*": [path.join(types, "react-dom", "*")],
      },
    },
    files: ["src.tsx", "Generate.tsx", "handles.ts"].map((n) =>
      path.join(frontend, n),
    ),
    include: [],
  }),
);
const ts = require("typescript");
const config = ts.getParsedCommandLineOfConfigFile(
  path.join(local, "tsconfig18.json"),
  {},
  ts.sys,
);
const program = ts.createProgram(config.fileNames, config.options);
const errors = ts.getPreEmitDiagnostics(program);
if (errors.length)
  throw Error(ts.formatDiagnosticsWithColorAndContext(errors, ts.sys));
const shared = {
  bundle: true,
  write: false,
  platform: "browser",
  define: { "process.env.NODE_ENV": '"production"' },
};
const editor = await build({
  ...shared,
  absWorkingDir: frontend,
  jsx: "automatic",
  alias: {
    react: path.join(deps, "react"),
    "react-dom": path.join(deps, "react-dom"),
  },
  stdin: {
    contents:
      'import React from "react";import "./src.tsx";document.body.dataset.react=React.version',
    resolveDir: frontend,
  },
  outfile: "editor.js",
  metafile: true,
});
assert(
  !Object.keys(editor.metafile.inputs).some((k) =>
    /^node_modules\/react(-dom)?\//.test(k),
  ),
);
const host = await build({
  ...shared,
  stdin: {
    resolveDir: path.join(local, "host17"),
    contents:
      'import R from "react";import D from "react-dom";function Site(){const [i,set]=R.useState(0);return R.createElement("div",{},R.createElement("button",{onClick:()=>set(i+1)},R.version+" / "+i),R.createElement("iframe",{src:"/studio/",style:{width:"100%",height:"92vh",border:0}}))}D.render(R.createElement(Site),document.getElementById("root"))',
  },
});
const pages = new Map([
  [
    "/",
    '<meta charset="utf-8"><div id="root"></div><script src="/host.js"></script>',
  ],
  ["/host.js", host.outputFiles[0].contents],
  [
    "/studio/",
    '<meta charset="utf-8"><link rel="stylesheet" href="editor.css"><body style="margin:0"><div id="root"></div><script src="editor.js"></script>',
  ],
  ...editor.outputFiles.map((o) => [
    "/studio/" + path.basename(o.path),
    o.contents,
  ]),
]);
const server = createServer(async (req, res) => {
  try {
    if (req.url.startsWith("/api/")) {
      const data = [];
      for await (const chunk of req) data.push(chunk);
      const result = await fetch("http://127.0.0.1:" + api + req.url, {
        method: req.method,
        redirect: "error",
        headers: {
          "X-Workshop": req.headers["x-workshop"] || "",
          "Content-Type": req.headers["content-type"] || "application/json",
          "Sec-Fetch-Site": req.headers["sec-fetch-site"] || "none",
        },
        body: data.length ? Buffer.concat(data) : undefined,
      });
      res.writeHead(result.status, {
        "content-type": result.headers.get("content-type"),
        "cache-control": result.headers.get("cache-control") || "",
      });
      res.end(Buffer.from(await result.arrayBuffer()));
      return;
    }
    if (!pages.has(req.url)) {
      res.writeHead(404);
      res.end();
      return;
    }
    res.setHeader(
      "content-type",
      req.url.endsWith(".js")
        ? "text/javascript"
        : req.url.endsWith(".css")
          ? "text/css"
          : "text/html",
    );
    res.end(pages.get(req.url));
  } catch {
    res.writeHead(502);
    res.end();
  }
});
const browser = await chromium.launch({
  channel: "chrome",
  headless: true,
  args: ["--disable-crashpad-for-testing", "--disable-webgl"],
});
try {
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const page = await browser.newPage({
    viewport: { width: 1440, height: 960 },
  });
  page.setDefaultTimeout(12000);
  const failures = [],
    events = [];
  page.on("pageerror", (e) => failures.push(String(e)));
  page.on("response", (r) => {
    const u = new URL(r.url());
    if (!u.pathname.startsWith("/api/")) return;
    events.push(u.pathname);
    if (
      !r.ok() ||
      !["image/png", "application/json"].includes(
        r.headers()["content-type"]?.split(";")[0],
      ) ||
      !r.headers()["cache-control"]?.includes("no-store")
    )
      failures.push(u.pathname);
  });
  await page.goto("http://127.0.0.1:" + server.address().port);
  const frame = page.frameLocator("iframe");
  await frame.locator(".workshop").waitFor();
  assert.equal(
    await frame.locator("body").getAttribute("data-react"),
    "18.3.1",
  );
  await page.getByText("17.0.2 / 0").click();
  await frame.getByText("加载本机演示模型").click();
  await frame.locator(".card img").first().waitFor();
  await frame.getByText("新建组装", { exact: true }).first().click();
  await frame.getByText("Robot A", { exact: true }).click();
  await frame.getByRole("button", { name: "添加到组装" }).click();
  await frame.getByText(/尺寸锁定/).waitFor();
  const surface = frame.locator(".surface");
  await surface.waitFor();
  const box = await surface.boundingBox();
  const x = box.x + box.width / 2,
    y = box.y + box.height / 2;
  const input = frame.locator(".axes input").first();
  const before = await input.inputValue();
  await page.mouse.move(x, y);
  await page.mouse.down({ button: "right" });
  const count = events.length;
  await page.mouse.move(x + 33, y - 15, { steps: 12 });
  assert.equal(events.length, count);
  const rendered = () =>
    page.waitForResponse((r) => r.url().endsWith("/drafts/frame"));
  await Promise.all([rendered(), page.mouse.up({ button: "right" })]);
  assert.notEqual(await input.inputValue(), before);
  await Promise.all([rendered(), frame.locator('[title="撤销"]').click()]);
  assert.equal(await input.inputValue(), before);
  await page.getByText("17.0.2 / 1").click();
  await page.getByText("17.0.2 / 2").waitFor();
  assert.equal(await input.inputValue(), before);
  assert.deepEqual(failures, []);
  console.log(
    "PASS React 17 host + React 18 editor, lock, right drag, undo, no-store JSON/PNG",
    events.length,
  );
} finally {
  await browser.close();
  server.close();
}

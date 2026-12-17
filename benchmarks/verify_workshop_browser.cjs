
"use strict";
const assert = require("node:assert/strict");
const { chromium } = require(require.resolve("playwright-core", { paths: [process.cwd()] }));
const origin = process.argv[2];
if (!/^http:\/\/127\.0\.0\.1:\d+$/.test(origin)) throw new Error("Loopback only.");

async function verify(channel) {
  const browser = await chromium.launch({
    channel, headless: true, args: ["--disable-webgl", "--disable-webgl2"],
  });
  try {
    const context = await browser.newContext({ viewport: { width: 1440, height: 920 } });
    const page = await context.newPage();
    const images = [];
    const leaks = [];
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    page.on("download", file => leaks.push(file.suggestedFilename()));
    page.on("response", response => {
      const dest = new URL(response.url());
      if (dest.origin !== origin) { leaks.push(dest.origin); return; }
      if (!dest.pathname.startsWith("/api/")) return;
      const ct = response.headers()["content-type"] || "";
      if (/\.(glb|gltf|urdf|zip)$/i.test(dest.pathname) ||
          !/^(application\/json|image\/png)(?:;|$)/i.test(ct)) leaks.push(dest.pathname + " " + ct);
      if (/^image\/png/i.test(ct)) images.push(dest.pathname);
    });
    await page.goto(origin, { waitUntil: "domcontentloaded" });
    const nav = page.getByRole("navigation", { name: "主菜单" });
    await nav.getByRole("button", { name: "我的模型", exact: true }).click();
    await page.getByRole("button", { name: /组装模型/ }).click();
    const assembly = page.locator("article.card").filter({
      has: page.getByRole("heading", { name: "V2 stockroom assembly", exact: true }),
    });
    await assembly.getByRole("button", { name: "编辑组装", exact: true }).click();
    const machine = page.locator("#studio-tree").getByRole("button", { name: "Machine", exact: true });
    await machine.click();
    const axis = page.getByRole("heading", { name: "旋转 · °", exact: true })
      .locator("..").getByRole("spinbutton", { name: "Y", exact: true });
    const rotated = page.waitForResponse(response => {
      if (!response.url().endsWith("/api/drafts/frame") || response.request().method() !== "POST") return false;
      const data = response.request().postDataJSON();
      return data?.scene?.instances?.find(item => item.id === "machine")?.rotationDeg?.[1] === 27;
    });
    await axis.fill("27");
    await axis.press("Enter");
    const response = await rotated;
    const frame = await response.json();
    assert.equal(frame.code, 0);
    assert.ok(Buffer.from(frame.data.image, "base64").subarray(0, 8).equals(Buffer.from([137,80,78,71,13,10,26,10])));
    // The frame PNG is delivered inside the JSON envelope; thumbnails may be cancelled on navigation.
    await page.locator(".surface img").first().waitFor({ state: "attached" });
    page.once("dialog", dialog => dialog.accept());
    await page.getByRole("button", { name: "返回", exact: true }).click();
    await nav.getByRole("button", { name: "Text to CAD", exact: true }).click();
    const taskName = "Synthetic browser rig " + channel;
    await page.getByLabel("模型名称", { exact: true }).fill(taskName);
    await page.getByLabel("模型描述", { exact: true }).fill("Synthetic articulated robot for browser acceptance.");
    const submits = [];
    let accepted;
    await page.route("**/api/generate", async route => {
      submits.push(route.request().postDataJSON().requestId);
      if (submits.length === 1) {
        const received = await route.fetch();
        accepted = await received.json();
        await route.abort("failed");
      } else {
        await route.continue();
      }
    });
    const submit = page.getByRole("button", { name: "确认生成", exact: true });
    await submit.click();
    await page.getByRole("alert").filter({ hasText: /.+/ }).first().waitFor();
    const replay = page.waitForResponse(r => r.url().endsWith("/api/generate"));
    await submit.click();
    const retried = await (await replay).json();
    assert.equal(accepted.code, 0, JSON.stringify(accepted));
    assert.equal(retried.code, 0, JSON.stringify(retried));
    assert.equal(retried.data.id, accepted.data.id);
    assert.equal(submits.length, 2);
    assert.match(submits[0], /^[a-f0-9]{32}$/);
    assert.equal(submits[0], submits[1]);
    await nav.getByRole("button", { name: "任务中心", exact: true }).click();
    const task = page.getByRole("row").filter({ hasText: taskName });
    await task.getByRole("button", { name: /更新进度|查看结果/ }).first().waitFor();
    const refresh = task.getByRole("button", { name: "更新进度", exact: true });
    const result = task.getByRole("button", { name: "查看结果", exact: true });
    for (let i = 0; i < 12 && !(await result.isVisible()); i++) {
      if (!(await refresh.isVisible())) break;
      const sync = page.waitForResponse(r => r.url().endsWith("/sync"));
      await refresh.click();
      const updated = await (await sync).json();
      assert.equal(updated.code, 0, JSON.stringify(updated));
      await new Promise(resolve => setTimeout(resolve, 600));
    }
    assert.ok(await result.isVisible(), await task.innerText());
    await result.click();
    const views = page.getByRole("group", { name: "六向预览", exact: true });
    assert.equal(await views.getByRole("button").count(), 6);
    await page.waitForFunction(() => { const i = document.querySelector(".preview-surface img"); return i?.complete && i.naturalWidth > 0; });
    for (const [label, key] of [["背面","back"],["左侧","left"],["右侧","right"],["顶部","top"],["底部","bottom"]]) {
      const png = page.waitForResponse(r => r.url().endsWith("/preview/" + key));
      await views.getByRole("button", { name: label, exact: true }).click();
      const viewed = await png;
      assert.equal(viewed.status(), 200);
      assert.match(viewed.headers()["content-type"], /^image\/png/);
    }
    const saved = page.waitForResponse(r => r.url().endsWith("/decide"));
    await page.getByRole("button", { name: "仅保存", exact: true }).click();
    const receipt = await (await saved).json();
    assert.equal(receipt.code, 0, JSON.stringify(receipt));
    assert.ok(receipt.data.assetId);
    await views.waitFor({ state: "hidden" });
    await page.getByText("结果已保存到我的模型。", { exact: true }).waitFor();
    assert.equal(new Set(images.filter(p => /\/api\/jobs\/[^/]+\/preview\//.test(p))).size, 6);
    assert.deepEqual(leaks, []);
    assert.deepEqual(errors, []);
    console.log(channel + " gateway browser: opened a persisted draft, rotated in VTK, created a synthetic rig, saved six-view PNG result; no geometry downloads.");
  } finally { await browser.close(); }
}

(async () => { for (const channel of ["chrome", "msedge"]) await verify(channel); })().catch(error => { console.error(error); process.exitCode = 1; });

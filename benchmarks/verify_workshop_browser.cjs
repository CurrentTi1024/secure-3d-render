
"use strict";
const assert = require("node:assert/strict");
const { chromium } = require(require.resolve("playwright-core", { paths: [process.cwd()] }));
const origin = process.argv[2];
if (!/^http:\/\/127\.0\.0\.1:\d+$/.test(origin)) throw new Error("Loopback only.");

async function verify(channel) {
  const browser = await chromium.launch({
    ...(process.env.WORKSHOP_CHROMIUM ? { executablePath: process.env.WORKSHOP_CHROMIUM } : { channel }), headless: true, args: ["--disable-webgl", "--disable-webgl2"],
  });
  try {
    const context = await browser.newContext({ viewport: { width: 1440, height: 920 } });
    const page = await context.newPage();
    const images = [];
    const leaks = [];
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    page.on("download", file => leaks.push(file.suggestedFilename()));
    page.on("request", request => {
      const dest = new URL(request.url());
      if (dest.origin === origin && dest.pathname.startsWith("/api/") &&
          (request.method() !== "POST" || dest.search ||
           !/^\/api\/[a-z-]+\/v1\/[a-z-]+$/.test(dest.pathname))) {
        leaks.push(request.method() + " " + dest.pathname + dest.search);
      }
    });
    page.on("response", response => {
      const dest = new URL(response.url());
      if (dest.origin !== origin) { leaks.push(dest.origin); return; }
      if (!dest.pathname.startsWith("/api/")) return;
      const ct = response.headers()["content-type"] || "";
      if (/\.(glb|gltf|urdf|zip)$/i.test(dest.pathname) ||
          !/^(application\/json|image\/png)(?:;|$)/i.test(ct)) leaks.push(dest.pathname + " " + ct);
      if (/^image\/png/i.test(ct)) images.push({ path: dest.pathname, body: response.request().postDataJSON() });
    });
    await page.clock.install();
    await page.goto(origin, { waitUntil: "domcontentloaded" });
    const demoLink = page.getByRole("link", { name: /播放操作示範/ });
    const demoHref = await demoLink.getAttribute("href");
    assert.ok(demoHref);
    const demo = await context.newPage();
    const demoRequests = [];
    demo.on("request", req => {
      if (/^https?:/.test(req.url())) demoRequests.push(req.url());
    });
    await demo.goto(new URL(demoHref, origin).href);
    assert.ok(new URL(demo.url()).pathname.endsWith("/workshop-live-demo.html"));
    const demoRoot = demo.locator(".demo-player");
    await demo.locator(".demo-player-workspace .workbench-steps").waitFor();
    assert.equal(await demoRoot.getAttribute("data-demo-status"), "waiting");
    assert.equal(await demoRoot.getAttribute("data-demo-step"), "0");
    await demo.getByRole("button", { name: "下一步", exact: true }).click();
    await demo.getByRole("heading", { name: "用照片或影片做模型", exact: true }).waitFor();
    await demo.getByRole("button", { name: "上一步", exact: true }).click();
    await demo.locator(".demo-player-workspace .workbench-steps").waitFor();
    assert.equal(await demoRoot.getAttribute("data-demo-step"), "0");
    assert.ok(demoRequests.every(value => {
      const url = new URL(value);
      return url.origin === origin && !url.pathname.startsWith("/api/") &&
        !/\.(?:glb|gltf|urdf|zip|7z)$/i.test(url.pathname);
    }), demoRequests.join(", "));
    await demo.close();
    const nav = page.getByRole("navigation", { name: "主選單" });
    await nav.getByRole("button", { name: "我的模型", exact: true }).click();
    await page.getByRole("radio", { name: "組裝模型", exact: true }).click();
    const assembly = page.locator("article.card").filter({
      has: page.getByRole("heading", { name: "ASSEMBLY-V2 stockroom assembly", exact: true }),
    });
    await assembly.getByRole("button", { name: "編輯組裝", exact: true }).click();
    const machine = page.locator("#studio-tree").getByRole("button", { name: "Machine", exact: true });
    await machine.click();
    const axis = page.getByRole("heading", { name: "旋轉 · °", exact: true }).locator("..").getByRole("spinbutton", { name: "Y", exact: true });
    const rotated = page.waitForResponse(response => {
      if (!response.url().endsWith("/api/drafts/v1/frame") || response.request().method() !== "POST") return false;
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
    const saves = [];
    let firstSave;
    const saveRoute = async route => {
      saves.push(route.request().postDataJSON());
      if (saves.length === 1) {
        firstSave = await (await route.fetch()).json();
        await route.abort("failed");
      } else {
        await route.continue();
      }
    };
    await page.route("**/api/drafts/v1/save", saveRoute);
    const save = page.getByRole("button", { name: "儲存", exact: true });
    await save.click();
    await page.getByRole("alert").filter({ hasText: /.+/ }).first().waitFor();
    const replaySave = page.waitForResponse(r => r.url().endsWith("/drafts/v1/save"));
    await save.click();
    const savedDraft = await (await replaySave).json();
    assert.equal(firstSave.code, 0, JSON.stringify(firstSave));
    assert.equal(savedDraft.code, 0, JSON.stringify(savedDraft));
    assert.deepEqual(savedDraft.data, firstSave.data);
    assert.deepEqual(saves[0], saves[1]);
    await page.unroute("**/api/drafts/v1/save", saveRoute);
    await page.getByRole("button", { name: "復原", exact: true }).click();
    const restore = page.waitForResponse(r => r.url().endsWith("/drafts/v1/save"));
    await save.click();
    assert.equal((await (await restore).json()).code, 0);
    await page.getByRole("button", { name: "返回", exact: true }).click();
    await nav.getByRole("button", { name: "Text to CAD", exact: true }).click();
    const taskName = "Synthetic browser rig " + channel;
    await page.getByRole("textbox", { name: "模型名稱", exact: true }).fill(taskName);
    await page.getByLabel("描述", { exact: true }).fill("Synthetic articulated robot for browser acceptance.");
    const submits = [];
    let accepted;
    await page.route("**/api/generation/v1/submit", async route => {
      submits.push(route.request().postDataJSON().requestId);
      if (submits.length === 1) {
        const received = await route.fetch();
        accepted = await received.json();
        await route.abort("failed");
      } else {
        await route.continue();
      }
    });
    const submit = page.getByRole("button", { name: "送出產生任務", exact: true });
    await submit.click();
    await page.getByRole("alert").filter({ hasText: /.+/ }).first().waitFor();
    const replay = page.waitForResponse(r => r.url().endsWith("/api/generation/v1/submit"));
    await submit.click();
    const retried = await (await replay).json();
    assert.equal(accepted.code, 0, JSON.stringify(accepted));
    assert.equal(retried.code, 0, JSON.stringify(retried));
    assert.equal(retried.data.id, accepted.data.id);
    assert.equal(submits.length, 2);
    assert.match(submits[0], /^[a-f0-9]{32}$/);
    assert.equal(submits[0], submits[1]);
    await page.getByRole("heading", { name: "任務中心", exact: true }).waitFor();
    const task = page.getByRole("row").filter({ hasText: taskName });
    await task.waitFor();
    const result = task.getByRole("button", { name: "檢視結果", exact: true });
    for (let i = 0; i < 4 && !(await result.isVisible()); i++) {
      const sync = page.waitForResponse(r => r.url().endsWith("/api/tasks/v1/sync") && r.request().postDataJSON()?.job === retried.data.id);
      await page.clock.fastForward(61_000);
      const updated = await (await sync).json();
      assert.equal(updated.code, 0, JSON.stringify(updated));
      if (updated.data.status === "ready") { await result.waitFor(); break; }
      // Wait for the actual network-driven polling cycle to settle before advancing again.
      await page.waitForLoadState("networkidle");
    }
    await result.click();
    const views = page.getByRole("region", { name: "六向預覽", exact: true });
    assert.equal(await views.getByRole("button", { name: /^放大/ }).count(), 6);
    await views.getByRole("button", { name: "放大正面", exact: true }).click();
    const dialog = page.getByRole("dialog", { name: /六視角預覽/ });
    for (const [label, key] of [["正面","front"],["背面","back"],["左側","left"],["右側","right"],["頂部","top"],["底部","bottom"]]) {
      if (key !== "front") await dialog.getByRole("button", { name: "檢視" + label, exact: true }).click();
      const img = dialog.locator('.six-gallery-focused .is-current img[src^="blob:"]');
      await img.waitFor();
      await img.evaluate(i => i.decode());
    }
    await page.keyboard.press("Escape");
    await dialog.waitFor({ state: "hidden" });
    const calibrate = channel === "chrome";
    const saved = page.waitForResponse(r => r.url().endsWith("/decide"));
    await page.getByRole("button", { name: calibrate ? "儲存並校正" : "僅儲存", exact: true }).click();
    const receipt = await (await saved).json();
    assert.equal(receipt.code, 0, JSON.stringify(receipt));
    assert.ok(receipt.data.assetId);
    await views.waitFor({ state: "hidden" });
    const savedViews = new Set(images.filter(entry => entry.path === "/api/tasks/v1/preview" && entry.body?.job === retried.data.id).map(entry => entry.body.view));
    for (const key of ["front", "back", "left", "right", "top", "bottom"]) {
      assert.ok(savedViews.has(key), "Missing job view " + key);
    }
    if (calibrate) {
      const slider = page.getByRole("slider", { name: "axis", exact: true });
      await slider.waitFor();
      const changed = page.waitForResponse(r => {
        if (!r.url().endsWith("/drafts/v1/frame")) return false;
        return r.request().postDataJSON()?.scene?.instances?.[0]?.joints?.axis < 0;
      });
      await slider.press("Home");
      assert.equal((await (await changed).json()).code, 0);
      const savedPose = page.waitForResponse(r => r.url().endsWith("/drafts/v1/save"));
      await page.getByRole("button", { name: "儲存", exact: true }).click();
      assert.equal((await (await savedPose).json()).code, 0);
      const newAsset = page.locator("article.card").filter({
        has: page.getByRole("heading", { name: new RegExp(taskName + "$") }),
      });
      await newAsset.getByRole("button", { name: "尺寸校正", exact: true }).click();
      await slider.waitFor();
      assert.ok(Number(await slider.inputValue()) < 0);
      await page.getByRole("button", { name: "返回", exact: true }).click();
    } else {
      await page.getByRole("heading", { name: "我的模型", exact: true }).waitFor();
      const assetPreview = page.getByRole("dialog", { name: new RegExp(taskName + "$") });
      await assetPreview.waitFor();
      await page.keyboard.press("Escape");
      await assetPreview.waitFor({ state: "hidden" });
    }
    const icon = page.getByRole("button", { name: new RegExp("^刪除 .*" + taskName + "$") });
    const confirmDelete = page.getByRole("dialog", { name: "刪除", exact: true });
    const deleteRequests = [];
    let deletedFirst;
    await page.route("**/api/assets/v1/delete", async route => {
      deleteRequests.push(route.request().postDataJSON());
      if (deleteRequests.length === 1) {
        deletedFirst = await (await route.fetch()).json();
        await route.abort("failed");
      } else {
        await route.continue();
      }
    });
    await icon.click();
    await confirmDelete.getByRole("button", { name: "取消", exact: true }).click();
    await icon.waitFor();
    assert.equal(deleteRequests.length, 0);
    await icon.click();
    const deleteButton = confirmDelete.getByRole("button", { name: "確認刪除", exact: true });
    await deleteButton.click();
    await confirmDelete.getByRole("alert").waitFor();
    const deleteResponse = page.waitForResponse(r => r.url().endsWith("/delete"));
    await deleteButton.click();
    const deleted = await (await deleteResponse).json();
    assert.equal(deletedFirst.code, 0, JSON.stringify(deletedFirst));
    assert.deepEqual(deleted, deletedFirst);
    assert.deepEqual(deleteRequests[0], deleteRequests[1]);
    await icon.waitFor({ state: "hidden" });
    assert.deepEqual(leaks, []);
    assert.deepEqual(errors, []);
    console.log(channel + " gateway browser: opened a persisted draft, rotated in VTK, created a synthetic rig, saved six-view PNG result; no geometry downloads.");
  } finally { await browser.close(); }
}

(async () => { for (const channel of (process.env.WORKSHOP_TEST_CHANNELS || "chrome,msedge").split(",")) await verify(channel); })().catch(error => { console.error(error); process.exitCode = 1; });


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
    const [demo] = await Promise.all([
      context.waitForEvent("page"),
      page.getByRole("link", { name: /播放操作演示/ }).click(),
    ]);
    const demoRequests = [];
    demo.on("request", req => {
      if (/^https?:/.test(req.url())) demoRequests.push(req.url());
    });
    const demoStart = demo.getByRole("heading", { name: "搭建你的 3D 工作站", exact: true });
    await demoStart.waitFor();
    assert.equal(await demo.evaluate(() => playback.active), false);
    assert.equal(await demo.evaluate(() => playback.completed), 0);
    await demo.getByRole("button", { name: "下一步", exact: true }).click();
    await demo.getByRole("heading", { name: "用照片或视频做模型", exact: true }).waitFor();
    await demo.getByRole("button", { name: "上一步", exact: true }).click();
    await demoStart.waitFor();
    assert.ok(demoRequests.every(url => url.startsWith(origin + "/workshop-demo.html")), demoRequests.join(", "));
    await demo.close();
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
    await page.route("**/api/drafts/save", saveRoute);
    const save = page.getByRole("button", { name: "保存", exact: true });
    await save.click();
    await page.getByRole("alert").filter({ hasText: /.+/ }).first().waitFor();
    const replaySave = page.waitForResponse(r => r.url().endsWith("/drafts/save"));
    await save.click();
    const savedDraft = await (await replaySave).json();
    assert.equal(firstSave.code, 0, JSON.stringify(firstSave));
    assert.equal(savedDraft.code, 0, JSON.stringify(savedDraft));
    assert.deepEqual(savedDraft.data, firstSave.data);
    assert.deepEqual(saves[0], saves[1]);
    await page.unroute("**/api/drafts/save", saveRoute);
    await page.getByRole("button", { name: "撤销", exact: true }).click();
    const restore = page.waitForResponse(r => r.url().endsWith("/drafts/save"));
    await save.click();
    assert.equal((await (await restore).json()).code, 0);
    await page.getByRole("button", { name: "返回", exact: true }).click();
    await nav.getByRole("button", { name: "Text to CAD", exact: true }).click();
    const taskName = "Synthetic browser rig " + channel;
    await page.getByLabel("任务名称", { exact: true }).fill(taskName);
    await page.getByLabel("描述（尺寸可不填）", { exact: true }).fill("Synthetic articulated robot for browser acceptance.");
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
    const submit = page.getByRole("button", { name: "提交生成任务", exact: true });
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
    await page.getByRole("heading", { name: "任务中心", exact: true }).waitFor();
    const task = page.getByRole("row").filter({ hasText: taskName });
    try {
      await task.getByRole("button", { name: /更新进度|查看结果/ }).first().waitFor({ timeout: 8000 });
    } catch (error) {
      const apiTasks = await page.request.get(origin + "/api/tasks");
      throw new Error("Task list did not show " + taskName + "; page: " +
        (await page.locator("main").innerText()) + "; API: " + (await apiTasks.text()), { cause: error });
    }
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
    const views = page.getByRole("region", { name: "六向预览", exact: true });
    assert.equal(await views.getByRole("button", { name: /^放大/ }).count(), 6);
    const labels = [["正面","front"],["背面","back"],["左侧","left"],["右侧","right"],["顶部","top"],["底部","bottom"]];
    for (const [label, key] of labels) {
      const tile = views.getByRole("button", { name: "放大" + label, exact: true });
      await tile.click();
      const dialog = page.getByRole("dialog", { name: label + "预览", exact: true });
      const enlarged = dialog.locator("img");
      assert.ok((await enlarged.getAttribute("src")).endsWith("/preview/" + key));
      await page.waitForFunction(() => { const i = document.querySelector("dialog[open] img"); return i?.complete && i.naturalWidth > 0; });
      await dialog.getByRole("button", { name: "返回六向预览", exact: true }).click();
      await dialog.waitFor({ state: "hidden" });
    }
    const calibrate = channel === "chrome";
    const saved = page.waitForResponse(r => r.url().endsWith("/decide"));
    await page.getByRole("button", { name: calibrate ? "保存并校准" : "仅保存", exact: true }).click();
    const receipt = await (await saved).json();
    assert.equal(receipt.code, 0, JSON.stringify(receipt));
    assert.ok(receipt.data.assetId);
    await views.waitFor({ state: "hidden" });
    assert.equal(new Set(images.filter(p => /\/api\/jobs\/[^/]+\/preview\//.test(p))).size, 6);
    if (calibrate) {
      const slider = page.getByRole("slider", { name: "axis", exact: true });
      await slider.waitFor();
      const changed = page.waitForResponse(r => {
        if (!r.url().endsWith("/drafts/frame")) return false;
        return r.request().postDataJSON()?.scene?.instances?.[0]?.joints?.axis === -1.57;
      });
      await slider.press("Home");
      assert.equal((await (await changed).json()).code, 0);
      const savedPose = page.waitForResponse(r => r.url().endsWith("/drafts/save"));
      await page.getByRole("button", { name: "保存", exact: true }).click();
      assert.equal((await (await savedPose).json()).code, 0);
      const newAsset = page.locator("article.card").filter({
        has: page.getByRole("heading", { name: taskName, exact: true }),
      });
      await newAsset.getByRole("button", { name: "尺寸校准", exact: true }).click();
      await slider.waitFor();
      assert.equal(await slider.inputValue(), "-1.57");
      await page.getByRole("button", { name: "返回", exact: true }).click();
    } else {
      await page.getByText("结果已保存到我的模型。", { exact: true }).waitFor();
      const assetPreview = page.getByRole("dialog", { name: taskName, exact: true });
      await assetPreview.getByRole("button", { name: "关闭预览", exact: true }).click();
    }
    const icon = page.getByRole("button", { name: "删除 " + taskName, exact: true });
    const confirmDelete = page.getByRole("dialog", { name: "删除", exact: true });
    const deleteRequests = [];
    let deletedFirst;
    await page.route("**/api/catalog/*/delete", async route => {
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
    const deleteButton = confirmDelete.getByRole("button", { name: "确认删除", exact: true });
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

(async () => { for (const channel of ["chrome", "msedge"]) await verify(channel); })().catch(error => { console.error(error); process.exitCode = 1; });

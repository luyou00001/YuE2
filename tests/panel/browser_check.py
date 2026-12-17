"""Open the page in a real browser with fake machines and check it works.

Run with a Python that has playwright (this repo's H200 box: /public/sunchoi/pw/venv, see the panel skill):
    python tests/panel/browser_check.py [--shot out.png]
Also run by pytest (tests/panel/test_browser.py) when playwright is importable.
"""
import os
import re
import sys
import tempfile
import threading
import time
from pathlib import Path

os.environ.setdefault("YUE2_DATA", tempfile.mkdtemp(prefix="yue2_panel_browser_"))
os.environ.pop("YUE2_STANDALONE", None)
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "public"))

from panelapp import fleet, machines, server  # noqa: E402


def gpus(count=8):
    return [{"index": str(i), "name": "Tesla V100-SXM2-32GB", "memory_used": "30211", "memory_total": "32510", "util": "97"}
            for i in range(count)]


def snapshot(node, label, job, done=0):
    return {"id": node, "label": label, "time": time.strftime("%Y-%m-%d %H:%M:%S"), "job": job, "log": "x.log", "gpus": gpus(),
            "logs": [],
            "memory": {"total": 502.0, "avail": 90.0, "workers_rss": 260.0, "biggest": 38.0, "workers": 9},
            "retrain": {"done": done, "total": 10000, "failed": 0, "eta": "", "oldest": 0, "newest": 0, "uploaded": 0,
                        "gpus": [{"gpu": i, "done": done // 8, "failed": 0, "total": 1250} for i in range(8)]}}


def install_fakes():
    fake = [snapshot("node-34178", "hk-sun-dev-01", "retrain_50k", 2454), snapshot("node-39404", "hk-jukebox-qwen-01", "idle"),
            snapshot("node-38337", "hk-jukebox-qwen-02", "copy_yue2_files"), snapshot("node-33496", "hk-jukebox-qwen-03", "尚未回報"),
            snapshot("node-31134", "hk-rl-develop-01", "retrain_50k", 100)]
    machines.remote_snapshots = lambda: fake
    machines.machine_id = lambda: "node-34456"
    original = fleet.local_snapshot
    fleet.local_snapshot = lambda: {**original(), "id": "node-34456", "label": "hk-train-02", "gpus": gpus(4), "job": "idle", "logs": []}


def run(shot=None):
    from playwright.sync_api import sync_playwright

    install_fakes()
    httpd = server.PanelServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{httpd.server_address[1]}/"
    errors = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_context(viewport={"width": 1700, "height": 1100}).new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.goto(url, wait_until="domcontentloaded")
        page.wait_for_timeout(4500)
        revision = page.locator("#revision").inner_text()
        assert "不是有效資料" not in revision and "連不上" not in revision
        assert page.locator(".server-row").count() == 6, "expected six machines"
        assert page.locator("#task-board details.task-card").count() == 1, "expected only the generation task card"
        assert page.locator("#lisi-board details.task-card").count() == 1, "extract card stays on its own page"
        assert page.locator("#train-box").count() == 1
        assert page.locator(".task-tab").count() == 4
        assert page.locator(".task-tab[data-task-tab=extract]").inner_text() == "提取 ABC 和 v9"
        assert page.locator(".task-tab[data-task-tab=lora]").inner_text() == "rank-8 LoRA"
        assert page.locator(".task-tab[data-task-tab=top]").inner_text() == "最後 8 層全參數"
        colors = page.evaluate("""() => {
          const idle = document.querySelector(".task-tab[data-task-tab=infer]");
          const on = document.querySelector(".task-tab.on");
          return {idle: getComputedStyle(idle).color, on: getComputedStyle(on).color};
        }""")
        assert colors["idle"] != "rgb(255, 255, 255)"
        assert colors["on"] != "rgb(255, 255, 255)"
        assert page.locator("#top-box").count() == 1
        assert page.locator("#top-start").inner_text() == "開始訓練 start"
        assert page.locator("#top-top-layers").input_value() == "8"
        assert page.locator("#top-micro").input_value() == "2"
        assert page.locator("#top-warmup").input_value() == "500"
        assert page.locator("#top-save-best").is_checked() is True
        assert page.locator("button[data-sync-code]").inner_text() == "同步代碼到華北一"
        page.locator(".task-tab[data-task-tab=top]").click()
        assert page.locator("#top-box").is_visible()
        page.locator(".task-tab[data-task-tab=lora]").click()
        assert page.locator(".topbar .sync-label").inner_text() == "同步："
        assert page.locator(".topbar #sync-steps").count() == 1
        assert page.locator("[data-fold=sync] > summary").inner_text() == "代碼樹"
        assert page.evaluate("""() => {
          const train = document.querySelector("[data-task-pane=lora]");
          const board = document.querySelector("[data-task-pane=infer]");
          return Boolean(train && board);
        }""")
        assert page.locator("#task-board #done-ids").count() == 1
        assert page.locator("button[data-upload]").count() == 1
        assert page.locator("#train-start").count() == 1
        assert page.locator("#train-resume").count() == 0
        assert page.locator("#train-start").inner_text() == "開始訓練 start"
        assert page.locator("#train-out-now").count() == 1
        assert page.locator("#train-out-keep").count() == 1
        assert page.locator("#train-out-keep").is_hidden()
        assert page.locator("#train-infer-one").count() == 0
        assert page.locator("#train-base").count() == 1
        assert page.locator("#top-base").count() == 1
        assert page.locator("#infer-box").count() == 1
        assert page.locator("#infer-start").inner_text() == "開始推理"
        assert page.locator("#infer-gpus input").count() == 8
        assert page.locator("#train-listen-frame").count() == 0
        assert page.locator("#infer-link").count() == 1
        order = page.evaluate("() => { const infer = document.getElementById('infer-box'); const review = document.querySelector('[data-fold=review]'); return Boolean(infer && review && infer.compareDocumentPosition(review) & Node.DOCUMENT_POSITION_FOLLOWING); }")
        assert order
        columns = page.evaluate("() => getComputedStyle(document.getElementById('train-curves')).gridTemplateColumns.split(/\\s+/).filter(Boolean)")
        assert len(columns) == 2
        topColumns = page.evaluate("() => getComputedStyle(document.getElementById('top-curves')).gridTemplateColumns.split(/\\s+/).filter(Boolean)")
        assert len(topColumns) == 2
        assert page.locator("#task-grow").count() == 1
        assert page.locator("[data-fold=progress]").count() == 0
        assert page.locator("#task-board #retrain-bar").count() == 1
        inset = page.evaluate("""() => {
          const pick = document.getElementById("train-run");
          const card = document.getElementById("train-box");
          return pick.getBoundingClientRect().left - card.getBoundingClientRect().left;
        }""")
        assert inset >= 12
        assert page.locator("#task-grow").inner_text() == "展開"
        assert page.locator("#server-grow").inner_text() == "展開"
        geom = page.evaluate("""() => {
          const box = (sel) => document.querySelector(sel).getBoundingClientRect();
          const slot = box(".task-slot");
          const infer = box(".infer-slot");
          const server = box(".server-slot");
          return {sw: slot.width, iw: infer.width, sh: slot.height, vh: server.height};
        }""")
        assert abs(geom["sw"] - geom["iw"]) < 4
        assert abs(geom["sh"] - geom["vh"]) < 8
        page.locator("#task-grow").click()
        tall = page.evaluate("""() => {
          const slot = document.querySelector(".task-slot").getBoundingClientRect();
          const layout = document.querySelector(".layout").getBoundingClientRect();
          return {sh: slot.height, lh: layout.height, open: document.querySelector("[data-fold=task]").open};
        }""")
        assert tall["open"] is True
        assert page.locator(".infer-slot").is_visible()
        assert tall["lh"] > tall["sh"] + 20
        page.locator("#task-grow").click()
        assert page.locator("#copy-task-log").count() == 0
        assert page.locator("#train-mode").input_value() == "full"
        assert page.locator("#train-epochs").input_value() == "10"
        assert page.locator("#train-accum").input_value() == "64"
        assert page.locator("#train-micro").input_value() == "4"
        assert page.locator("#train-holdout").input_value() == "500"
        assert page.locator("#train-eval-every").input_value() == "500"
        assert page.locator("#train-save-every").input_value() == "500"
        assert page.locator("#train-gpus input:checked").count() == 8
        assert page.locator("#train-save-best").is_checked() is False
        assert re.fullmatch(r"/cache/yue2_ckpts/llm-suno12w/full-\d{8}-\d{6}", page.locator("#train-out").input_value())
        page.locator("#train-mode").select_option("smoke")
        assert re.fullmatch(r"/cache/yue2_ckpts/llm-suno12w/smoke-\d{8}-\d{6}", page.locator("#train-out").input_value())
        page.locator("#train-out").fill("/cache/yue2_ckpts/llm-suno12w/keep")
        page.locator("#train-mode").select_option("full")
        assert page.locator("#train-out").input_value() == "/cache/yue2_ckpts/llm-suno12w/keep"
        box = page.locator("#train-box").inner_text()
        assert "micro-batch" in box and "songs / step" in box and "server" in box
        ink = page.evaluate("""() => {
          const host = document.getElementById("train-curves");
          host.innerHTML = "";
          const canvas = document.createElement("canvas");
          canvas.className = "train-curve";
          canvas.dataset.tall = "1";
          host.appendChild(canvas);
          drawChart(canvas, [
            {step: 10, "train/loss": 4.2, "train/grad_norm": 1.1},
            {step: 200, "train/loss": 3.6, "holdout/loss": 3.9},
            {step: 400, "train/loss": 3.4}
          ], [["train/loss", "#7dcea0", "train"], ["holdout/loss", "#e8a87c", "holdout"]]);
          const data = canvas.getContext("2d").getImageData(0, 0, canvas.width, canvas.height).data;
          let count = 0;
          for (let i = 0; i < data.length; i += 16) if (data[i] + data[i + 1] + data[i + 2] > 80) count++;
          const tip = document.createElement("div");
          tip.className = "train-tip";
          host.appendChild(tip);
          const hit = (canvas._hits || []).find(item => item.step === 200 && item.key === "train/loss");
          let text = "";
          if (hit) { chartTipAt(canvas, tip, hit.x, hit.y); text = tip.textContent; }
          host.innerHTML = "";
          return {count, text};
        }""")
        assert ink["count"] > 30, ink
        assert "step 200" in ink["text"] and "train 3.60" in ink["text"] and "holdout 3.90" in ink["text"]
        assert page.locator("#train-gpus input").count() == 8
        assert page.locator("button[data-ids]").count() == 1
        assert page.locator(".cmd-box").count() == 6
        assert page.locator("#retrain-pick input").count() == 6
        page.locator(".cmd-input").first.fill("echo hi")
        page.locator("#retrain-pick input").nth(1).uncheck()
        page.wait_for_timeout(2500)
        assert page.locator(".cmd-input").first.input_value() == "echo hi"
        assert page.locator("#retrain-pick input").nth(1).is_checked() is False
        assert page.locator("#reply-pick option").count() >= 1
        before = page.eval_on_selector("#reply-pick", "e => e.value")
        page.click("#reply-prev")
        page.wait_for_timeout(800)
        assert page.eval_on_selector("#reply-pick", "e => e.value") != before or page.locator("#reply-pick option").count() == 1
        page.click("[data-copy-all]", trial=True)
        if shot:
            page.screenshot(path=shot)
        page.click(".server-tools [data-all-view=progress]")
        assert page.locator(".server-row.show-prog").count() >= 1, "看進度 should switch rows to progress bars"
        browser.close()
    httpd.shutdown()
    assert not errors, errors
    print("browser check ok")


if __name__ == "__main__":
    run(sys.argv[sys.argv.index("--shot") + 1] if "--shot" in sys.argv else None)

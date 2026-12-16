#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
FetchWebArchive.py — 一键抓取 alphaXiv 筛选页并保存为 Safari .webarchive

用法：
    python3 FetchWebArchive.py                   # 抓取全部 4 个目标（默认向下翻 200 篇）
    python3 FetchWebArchive.py --papers 60       # 指定翻取篇数
    python3 FetchWebArchive.py --only control    # 只抓某个目标（可重复/逗号分隔）
    python3 FetchWebArchive.py --headful         # 显示浏览器窗口（调试用）

产物：
    cache-self-driving/self-driving_<时间戳>.webarchive
    cache-robot/control_<时间戳>.webarchive
    cache-robot/perception_<时间戳>.webarchive
    cache-robot/robot_<时间戳>.webarchive

原理：
    alphaXiv 列表是「虚拟滚动」——离屏卡片会从 DOM 中移除，因此单纯另存只能得到
    十几篇。本脚本每滚一屏就把当前渲染出的卡片按 paper_id 累积去重，最后把累积到的
    全部卡片回填进列表容器，导出为完整的静态 HTML，再按 Safari 的 webarchive
    (binary plist) 结构写出，供 PaperGrep.py 解析。
"""

import os
import re
import sys
import json
import time
import argparse
import plistlib
from datetime import datetime
from urllib.parse import quote

BASE_URL = "https://www.alphaxiv.org/"

# alphaXiv 卡片 / 容器（Tailwind class）
CARD_SEL = "div.relative.cursor-pointer.rounded-xl.px-4.py-3"

# 抓取目标：筛选条件 -> (目录, 文件名, 说明)
# 注意取值口径不同：
#   - 「人工智能与机器学习」下的是自定义类别 -> custom-categories，取值是 slug 本身
#   - 「计算机科学」走 arXiv 分类体系 -> subcategories，取值是 label（robotics），不是 cs.RO
TARGETS = [
    {
        "name": "self-driving",
        "dir": "cache-self-driving",
        "label": "人工智能与机器学习 > 自动驾驶汽车",
        "params": {"custom-categories": ["autonomous-vehicles"], "sort": "Hot"},
    },
    {
        "name": "control",
        "dir": "cache-robot",
        "label": "人工智能与机器学习 > 机器人控制",
        "params": {"custom-categories": ["robotic-control"], "sort": "Hot"},
    },
    {
        "name": "perception",
        "dir": "cache-robot",
        "label": "人工智能与机器学习 > 机器人感知",
        "params": {"custom-categories": ["robotics-perception"], "sort": "Hot"},
    },
    {
        "name": "robot",
        "dir": "cache-robot",
        "label": "计算机科学 > 机器人学",
        "params": {"subcategories": ["robotics"], "sort": "Hot"},
    },
]

# 采集卡片的 JS：返回 {paper_id: 卡片outerHTML}，保持 DOM 顺序
JS_COLLECT_CARDS = """
(sel) => {
    const out = {};
    document.querySelectorAll(sel).forEach(card => {
        const a = card.querySelector('a[href*="/abs/"]');
        if (!a) return;
        const m = (a.getAttribute('href') || '').match(/\\/abs\\/(\\d{4}\\.\\d{4,5})/);
        if (!m) return;
        if (!out[m[1]]) out[m[1]] = card.outerHTML;
    });
    return out;
}
"""

# 判定是否已滚到底部（用于决定等待时长）
JS_AT_BOTTOM = """
() => {
    const se = document.scrollingElement || document.documentElement;
    return se.scrollTop + se.clientHeight >= se.scrollHeight - 400;
}
"""

# 当前 DOM 中的卡片数量（用于判断前端是否已完成 hydration：未 hydrate 时是服务端整块 20 张）
JS_CARD_COUNT = "() => document.querySelectorAll('%s').length" % CARD_SEL

# 回填 + 导出：把累积卡片塞回列表容器后立即取整页 HTML（同一次 evaluate 内完成，避免被前端重渲染覆盖）
# 容器用「中间那张卡片向上找最近的同时包含 ≥3 张卡片的祖先」，避免误判到整页/轮播图；
# 找不到则退化为在 body 末尾新建容器（PaperGrep 会按卡片 class 解析，按 paper_id 自动去重）。
JS_ASSEMBLE = """
(args) => {
    const [sel, cardsHtml] = args;
    const cards = Array.from(document.querySelectorAll(sel));
    let target = null;
    if (cards.length) {
        const mid = cards[Math.floor(cards.length / 2)];
        let n = mid.parentElement;
        while (n && n !== document.body) {
            if (n.querySelectorAll(sel).length >= 3) { target = n; break; }
            n = n.parentElement;
        }
    }
    if (!target) {
        target = document.createElement('div');
        target.setAttribute('data-webcache-cards', '1');
        document.body.appendChild(target);
    }
    target.innerHTML = cardsHtml;
    return '<!DOCTYPE html>\\n' + document.documentElement.outerHTML;
}
"""


def build_url(params):
    """把筛选条件编码成 alphaXiv 首页查询串（数组参数按 JSON 编码）。"""
    parts = []
    for k, v in params.items():
        if isinstance(v, (list, tuple)):
            parts.append(f"{k}={quote(json.dumps(list(v)), safe='')}")
        else:
            parts.append(f"{k}={quote(str(v), safe='')}")
    return BASE_URL + "?" + "&".join(parts)


def wait_hydrated(page, timeout_s=25):
    """等待前端 hydration 完成。

    未 hydrate 时，DOM 里是服务端整块渲染的 ~20 张卡片（此时无限滚动还没接管，滚动
    不会加载新内容）；hydrate 后列表改为虚拟滚动，DOM 中只保留十余张。以「卡片数量
    发生变化」作为信号，超时则不再等待（交由外层重试兜底）。
    """
    try:
        initial = page.evaluate(JS_CARD_COUNT)
    except Exception:
        return False
    waited = 0.0
    while waited < timeout_s:
        page.wait_for_timeout(1000)
        waited += 1.0
        now = page.evaluate(JS_CARD_COUNT)
        if now != initial and now > 0:
            return True
    return False


def scrape_feed(page, url, target_papers, step_px=900, max_steps=200, max_stagnant=12):
    """打开筛选页，边滚边累积卡片；返回 (完整HTML, 收集到的篇数)。

    仅用鼠标滚轮会在滚动若干屏后失效，因此用 JS window.scrollBy 逐屏推进：每屏移动
    ~900px（小于 DOM 中保留的卡片总高度，保证不漏卡片），滚到底部时多等一会儿让无限
    滚动加载；连续多屏无新增时上下"补滚"一次以重新触发懒加载哨兵。
    """
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=45000)
    except Exception as e:
        # 页面资源较多，"load" 事件可能迟迟不触发；只要 DOM 已可用就继续抓取
        print(f"    [WARN] 页面加载未完全就绪（{type(e).__name__}），继续尝试抓取 …")
    try:
        page.wait_for_load_state("networkidle", timeout=30000)
    except Exception:
        pass  # networkidle 超时不致命，继续
    wait_hydrated(page)

    cards = {}          # paper_id -> 卡片HTML（dict 保序）
    stagnant = 0
    step = 0
    while len(cards) < target_papers and step < max_steps and stagnant < max_stagnant:
        step += 1
        fresh = page.evaluate(JS_COLLECT_CARDS, CARD_SEL)
        before = len(cards)
        for pid, html in fresh.items():
            cards.setdefault(pid, html)
        gained = len(cards) - before

        at_bottom = page.evaluate(JS_AT_BOTTOM)
        stagnant = stagnant + 1 if gained == 0 else 0
        flag = "（到底部，等待加载）" if at_bottom else ""
        print(f"    滚动 {step:>3} 步：新增 {gained:>2} 篇，累计 {len(cards):>3}/{target_papers} 篇{flag}")

        if stagnant and stagnant % 4 == 0:
            # 补滚：先上退一屏再下冲两屏，重新触发懒加载
            page.evaluate("(dy) => window.scrollBy(0, dy)", -step_px)
            page.wait_for_timeout(400)
            page.evaluate("(dy) => window.scrollBy(0, dy)", step_px * 2)
            page.wait_for_timeout(2500)
        else:
            page.evaluate("(dy) => window.scrollBy(0, dy)", step_px)
            page.wait_for_timeout(2200 if at_bottom else 800)

    html = page.evaluate(JS_ASSEMBLE, [CARD_SEL, "".join(cards.values())])
    return html, len(cards)


def write_webarchive(path, html, url):
    """按 Safari .webarchive 结构（binary plist）写出。"""
    plist = {
        "WebMainResource": {
            "WebResourceData": html.encode("utf-8", errors="replace"),
            "WebResourceMIMEType": "text/html",
            "WebResourceTextEncodingName": "utf-8",
            "WebResourceURL": url,
        },
        "WebSubresources": [],
        "WebSubframeArchives": [],
    }
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        plistlib.dump(plist, f, fmt=plistlib.FMT_BINARY)


def verify_webarchive(path):
    """回读校验：确认 plist 可解析，并统计其中的论文篇数（按 /abs/{id} 去重）。"""
    with open(path, "rb") as f:
        plist = plistlib.load(f)
    html = plist["WebMainResource"]["WebResourceData"].decode("utf-8", errors="replace")
    ids = set(re.findall(r"/abs/(\d{4}\.\d{4,5})", html))
    return len(ids), len(html)


def main():
    ap = argparse.ArgumentParser(
        description="一键抓取 alphaXiv 筛选页并保存为 Safari .webarchive",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("--papers", type=int, default=200,
                    help="每个页面向下翻取的论文篇数（默认 200）")
    ap.add_argument("--only", default="",
                    help="只处理指定目标，逗号分隔（可选：self-driving, control, perception, robot）")
    ap.add_argument("--attempts", type=int, default=3,
                    help="单页最多重试次数（页面偶发未完成 hydration 导致抓不满时自动重试，默认 3）")
    ap.add_argument("--headful", action="store_true",
                    help="显示浏览器窗口（调试用，默认无头）")
    args = ap.parse_args()

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("[ERROR] 缺少依赖 Playwright，请先安装：")
        print("        pip3 install playwright && python3 -m playwright install chromium")
        return 1

    wanted = [s.strip() for s in args.only.split(",") if s.strip()]
    targets = [t for t in TARGETS if not wanted or t["name"] in wanted]
    if not targets:
        print(f"[ERROR] --only 未匹配到任何目标：{args.only}")
        return 1

    project_root = os.path.dirname(os.path.abspath(__file__))
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")

    print("=" * 68)
    print(f"  FetchWebArchive  |  目标 {len(targets)} 个页面  |  每页约 {args.papers} 篇  |  时间戳 {ts}")
    print("=" * 68)

    results = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=not args.headful)
        try:
            for i, t in enumerate(targets, 1):
                url = build_url(t["params"])
                out_dir = os.path.join(project_root, t["dir"])
                out_path = os.path.join(out_dir, f"{t['name']}_{ts}.webarchive")

                print(f"\n[{i}/{len(targets)}] {t['label']}  ({t['name']})")
                print(f"     URL: {url}")

                best_html, best_n = None, 0
                for attempt in range(1, args.attempts + 1):
                    if attempt > 1:
                        print(f"    [RETRY] 第 {attempt} 次尝试（上次仅 {best_n} 篇）…")
                    # 每次尝试用全新 context，避免上一次的页面状态/缓存干扰
                    ctx = browser.new_context(viewport={"width": 1440, "height": 950}, locale="en-US")
                    page = ctx.new_page()
                    try:
                        html, n = scrape_feed(page, url, args.papers)
                    except Exception as e:
                        print(f"    [WARN] 第 {attempt} 次尝试失败：{type(e).__name__}: {e}")
                        html, n = None, 0
                    finally:
                        try:
                            ctx.close()
                        except Exception:
                            pass
                    if html and n > best_n:
                        best_html, best_n = html, n
                    if best_n >= args.papers:
                        break
                    time.sleep(2)

                if best_html is None:
                    print(f"    [FAIL] 该目标全部 {args.attempts} 次尝试均失败，跳过")
                    results.append((t["name"], None, 0))
                    continue

                write_webarchive(out_path, best_html, url)
                verified, size = verify_webarchive(out_path)

                status = "OK" if verified >= args.papers else "WARN"
                if status == "WARN":
                    print(f"    [WARN] 仅收集到 {verified} 篇（少于目标 {args.papers}），已照常保存")
                print(f"    [{status}] 已保存: {os.path.relpath(out_path, project_root)}"
                      f"  ({verified} 篇, {size / 1024:.0f} KB)")
                results.append((t["name"], out_path, verified))

                time.sleep(1.5)  # 目标之间稍作间隔，降低被限流概率
        finally:
            browser.close()

    print("\n" + "=" * 68)
    print("  汇总")
    print("=" * 68)
    for name, path, n in results:
        loc = os.path.relpath(path, project_root) if path else "（失败，未生成）"
        print(f"  {name:<14} {n:>3} 篇   {loc}")
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())

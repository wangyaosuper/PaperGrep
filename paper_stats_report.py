#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
PaperGrep 统计报表生成器

读取 papergrep.db，生成一个自包含（无外部依赖、可离线打开）的 HTML 统计看板：
  A 导入日历热力图      （papers.first_seen）
  B 每日入库论文数      （papers.first_seen）
  C 每日新增论文数      （runs.new_papers_json）
  D 论文发布日期分布    （papers.published_date）
  E 论文类别占比        （papers.categories_json）
  F 入库明细表

既可作为独立脚本使用，也可被 SuperDBViewr.py 通过 build_html() 调用。

用法:
    python3 paper_stats_report.py                          # 生成 stats_report.html
    python3 paper_stats_report.py --out stats.html
    python3 paper_stats_report.py --db db/papergrep.db --out stats.html
"""

import argparse
import collections
import datetime
import json
import math
import os
import sqlite3
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_DIR = os.path.join(BASE_DIR, "db")
DEFAULT_DB_PATH = os.path.join(DB_DIR, "papergrep.db")

WEEKDAY_LABELS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
CATEGORY_PALETTE = ["#3b82e0", "#e07b39", "#0d9488", "#7c5cd6", "#d946a0", "#c2410c", "#0891b2"]
MULTI_COLOR = "#16a34a"
UNLABELED_COLOR = "#cbd5e1"


# ============================================================
# 数据采集
# ============================================================

def parse_categories(raw):
    """把 categories_json 解析成类别名集合。"""
    names = set()
    try:
        arr = json.loads(raw or "[]")
    except Exception:
        return names
    if not isinstance(arr, list):
        return names
    for item in arr:
        if isinstance(item, str):
            name = item
        elif isinstance(item, dict):
            name = item.get("name") or item.get("title") or ""
        else:
            name = str(item)
        name = (name or "").strip()
        if name:
            names.add(name)
    return names


def collect(db_path=DEFAULT_DB_PATH):
    """从数据库汇总所有统计所需的数据。"""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        cur = conn.cursor()

        first_seen = collections.Counter()
        for (val,) in cur.execute(
                "SELECT substr(first_seen, 1, 10) FROM papers "
                "WHERE first_seen IS NOT NULL AND first_seen <> ''"):
            first_seen[val] += 1

        runs_new = collections.Counter()
        runs_count = collections.Counter()
        for row in cur.execute("SELECT run_time, new_papers_json FROM runs "
                               "WHERE run_time IS NOT NULL ORDER BY run_time"):
            day = row["run_time"][:10]
            try:
                n = len(json.loads(row["new_papers_json"] or "[]"))
            except Exception:
                n = 0
            runs_new[day] += n
            runs_count[day] += 1

        published_month = collections.Counter()
        published_weekday = collections.Counter()
        published_missing = 0
        for (val,) in cur.execute("SELECT published_date FROM papers"):
            if not val:
                published_missing += 1
                continue
            try:
                day = datetime.date.fromisoformat(str(val)[:10])
            except Exception:
                published_missing += 1
                continue
            published_month[str(val)[:7]] += 1
            published_weekday[day.weekday()] += 1

        category_count = collections.Counter()
        solo = collections.Counter()
        multi_cats = set()
        multi_count = 0
        unlabeled = 0
        for (val,) in cur.execute("SELECT categories_json FROM papers"):
            names = parse_categories(val)
            if not names:
                unlabeled += 1
                continue
            for name in names:
                category_count[name] += 1
            if len(names) == 1:
                solo[next(iter(names))] += 1
            else:
                multi_count += 1
                multi_cats |= names

        total = cur.execute("SELECT COUNT(*) FROM papers").fetchone()[0]
    finally:
        conn.close()

    return {
        "total": total,
        "first_seen": first_seen,
        "runs_new": runs_new,
        "runs_count": runs_count,
        "published_month": published_month,
        "published_weekday": published_weekday,
        "published_missing": published_missing,
        "categories": category_count.most_common(),
        "solo": solo,
        "multi_cats": multi_cats,
        "multi_count": multi_count,
        "unlabeled": unlabeled,
    }


# ============================================================
# SVG 绘制
# ============================================================

def _heatmap_svg(colors, first, last):
    """日历热力图：颜色越深表示当天入库论文越多。"""
    max_value = max(colors.values()) or 1

    def shade(v):
        if v <= 0:
            return "#eceff4"
        t = (v / max_value) ** 0.5
        bands = ["#cfe3fb", "#9cc6f6", "#68a6ef", "#3b82e0", "#1f5fc0"]
        for i, threshold in enumerate((0.18, 0.36, 0.54, 0.72, 0.9)):
            if t < threshold:
                return bands[i]
        return "#123f85"

    cw, ch, gap = 15, 15, 4
    left, top = 44, 26
    grid_start = first - datetime.timedelta(days=first.weekday())
    grid_end = last + datetime.timedelta(days=(6 - last.weekday()))
    weeks = ((grid_end - grid_start).days + 1) // 7
    width = left + weeks * (cw + gap) + 4
    height = top + 7 * (ch + gap) + 4

    parts = [f'<svg viewBox="0 0 {width} {height}" width="100%" '
             f'preserveAspectRatio="xMinYMin meet" style="min-width:{width}px">']
    parts.append(f'<text x="{left}" y="{top - 8}" class="hmmon">{first.month}月</text>')
    for idx, label in enumerate(WEEKDAY_LABELS):
        parts.append(f'<text x="34" y="{top + idx * (ch + gap) + 12}" '
                     f'text-anchor="end" class="hmd">{label[-1]}</text>')

    cursor = grid_start
    while cursor <= grid_end:
        if cursor.day <= 7 and (cursor - grid_start).days % 7 == 0:
            x = left + ((cursor - grid_start).days // 7) * (cw + gap)
            parts.append(f'<text x="{x}" y="{top - 8}" class="hmmon">{cursor.month}月</text>')
        cursor += datetime.timedelta(days=1)

    days = [grid_start + datetime.timedelta(days=i)
            for i in range((grid_end - grid_start).days + 1)]
    for i, day in enumerate(days):
        if day < first or day > last:
            continue
        key = day.isoformat()
        value = colors.get(key, 0)
        x = left + (i // 7) * (cw + gap)
        y = top + day.weekday() * (ch + gap)
        tip = f"{key}：入库 {value} 篇"
        parts.append(f'<rect class="hcell" x="{x}" y="{y}" width="{cw}" height="{ch}" '
                     f'rx="3" fill="{shade(value)}"><title>{tip}</title></rect>')
    parts.append('</svg>')
    return ''.join(parts)


def _bar_chart_svg(days, colors, color, extra=None, per_day=9, height=250,
                   pad_left=40, pad_bottom=28, pad_top=18):
    """按天的柱状图。"""
    width = pad_left + len(days) * per_day + 12
    max_value = max([colors.get(d.isoformat(), 0) for d in days] + [1])
    plot_h = height - pad_bottom - pad_top
    parts = [f'<svg viewBox="0 0 {width} {height}" width="100%" '
             f'preserveAspectRatio="xMinYMin meet" style="min-width:{width}px">']

    step = 10 ** max(0, len(str(max_value)) - 2)
    for tick in sorted(set([0, max_value] + list(range(0, max_value + 1, step)))):
        y = pad_top + plot_h - (tick / max_value) * plot_h
        parts.append(f'<line x1="{pad_left}" y1="{y:.1f}" x2="{width - 6}" y2="{y:.1f}" class="grid"/>'
                     f'<text x="{pad_left - 6}" y="{y + 4:.1f}" text-anchor="end" class="ax">{tick}</text>')

    last_month = None
    for i, day in enumerate(days):
        key = day.isoformat()
        value = colors.get(key, 0)
        x = pad_left + i * per_day
        if value > 0:
            bar_h = (value / max_value) * plot_h
            y = pad_top + plot_h - bar_h
            tip = f"{key}：{value} 篇"
            if extra and key in extra:
                tip += "（" + extra[key] + "）"
            parts.append(f'<rect x="{x + 1}" y="{y:.1f}" width="{per_day - 2}" height="{bar_h:.1f}" '
                         f'rx="1.5" fill="{color}"><title>{tip}</title></rect>')
            if value == max_value:
                parts.append(f'<text x="{x + per_day / 2:.1f}" y="{y - 4:.1f}" '
                             f'text-anchor="middle" class="bl">{value}</text>')
        if day.month != last_month and day.day <= 7:
            parts.append(f'<text x="{x + per_day / 2:.1f}" y="{height - pad_bottom + 16}" '
                         f'text-anchor="middle" class="ax">{day.month}月</text>')
            parts.append(f'<line x1="{x:.1f}" y1="{pad_top}" x2="{x:.1f}" '
                         f'y2="{pad_top + plot_h}" class="mline"/>')
            last_month = day.month
    parts.append('</svg>')
    return ''.join(parts)


def _category_chart_svg(items, color, height=250, per_bar=74, pad_left=44,
                        pad_bottom=34, pad_top=26, total_for_pct=None):
    """类别柱状图（纵柱）。items: [(label, value)]"""
    width = pad_left + len(items) * per_bar + 14
    max_value = max([v for _, v in items] + [1])
    plot_h = height - pad_bottom - pad_top
    parts = [f'<svg viewBox="0 0 {width} {height}" width="100%" '
             f'preserveAspectRatio="xMinYMin meet" style="min-width:{width}px">']

    step = 10 ** max(0, len(str(max_value)) - 2) if max_value >= 20 else 5
    for tick in sorted(set([0, max_value] + list(range(0, max_value + 1, step)))):
        y = pad_top + plot_h - (tick / max_value) * plot_h
        parts.append(f'<line x1="{pad_left}" y1="{y:.1f}" x2="{width - 8}" y2="{y:.1f}" class="grid"/>'
                     f'<text x="{pad_left - 6}" y="{y + 4:.1f}" text-anchor="end" class="ax">{tick}</text>')

    for i, (label, value) in enumerate(items):
        x = pad_left + i * per_bar
        bar_h = (value / max_value) * plot_h
        y = pad_top + plot_h - bar_h
        tip = f"{label}：{value} 篇"
        if total_for_pct:
            tip += f"（占已标注 {value / total_for_pct * 100:.1f}%）"
        parts.append(f'<rect x="{x + 13}" y="{y:.1f}" width="{per_bar - 26}" height="{bar_h:.1f}" '
                     f'rx="3" fill="{color}"><title>{tip}</title></rect>'
                     f'<text x="{x + per_bar / 2:.1f}" y="{y - 5:.1f}" text-anchor="middle" class="bl">{value}</text>'
                     f'<text x="{x + per_bar / 2:.1f}" y="{height - pad_bottom + 18}" '
                     f'text-anchor="middle" class="ax">{label}</text>')
    parts.append('</svg>')
    return ''.join(parts)


def _donut_svg(segments, total, size=260):
    """环形图。segments: [(label, value, color)]"""
    cx = cy = size / 2
    radius, inner = size * 0.404, size * 0.238

    def point(angle, rad):
        return (cx + rad * math.cos(math.radians(angle)), cy + rad * math.sin(math.radians(angle)))

    def arc_path(start, end):
        x0, y0 = point(start, radius)
        x1, y1 = point(end, radius)
        x2, y2 = point(end, inner)
        x3, y3 = point(start, inner)
        large = 1 if end - start > 180 else 0
        return (f'M{x0:.2f} {y0:.2f} A{radius} {radius} 0 {large} 1 {x1:.2f} {y1:.2f} '
                f'L{x2:.2f} {y2:.2f} A{inner} {inner} 0 {large} 0 {x3:.2f} {y3:.2f} Z')

    parts = [f'<svg viewBox="0 0 {size:.0f} {size:.0f}" width="{size:.0f}" height="{size:.0f}">']
    angle = -90
    for label, value, color in segments:
        if value <= 0:
            continue
        span = value / total * 360
        parts.append(f'<path d="{arc_path(angle, angle + span)}" fill="{color}" '
                     f'stroke="#fff" stroke-width="2">'
                     f'<title>{label}：{value} 篇（{value / total * 100:.1f}%）</title></path>')
        if value / total > 0.07:
            tx, ty = point(angle + span / 2, (radius + inner) / 2)
            parts.append(f'<text x="{tx:.1f}" y="{ty + 4:.1f}" text-anchor="middle" fill="#fff" '
                         f'font-size="13" font-weight="600">{value / total * 100:.0f}%</text>')
        angle += span
    parts.append(f'<text x="{cx}" y="{cy - 4}" text-anchor="middle" font-size="26" '
                 f'font-weight="650" fill="#1c2430">{total}</text>')
    parts.append(f'<text x="{cx}" y="{cy + 16}" text-anchor="middle" font-size="12" '
                 f'fill="#64748b">篇论文</text></svg>')
    return ''.join(parts)


def _hbar_svg(items, total, bar_width=470):
    """横向条形图。items: [(label, value, color)]"""
    height = 40 + len(items) * 46
    parts = [f'<svg viewBox="0 0 620 {height}" width="100%" '
             f'preserveAspectRatio="xMinYMin meet" style="min-width:520px">']
    for i, (label, value, color) in enumerate(items):
        y = 30 + i * 46
        pct = value / total * 100 if total else 0
        parts.append(f'<text x="0" y="{y + 13}" font-size="12.5" fill="#1c2430">{label}</text>'
                     f'<rect x="0" y="{y + 20}" width="{bar_width}" height="16" rx="8" fill="#eef1f6"/>'
                     f'<rect x="0" y="{y + 20}" width="{max(2, value / total * bar_width):.1f}" '
                     f'height="16" rx="8" fill="{color}">'
                     f'<title>{label}：{value} 篇（占全部 {pct:.1f}%）</title></rect>'
                     f'<text x="{bar_width + 8}" y="{y + 33}" font-size="12.5" fill="#64748b">'
                     f'{value} 篇 · {pct:.1f}%</text>')
    parts.append('</svg>')
    return ''.join(parts)


# ============================================================
# 页面组装
# ============================================================

CSS = """
:root{--bg:#f6f8fb;--card:#fff;--line:#e3e8ef;--ink:#1c2430;--sub:#64748b}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);padding:28px 22px 60px;
font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif}
h1{font-size:22px;margin:0 0 4px}
.sub{color:var(--sub);font-size:13px;margin-bottom:22px}
.wrap{max-width:1180px;margin:0 auto}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:18px 20px;
margin-bottom:20px;box-shadow:0 1px 2px rgba(16,24,40,.04)}
.card h2{font-size:15px;margin:0 0 4px}
.card .note{color:var(--sub);font-size:12px;margin:0 0 14px;line-height:1.6}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin-bottom:20px}
.kpi{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px}
.kpi .v{font-size:23px;font-weight:650;letter-spacing:-.5px}
.kpi .k{color:var(--sub);font-size:12px;margin-top:2px}
.scroll{overflow-x:auto;padding-bottom:6px}
.hmd,.hmmon{font-size:11px;fill:#8794a7}
.hcell{stroke:rgba(255,255,255,.85);stroke-width:1}
.lg{display:inline-flex;align-items:center;gap:5px;font-size:11px;color:var(--sub);margin-right:12px}
.lg i{width:11px;height:11px;border-radius:3px;display:inline-block}
.lgrow{display:flex;align-items:center;gap:8px;font-size:12.5px;padding:5px 0;border-bottom:1px dashed #eef1f6}
.lgrow i{width:11px;height:11px;border-radius:3px;flex:none}
.lgrow span{flex:1;color:#334155}
.lgrow b{font-variant-numeric:tabular-nums;color:#1c2430}
.lgrow em{font-style:normal;color:#64748b;font-variant-numeric:tabular-nums;min-width:52px;text-align:right}
.grid{stroke:#eef1f6}
.mline{stroke:#dbe2ec;stroke-dasharray:2 3}
.ax{font-size:10px;fill:#8794a7}
.bl{font-size:10px;fill:#1c2430;font-weight:600}
table{width:100%;border-collapse:collapse;font-size:12.5px}
th,td{padding:7px 10px;border-bottom:1px solid var(--line);text-align:left}
th{color:var(--sub);font-weight:500;background:#fafbfd;position:sticky;top:0}
td.n{text-align:right;font-variant-numeric:tabular-nums}
tr.hl td{background:#fdfaf3}
.tblwrap{max-height:430px;overflow:auto;border:1px solid var(--line);border-radius:8px}
.legend{margin-top:10px}
.warn{background:#fff8ec;border:1px solid #f6dfb8;color:#8a5a12;font-size:12.5px;padding:10px 12px;
border-radius:8px;line-height:1.75}
code{background:#eef2f7;padding:1px 5px;border-radius:4px;font-size:12px}
"""


def build_html(db_path=DEFAULT_DB_PATH):
    """生成完整的统计看板 HTML 字符串。"""
    data = collect(db_path)
    total = data["total"]
    first_seen = data["first_seen"]
    runs_new = data["runs_new"]
    runs_count = data["runs_count"]

    if total == 0 or not first_seen:
        return ('<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">'
                '<title>PaperGrep · 数据统计看板</title><style>' + CSS + '</style></head>'
                '<body><div class="wrap"><h1>PaperGrep · 数据统计看板</h1>'
                '<div class="sub">数据库为空或尚未记录任何入库时间，暂无可统计的数据。</div>'
                '</div></body></html>')

    start = min(datetime.date.fromisoformat(k) for k in first_seen)
    end = max(datetime.date.fromisoformat(k) for k in first_seen)
    all_days = [start + datetime.timedelta(days=i) for i in range((end - start).days + 1)]

    # ---- A 热力图 ----
    max_daily = max(first_seen.values())
    peak_day = max(first_seen, key=first_seen.get)
    days_with_import = sum(1 for d in all_days if first_seen.get(d.isoformat(), 0) > 0)
    heat_svg = _heatmap_svg(first_seen, start, end)

    legend_items = [(0, "0 篇"), (1, "1-8"), (9, "9-35"), (36, "36-80"),
                    (81, "81-142"), (143, "143-222"), (223, "223+")]
    legend_bg = ["#eceff4", "#cfe3fb", "#9cc6f6", "#68a6ef", "#3b82e0", "#1f5fc0", "#123f85"]
    legend_html = ''.join(f'<span class="lg"><i style="background:{bg}"></i>{label}</span>'
                          for (_, label), bg in zip(legend_items, legend_bg))

    # ---- B 每日入库 ----
    bars_first_seen = _bar_chart_svg(all_days, first_seen, "#3b82e0")

    # ---- C 运行日志 ----
    runs_first = min(datetime.date.fromisoformat(k) for k in runs_new)
    run_days = sorted((datetime.date.fromisoformat(k) for k in runs_new))
    runs_last = max(run_days)
    bars_runs = _bar_chart_svg(
        [d for d in all_days if runs_first <= d <= runs_last], runs_new, "#e07b39",
        extra={k: f"运行 {v} 次" for k, v in runs_count.items()})

    # ---- D 发布日期 ----
    months = [(k.replace("-", "/"), data["published_month"][k]) for k in sorted(data["published_month"])]
    known_published = sum(data["published_month"].values())
    missing_published = data["published_missing"]
    peak_month = max(months, key=lambda x: x[1]) if months else ("—", 0)
    svg_months = _category_chart_svg(months, "#3b82e0", total_for_pct=known_published)
    svg_weekday = _category_chart_svg(
        [(WEEKDAY_LABELS[i], data["published_weekday"].get(i, 0)) for i in range(7)],
        "#7c5cd6", height=228)

    # ---- E 类别 ----
    categories = data["categories"]
    segments = []
    legend_rows = []
    hbar_items = []
    for i, (name, count) in enumerate(categories):
        color = CATEGORY_PALETTE[i % len(CATEGORY_PALETTE)]
        solo_count = data["solo"].get(name, 0)
        if solo_count:
            segments.append((f"仅 {name}", solo_count, color))
            legend_rows.append((f"仅 {name}", solo_count, color))
        hbar_items.append((name, count, color))
    if data["multi_count"]:
        cats = sorted(data["multi_cats"])
        label = " + ".join(cats) if 0 < len(cats) <= 3 else "多类别（≥2 个标签）"
        segments.append((label, data["multi_count"], MULTI_COLOR))
        legend_rows.append((label, data["multi_count"], MULTI_COLOR))
    if data["unlabeled"]:
        segments.append(("无标签", data["unlabeled"], UNLABELED_COLOR))
        legend_rows.append(("无标签", data["unlabeled"], UNLABELED_COLOR))

    donut_svg = _donut_svg(segments, total)
    legend_html_cat = ''.join(
        f'<div class="lgrow"><i style="background:{color}"></i><span>{label}</span>'
        f'<b>{value}</b><em>{value / total * 100:.1f}%</em></div>'
        for label, value, color in legend_rows)
    hbar_svg = _hbar_svg(hbar_items, total)

    cat_names = "、".join(f"<b>{name}</b>（{count} 篇）" for name, count in categories) or "无"
    multi_label = sorted(data["multi_cats"])
    multi_text = ("、".join(multi_label) if multi_label else "多个")
    single_count = sum(data["solo"].values())

    # ---- F 明细表 ----
    rows = []
    for day in all_days:
        key = day.isoformat()
        value = first_seen.get(key, 0)
        rc = runs_count.get(key, 0)
        rn = runs_new.get(key, 0)
        if value == 0 and rc == 0:
            continue
        rows.append((key, value, rc, rn))
    table_rows = ''.join(
        f'<tr class="{"hl" if (rc or rn) else ""}"><td>{key}</td><td class="n">{value}</td>'
        f'<td class="n">{"—" if rc == 0 else rc}</td>'
        f'<td class="n">{"—" if rc == 0 else rn}</td></tr>'
        for key, value, rc, rn in rows)

    unlogged_days = sorted(d.isoformat() for d in all_days
                           if first_seen.get(d.isoformat(), 0) > 0 and not runs_count.get(d.isoformat()))
    unlogged_papers = sum(first_seen[d] for d in unlogged_days)

    return f'''<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>PaperGrep · 数据统计看板</title>
<style>{CSS}</style></head><body><div class="wrap">
<h1>PaperGrep · 数据统计看板</h1>
<div class="sub">数据源：<code>{os.path.basename(db_path)}</code>（papers.first_seen 入库时间 + papers.published_date 发布日期 + papers.categories_json 类别 + runs 运行日志） · 数据快照：库内 {total} 篇 · 生成时间 {datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")}</div>

<div class="cards">
  <div class="kpi"><div class="v">{total}</div><div class="k">库内论文总数</div></div>
  <div class="kpi"><div class="v">{days_with_import}</div><div class="k">有导入的日子（天）</div></div>
  <div class="kpi"><div class="v">{max_daily}</div><div class="k">单日最多入库 · {peak_day}</div></div>
  <div class="kpi"><div class="v">{len(runs_count)}</div><div class="k">运行日志覆盖天数</div></div>
</div>

<div class="card">
  <h2>A · 导入日历热力图</h2>
  <p class="note">一格 = 一天，颜色越深 = 当天首次入库论文越多（papers.first_seen）；浅灰 = 当天没有导入。悬停查看明细。</p>
  <div class="scroll">{heat_svg}</div>
  <div class="legend">{legend_html}</div>
</div>

<div class="card">
  <h2>B · 每日入库论文数（papers.first_seen，完整记录）</h2>
  <p class="note">按论文首次写入数据库的时间统计，覆盖 {start} ~ {end} 每一天（含 0 篇的空档日，柱高为 0 即当天无导入）。</p>
  <div class="scroll">{bars_first_seen}</div>
</div>

<div class="card">
  <h2>C · 每日新增论文数（runs 运行日志）</h2>
  <p class="note">按 runs 表每次运行记录的「新增论文」汇总，日志仅覆盖 {runs_first} ~ {runs_last}，共 {len(runs_count)} 天 / {sum(runs_count.values())} 次运行。</p>
  <div class="scroll">{bars_runs}</div>
</div>

<div class="card">
  <h2>D · 论文发布日期分布（papers.published_date）</h2>
  <p class="note">统计论文自身的<b>发布/公开日期</b>（不是入库时间）。共 {total} 篇中 <b>{known_published}</b> 篇有发布日期的完整标注，另有 <b>{missing_published}</b> 篇未标注日期。峰值在 {peak_month[0]}（{peak_month[1]} 篇，占已标注的 {peak_month[1] / known_published * 100:.1f}%）。</p>
  <div style="font-size:12.5px;color:#64748b;margin:6px 0 2px">按「发布月份」统计</div>
  <div class="scroll">{svg_months}</div>
  <div style="font-size:12.5px;color:#64748b;margin:18px 0 2px">按「发布是星期几」统计</div>
  <div class="scroll">{svg_weekday}</div>
</div>

<div class="card">
  <h2>E · 论文类别占比（papers.categories_json）</h2>
  <p class="note">库内 {total} 篇论文中，共 <b>{len(categories)}</b> 个类别：{cat_names}。<b>{single_count}</b> 篇只属于单一类别，<b>{data["multi_count"]}</b> 篇同时被打上多个类别标签（{multi_text}），所以各类别占比之和可能大于 100%。</p>
  <div style="display:flex;flex-wrap:wrap;gap:28px;align-items:center">
    <div>{donut_svg}</div>
    <div style="min-width:260px;flex:1">
      <div style="font-size:12.5px;color:#64748b;margin-bottom:8px">按「标签组合」划分（互不重叠）</div>
      {legend_html_cat}
      <div style="font-size:12.5px;color:#64748b;margin:20px 0 6px">各类别覆盖的论文数（可重叠）</div>
      {hbar_svg}
    </div>
  </div>
</div>

<div class="card">
  <h2>F · 入库明细表</h2>
  <p class="note">「入库数」来自 papers.first_seen；「运行次数 / 日志新增」来自 runs 表（— 表示当天无运行记录）。</p>
  <div class="tblwrap"><table>
    <thead><tr><th>日期</th><th class="n">入库数</th><th class="n">运行次数</th><th class="n">日志新增</th></tr></thead>
    <tbody>{table_rows}</tbody>
  </table></div>
</div>

<div class="card">
  <h2>说明</h2>
  <div class="warn">runs 运行日志最新记录到 <b>{runs_last}</b>，之后没有新条目，但 papers.first_seen 显示之后的导入仍在继续：<b>{len(unlogged_days)}</b> 天、共 <b>{unlogged_papers}</b> 篇论文入库却没有对应日志{("（如 " + "、".join(unlogged_days[:6]) + " …）") if unlogged_days else ""}。判断「哪些日子导入过论文」应以图 A / B（first_seen）为准，图 C（运行日志）仅作参考。</div>
</div>
</div></body></html>
'''


def generate_report(db_path=DEFAULT_DB_PATH, out_path=None):
    """生成报表文件，返回输出路径。"""
    if out_path is None:
        out_path = os.path.join(BASE_DIR, "stats_report.html")
    html = build_html(db_path)
    out_dir = os.path.dirname(os.path.abspath(out_path))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(html)
    return out_path


def main():
    parser = argparse.ArgumentParser(description="PaperGrep 统计报表生成器")
    parser.add_argument("--db", default=DEFAULT_DB_PATH, help=f"数据库路径（默认: {DEFAULT_DB_PATH}）")
    parser.add_argument("--out", default=None, help="输出 HTML 路径（默认: <脚本目录>/stats_report.html）")
    parser.add_argument("--print", dest="to_stdout", action="store_true", help="把 HTML 输出到标准输出而不是写文件")
    args = parser.parse_args()

    if not os.path.exists(args.db):
        print(f"[ERROR] 数据库文件不存在: {args.db}", file=sys.stderr)
        return 2
    if args.to_stdout:
        sys.stdout.write(build_html(args.db))
        return 0
    out = generate_report(args.db, args.out)
    print(f"[OK] 统计报表已生成: {out} ({os.path.getsize(out)} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

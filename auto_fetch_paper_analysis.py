#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
auto_fetch_paper_analysis.py — 一键「清理缓存 → 抓取 webarchive → 分门别类分析入库」

它按顺序自动完成下面三件事（等价于手工逐条执行）：

    1) 清空 cache-self-driving/ 与 cache-robot/ 两个目录
    2) python3 FetchWebArchive.py                                   # 抓取 4 个筛选页
    3) python3 PaperGrep.py --dir cache-self-driving --category self-driving --model <model>
       python3 PaperGrep.py --dir cache-robot        --category robot        --model <model>

类别映射（硬编码于 PIPELINE，不可混淆）：
    --category self-driving  <->  目录 cache-self-driving/
        <->  网站筛选器「人工智能与机器学习 > 自动驾驶汽车」
    --category robot         <->  目录 cache-robot/
        <->  网站筛选器「人工智能与机器学习 > 机器人控制」「… > 机器人感知」「计算机科学 > 机器人学」

用法：
    python3 auto_fetch_paper_analysis.py                   # 清理 + 抓取 + 两次分析（分析阶段交互审核）
    python3 auto_fetch_paper_analysis.py --yes             # 分析阶段跳过交互审核，全自动入库
    python3 auto_fetch_paper_analysis.py --model xxx       # 覆盖 LLM 模型
    python3 auto_fetch_paper_analysis.py --papers 60       # 传给 FetchWebArchive.py 的翻取篇数
    python3 auto_fetch_paper_analysis.py --skip-fetch      # 跳过抓取，直接用现有 webarchive 分析
"""

import os
import sys
import shutil
import argparse
import subprocess
import importlib.util

# 项目根目录（本脚本所在目录）
ROOT = os.path.dirname(os.path.abspath(__file__))

# 分析阶段使用的默认 LLM 模型
DEFAULT_MODEL = "deepseek-v4.1-flash-1017"

FETCH_SCRIPT = "FetchWebArchive.py"
ANALYSIS_SCRIPT = "PaperGrep.py"

# ============================================================
# 目录 <-> --category 映射（硬编码，确保 self-driving 与 robot 绝不错配）
#   self-driving 只对应「自动驾驶汽车」这一门类；
#   robot        对应「机器人控制 / 机器人感知 / 机器人学」这三门类。
# ============================================================
PIPELINE = [
    {
        "dir": "cache-self-driving",
        "category": "self-driving",
        "file_prefixes": ["self-driving"],
        "site": "人工智能与机器学习 > 自动驾驶汽车",
    },
    {
        "dir": "cache-robot",
        "category": "robot",
        "file_prefixes": ["control", "perception", "robot"],
        "site": "人工智能与机器学习 > 机器人控制 / 机器人感知；计算机科学 > 机器人学",
    },
]


def banner(text):
    print("=" * 80)
    print(text)
    print("=" * 80)


def print_mapping():
    print("类别映射（硬编码，确保 self-driving / robot 不混淆）：")
    for t in PIPELINE:
        print(f"  --category {t['category']:<13} <-  {t['dir']}/")
        print(f"      {t['site']}")
    print()


def clean_dir(dir_name):
    """清空目录内容（保留目录本身）。返回删除项数；路径越界时返回 -1。"""
    path = os.path.join(ROOT, dir_name)
    if not os.path.isdir(path):
        print(f"  [SKIP] {dir_name}/ 不存在，跳过清理")
        return 0
    # 破坏性操作边界保护：只允许清理项目根目录以内的路径
    if not os.path.abspath(path).startswith(ROOT + os.sep):
        print(f"  [ERROR] 拒绝清理项目目录以外的路径：{path}")
        return -1
    removed = 0
    for entry in os.listdir(path):
        full = os.path.join(path, entry)
        try:
            if os.path.isdir(full) and not os.path.islink(full):
                shutil.rmtree(full)
            else:
                os.remove(full)
            removed += 1
        except OSError as e:
            print(f"  [WARN] 删除失败 {full}: {e}")
    print(f"  [OK]   {dir_name}/ 已清空（删除 {removed} 项）")
    return removed


def run_cmd(cmd):
    """执行子进程（继承 stdin/stdout/stderr，支持交互式审核与实时输出）。"""
    print(f"  $ {' '.join(cmd)}")
    print()
    try:
        rc = subprocess.call(cmd, cwd=ROOT)
    except FileNotFoundError as e:
        print(f"[ERROR] 无法执行：{e}")
        return 127
    print()
    return rc


def verify_dir(dir_name, prefixes):
    """校验目录内 .webarchive 的文件名前缀是否符合该类别预期。

    返回 (ok, message, files)。文件名形如 `control_20261126_231213.webarchive`，
    前缀（首段）应为 control / perception / robot / self-driving。
    """
    path = os.path.join(ROOT, dir_name)
    files = []
    if os.path.isdir(path):
        files = sorted(fn for fn in os.listdir(path) if fn.endswith(".webarchive"))
    if not files:
        return False, f"{dir_name}/ 中没有 .webarchive 文件", files

    bad, present = [], set()
    for fn in files:
        prefix = fn.split("_")[0]
        present.add(prefix)
        if prefix not in prefixes:
            bad.append(fn)
    missing = [p for p in prefixes if p not in present]

    if bad:
        return False, f"{dir_name}/ 出现不属于本类别的文件：{', '.join(bad)}", files
    if missing:
        return False, f"{dir_name}/ 缺少预期文件：{', '.join(p + '_*.webarchive' for p in missing)}", files
    return True, "文件名前缀与类别一致", files


def finish(results):
    banner("运行汇总")
    failed = False
    for title, rc in results:
        if rc != 0:
            failed = True
        print(f"  [{'OK  ' if rc == 0 else 'FAIL'}] {title}  (exit={rc})")
    print()
    if failed:
        print("[WARN] 存在失败步骤，请检查上方日志。")
        return 1
    print("[INFO] 全部步骤完成。")
    return 0


def build_arg_parser():
    parser = argparse.ArgumentParser(
        prog="auto_fetch_paper_analysis.py",
        description="一键完成：清空缓存目录 → 抓取 alphaXiv webarchive → 分门别类分析入库",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "类别映射（硬编码，不可混淆）：\n"
            "  --category self-driving  <-  cache-self-driving/  <-  人工智能与机器学习 > 自动驾驶汽车\n"
            "  --category robot         <-  cache-robot/         <-  机器人控制 / 机器人感知 / 机器人学\n"
        ),
    )
    parser.add_argument("--model", default=DEFAULT_MODEL,
                        help=f"传给 PaperGrep.py 的 LLM 模型（默认：{DEFAULT_MODEL}）")
    parser.add_argument("--yes", action="store_true",
                        help="传给 PaperGrep.py：跳过交互式审核，自动批准入库（默认仍需人工 y/N 确认）")
    parser.add_argument("--papers", type=int, default=None,
                        help="传给 FetchWebArchive.py 的翻取篇数（默认沿用其自身默认值 200）")
    parser.add_argument("--skip-fetch", action="store_true",
                        help="跳过抓取步骤，直接用现有 webarchive 进行分析")
    return parser


def main():
    args = build_arg_parser().parse_args()

    # --- 预校验（Preflight）：抓取耗时长，先确认前提条件 ---
    missing = [s for s in (FETCH_SCRIPT, ANALYSIS_SCRIPT)
               if not os.path.isfile(os.path.join(ROOT, s))]
    if missing:
        print(f"[ERROR] 缺少必需脚本：{', '.join(missing)}（应位于 {ROOT}）")
        return 1
    if not args.skip_fetch and importlib.util.find_spec("playwright") is None:
        print("[ERROR] 未安装 Playwright，无法抓取。请先执行：")
        print("        pip3 install playwright && python3 -m playwright install chromium")
        return 1

    print_mapping()

    total = 1 + (0 if args.skip_fetch else 1) + len(PIPELINE)
    step = 0
    results = []

    # --- 步骤 1：清理缓存目录 ---
    step += 1
    banner(f"步骤 {step}/{total}  清理缓存目录")
    clean_rc = 0
    for t in PIPELINE:
        if clean_dir(t["dir"]) < 0:
            clean_rc = 1
    results.append(("清理缓存目录", clean_rc))

    # --- 步骤 2：抓取 webarchive ---
    if not args.skip_fetch:
        step += 1
        fetch_cmd = [sys.executable, os.path.join(ROOT, FETCH_SCRIPT)]
        if args.papers is not None:
            fetch_cmd += ["--papers", str(args.papers)]
        banner(f"步骤 {step}/{total}  抓取 webarchive（{FETCH_SCRIPT}）")
        rc = run_cmd(fetch_cmd)
        results.append((f"抓取 webarchive（{FETCH_SCRIPT}）", rc))
        if rc != 0:
            print("\n[ERROR] 抓取步骤失败，终止后续分析以避免使用过期数据。")
            return finish(results)

    # --- 步骤 3+：逐个类别分析入库 ---
    for t in PIPELINE:
        step += 1
        title = f"分析入库 {t['dir']} → --category {t['category']}"
        banner(f"步骤 {step}/{total}  {title}")

        ok, msg, files = verify_dir(t["dir"], t["file_prefixes"])
        if files:
            print(f"  目录内容：{', '.join(files)}")
        if not ok:
            print(f"  [ERROR] {msg}")
            print(f"  [SKIP]  为避免错误归类到 --category {t['category']}，跳过该类别。")
            results.append((title, 1))
            continue
        print(f"  [OK]    {msg}")
        print()

        cmd = [sys.executable, os.path.join(ROOT, ANALYSIS_SCRIPT),
               "--dir", t["dir"], "--category", t["category"], "--model", args.model]
        if args.yes:
            cmd.append("--yes")
        results.append((title, run_cmd(cmd)))

    return finish(results)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n[INFO] 用户中断。")
        sys.exit(130)

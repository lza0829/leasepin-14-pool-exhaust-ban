#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
满池双签交错 —— 真线程对撞验收脚本（leasepin · 14-pool-exhaust-ban）

构造「上限 14、已灌 13 条活牒、只剩 1 个地址位」的满池段（料袋 pool_exh_ok），
然后用**真实 threading 线程**在屏障处同时过闸签发，制造双签交错对撞：

  波次 A（双线程决斗最后一位）：恰好 1 笔成功、1 笔败方错码=满池耗尽；
  波次 B（10 线程触顶对撞）：全部失败闭，错码一律 满池耗尽；
  全程活牒数 == 14、段内地址无重复、绝无越过上限；
  波次 C（收牒还址回翻）：释放最新一牒后水位回到 13，单签转绿并铸出证号链第 2 号，
  前证号回指 满池证-0001。

并发安全由 pool_exh_gate 的进程内 RLock + SQLite BEGIN IMMEDIATE 共同保证；
线程是真 OS 线程（非 asyncio 假并发）。

退出码：0 = 全部断言通过；1 = 任一不变量被破坏。
用法：python3 scripts/满池双签交错.py
"""
from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
import threading
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))

# 必须在导入 app.db 之前钉死独立数据目录，脚本运行不污染仓库 data-smoke。
os.environ["数据目录"] = tempfile.mkdtemp(prefix="pool_exh_dual_")
os.environ.setdefault("预置目录", str(ROOT / "fixtures"))

from app import seed, service  # noqa: E402
from app.modules.满池拒发 import pool_exh_gate as gate  # noqa: E402

SEG = "段满池"
CAP = 14
_failures: list[str] = []


def check(cond: bool, msg: str) -> None:
    print(("  [PASS] " if cond else "  [FAIL] ") + msg)
    if not cond:
        _failures.append(msg)


def 活牒与地址() -> tuple[int, list[str]]:
    c = gate._con()
    try:
        n = c.execute(
            "SELECT COUNT(*) n FROM 租牒本 WHERE 段号=? AND 态='活'", (SEG,)
        ).fetchone()["n"]
        addrs = [
            r["地址"]
            for r in c.execute(
                "SELECT 地址 FROM 租牒本 WHERE 段号=? AND 态='活'", (SEG,)
            ).fetchall()
        ]
        return int(n), addrs
    finally:
        c.close()


def 波次A_双线程决斗() -> None:
    print("\n== 波次 A：双线程屏障对撞最后一个地址位（已用 13 / 上限 14） ==")
    results: list[dict] = []
    收果锁 = threading.Lock()
    屏障 = threading.Barrier(2)

    def worker(i: int) -> None:
        屏障.wait()  # 两线程同时冲出，最大化交错
        r = gate.过闸签发(主机指纹=f"双签{i:02d}")
        with 收果锁:
            results.append(r)

    t1 = threading.Thread(target=worker, args=(1,), name="双签-甲")
    t2 = threading.Thread(target=worker, args=(2,), name="双签-乙")
    t1.start(); t2.start()
    t1.join(); t2.join()

    wins = [r for r in results if r.get("ok")]
    reds = [r for r in results if not r.get("ok")]
    check(len(results) == 2, f"两个线程都返回（收到 {len(results)} 份结果）")
    check(len(wins) == 1, f"恰好 1 笔抢到最后一位（实际成功 {len(wins)}）")
    check(len(reds) == 1, f"恰好 1 笔失败闭（实际失败 {len(reds)}）")
    check(all(r.get("错码") == gate.错码_耗尽 for r in reds),
          f"败方错码钉死 {gate.错码_耗尽}（实际 {[r.get('错码') for r in reds]}）")
    if wins:
        w = wins[0]
        check(w["已用"] == CAP and w["上限"] == CAP,
              f"胜者落笔后水位 {w['已用']}/{w['上限']}")
        check(w["证号"] == "满池证-0001",
              f"触顶同刻铸出 满池证-0001（实际 {w.get('证号')}）")
    n, addrs = 活牒与地址()
    check(n == CAP, f"对撞后活牒数 == 上限 {CAP}（实际 {n}）——无越限")
    check(len(set(addrs)) == CAP, f"段内地址无重复（{len(addrs)} 牒 / {len(set(addrs))} 址）")
    览 = gate.闸览()
    check(览["可签"] is False and 览["耗尽"] is True, "水位灯此刻为耗尽·拒签，不画可签")


def 波次B_十线程触顶对撞() -> None:
    print("\n== 波次 B：触顶态 10 线程交错再签（已用 14 / 上限 14） ==")
    results: list[dict] = []
    收果锁 = threading.Lock()
    屏障 = threading.Barrier(10)

    def worker(i: int) -> None:
        屏障.wait()
        r = gate.过闸签发(主机指纹=f"撞顶{i:02d}")
        with 收果锁:
            results.append(r)

    threads = [threading.Thread(target=worker, args=(i,), name=f"撞顶-{i:02d}") for i in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    check(len(results) == 10, "10 个线程全部返回")
    check(all(not r.get("ok") for r in results), "10 笔全部失败闭")
    check(all(r.get("错码") == gate.错码_耗尽 for r in results),
          f"错码一律 {gate.错码_耗尽}（前缀满池）")
    n, addrs = 活牒与地址()
    check(n == CAP, f"连点/并发后活牒仍为 {CAP}（实际 {n}），满池证栏不因并发变花")
    check(len(set(addrs)) == CAP, "地址仍无重复")
    链 = gate.读证全景(SEG)["链"]
    check([c["证号"] for c in 链] == ["满池证-0001"],
          f"触顶对撞没有重复铸证/没有证链错乱（链={[c['证号'] for c in 链]}）")


def 波次C_收牒还址回翻() -> None:
    print("\n== 波次 C：收牒还址 → 水位回翻 → 单签转绿 → 证链第 2 号 ==")
    rel = service.收牒还址()
    check(rel.get("ok") is True, f"收牒还址成功：{rel.get('牒号')}")
    览 = gate.闸览()
    check(览["已用"] == CAP - 1 and 览["可签"] is True,
          f"还址后水位回翻 {览['已用']}/{览['上限']}，灯转可签")
    ok = gate.过闸签发(主机指纹="回翻复签")
    check(ok.get("ok") is True, f"收牒后正例须绿：{ok.get('牒号')} -> {ok.get('地址')}")
    check(ok.get("地址") == "10.8.14.23",
          f"复用刚还回的末址 10.8.14.23（实际 {ok.get('地址')}）")
    check(ok.get("证号") == "满池证-0002",
          f"再触顶铸 满池证-0002（实际 {ok.get('证号')}）")
    check(ok.get("满池证", {}).get("前证号") == "满池证-0001",
          "证号链回指 满池证-0001")
    n, _ = 活牒与地址()
    check(n == CAP, f"回翻复签后活牒回到 {CAP}（实际 {n}）")
    导 = gate.导出水文()
    print(f"  导出已用/上限：已用={导['已用']} 上限={导['上限']} 证号={导['证号']} 段号={导['段号']}")
    check(导["已用"] == CAP and 导["上限"] == CAP, "导出摘要已用与上限同屏且不拧花")


def main() -> int:
    print("=" * 72)
    print("满池双签交错 · 真线程对撞验收（pool_exh_gate / 权威=水位 / 上限=14）")
    print("=" * 72)
    seed.初始化库()
    开 = gate.开满池匣()
    if not 开.get("ok"):
        print(f"[FATAL] 开满池匣失败：{开}")
        return 1
    print(f"料袋 pool_exh_ok 挂闸：段号={开['段号']} 上限={开['上限']} 址数={开['址数']}")

    灌 = gate.灌活牒(SEG, n=CAP - 1)  # 13 活牒，留最后一位
    if not 灌.get("ok") or 灌["已用"] != CAP - 1:
        print(f"[FATAL] 预灌 13 活牒失败：{灌}")
        return 1
    print(f"预灌活牒 {灌['灌入']} 条，当前水位 {灌['已用']}/{灌['上限']}（留 1 位对撞）")

    波次A_双线程决斗()
    波次B_十线程触顶对撞()
    波次C_收牒还址回翻()

    print("\n" + "=" * 72)
    if _failures:
        print(f"FAIL：{len(_failures)} 项不变量被破坏：")
        for m in _failures:
            print("  - " + m)
        print("满池双签交错：未通过（失败闭被破坏）")
        return 1
    print("PASS：真双线程交错对撞全部失败闭；14 水位可回翻；证链与已用/上限同源一致。")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        traceback.print_exc()
        print("满池双签交错：脚本异常，按失败处理")
        raise SystemExit(1)

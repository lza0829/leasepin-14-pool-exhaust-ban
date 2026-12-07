#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
满池证半截注入 —— 半写残证注入与清理验收脚本

流程（对应联调「满池红 → 半写回空 → 无证再签红」中的半截/缺证两拍）：
  1. 用 pool_exh_ok 料袋种顶：段满池、上限 14、已用触顶 14、真证 满池证-0001；
  2. 按 pool_exh_torn 料袋裸写一行半截证（截断 JSON + 失配摘要，证号 满池证-0002），
     模拟签发与铸证同刻崩溃留下的半写残行；
  3. 残醒核验：读证全景检出残行；闸快照的已用仍只从租牒本计数（=14），
     残证不得假抬活牒；
  4. 清半截：残行删净，真证 满池证-0001 与 14 条活牒原样保留，清理幂等；
  5. 抽除真证模拟「无证」：水位权威仍裁决 满池耗尽，直连签发失败闭、活牒不涨；
  6. 导出已用/上限 JSON 到 scripts/pool_exh_水位导出.json。

退出码：0=通过；1=失败。用法：python3 scripts/满池证半截注入.py [导出路径]
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))

os.environ["数据目录"] = tempfile.mkdtemp(prefix="pool_exh_torn_")
os.environ.setdefault("预置目录", str(ROOT / "fixtures"))

from app import seed  # noqa: E402
from app.modules.满池拒发 import pool_exh_gate as gate  # noqa: E402

SEG = "段满池"
CAP = 14
TORN = "满池证-0002"
OK = "满池证-0001"
导出路径 = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "scripts" / "pool_exh_水位导出.json"

_failures: list[str] = []


def check(cond: bool, msg: str) -> None:
    print(("  [PASS] " if cond else "  [FAIL] ") + msg)
    if not cond:
        _failures.append(msg)


def 活牒数() -> int:
    c = gate._con()
    try:
        return int(c.execute(
            "SELECT COUNT(*) n FROM 租牒本 WHERE 段号=? AND 态='活'", (SEG,)
        ).fetchone()["n"])
    finally:
        c.close()


def main() -> int:
    print("=" * 72)
    print("满池证半截注入 · 残醒不抬活 / 半截清 / 缺证仍红（pool_exh_gate）")
    print("=" * 72)

    袋ok = gate.读料袋("pool_exh_ok")
    袋torn = gate.读料袋("pool_exh_torn")
    print(f"料袋 pool_exh_ok：段号={袋ok['段号']} 上限={袋ok['上限']} seed已用={袋ok['seed已用']}")
    print(f"料袋 pool_exh_torn：残证号={袋torn['证号']} 残体长度={len(袋torn['残体'])}")

    seed.初始化库()

    print("\n-- 1) seed 已用触顶（pool_exh_ok） --")
    种 = gate.种顶("pool_exh_ok")
    check(种.get("ok") is True, f"种顶成功：已用={种.get('已用')}/{种.get('上限')} 证号={种.get('证号')}")
    check(种.get("已用") == CAP and 种.get("证号") == OK, "触顶 14 且同刻铸出 满池证-0001")
    check(活牒数() == CAP, f"租牒本活牒 {CAP} 条")

    print("\n-- 2) 注入半截证（pool_exh_torn 裸写残行） --")
    注 = gate.注入半截证("pool_exh_torn")
    check(注.get("ok") is True and 注.get("注入证号") == TORN, f"残行已注入：{注.get('注入证号')}")

    print("\n-- 3) 残醒核验：检出残证，但水位不被残证抬高 --")
    全景 = gate.读证全景(SEG)
    坏 = [b for b in 全景["半截"] if b["证号"] == TORN]
    check(len(坏) == 1, f"读证全景检出半截行（原因：{坏[0]['原因'] if 坏 else '未检出'}）")
    闸 = gate.闸览(SEG)
    check(闸["已用"] == CAP and 闸["上限"] == CAP,
          f"闸快照已用/上限仍为 {闸['已用']}/{闸['上限']}（源自租牒本，非残证）")
    check(闸["证号"] == OK, f"当前有效证仍是真证 {OK}（实际 {闸['证号']}）")
    check(活牒数() == CAP, "残醒后活牒数未被假抬（仍为 14）")
    红试 = gate.过闸签发(主机指纹="残态试签")
    check(红试.get("ok") is False and 红试.get("错码") == gate.错码_耗尽,
          f"残证存在时签发仍按水位红：{红试.get('错码')}")
    check(活牒数() == CAP, "红试未新增活牒")

    print("\n-- 4) 清半截：删残行、留真证、幂等 --")
    清 = gate.清半截证(SEG)
    check(TORN in 清["清掉"], f"半截残行已清：{清['清掉']}")
    全景2 = gate.读证全景(SEG)
    check([c["证号"] for c in 全景2["链"]] == [OK],
          f"清后证链只剩真证 {OK}（实际 {[c['证号'] for c in 全景2['链']]}）")
    check(全景2["半截"] == [], "无残留半截")
    清2 = gate.清半截证(SEG)
    check(清2["清掉"] == [], "清理幂等（第二次无可清）")
    check(活牒数() == CAP, "清证不动租牒本活牒（仍 14）")

    print("\n-- 5) 抽除真证 → 无证再签红（权威只选水位） --")
    抽 = gate.抽除满池证(SEG)
    check(抽.get("删除", 0) >= 1, f"满池证已抽除（删除 {抽.get('删除')} 行），证栏回空")
    闸无 = gate.闸览(SEG)
    check(闸无["证有无"] is False and 闸无["证号"] is None, "闸快照如实报无证")
    check(闸无["权威"] == "水位" and 闸无["可签"] is False,
          "无证不改变水位权威裁决：已用 14/上限 14 → 不可签")
    缺红 = gate.过闸签发(主机指纹="无证再签")
    check(缺红.get("ok") is False and 缺红.get("错码") == "满池耗尽",
          f"缺满池证再发红，错码钉死 满池耗尽（实际 {缺红.get('错码')}）")
    check(活牒数() == CAP, "无证红后活牒仍为 14（无证却活牒上涨即错——未发生）")

    print("\n-- 6) 导出已用与上限 --")
    导 = gate.导出水文(路径=导出路径, 段号=SEG)
    check(导["已用"] == CAP and 导["上限"] == CAP and 导["段号"] == SEG,
          f"导出摘要：{json.dumps(导, ensure_ascii=False)}")
    check(导出路径.exists(), f"导出文件已写出：{导出路径}")
    if 导出路径.exists():
        落盘 = json.loads(导出路径.read_text(encoding="utf-8"))
        check(落盘["已用"] == CAP and 落盘["上限"] == CAP, "落盘 JSON 已用/上限可断言")

    print("\n" + "=" * 72)
    if _failures:
        print(f"FAIL：{len(_failures)} 项不变量被破坏：")
        for m in _failures:
            print("  - " + m)
        print("满池证半截注入：未通过")
        return 1
    print("PASS：半截证可检出可清、不抬活；缺证仍按水位失败闭；已用/上限已导出。")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        traceback.print_exc()
        print("满池证半截注入：脚本异常，按失败处理")
        raise SystemExit(1)

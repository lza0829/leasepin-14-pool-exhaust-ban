# -*- coding: utf-8 -*-
"""
验收：test_满池证半截清

用 scripts/满池证半截注入.py 同款 pool_exh_torn 料袋，向满池证表裸写一行
半写残证（截断 JSON + 假摘要）。要求：
  1. 残醒即被识别为半截（读证全景/闸览能报出证号与原因）；
  2. 残证不得假抬活牒——已用始终只从租牒本活牒计数，保持 14；
  3. 清闸把半截残行删净，完好的 pool_exh_ok 证（满池证-0001）保留；
  4. 清理幂等；清后水位裁决不变（仍耗尽、不可签）。
"""
import json
import sys
from pathlib import Path

import pytest

_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from app.modules.满池拒发 import pool_exh_gate as gate  # noqa: E402

CAP = 14
SEG = "段满池"
TORN证号 = "满池证-0002"
OK证号 = "满池证-0001"


def test_半截料袋存在且为残料():
    袋 = gate.读料袋("pool_exh_torn")
    assert 袋["料袋名"] == "pool_exh_torn"
    assert 袋["证号"] == TORN证号
    with pytest.raises(json.JSONDecodeError):
        json.loads(袋["残体"])  # 残体本身必须是截断的


def test_半截证注入_识别_清除_不抬活(pool_client):
    client = pool_client

    # 完好态：seed 已用触顶，有 pool_exh_ok 铸出的真证
    seed = client.post("/api/满池种顶", json={"料袋": "pool_exh_ok"}).json()
    assert seed["ok"] is True and seed["证号"] == OK证号

    def 活牒数() -> int:
        rows = client.get("/api/列表/租牒本").json()
        return sum(1 for r in rows if r["态"] == "活")

    assert 活牒数() == CAP

    # 注入半截证（与 scripts/满池证半截注入.py 同一料袋、同一入口）
    inj = client.post("/api/满池半截注入").json()
    assert inj["ok"] is True
    assert inj["注入证号"] == TORN证号
    assert inj["料袋"] == "pool_exh_torn"

    # 残醒：读证全景必须检出残行
    全景 = client.get("/api/满池证").json()
    assert 全景["ok"] is True
    坏 = [b for b in 全景["半截"] if b["证号"] == TORN证号]
    assert len(坏) == 1, 全景["半截"]
    assert 坏[0]["原因"]  # 有明确失校原因
    链项 = next(c for c in 全景["链"] if c["证号"] == TORN证号)
    assert 链项["有效"] is False

    # 关键 invariant：半截残醒后禁止假抬活
    闸 = client.get("/api/满池闸").json()
    assert 闸["已用"] == CAP          # 水位只认租牒本
    assert 闸["上限"] == CAP
    assert 闸["耗尽"] is True and 闸["可签"] is False
    assert 闸["证号"] == OK证号       # 当前有效证仍是真证，残证不顶替
    assert 活牒数() == CAP
    览 = client.get("/api/址况览").json()
    assert 览["牒活"] == CAP

    # 清半截
    clr = client.post("/api/满池半截清").json()
    assert clr["ok"] is True
    assert TORN证号 in clr["清掉"]
    # 回执的 半截 是本次清掉的残行清单（含该残证与其失校原因）
    assert any(b["证号"] == TORN证号 and b["原因"] for b in clr["半截"])

    # 清后：残行消失，真证与链保留
    全景2 = client.get("/api/满池证").json()
    assert [c["证号"] for c in 全景2["链"]] == [OK证号]
    assert 全景2["半截"] == []
    assert 全景2["当前"]["证号"] == OK证号
    assert 全景2["当前"]["已用"] == CAP and 全景2["当前"]["上限"] == CAP

    闸2 = client.get("/api/满池闸").json()
    assert 闸2["已用"] == CAP and 闸2["上限"] == CAP
    assert 闸2["可签"] is False and 闸2["证有无"] is True
    assert 活牒数() == CAP  # 清证不动牒

    # 幂等：再清一次无可清
    clr2 = client.post("/api/满池半截清").json()
    assert clr2["清掉"] == []

    # 残证从未参与拒签权威：此时签发依旧按水位红（不是按残证状态）
    client.post("/api/塞入发现笺", json={"主机指纹": "清后试签"})
    red = client.post("/api/签发租牒").json()
    assert red["ok"] is False
    assert red["错码"] == gate.错码_耗尽 == "满池耗尽"
    assert 活牒数() == CAP


def test_直连清闸同样可用(tmp_path, monkeypatch):
    """不经过 HTTP，模块自身在临时库上完成注入→扫描→清理闭环。"""
    monkeypatch.setenv("数据目录", str(tmp_path / "direct"))
    monkeypatch.setenv("预置目录", str(_BACKEND.parent / "fixtures"))
    from app import seed
    seed.初始化库()
    assert gate.种顶()["ok"] is True
    assert gate.注入半截证()["注入证号"] == TORN证号
    扫描 = gate.读证全景()["半截"]
    assert any(b["证号"] == TORN证号 for b in 扫描)
    清 = gate.清半截证()
    assert TORN证号 in 清["清掉"]
    assert gate.闸览()["已用"] == CAP

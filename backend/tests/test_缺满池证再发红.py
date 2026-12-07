# -*- coding: utf-8 -*-
"""
验收：test_缺满池证再发红

联调链最后一拍：满池红 → 收牒可签 → 半写回空（见 test_满池证半截清）→
**无证再签红**。

把整段满池证抽除（模拟满池证栏空白/证号链丢失）后：
  * 闸快照必须如实报 证有无=False、证号=None；
  * 但水位已用=14、上限=14，唯一权威（水位灯）仍裁决不可签；
  * HTTP 签发与模块直连签发都必须失败闭，错码钉死 满池耗尽（前缀满池）；
  * 活牒数保持 14——「无证却活牒上涨即错」被钉死。
"""
import sys
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from app.modules.满池拒发 import pool_exh_gate as gate  # noqa: E402

CAP = 14
SEG = "段满池"


def test_缺证但水位触顶_HTTP再签红_不涨牒(pool_client):
    client = pool_client
    assert client.post("/api/满池种顶", json={"料袋": "pool_exh_ok"}).json()["ok"] is True

    # 先确认有证
    assert client.get("/api/满池闸").json()["证有无"] is True

    # 抽除满池证：证栏回空
    rm = client.post("/api/满池证抽除").json()
    assert rm["ok"] is True
    assert rm["段号"] == SEG
    assert rm["删除"] >= 1

    闸 = client.get("/api/满池闸").json()
    assert 闸["挂闸"] is True
    assert 闸["证有无"] is False
    assert 闸["满池证"] is None
    assert 闸["证号"] is None
    # 权威仍是水位，且水位仍触顶
    assert 闸["权威"] == gate.闸权威 == "水位"
    assert 闸["已用"] == CAP and 闸["上限"] == CAP
    assert 闸["可签"] is False and 闸["耗尽"] is True

    # 址核位同样交「满池证有无=否」+ 已用/上限
    核 = client.get("/api/址核位").json()
    assert 核["段号"] == SEG
    assert 核["满池证有无"] is False
    assert 核["已用"] == CAP and 核["上限"] == CAP

    # 无证再签：HTTP 主链红
    client.post("/api/塞入发现笺", json={"主机指纹": "缺证试签"})
    red = client.post("/api/签发租牒").json()
    assert red["ok"] is False
    assert red["红"] is True
    assert red["错码"] == "满池耗尽"
    assert red["错码"].startswith("满池")
    assert red["已用"] == CAP and red["上限"] == CAP

    # 活牒不得上涨
    assert client.get("/api/址况览").json()["牒活"] == CAP
    活 = [r for r in client.get("/api/列表/租牒本").json() if r["态"] == "活"]
    assert len(活) == CAP

    # 模块直连同一闸口同样失败闭（旁路段票串不进：任何调用方都过这一道）
    direct = gate.过闸签发(主机指纹="缺证直连试签")
    assert direct["ok"] is False
    assert direct["错码"] == gate.错码_耗尽
    assert gate.闸览()["已用"] == CAP
    assert sum(1 for r in gate._con().execute(
        "SELECT 1 FROM 租牒本 WHERE 段号=? AND 态='活'", (SEG,)
    ).fetchall()) == CAP


def test_证链权威不参与裁决_缺证与残证结论一致(tmp_path, monkeypatch):
    """同一水位下，有证/缺证/残证三种证状态的裁决必须完全一致（权威只选一）。"""
    monkeypatch.setenv("数据目录", str(tmp_path / "auth"))
    monkeypatch.setenv("预置目录", str(_BACKEND.parent / "fixtures"))
    from app import seed
    seed.初始化库()
    gate.种顶()

    def 裁决():
        return gate.过闸签发(主机指纹="权威比对")["错码"]

    assert gate.闸览()["证有无"] is True
    assert 裁决() == "满池耗尽"

    gate.抽除满池证()
    assert gate.闸览()["证有无"] is False
    assert 裁决() == "满池耗尽"

    gate.注入半截证()
    assert len(gate.读证全景()["半截"]) == 1
    assert 裁决() == "满池耗尽"
    assert gate.闸览()["已用"] == CAP

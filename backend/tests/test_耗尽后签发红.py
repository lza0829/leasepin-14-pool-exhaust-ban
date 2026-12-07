# -*- coding: utf-8 -*-
"""
验收：test_耗尽后签发红

叙事链：灌满 14 条活牒（点验 14 个水位逐级可翻）→ 第 14 笔同刻铸出满池证
（段号/已用/上限/证号四要素）→ 第 15 笔签发必须红，败方错码钉死为前缀「满池」
的 满池耗尽 → 活牒不得越过上限 → 可翻到满池证、址核位同交四件 → 导出已用与上限。

权威口径：水位灯（租牒本活牒计数 vs 段钉上限 14）为唯一拒签权威。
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


def test_闸权威只选水位():
    """权威只能选一：纯判定函数在触顶时红、未满时绿，且不读任何证。"""
    assert gate.闸权威 == "水位"
    assert gate.判水位(CAP, CAP)["错码"] == gate.错码_耗尽 == "满池耗尽"
    assert gate.判水位(CAP - 1, CAP)["可签"] is True


def test_十四水位灌满_触顶铸证_再签红_读证导出(pool_client, tmp_path):
    client = pool_client

    # 挂上 pool_exh_ok 料袋：网段匣主写开匣 + 钉上限 14
    opened = client.post("/api/满池开匣", json={"料袋": "pool_exh_ok"}).json()
    assert opened["ok"] is True
    assert opened["段号"] == SEG and opened["上限"] == CAP

    # 逐级灌满：点验 14 个水位，每一级 已用=i、可签=(i<14)
    for i in range(1, CAP + 1):
        jian = client.post(
            "/api/塞入发现笺", json={"主机指纹": f"满机{i:02d}"}
        ).json()
        assert jian["ok"] is True, jian

        issued = client.post("/api/签发租牒").json()
        assert issued["ok"] is True, f"第 {i} 笔应成功：{issued}"

        闸 = client.get("/api/满池闸").json()
        assert 闸["挂闸"] is True
        assert 闸["段号"] == SEG
        assert 闸["已用"] == i
        assert 闸["上限"] == CAP
        assert bool(闸["可签"]) == (i < CAP), f"水位 {i} 灯色错误"
        assert 闸["权威"] == "水位"

        if i < CAP:
            assert issued.get("证号") is None
            assert 闸["证有无"] is False
        else:
            # 第 14 笔触顶：签发与满池证同刻
            assert issued["证号"] == "满池证-0001"
            assert issued["满池证"]["已用"] == CAP
            assert issued["满池证"]["上限"] == CAP
            assert 闸["证号"] == "满池证-0001"
            assert 闸["证有无"] is True

    # 耗尽后再签：必须红，错码钉死且前缀「满池」
    client.post("/api/塞入发现笺", json={"主机指纹": "满机十五"})
    red = client.post("/api/签发租牒").json()
    assert red["ok"] is False
    assert red.get("红") is True
    assert red["错码"] == "满池耗尽"
    assert red["错码"] == gate.错码_耗尽
    assert red["错码"].startswith("满池")
    assert red["段号"] == SEG
    assert red["已用"] == CAP and red["上限"] == CAP
    assert red["证号"] == "满池证-0001"

    # 失败闭：活牒数悄悄越过上限即错
    览 = client.get("/api/址况览").json()
    assert 览["牒活"] == CAP
    活牒行 = [r for r in client.get("/api/列表/租牒本").json() if r["态"] == "活"]
    assert len(活牒行) == CAP
    assert len({r["地址"] for r in 活牒行}) == CAP  # 地址无重复

    # 须能翻到满池证：段号、已用、上限、证号 同屏同源
    cert_resp = client.get("/api/满池证").json()
    assert cert_resp["ok"] is True
    cert = cert_resp["当前"]
    assert cert is not None
    assert cert["证号"] == "满池证-0001"
    assert cert["段号"] == SEG
    assert cert["已用"] == CAP
    assert cert["上限"] == CAP
    assert cert["链序"] == 1 and cert["前证号"] is None

    # 址核位交段号、满池证有无、已用、上限
    核 = client.get("/api/址核位").json()
    assert 核["段号"] == SEG
    assert 核["满池证有无"] is True
    assert 核["已用"] == CAP
    assert 核["上限"] == CAP
    assert 核["闸权威"] == "水位"

    # 网段匣页与租牒本页同源：都能看到段满池与带段号的活牒
    匣行 = client.get("/api/列表/网段匣").json()
    assert any(r["段号"] == SEG and r["态"] == "开" for r in 匣行)
    牒行 = client.get("/api/列表/租牒本").json()
    assert all(r.get("段号") == SEG for r in 牒行 if r["态"] == "活")

    # 导出已用与上限（文件 + 接口两种导出）
    out_file = tmp_path / "pool_exh_water.json"
    payload = gate.导出水文(路径=str(out_file), 段号=SEG)
    saved = json.loads(out_file.read_text(encoding="utf-8"))
    assert saved["段号"] == SEG
    assert saved["已用"] == CAP and saved["上限"] == CAP
    assert saved["证号"] == "满池证-0001"
    assert payload["已用"] == CAP and payload["上限"] == CAP
    exported = client.get("/api/满池导出").json()
    assert exported["已用"] == CAP and exported["上限"] == CAP

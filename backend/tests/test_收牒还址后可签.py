# -*- coding: utf-8 -*-
"""
验收：test_收牒还址后可签

满池红态（seed 已用触顶=14，pool_exh_ok 料袋）→ 收牒还址使水位回翻到 13
（14 个水位可回翻）→ 再签正例必须绿，且复用刚还的段内地址；
再次触顶铸出证号链第 2 号，前证号回指第 1 号（满池号与段号同屏、已用上限同屏）。
"""
import sys
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from app.modules.满池拒发 import pool_exh_gate as gate  # noqa: E402

CAP = 14
SEG = "段满池"
还址 = "10.8.14.23"


def test_seed已用触顶_满池红(pool_client):
    client = pool_client
    seed = client.post("/api/满池种顶", json={"料袋": "pool_exh_ok"}).json()
    assert seed["ok"] is True, seed
    assert seed["已用"] == CAP and seed["上限"] == CAP
    assert seed["证号"] == "满池证-0001"

    闸 = client.get("/api/满池闸").json()
    assert 闸["挂闸"] is True
    assert 闸["段号"] == SEG
    assert 闸["已用"] == CAP and 闸["上限"] == CAP
    assert 闸["可签"] is False and 闸["耗尽"] is True
    assert 闸["证有无"] is True and 闸["证号"] == "满池证-0001"

    # 触顶态签发仍红（与 test_耗尽后签发红 同口径）
    client.post("/api/塞入发现笺", json={"主机指纹": "触顶试签"})
    red = client.post("/api/签发租牒").json()
    assert red["ok"] is False
    assert red["错码"] == gate.错码_耗尽 == "满池耗尽"


def test_收牒还址_水位回翻_再签绿_证链递增(pool_client):
    client = pool_client
    assert client.post("/api/满池种顶", json={"料袋": "pool_exh_ok"}).json()["ok"] is True

    # 收牒还址：底座主链释放最新一牒（即灌满的第 14 牒，地址 .23）
    rel = client.post("/api/收牒还址").json()
    assert rel["ok"] is True, rel
    assert rel["牒号"]

    闸 = client.get("/api/满池闸").json()
    assert 闸["已用"] == CAP - 1
    assert 闸["上限"] == CAP
    assert 闸["可签"] is True
    assert 闸["耗尽"] is False
    # 旧满池证仍是历史证据，但水位权威已放行
    assert 闸["证号"] == "满池证-0001"

    # 收牒复测：正例须绿
    jian = client.post("/api/塞入发现笺", json={"主机指纹": "满机复签"}).json()
    assert jian["ok"] is True
    ok = client.post("/api/签发租牒").json()
    assert ok["ok"] is True, ok
    assert ok["段号"] == SEG
    assert ok["地址"] == 还址, f"应复用刚还回的地址 {还址}，实际 {ok.get('地址')}"
    assert ok["已用"] == CAP and ok["上限"] == CAP
    assert ok["可签"] is False
    # 再次触顶 → 证号链第 2 号，回指第 1 号
    assert ok["证号"] == "满池证-0002"
    assert ok["满池证"]["前证号"] == "满池证-0001"

    链 = client.get("/api/满池证链").json()
    assert [c["证号"] for c in 链["链"]] == ["满池证-0001", "满池证-0002"]
    assert all(c["段号"] == SEG for c in 链["链"])

    # 同屏断言：满池号与段号、已用与上限在同一份闸快照
    闸2 = client.get("/api/满池闸").json()
    assert 闸2["证号"] == "满池证-0002"
    assert 闸2["段号"] == SEG
    assert (闸2["已用"], 闸2["上限"]) == (CAP, CAP)

    # 活牒回到 14，且未越过上限
    assert client.get("/api/址况览").json()["牒活"] == CAP
    核 = client.get("/api/址核位").json()
    assert 核["核对位"] == "通过"
    assert 核["已用"] == CAP and 核["上限"] == CAP
    assert 核["满池证号"] == "满池证-0002"

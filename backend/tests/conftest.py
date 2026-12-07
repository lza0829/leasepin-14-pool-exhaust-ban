# -*- coding: utf-8 -*-
"""满池拒发验收测试共享夹具：每个用例独立临时数据目录，互不串库。"""
import sys
from pathlib import Path

import pytest

_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


@pytest.fixture()
def pool_client(tmp_path, monkeypatch):
    """指向临时库的 TestClient；启动时 seed 会按 预置目录 装载料袋。"""
    monkeypatch.setenv("数据目录", str(tmp_path / "leasepin_data"))
    monkeypatch.setenv("预置目录", str(_BACKEND.parent / "fixtures"))
    with TestClient(app) as client:
        client.post("/api/址面卸净")
        yield client

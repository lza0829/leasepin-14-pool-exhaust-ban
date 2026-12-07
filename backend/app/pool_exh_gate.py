# -*- coding: utf-8 -*-
"""
pool_exh_gate 的顶层导入别名。

实现位于 ``app/modules/满池拒发/pool_exh_gate.py``（满池拒发袋内，自包含料袋
pool_exh_ok / pool_exh_torn）。本文件把 ``app.pool_exh_gate`` 直接别名为同一模块
对象，保证以下两条导入路径同源同物：

* ``from app.pool_exh_gate import 过闸签发, 错码_耗尽``
* ``from app.modules.满池拒发 import pool_exh_gate``
"""
import sys as _sys

from app.modules.满池拒发 import pool_exh_gate as _gate

_sys.modules[__name__] = _gate

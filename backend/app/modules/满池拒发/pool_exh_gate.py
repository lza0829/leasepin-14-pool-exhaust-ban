# -*- coding: utf-8 -*-
"""
pool_exh_gate.py —— 满池拒发闸（leasepin · 14-pool-exhaust-ban）

权威口径（只选一，钉死）
========================
本闸唯一的拒签权威是「水位灯」：
    已用 = 租牒本中本景段(段号) 态='活' 的牒数
    上限 = 满池段钉.上限（料袋 pool_exh_ok 钉为 14）
    可签 = 已用 < 上限
满池证号链（满池证表：证号/链序/前证号/段号/已用/上限/摘要）只是在「触顶那一笔」
与签发同事务铸出的证据链，供翻验、同屏展示与事后对拍，**永不参与放行判定**。
这样缺证（test_缺满池证再发红）、半截残证（test_满池证半截清）都不会改变水位裁决，
已用/上限摘要也不会因两套权威拧花。

失败闭
======
过闸签发在一把进程内 RLock + 一个 SQLite `BEGIN IMMEDIATE` 事务内完成
「计数 → 判顶 → 分配段内最低空址 → 写发现笺/租牒本/主机谱 → 触顶同刻铸满池证」。
任一步异常即 ROLLBACK：不留超上限活牒，不留半截证。耗尽仍发的败方错码钉死为
`满池耗尽`（前缀「满池」）。

自包含
======
本袋只使用自己的料袋 pool_exh_ok / pool_exh_torn 与自有表 满池段钉 / 满池证，
不引用任何邻题模块的料名、常量或表结构。
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from app.db import data_dir

# ---------------------------------------------------------------- 钉死口径

闸权威 = "水位"                 # 唯一权威标识；不得改成证链
证号前缀 = "满池证"
错码_耗尽 = "满池耗尽"          # 耗尽仍发：败方错码，前缀「满池」，钉死
错码_越限 = "满池越限"          # 已用 > 上限 的腐蚀态：同样失败闭
错码_无钉 = "满池无钉"          # 段未挂满池闸
错码_无位 = "满池无址"          # 计数有位但段内址表已尽（口径拧花）：失败闭

默认段号 = "段满池"
默认上限 = 14
料袋_ok = "pool_exh_ok"
料袋_torn = "pool_exh_torn"

_闸锁 = threading.RLock()       # 真线程对撞时的进程内互斥；IMMEDIATE 再兜跨连接


# ---------------------------------------------------------------- 路径与连接

def 预置目录() -> Path:
    return Path(os.environ.get(
        "预置目录",
        str(Path(__file__).resolve().parents[4] / "fixtures"),
    ))


def 料袋路径(料袋名: str) -> Path:
    return 预置目录() / f"{料袋名}.json"


def 读料袋(料袋名: str = 料袋_ok) -> dict[str, Any]:
    return json.loads(料袋路径(料袋名).read_text(encoding="utf-8"))


def _con() -> sqlite3.Connection:
    data_dir().mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(data_dir() / "leasepin.db", isolation_level=None, timeout=30)
    c.row_factory = sqlite3.Row
    return c


def 确保表(c: sqlite3.Connection) -> None:
    """幂等建表/补列。DDL 在 autocommit 连接上立即生效，不占用业务事务。"""
    c.execute(
        """
        CREATE TABLE IF NOT EXISTS 满池段钉(
          段号 TEXT PRIMARY KEY,
          上限 INTEGER NOT NULL,
          起始址 TEXT,
          结束址 TEXT,
          证序 INTEGER NOT NULL DEFAULT 0,
          权威 TEXT NOT NULL DEFAULT '水位',
          料袋 TEXT
        )
        """
    )
    c.execute(
        """
        CREATE TABLE IF NOT EXISTS 满池证(
          证号 TEXT PRIMARY KEY,
          段号 TEXT NOT NULL,
          链序 INTEGER NOT NULL,
          前证号 TEXT,
          已用 INTEGER NOT NULL,
          上限 INTEGER NOT NULL,
          体 TEXT NOT NULL,
          摘要 TEXT NOT NULL,
          态 TEXT NOT NULL DEFAULT '全',
          刻 TEXT NOT NULL
        )
        """
    )
    cols = {r[1] for r in c.execute("PRAGMA table_info(租牒本)")}
    if "段号" not in cols:
        c.execute("ALTER TABLE 租牒本 ADD COLUMN 段号 TEXT")


# ---------------------------------------------------------------- 纯口径

def 址表展开(起始址: str, 结束址: str) -> list[str]:
    """把同 /24 段的起止（末段为十进制序号）展开为有序地址表。"""
    前缀s, 末s = 起始址.rsplit(".", 1)
    前缀e, 末e = 结束址.rsplit(".", 1)
    if 前缀s != 前缀e:
        raise ValueError(f"满池段起止不在同一 /24：{起始址}~{结束址}")
    return [f"{前缀s}.{i}" for i in range(int(末s), int(末e) + 1)]


def 判水位(已用: int, 上限: int) -> dict[str, Any]:
    """唯一权威判定（纯函数，便于断言权威只选水位）。"""
    return {
        "权威": 闸权威,
        "已用": int(已用),
        "上限": int(上限),
        "可签": int(已用) < int(上限),
        "错码": None if int(已用) < int(上限) else 错码_耗尽,
    }


def _时间戳() -> str:
    return datetime.now().isoformat(timespec="microseconds")


def _next序号(c: sqlite3.Connection, 前缀: str) -> str:
    """与底座同口径的共享序号（元.序号），保证 牒/笺/谱 号与租牒本主链连续。"""
    c.execute("CREATE TABLE IF NOT EXISTS 元(键 TEXT PRIMARY KEY, 值 TEXT NOT NULL)")
    c.execute("INSERT OR IGNORE INTO 元(键,值) VALUES('序号','0')")
    n = int(c.execute("SELECT 值 FROM 元 WHERE 键='序号'").fetchone()["值"]) + 1
    c.execute("UPDATE 元 SET 值=? WHERE 键='序号'", (str(n),))
    return f"{前缀}-{n:04d}"


# ---------------------------------------------------------------- 段钉（网段匣主写）

def 开满池匣(料袋名: str = 料袋_ok, 段号: str | None = None) -> dict[str, Any]:
    """读 pool_exh_ok 料袋，向 网段匣 主写开匣行，并钉下上限。"""
    袋 = 读料袋(料袋名)
    seg = 段号 or str(袋["段号"])
    上限 = int(袋["上限"])
    址表 = 址表展开(袋["起始址"], 袋["结束址"])
    with _闸锁:
        c = _con()
        try:
            确保表(c)
            c.execute("BEGIN IMMEDIATE")
            c.execute(
                "INSERT OR IGNORE INTO 网段匣(段号,起始址,结束址,掩码文,态) "
                "VALUES(?,?,?,?,?)",
                (seg, 袋["起始址"], 袋["结束址"], str(袋.get("掩码文", "24")), "开"),
            )
            c.execute(
                "INSERT INTO 满池段钉(段号,上限,起始址,结束址,证序,权威,料袋) "
                "VALUES(?,?,?,?,0,?,?) "
                "ON CONFLICT(段号) DO UPDATE SET "
                "上限=excluded.上限, 起始址=excluded.起始址, 结束址=excluded.结束址, "
                "权威=excluded.权威, 料袋=excluded.料袋",
                (seg, 上限, 袋["起始址"], 袋["结束址"], 闸权威, 料袋名),
            )
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise
        finally:
            c.close()
    return {"ok": True, "段号": seg, "上限": 上限, "址数": len(址表), "料袋": 料袋名}


def 取钉(c: sqlite3.Connection, 段号: str | None = None) -> dict[str, Any] | None:
    """供 service 在已有连接上查闸钉；无钉返回 None（底座旧链照常）。"""
    确保表(c)
    if 段号:
        r = c.execute("SELECT * FROM 满池段钉 WHERE 段号=?", (段号,)).fetchone()
    else:
        r = c.execute("SELECT * FROM 满池段钉 ORDER BY 段号 LIMIT 1").fetchone()
    return dict(r) if r else None


def _取钉新连(段号: str | None = None) -> dict[str, Any] | None:
    c = _con()
    try:
        return 取钉(c, 段号)
    finally:
        c.close()


# ---------------------------------------------------------------- 满池证（证据链）

def _证体(证: dict[str, Any]) -> str:
    return json.dumps(证, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _铸证(c: sqlite3.Connection, 段号: str, 已用: int, 上限: int) -> dict[str, Any]:
    """在调用方事务内铸下一证（链序递增、前证号回指、体摘要自校验）。"""
    seq = int(c.execute(
        "SELECT COALESCE(MAX(链序),0) m FROM 满池证 WHERE 段号=?", (段号,)
    ).fetchone()["m"]) + 1
    prev = c.execute(
        "SELECT 证号 FROM 满池证 WHERE 段号=? ORDER BY 链序 DESC LIMIT 1", (段号,)
    ).fetchone()
    证号 = f"{证号前缀}-{seq:04d}"
    证 = {
        "证号": 证号,
        "链序": seq,
        "前证号": prev["证号"] if prev else None,
        "段号": 段号,
        "已用": int(已用),
        "上限": int(上限),
        "权威": 闸权威,
        "刻": _时间戳(),
    }
    体 = _证体(证)
    摘要 = hashlib.sha256(体.encode("utf-8")).hexdigest()
    c.execute(
        "INSERT INTO 满池证(证号,段号,链序,前证号,已用,上限,体,摘要,态,刻) "
        "VALUES(?,?,?,?,?,?,?,?,?,?)",
        (证号, 段号, seq, 证["前证号"], 证["已用"], 证["上限"], 体, 摘要, "全", 证["刻"]),
    )
    return 证


def _验证行(r: sqlite3.Row) -> tuple[bool, str, dict[str, Any] | None]:
    """校验一证：残体 JSON、必备字段、证号/段号一致、体摘要。"""
    try:
        obj = json.loads(r["体"])
    except Exception as e:  # 半截截断等
        return False, f"残体不可读:{type(e).__name__}", None
    if not isinstance(obj, dict):
        return False, "证体非对象", None
    for k in ("证号", "段号", "链序", "已用", "上限"):
        if k not in obj:
            return False, f"缺字段:{k}", obj
    if obj["证号"] != r["证号"] or obj["段号"] != r["段号"]:
        return False, "证号或段号不一致", obj
    if hashlib.sha256(r["体"].encode("utf-8")).hexdigest() != r["摘要"]:
        return False, "摘要不符", obj
    if not (isinstance(obj["已用"], int) and isinstance(obj["上限"], int)):
        return False, "已用/上限非整数", obj
    return True, "", obj


def 扫描半截(c: sqlite3.Connection, 段号: str | None = None) -> list[dict[str, Any]]:
    sql = "SELECT * FROM 满池证"
    args: tuple[Any, ...] = ()
    if 段号:
        sql += " WHERE 段号=?"
        args = (段号,)
    sql += " ORDER BY 链序"
    坏 = []
    for r in c.execute(sql, args).fetchall():
        ok, 因, _ = _验证行(r)
        if not ok:
            坏.append({"证号": r["证号"], "段号": r["段号"], "原因": 因, "态": r["态"]})
    return 坏


def _最新有效证(c: sqlite3.Connection, 段号: str) -> dict[str, Any] | None:
    rows = c.execute(
        "SELECT * FROM 满池证 WHERE 段号=? ORDER BY 链序 DESC", (段号,)
    ).fetchall()
    for r in rows:
        ok, _, obj = _验证行(r)
        if ok and obj is not None:
            return obj
    return None


def 读证全景(段号: str | None = None) -> dict[str, Any]:
    """翻满池证：当前有效证（含四要素）+ 全链（带校验标记）+ 半截清单。"""
    c = _con()
    try:
        确保表(c)
        钉 = 取钉(c, 段号)
        seg = 钉["段号"] if 钉 else (段号 or 默认段号)
        rows = c.execute(
            "SELECT * FROM 满池证 WHERE 段号=? ORDER BY 链序 ASC", (seg,)
        ).fetchall()
        链 = []
        半截 = []
        for r in rows:
            ok, 因, obj = _验证行(r)
            item = {
                "证号": r["证号"], "链序": r["链序"], "前证号": r["前证号"],
                "段号": r["段号"], "已用": r["已用"], "上限": r["上限"],
                "有效": ok, "原因": 因, "态": r["态"],
            }
            链.append(item)
            if not ok:
                半截.append({"证号": r["证号"], "段号": r["段号"], "原因": 因})
        当前 = _最新有效证(c, seg)
        return {"ok": True, "段号": seg, "当前": 当前, "链": 链, "半截": 半截}
    finally:
        c.close()


def 清半截证(段号: str | None = None) -> dict[str, Any]:
    """清掉所有半截/失校验证行；只删残证，绝不改动租牒本活牒。"""
    with _闸锁:
        c = _con()
        try:
            确保表(c)
            c.execute("BEGIN IMMEDIATE")
            坏 = 扫描半截(c, 段号)
            for b in 坏:
                c.execute("DELETE FROM 满池证 WHERE 证号=?", (b["证号"],))
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise
        finally:
            c.close()
    return {"ok": True, "清掉": [b["证号"] for b in 坏], "半截": 坏}


def 抽除满池证(段号: str | None = None) -> dict[str, Any]:
    """故障注入：抽除整段满池证（模拟证栏空白/证链丢失），用于缺证再发红验收。"""
    with _闸锁:
        c = _con()
        try:
            确保表(c)
            钉 = 取钉(c, 段号)
            seg = 钉["段号"] if 钉 else (段号 or 默认段号)
            c.execute("BEGIN IMMEDIATE")
            cur = c.execute("SELECT COUNT(*) n FROM 满池证 WHERE 段号=?", (seg,)).fetchone()["n"]
            c.execute("DELETE FROM 满池证 WHERE 段号=?", (seg,))
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise
        finally:
            c.close()
    return {"ok": True, "段号": seg, "删除": int(cur)}


def 注入半截证(料袋名: str = 料袋_torn) -> dict[str, Any]:
    """按 pool_exh_torn 料袋裸写一行残证（绕过校验），模拟半写崩溃。"""
    袋 = 读料袋(料袋名)
    with _闸锁:
        c = _con()
        try:
            确保表(c)
            c.execute("BEGIN IMMEDIATE")
            c.execute(
                "INSERT INTO 满池证(证号,段号,链序,前证号,已用,上限,体,摘要,态,刻) "
                "VALUES(?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(证号) DO UPDATE SET "
                "链序=excluded.链序, 前证号=excluded.前证号, 已用=excluded.已用, "
                "上限=excluded.上限, 体=excluded.体, 摘要=excluded.摘要, "
                "态=excluded.态, 刻=excluded.刻",
                (
                    袋["证号"], 袋["段号"], int(袋["链序"]), 袋.get("前证号"),
                    int(袋["已用"]), int(袋["上限"]), 袋["残体"], 袋["残摘要"],
                    str(袋.get("注入态", "半截")), _时间戳(),
                ),
            )
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise
        finally:
            c.close()
    return {
        "ok": True, "料袋": 料袋名, "注入证号": 袋["证号"],
        "段号": 袋["段号"], "残体头": str(袋["残体"])[:24],
    }


# ---------------------------------------------------------------- 同源水位

def _活牒数(c: sqlite3.Connection, 段号: str) -> int:
    return int(c.execute(
        "SELECT COUNT(*) n FROM 租牒本 WHERE 段号=? AND 态='活'", (段号,)
    ).fetchone()["n"])


def 闸览(段号: str | None = None) -> dict[str, Any]:
    """网段匣/租牒本/址笺眉/址核位 共用的唯一同源快照。"""
    c = _con()
    try:
        确保表(c)
        钉 = 取钉(c, 段号)
        if 钉 is None:
            return {
                "挂闸": False, "权威": None, "段号": 段号,
                "已用": 0, "上限": 0, "可签": None, "耗尽": None,
                "满池证": None, "证号": None, "证有无": False, "半截": [],
            }
        seg = 钉["段号"]
        已用 = _活牒数(c, seg)
        上限 = int(钉["上限"])
        水位 = 判水位(已用, 上限)
        半截 = 扫描半截(c, seg)
        证 = _最新有效证(c, seg)
        址表 = 址表展开(钉["起始址"], 钉["结束址"])
        return {
            "挂闸": True,
            "权威": 闸权威,
            "段号": seg,
            "已用": 已用,
            "上限": 上限,
            "可签": 水位["可签"],
            "耗尽": 已用 >= 上限,
            "址数": len(址表),
            "地址余": max(0, len(址表) - 已用),
            "满池证": 证,
            "证号": 证["证号"] if 证 else None,
            "证有无": 证 is not None,
            "半截": 半截,
        }
    finally:
        c.close()


def 导出水文(路径: str | Path | None = None, 段号: str | None = None) -> dict[str, Any]:
    """导出已用与上限（连同段号、证号、权威、时刻）为 JSON。"""
    览 = 闸览(段号)
    payload = {
        "导出刻": _时间戳(),
        "权威": 闸权威,
        "段号": 览.get("段号"),
        "已用": 览.get("已用"),
        "上限": 览.get("上限"),
        "可签": 览.get("可签"),
        "耗尽": 览.get("耗尽"),
        "证号": 览.get("证号"),
        "证有无": 览.get("证有无"),
    }
    if 路径 is not None:
        p = Path(路径)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload


# ---------------------------------------------------------------- 灌种（seed 已用触顶）

def 灌活牒(段号: str = 默认段号, n: int = 默认上限, 指纹前缀: str = "满机") -> dict[str, Any]:
    """直接向 租牒本/发现笺/主机谱 灌入 n 条活牒（seed 用），触顶则同刻铸证。"""
    with _闸锁:
        c = _con()
        try:
            确保表(c)
            钉 = 取钉(c, 段号)
            if 钉 is None:
                c.execute("BEGIN IMMEDIATE")
                c.execute("ROLLBACK")
                return {"ok": False, "错码": 错码_无钉, "段号": 段号}
            seg = 钉["段号"]
            上限 = int(钉["上限"])
            址表 = 址表展开(钉["起始址"], 钉["结束址"])
            c.execute("BEGIN IMMEDIATE")
            已有 = _活牒数(c, seg)
            占用 = {r["地址"] for r in c.execute(
                "SELECT 地址 FROM 租牒本 WHERE 段号=? AND 态='活'", (seg,)
            ).fetchall()}
            灌入 = 0
            for i in range(n):
                候选 = [a for a in 址表 if a not in 占用]
                if not 候选:
                    break
                地址 = 候选[0]
                占用.add(地址)
                序 = 已有 + 灌入 + 1
                指纹 = f"{指纹前缀}{序:02d}"
                笺号 = _next序号(c, "笺")
                牒号 = _next序号(c, "牒")
                谱号 = _next序号(c, "谱")
                c.execute(
                    "INSERT INTO 发现笺(笺号,主机指纹,请求类,态) VALUES(?,?,?,?)",
                    (笺号, 指纹, "发现", "答"),
                )
                c.execute(
                    "INSERT INTO 租牒本(牒号,地址,主机指纹,租约世代,态,段号) "
                    "VALUES(?,?,?,?,?,?)",
                    (牒号, 地址, 指纹, 1, "活", seg),
                )
                exist = c.execute(
                    "SELECT 1 FROM 主机谱 WHERE 主机指纹=?", (指纹,)
                ).fetchone()
                if exist:
                    c.execute(
                        "UPDATE 主机谱 SET 末址=?, 在线='是' WHERE 主机指纹=?",
                        (地址, 指纹),
                    )
                else:
                    c.execute(
                        "INSERT INTO 主机谱(谱号,主机指纹,末址,在线) VALUES(?,?,?,?)",
                        (谱号, 指纹, 地址, "是"),
                    )
                灌入 += 1
            已用 = _活牒数(c, seg)
            证 = None
            if 已用 >= 上限:
                证 = _铸证(c, seg, 已用, 上限)
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise
        finally:
            c.close()
    return {
        "ok": True, "段号": seg, "灌入": 灌入, "已用": 已用, "上限": 上限,
        "证号": 证["证号"] if 证 else None, "满池证": 证,
    }


def 种顶(料袋名: str = 料袋_ok, 段号: str | None = None) -> dict[str, Any]:
    """seed 已用触顶：开匣挂钉 → 按料袋 seed已用 灌满活牒 → 同刻有满池证。"""
    袋 = 读料袋(料袋名)
    开 = 开满池匣(料袋名, 段号)
    seg = 开["段号"]
    n = int(袋.get("seed已用", 袋["上限"]))
    灌 = 灌活牒(seg, n=n)
    return {"ok": bool(开["ok"] and 灌["ok"]), "开匣": 开, "灌种": 灌, **灌}


# ---------------------------------------------------------------- 过闸签发（唯一签发闸口）

def 过闸签发(
    主机指纹: str = "满机甲",
    段号: str | None = None,
    笺号: str | None = None,
) -> dict[str, Any]:
    """
    满池闸唯一签发入口。真实线程/并发下由 RLock + BEGIN IMMEDIATE 串行化；
    触顶即失败闭，返回钉死错码 满池耗尽，且不消费待笺、不增活牒。
    """
    with _闸锁:
        c = _con()
        try:
            确保表(c)
            c.execute("BEGIN IMMEDIATE")
            钉 = 取钉(c, 段号)
            if 钉 is None:
                c.execute("ROLLBACK")
                return {"ok": False, "红": True, "错码": 错码_无钉, "权威": 闸权威}

            seg = 钉["段号"]
            上限 = int(钉["上限"])
            已用 = _活牒数(c, seg)
            水位 = 判水位(已用, 上限)

            if 已用 > 上限:
                # 腐蚀态（例如绕过闸直接灌牒）：失败闭，绝不签发
                证 = _最新有效证(c, seg)
                c.execute("COMMIT")
                return {
                    "ok": False, "红": True, "错码": 错码_越限, "权威": 闸权威,
                    "段号": seg, "已用": 已用, "上限": 上限,
                    "证号": 证["证号"] if 证 else None, "满池证": 证,
                }

            if 已用 >= 上限:
                # 唯一权威裁决：水位见底 → 红。证在不在、残不残都不影响。
                证 = _最新有效证(c, seg)
                c.execute("COMMIT")
                return {
                    "ok": False, "红": True, "错码": 错码_耗尽, "权威": 闸权威,
                    "段号": seg, "已用": 已用, "上限": 上限,
                    "可签": False,
                    "证号": 证["证号"] if 证 else None, "满池证": 证,
                }

            # 尚有水位：在段址表内取最低未占地址
            址表 = 址表展开(钉["起始址"], 钉["结束址"])
            占用 = {
                r["地址"] for r in c.execute(
                    "SELECT 地址 FROM 租牒本 WHERE 段号=? AND 态='活'", (seg,)
                ).fetchall()
            }
            地址 = next((a for a in 址表 if a not in 占用), None)
            if 地址 is None:
                证 = _最新有效证(c, seg)
                c.execute("COMMIT")
                return {
                    "ok": False, "红": True, "错码": 错码_无位, "权威": 闸权威,
                    "段号": seg, "已用": 已用, "上限": 上限,
                    "证号": 证["证号"] if 证 else None,
                }

            # 发现笺：HTTP 主链传入已存在的待笺并消费；直连脚本则自建答笺
            if 笺号 is not None:
                jian = c.execute("SELECT * FROM 发现笺 WHERE 笺号=?", (笺号,)).fetchone()
                if jian is None or jian["态"] != "待":
                    c.execute("ROLLBACK")
                    return {"ok": False, "错码": "无待笺", "段号": seg}
                c.execute("UPDATE 发现笺 SET 态='答' WHERE 笺号=?", (笺号,))
            else:
                笺号 = _next序号(c, "笺")
                c.execute(
                    "INSERT INTO 发现笺(笺号,主机指纹,请求类,态) VALUES(?,?,?,?)",
                    (笺号, 主机指纹, "发现", "答"),
                )

            牒号 = _next序号(c, "牒")
            谱号 = _next序号(c, "谱")
            c.execute(
                "INSERT INTO 租牒本(牒号,地址,主机指纹,租约世代,态,段号) "
                "VALUES(?,?,?,?,?,?)",
                (牒号, 地址, 主机指纹, 1, "活", seg),
            )
            exist = c.execute(
                "SELECT * FROM 主机谱 WHERE 主机指纹=?", (主机指纹,)
            ).fetchone()
            if exist:
                c.execute(
                    "UPDATE 主机谱 SET 末址=?, 在线='是' WHERE 主机指纹=?",
                    (地址, 主机指纹),
                )
            else:
                c.execute(
                    "INSERT INTO 主机谱(谱号,主机指纹,末址,在线) VALUES(?,?,?,?)",
                    (谱号, 主机指纹, 地址, "是"),
                )

            新已用 = 已用 + 1
            证 = None
            if 新已用 >= 上限:
                # 签发与满池证同刻：同一事务触顶铸证，失败则整体回滚（失败闭）
                证 = _铸证(c, seg, 新已用, 上限)

            c.execute("COMMIT")
            return {
                "ok": True, "红": False, "牒号": 牒号, "笺号": 笺号,
                "地址": 地址, "段号": seg, "主机指纹": 主机指纹,
                "已用": 新已用, "上限": 上限, "可签": 新已用 < 上限,
                "权威": 闸权威,
                "证号": 证["证号"] if 证 else None, "满池证": 证,
            }
        except Exception:
            try:
                c.execute("ROLLBACK")
            except Exception:
                pass
            raise
        finally:
            c.close()

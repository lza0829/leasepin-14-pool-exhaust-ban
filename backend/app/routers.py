from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app import service

api = APIRouter(prefix="/api")


class 划段体(BaseModel):
    段号: str = Field(default="段甲")


class 发现体(BaseModel):
    主机指纹: str = Field(default="机甲")


class 满池袋体(BaseModel):
    料袋: str = Field(default="pool_exh_ok")
    段号: str | None = None


@api.get("/址况览")
def 址况览():
    return service.址况览()


@api.get("/列表/{name}")
def 列表(name: str):
    return service.列表(name)


@api.get("/址核位")
def 址核位():
    return service.址核位()


@api.post("/址面卸净")
def 址面卸净():
    return service.址面卸净()


@api.post("/开匣划段")
def 开匣划段(body: 划段体):
    return service.开匣划段(body.段号)


@api.post("/塞入发现笺")
def 塞入发现笺(body: 发现体):
    return service.塞入发现笺(body.主机指纹)


@api.post("/签发租牒")
def 签发租牒(段号: str | None = None):
    # 段号为可选查询参：缺省时由满池闸自动取唯一挂钉段；未挂钉走底座旧链。
    return service.签发租牒(段号)


@api.post("/延牒加代")
def 延牒加代():
    return service.延牒加代()


@api.post("/收牒还址")
def 收牒还址():
    return service.收牒还址()


@api.post("/记入争址阱")
def 记入争址阱():
    return service.记入争址阱()


@api.post("/合阱收址")
def 合阱收址():
    return service.合阱收址()


@api.post("/发址砍半票")
def 发址砍半票():
    return service.发址砍半票()


# ---------------------------------------------------------------- 满池拒发闸

@api.get("/满池闸")
def 满池闸(段号: str | None = None):
    return service.满池闸览(段号)


@api.get("/满池证")
def 满池证(段号: str | None = None):
    return service.满池证读(段号)


@api.get("/满池证链")
def 满池证链(段号: str | None = None):
    return service.满池证链(段号)


@api.get("/满池导出")
def 满池导出(段号: str | None = None):
    return service.满池导出(段号)


@api.post("/满池开匣")
def 满池开匣(body: 满池袋体):
    return service.满池开匣(body.料袋, body.段号)


@api.post("/满池种顶")
def 满池种顶(body: 满池袋体):
    return service.满池种顶(body.料袋, body.段号)


@api.post("/满池半截注入")
def 满池半截注入():
    return service.满池半截注入()


@api.post("/满池半截清")
def 满池半截清():
    return service.满池半截清()


@api.post("/满池证抽除")
def 满池证抽除(段号: str | None = None):
    return service.满池证抽除(段号)

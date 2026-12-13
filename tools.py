# -*- coding: utf-8 -*-
"""
tools.py —— 企业智能工作流 POC 的「工具层」

职责：
1. 用 FastAPI 暴露一个 POST 接口 /search_ticket：接收工单号，返回工单详情。
2. 数据全部是 Mock（假数据），不连接任何真实系统，方便本地一键跑通演示。

设计要点（面试可讲）：
- 「业务逻辑」search_ticket_logic() 与「接口封装」解耦：
  同一份逻辑既能给 FastAPI 接口用，也能被 workflow.py 直接 import 调用，
  这样演示时不依赖服务是否已启动，避免「接口没起 -> 流程报错」的尴尬。
- 接口层只做参数校验 + 异常转换（查不到返回 404），不写业务判断。

运行方式：
    python tools.py            # 启动服务，默认 http://127.0.0.1:8000
    浏览器打开 http://127.0.0.1:8000/docs 可直接点按钮测试接口（Swagger 文档）
"""

# ---------- 标准库 ----------
from typing import Any, Dict, Optional  # 类型标注，让代码更易读

# ---------- 第三方库 ----------
from fastapi import FastAPI, HTTPException          # Web 框架 + HTTP 异常
from pydantic import BaseModel, Field               # 请求体/响应体的数据校验
import uvicorn                                      # ASGI 服务器，用来启动应用


# ============================================================
# 1. Mock 数据：模拟企业工单系统里的几条数据
# ============================================================
# key 是工单号，value 是工单详情。真实项目里这里会换成数据库查询或工单系统 API。
MOCK_TICKETS: Dict[str, Dict[str, Any]] = {
    "T-1001": {
        "ticket_id": "T-1001",
        "title": "OA 系统无法登录",
        "status": "处理中",
        "priority": "高",
        "applicant": "张三",
        "assignee": "李四",
        "created_at": "2026-12-10 09:30:00",
        "sla_hours_left": 2,
        "description": "员工反馈 OA 登录提示『账号或密码错误』，重置密码后仍无法登录。",
    },
    "T-1002": {
        "ticket_id": "T-1002",
        "title": "打印机无法连接",
        "status": "待处理",
        "priority": "中",
        "applicant": "王五",
        "assignee": "未分配",
        "created_at": "2026-12-11 14:05:00",
        "sla_hours_left": 20,
        "description": "三楼会议室打印机显示脱机，驱动已重装无效。",
    },
    "T-1003": {
        "ticket_id": "T-1003",
        "title": "申请开通 VPN 权限",
        "status": "已完成",
        "priority": "低",
        "applicant": "赵六",
        "assignee": "孙七",
        "created_at": "2026-12-09 16:40:00",
        "sla_hours_left": 0,
        "description": "市场部新员工入职，需开通远程办公 VPN 账号。",
    },
}


# ============================================================
# 2. 业务逻辑层：纯函数，不依赖 FastAPI，谁都能调
# ============================================================
def search_ticket_logic(ticket_id: str) -> Dict[str, Any]:
    """
    根据工单号查询工单详情（Mock 实现）。

    参数：
        ticket_id: 工单号，例如 "T-1001"（内部会自动去掉首尾空格并转大写）

    返回：
        一个字典，结构固定为：
        {
            "found": True/False,      # 是否查到
            "ticket": {...} 或 None,   # 查到的工单详情
            "message": "提示信息"
        }
        注意：查不到时也正常返回（found=False），不抛异常，
        这样工作流节点可以直接把结果写进状态里，不会中断流程。
    """
    # 规范化输入：去空格 + 转大写，避免 " t-1001 " 这类输入查不到
    normalized_id = (ticket_id or "").strip().upper()

    # 在 Mock 数据里查找
    ticket = MOCK_TICKETS.get(normalized_id)

    # 命中：返回 found=True + 工单详情
    if ticket is not None:
        return {
            "found": True,
            "ticket": ticket,
            "message": f"工单 {normalized_id} 查询成功",
        }

    # 未命中：返回 found=False，并提示可用的演示工单号
    return {
        "found": False,
        "ticket": None,
        "message": (
            f"未找到工单 {normalized_id}，"
            f"当前 Mock 数据中可用的工单号：{', '.join(MOCK_TICKETS.keys())}"
        ),
    }


# ============================================================
# 3. 接口层：FastAPI 应用
# ============================================================
# 创建应用对象，title/description 会显示在 /docs 文档页顶部
app = FastAPI(
    title="Enterprise-Agent-Workflow-POC 工具服务",
    description="提供工单查询等工具接口，供 Agent 工作流调用（数据为 Mock）",
    version="0.1.0",
)


# ---- 请求体模型：规定调用方必须传什么字段 ----
class TicketRequest(BaseModel):
    # Field(..., description=...) 表示这是必填字段，并附带说明
    ticket_id: str = Field(..., description="工单号，例如 T-1001", examples=["T-1001"])


# ---- 响应体模型：规定返回给调用方的结构（字段缺失会报错，类型会自动转换） ----
class TicketResponse(BaseModel):
    found: bool                               # 是否查到工单
    ticket: Optional[Dict[str, Any]] = None   # 工单详情，查不到时为 None
    message: str                              # 提示信息


# ---- 健康检查接口：用来确认服务是否活着 ----
@app.get("/health")
def health_check() -> Dict[str, str]:
    """健康检查：访问 http://127.0.0.1:8000/health 返回 ok"""
    return {"status": "ok", "service": "ticket-tool"}


# ---- 核心接口：查询工单 ----
@app.post("/search_ticket", response_model=TicketResponse)
def search_ticket(req: TicketRequest) -> TicketResponse:
    """
    POST /search_ticket
    请求体示例：{"ticket_id": "T-1001"}
    返回：工单详情（found/ticket/message）

    查不到工单时返回 HTTP 404，body 里同样带 message 提示。
    """
    # 调用业务逻辑层（接口层不自己写判断）
    result = search_ticket_logic(req.ticket_id)

    # 查不到 -> 转成 404 异常，FastAPI 会自动包装成标准错误响应
    if not result["found"]:
        raise HTTPException(status_code=404, detail=result["message"])

    # 查到 -> 按响应模型返回
    return TicketResponse(**result)


# ============================================================
# 4. 直接运行本文件即启动服务
# ============================================================
if __name__ == "__main__":
    # host="127.0.0.1" 只允许本机访问（安全）；port=8000 是默认端口
    # 想让局域网其他机器访问，可把 host 改成 "0.0.0.0"
    uvicorn.run(app, host="127.0.0.1", port=8000)

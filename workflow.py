# -*- coding: utf-8 -*-
"""
workflow.py —— 企业智能工作流 POC 的「编排层」（基于 LangGraph）

状态机流程（3 个节点）：
    [意图识别]  ->  [调用工具]  ->  [人工审批占位]  ->  结束
                      ↑
                非工单意图时跳过工具节点，直接进入人工审批兜底

运行方式：
    python workflow.py                     # 直接跑通内置的 2 个演示用例
    USE_REMOTE_TOOL=1 python workflow.py    # 改为通过 HTTP 调用已启动的 tools.py 服务

说明：
- 本文件不依赖任何大模型 API Key，意图识别用「关键词 + 正则」规则实现，
  目的是让面试官/自己 1 分钟内就能跑通，验证的是流程编排能力而非模型能力。
  真实项目里把 intent_node 里的规则换成 LLM 调用即可（见 README「演进方向」）。
"""

# ---------- 标准库 ----------
import os                       # 读取环境变量（决定走本地调用还是远程 HTTP 调用）
import re                       # 正则表达式，从用户输入里提取工单号
from typing import Any, Dict, List, TypedDict  # 类型标注

# ---------- 第三方库 ----------
from langgraph.graph import StateGraph, START, END  # LangGraph 核心：状态图 + 起止节点
import requests                                         # HTTP 客户端（远程调用工具时用）

# ---------- 本项目模块 ----------
from tools import search_ticket_logic   # 直接复用工具层的业务逻辑（本地调用模式）


# ============================================================
# 1. 定义状态（State）：工作流里所有节点共享的「数据黑板」
# ============================================================
class AgentState(TypedDict, total=False):
    """
    状态字典：每个节点只负责往里「写自己那几个字段」，LangGraph 负责合并。

    total=False 表示这些字段都是可选的，节点可以只写其中一部分。
    """

    user_input: str          # 用户原始输入
    intent: str              # 意图识别结果：query_ticket（查工单）/ unknown（未识别）
    ticket_id: str           # 从输入中提取到的工单号
    tool_result: Dict[str, Any]  # 工具返回的原始结果
    approval_status: str     # 人工审批状态：pending / approved / rejected
    logs: List[str]          # 流转日志，记录每一步发生了什么


# ============================================================
# 2. 定义工具调用方式：本地直调（默认） / 远程 HTTP 调用（可选）
# ============================================================
def call_search_ticket(ticket_id: str) -> Dict[str, Any]:
    """
    调用「工单查询」工具，返回结构统一的字典：
    {"found": bool, "ticket": dict|None, "message": str}

    两种模式：
    - 默认（USE_REMOTE_TOOL 未设置或为 0）：直接 import 调用 tools.py 里的业务函数，
      不需要先启动服务，最稳，演示不会翻车。
    - 远程（USE_REMOTE_TOOL=1）：通过 HTTP POST 调用 http://127.0.0.1:8000/search_ticket，
      模拟真实 Agent 通过接口调用外部系统。需要先另开终端执行 python tools.py。
    """
    # 读取环境变量，默认为 "0"（本地模式）
    use_remote = os.getenv("USE_REMOTE_TOOL", "0") == "1"

    # ---- 模式 A：本地直接调用 ----
    if not use_remote:
        return search_ticket_logic(ticket_id)

    # ---- 模式 B：远程 HTTP 调用 ----
    # 工具服务地址，可用环境变量 TOOL_API_BASE 覆盖，默认本机 8000 端口
    base_url = os.getenv("TOOL_API_BASE", "http://127.0.0.1:8000")
    url = f"{base_url}/search_ticket"

    try:
        # 发 POST 请求，json= 会自动设置 Content-Type: application/json；timeout 防止卡死
        resp = requests.post(url, json={"ticket_id": ticket_id}, timeout=5)

        # 200 正常返回：直接拿 JSON
        if resp.status_code == 200:
            return resp.json()

        # 其他状态码（如 404 工单不存在）：包装成统一结构，不让流程中断
        return {
            "found": False,
            "ticket": None,
            "message": f"远程工具返回 HTTP {resp.status_code}：{resp.text}",
        }
    except requests.RequestException as exc:
        # 网络异常（服务没启动等）：同样包装成统一结构
        return {
            "found": False,
            "ticket": None,
            "message": f"远程工具调用失败（请确认已运行 python tools.py）：{exc}",
        }


# ============================================================
# 3. 定义节点（Node）：每个节点是一个函数，输入 state，输出要更新的字段
# ============================================================
def intent_node(state: AgentState) -> Dict[str, Any]:
    """节点 1：意图识别 —— 判断用户在干什么，并提取工单号。"""
    print("\n[节点 1] 意图识别")
    print(f"    输入：{state.get('user_input', '')}")

    text = state.get("user_input", "")  # 取出用户输入

    # 用正则找工单号：字母 T + 短横线 + 数字，例如 T-1001（不区分大小写）
    match = re.search(r"[tT]-\d+", text)

    # 命中：意图为「查工单」，并记录工单号（统一转大写）
    if match:
        ticket_id = match.group(0).upper()
        intent = "query_ticket"
        print(f"    识别结果：意图 = {intent}，工单号 = {ticket_id}")
    else:
        # 没找到工单号：意图未知，流程会跳过工具节点
        ticket_id = ""
        intent = "unknown"
        print(f"    识别结果：意图 = {intent}（未检测到工单号）")

    # 返回要写回 state 的字段（没写的字段保持原值）
    return {
        "intent": intent,
        "ticket_id": ticket_id,
        "logs": state.get("logs", []) + [f"意图识别 -> {intent}"],
    }


def tool_node(state: AgentState) -> Dict[str, Any]:
    """节点 2：调用工具 —— 拿着工单号去查工单系统。"""
    print("\n[节点 2] 调用工具 /search_ticket")

    ticket_id = state.get("ticket_id", "")
    print(f"    请求参数：ticket_id = {ticket_id}")

    # 调用工具（本地或远程，由环境变量决定）
    result = call_search_ticket(ticket_id)

    # 打印工具返回，便于观察
    if result.get("found"):
        ticket = result.get("ticket") or {}
        print(
            f"    工具返回：命中工单《{ticket.get('title')}》，"
            f"状态={ticket.get('status')}，优先级={ticket.get('priority')}"
        )
    else:
        print(f"    工具返回：{result.get('message')}")

    return {
        "tool_result": result,
        "logs": state.get("logs", []) + [f"工具调用 -> {result.get('message')}"],
    }


def approval_node(state: AgentState) -> Dict[str, Any]:
    """
    节点 3：人工审批（Human-in-the-loop）占位。

    当前是「占位实现」：只打印待审批信息并把状态置为 pending，
    不会真正阻塞等待人工输入 —— 这样脚本才能无人值守一键跑通。

    真实项目里的做法（LangGraph 已内置支持）：
        from langgraph.types import interrupt
        decision = interrupt({"question": "是否同意处理该工单？", "data": state["tool_result"]})
        # 人工在界面上点「同意/驳回」后，工作流从这一行恢复继续往下跑
    配套还需要给 compile() 传入 checkpointer（如 MemorySaver / PostgresSaver）用于保存断点。
    """
    print("\n[节点 3] 人工审批（占位）")

    # 取出工单信息（如果工具节点没跑，这里就是 None）
    result = state.get("tool_result") or {}
    ticket = result.get("ticket") or {}

    # 有工单：打印待审批摘要
    if ticket:
        print(
            f"    待审批：工单 {ticket.get('ticket_id')}《{ticket.get('title')}》"
            f"（状态={ticket.get('status')}，负责人={ticket.get('assignee')}）"
        )
    else:
        # 没有工单（未识别意图，或工具没查到）：打印兜底说明
        print("    待审批：无有效工单，转人工兜底处理")

    # 标记为待审批（真实场景这里会等待人工输入 approved / rejected）
    print("    审批状态：pending（等待人工确认）")

    return {
        "approval_status": "pending",
        "logs": state.get("logs", []) + ["人工审批 -> pending"],
    }


# ============================================================
# 4. 定义路由：意图识别之后走哪条边
# ============================================================
def route_after_intent(state: AgentState) -> str:
    """
    条件边的路由函数：返回「下一个节点的名称」。

    - 识别为查工单 -> 去 tool 节点
    - 其他情况     -> 直接去 approval 节点（兜底，不让流程卡死）
    """
    if state.get("intent") == "query_ticket":
        return "tool"
    return "approval"


# ============================================================
# 5. 组装状态图并编译
# ============================================================
def build_workflow():
    """构建并编译工作流，返回可直接 invoke/stream 的 graph 对象。"""
    # 用 AgentState 作为图的状态结构创建状态图
    builder = StateGraph(AgentState)

    # 注册 3 个节点：名字 -> 函数
    builder.add_node("intent", intent_node)
    builder.add_node("tool", tool_node)
    builder.add_node("approval", approval_node)

    # 设置入口：从 START 进入意图识别节点
    builder.add_edge(START, "intent")

    # 条件边：意图识别之后，根据路由函数的结果走不同分支
    builder.add_conditional_edges(
        "intent",                      # 起点节点
        route_after_intent,            # 路由函数
        {                              # 路由返回值 -> 目标节点
            "tool": "tool",
            "approval": "approval",
        },
    )

    # 固定边：工具调用 -> 人工审批
    builder.add_edge("tool", "approval")

    # 人工审批 -> 结束
    builder.add_edge("approval", END)

    # 编译成可执行对象
    return builder.compile()


# ============================================================
# 6. 运行演示
# ============================================================
def run_case(graph, user_input: str) -> None:
    """跑一个用例：打印每个节点的流转过程 + 最终状态。"""
    print("\n" + "=" * 60)
    print(f"用户输入：{user_input}")
    print("=" * 60)

    # 初始状态：只放用户输入，其他字段由节点依次填充
    initial_state: AgentState = {
        "user_input": user_input,
        "intent": "",
        "ticket_id": "",
        "tool_result": {},
        "approval_status": "",
        "logs": [],
    }

    # 用 stream 逐节点流式执行，stream_mode="updates" 表示每次只吐出「本节点更新了哪些字段」
    # 这样可以实时打印流转过程，而不是等全部跑完才看到结果
    # 同时用一个字典累积所有更新，最后得到的就是最终状态（避免再跑第二遍）
    final_state: Dict[str, Any] = dict(initial_state)
    for update in graph.stream(initial_state, stream_mode="updates"):
        # update 形如 {"节点名": {更新的字段}}
        for node_name, node_output in update.items():
            print(f"\n>>> 状态流转：节点 [{node_name}] 完成，更新字段：{list(node_output.keys())}")
            # 把本节点的更新合并进最终状态
            final_state.update(node_output)

    # 打印最终结果
    print("\n" + "-" * 60)
    print("流程结束，最终状态：")
    print(f"    意图：{final_state.get('intent')}")
    print(f"    工单号：{final_state.get('ticket_id') or '无'}")
    print(f"    审批状态：{final_state.get('approval_status')}")
    print("    流转日志：")
    for step in final_state.get("logs", []):
        print(f"        - {step}")
    print("-" * 60)


def main() -> None:
    """主函数：打印图结构 + 跑 2 个演示用例。"""
    graph = build_workflow()

    print("\n" + "#" * 60)
    print("# Enterprise-Agent-Workflow-POC 演示")
    print("# 流程：意图识别 -> 调用工具 -> 人工审批（占位）")
    print("#" * 60)

    # 尝试打印 Mermaid 流程图（纯文本，不依赖额外库；失败也不影响主流程）
    try:
        print("\n流程图（Mermaid 语法，可贴到 README / Notion 渲染）：")
        print(graph.get_graph().draw_mermaid())
    except Exception as exc:  # noqa: BLE001 —— 这里只是锦上添花，失败就跳过
        print(f"\n（流程图打印跳过：{exc}）")

    # 用例 1：正常流程，能查到工单
    run_case(graph, "帮我查一下工单 T-1001 的处理进度")

    # 用例 2：未识别意图，不含工单号 -> 跳过工具节点，直接人工兜底
    run_case(graph, "今天天气怎么样？")


# 只有直接运行本文件时才执行 main()；被其他文件 import 时不会自动跑
if __name__ == "__main__":
    main()

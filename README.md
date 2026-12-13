# Enterprise-Agent-Workflow-POC

> 企业智能工作流 Agent 最小可行原型（POC）：**意图识别 → 工具调用 → 人工审批（Human-in-the-loop）**
>
> 技术栈：Python · FastAPI · LangGraph · Pydantic
> 数据全部为 Mock，无需任何大模型 API Key，本地 1 分钟跑通。

---

## 一、项目简介

企业内部存在大量「人工操作多、系统切换频繁、异常处理依赖经验」的流程（工单查询、审批、通知等）。
本项目用最小代码量验证一件事：**用状态机编排的 Agent 工作流，能不能把这类流程串成闭环**。

当前 POC 覆盖的场景：用户用自然语言问「帮我查一下工单 T-1001 的处理进度」，
工作流自动识别意图、调用工单查询工具、最后停在人工审批节点等待确认。

### 核心设计

| 设计点 | 说明 |
| --- | --- |
| **状态机编排** | 用 LangGraph 的 `StateGraph` 定义 3 个节点 + 1 个条件分支，流程可视化、可断点、可复现 |
| **工具层解耦** | `tools.py` 里业务逻辑 `search_ticket_logic()` 与 FastAPI 接口分离，同一份逻辑既能走 HTTP，也能被工作流直接 import |
| **Human-in-the-loop** | 人工审批节点是「占位实现」，跑通不阻塞；README 给出升级为 `interrupt()` 真实中断的写法 |
| **零外部依赖** | 意图识别用「关键词 + 正则」规则实现，不依赖 LLM，保证任何机器一键跑通 |

---

## 二、架构图

```mermaid
flowchart TD
    U([用户输入]) --> A

    subgraph WF[LangGraph 状态机 workflow.py]
        A[节点1: 意图识别<br/>正则提取工单号] --> C{条件路由<br/>意图 = query_ticket ?}
        C -- 是 --> B[节点2: 调用工具<br/>call_search_ticket]
        C -- 否/未识别 --> D
        B --> D[节点3: 人工审批占位<br/>状态置为 pending]
    end

    subgraph TOOL[工具层 tools.py]
        E[(Mock 工单数据<br/>MOCK_TICKETS)]
        F[search_ticket_logic<br/>业务逻辑纯函数]
        G[FastAPI<br/>POST /search_ticket]
        E --- F
        F --- G
    end

    B -- 本地直调/import --> F
    B -- 或 HTTP POST --> G
    D --> Z([流程结束<br/>输出最终状态])

    style A fill:#E8F1FF,stroke:#4C7DFF
    style B fill:#E8F8F0,stroke:#2FB67C
    style D fill:#FFF4E5,stroke:#F5A623
    style G fill:#F3EEFF,stroke:#8B5CF6
```

**调用关系说明**

- 节点 2 默认**本地直调** `tools.py` 的业务函数（不依赖服务是否启动，最稳）。
- 设置环境变量 `USE_REMOTE_TOOL=1` 后，节点 2 改为通过 **HTTP POST** 调用 `http://127.0.0.1:8000/search_ticket`，模拟真实 Agent 调外部系统。

---

## 三、目录结构

```text
Enterprise-Agent-Workflow-POC/
├── requirements.txt   # 依赖清单
├── tools.py           # 工具层：FastAPI 接口 + Mock 工单数据
├── workflow.py        # 编排层：LangGraph 状态机（3 节点）
└── README.md          # 项目文档
```

---

## 四、运行说明

### 1. 安装依赖

```bash
pip install -r requirements.txt
```

> 建议使用 Python 3.10+（开发环境 3.12）。可先建虚拟环境：
> `python -m venv .venv` → Windows 激活 `.venv\Scripts\activate`，macOS/Linux 激活 `source .venv/bin/activate`

### 2. 跑通工作流（核心演示，无需先启动服务）

```bash
python workflow.py
```

预期终端输出（节选）：

```text
############################################################
# Enterprise-Agent-Workflow-POC 演示
# 流程：意图识别 -> 调用工具 -> 人工审批（占位）
############################################################

流程图（Mermaid 语法，可贴到 README / Notion 渲染）：
---
config:
  flowchart:
    curve: linear
---
...

用户输入：帮我查一下工单 T-1001 的处理进度
============================================================

[节点 1] 意图识别
    输入：帮我查一下工单 T-1001 的处理进度
    识别结果：意图 = query_ticket，工单号 = T-1001

>>> 状态流转：节点 [intent] 完成，更新字段：['intent', 'ticket_id', 'logs']

[节点 2] 调用工具 /search_ticket
    请求参数：ticket_id = T-1001
    工具返回：命中工单《OA 系统无法登录》，状态=处理中，优先级=高

>>> 状态流转：节点 [tool] 完成，更新字段：['tool_result', 'logs']

[节点 3] 人工审批（占位）
    待审批：工单 T-1001《OA 系统无法登录》（状态=处理中，负责人=李四）
    审批状态：pending（等待人工确认）

>>> 状态流转：节点 [approval] 完成，更新字段：['approval_status', 'logs']

------------------------------------------------------------
流程结束，最终状态：
    意图：query_ticket
    工单号：T-1001
    审批状态：pending
    流转日志：
        - 意图识别 -> query_ticket
        - 工具调用 -> 工单 T-1001 查询成功
        - 人工审批 -> pending
------------------------------------------------------------
```

脚本内置 2 个用例：
1. `帮我查一下工单 T-1001 的处理进度` —— 正常流程（走工具节点）
2. `今天天气怎么样？` —— 未识别意图，跳过工具节点，直接人工兜底

### 3. 启动工具服务（可选）

另开一个终端：

```bash
python tools.py
```

服务地址：`http://127.0.0.1:8000`

| 地址 | 用途 |
| --- | --- |
| `http://127.0.0.1:8000/docs` | Swagger 交互文档，浏览器里点按钮就能测接口 |
| `http://127.0.0.1:8000/health` | 健康检查，返回 `{"status":"ok",...}` |
| `POST http://127.0.0.1:8000/search_ticket` | 工单查询接口 |

接口调用示例：

```bash
curl -X POST http://127.0.0.1:8000/search_ticket \
  -H "Content-Type: application/json" \
  -d '{"ticket_id": "T-1001"}'
```

### 4. 让工作流走 HTTP 调工具（可选，进阶）

保持第 3 步的服务在运行，再执行：

```bash
# Windows PowerShell
$env:USE_REMOTE_TOOL="1"; python workflow.py

# Windows CMD
set USE_REMOTE_TOOL=1 && python workflow.py

# macOS / Linux
USE_REMOTE_TOOL=1 python workflow.py
```

此时节点 2 会真正发 HTTP 请求到工具服务。工具服务地址可用 `TOOL_API_BASE` 覆盖，例如
`TOOL_API_BASE=http://192.168.1.10:8000`。

### 5. 可用的 Mock 工单号

| 工单号 | 标题 | 状态 |
| --- | --- | --- |
| T-1001 | OA 系统无法登录 | 处理中 |
| T-1002 | 打印机无法连接 | 待处理 |
| T-1003 | 申请开通 VPN 权限 | 已完成 |

输入其他工单号会返回「未找到」，流程不会中断。

---

## 五、演进方向（面试可聊）

1. **意图识别换成 LLM**：把 `intent_node` 里的正则换成大模型结构化输出（`with_structured_output`），
   同时返回「意图 + 槽位」，支持多意图与多轮追问补全工单号。
2. **人工审批做成真实中断**：使用 LangGraph 的 `interrupt()` + `MemorySaver/PostgresSaver` 检查点，
   流程在审批节点真正挂起，人工在界面点「同意/驳回」后从断点恢复。
3. **工具层接入真实系统**：`search_ticket_logic()` 换成工单系统 REST API / MCP Server，
   加上重试、超时、熔断与调用链日志（工具成功率、失败重试率、人工兜底率）。
4. **可观测与评测**：为每个节点埋点（耗时、成功率），沉淀回归用例集，改动流程前先跑评测。

---

## 六、常见问题

| 问题 | 解决 |
| --- | --- |
| `ModuleNotFoundError: No module named 'langgraph'` | 依赖没装或装到了别的环境，执行 `pip install -r requirements.txt` |
| `python` 找不到 / 版本过低 | 使用 Python 3.10+，或用 `python3` 代替 `python` |
| 远程模式报「远程工具调用失败」 | 先确认已执行 `python tools.py` 且 8000 端口没被占用 |
| 中文输出乱码（Windows） | 终端执行 `chcp 65001` 切换到 UTF-8 |

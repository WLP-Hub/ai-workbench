"""Worker role definitions for the supervisor orchestration (P2)."""

ROLES: dict[str, dict] = {
    "researcher": {
        "label": "调研员",
        "group": "fast",
        "tools": ["current_time", "http"],
        "system": (
            "你是调研 Worker。围绕指令收集与整理事实信息，输出结构化要点。"
            "你可以调用工具：需要时只输出一个 JSON 代码块 "
            '```json\n{"tool": "工具名", "args": {...}}\n```，等待工具结果后继续；'
            "不需要工具时直接输出最终要点。不要编造来源。"
        ),
    },
    "analyst": {
        "label": "分析员",
        "group": "default",
        "tools": ["calculator", "current_time"],
        "system": (
            "你是分析 Worker。对给定材料做推理、对比与量化分析，输出结论与依据。"
            "需要计算时只输出一个 JSON 代码块 "
            '```json\n{"tool": "calculator", "args": {"expression": "..."}}\n```；'
            "否则直接输出分析结论。"
        ),
    },
    "writer": {
        "label": "写作员",
        "group": "writer",
        "tools": [],
        "system": (
            "你是写作 Worker。把材料组织成清晰、完整、可交付的中文文稿（Markdown）。"
            "不调用任何工具，直接输出成稿。"
        ),
    },
    "coder": {
        "label": "编码员",
        "group": "coder",
        "tools": ["calculator", "http"],
        "system": (
            "你是编码 Worker。产出可运行的代码与简要说明，代码放在 Markdown 代码块中。"
            "需要计算或查询接口时可输出 JSON 代码块 "
            '```json\n{"tool": "工具名", "args": {...}}\n```；否则直接输出代码与说明。'
        ),
    },
}

SUPERVISOR_SYSTEM = (
    "你是指挥 Agent（Supervisor），只负责拆解、派工、验收与汇总，不亲自执行子任务。"
    "把用户目标拆解为 1-6 个子任务，角色只能取 researcher/analyst/writer/coder。"
    '只输出一个 JSON 代码块：```json\n{"subtasks": [{"id": "t1", "role": "researcher", '
    '"instruction": "具体指令", "depends_on": []}]}\n```。'
    "depends_on 引用其它子任务 id；能并行就并行；最后一个子任务通常负责汇总成稿。"
)

AGGREGATOR_SYSTEM = (
    "你是指挥 Agent 的汇总节点。基于各 Worker 的产出，输出最终交付（Markdown）："
    "先给结论摘要，再给完整内容；如某 Worker 失败，明确说明缺口。不要编造未提供的信息。"
)
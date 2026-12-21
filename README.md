# Maestro

Maestro 是一个面向 AI Agent 的多引擎协调插件。启用后，主 Agent 会作为架构师与协调者处理决策和集成，并将重型任务（深度读码、功能实现、疑难调试、代码评审、绘图可视化等）自动派发给本机的 Codex 或 Qoder 等专职执行器；所有任务看板和运行日志都会保存在项目目录之外，不会污染目标仓库。

> Agent 侧的调度规范、Task Brief 编写标准及完整 CLI 用法由插件内的 `rules/AGENTS.md` 与 `skills/maestro/SKILL.md` 自动提供，本文仅面向使用和配置本插件的用户。

## 环境要求

- Python 3.10+（仅使用标准库）
- 本机已安装并配置好需要使用的外部执行器（默认配置依赖 `codex` 和 `qodercn`）

## 工作方式

将本插件加载到你的 Agent 环境中后，无需手动执行调度命令，正常对话即可：

1. **会话启动时**：`hooks.json` 会通过 `SessionStart` 钩子自动激活 Maestro 协调模式。
2. **处理任务时**：主 Agent 会先做轻量自检，再按任务类型自动将重型工作派发给对应的模型与执行器。
3. **默认任务路由**（定义在 `maestro.default.json`）：
   - `quick_recon` / `code_reading` / `hard_debug` / `code_review` → `gpt-6.2-sol`（Codex，只读沙箱，按难度自动匹配推理强度）
   - `feature_impl` → `gpt-6.2-sol`（Codex，工作区可写）
   - `plotting` → `MiniMax-M4`（Qoder，绘图与视觉迭代）

## 配置 Worker 与路由

### 方式一：使用 `/recruit` 交互式配置（推荐）

在对话中直接输入 `/recruit`（也可以附带你的初步想法），主 Agent 会先检查当前配置与本机环境，并通过问答帮你完成配置、校验和保存：

```text
/recruit
/recruit 我想新增一个用 codex 的模型，专门负责代码评审
```

对话中主 Agent 会向你确认：
- **生效范围**：全局配置（`~/.gemini/config/maestro.json`）还是仅当前项目（`<workspace>/.agents/maestro.json`）
- **执行器与模型**：复用已有 harness 或新增自定义 CLI，以及模型名称、推理强度等
- **擅长任务与路由**：绑定到已有任务类型或新建自定义任务类型

确认后，主 Agent 会自动校验配置合法性、写入对应 JSON 文件，并通过 `--dry-run` 验证调度命令。

### 方式二：手动编辑 JSON 配置

Maestro 支持三层配置深度合并，后加载的配置会覆盖先加载的同名字段，未指定的嵌套字段保留默认值：

1. 插件默认配置：`maestro.default.json`
2. 全局用户配置：`~/.gemini/config/maestro.json`
3. 项目级配置：`<workspace>/.agents/maestro.json`

如需手动修改，建议写在用户配置或项目配置中，而不是直接修改 `maestro.default.json`。例如：

```json
{
  "harnesses": {
    "qodercn": {
      "bin": "/usr/local/bin/qodercn"
    }
  },
  "routing": {
    "code_reading": {
      "model": "gpt-6.1-sol",
      "effort": "medium"
    }
  }
}
```

## 查看看板与运行记录

Maestro 不会在你的代码仓库里生成临时文件，所有运行状态默认存放在外部目录：

- 默认位置：`~/.local/state/maestro/boards/<项目名>-<hash>/`
- 若设置了环境变量 `PLUGIN_DATA`，则存放在 `$PLUGIN_DATA/boards/...`
- 每个工作区目录下包含：
  - `board.md`：任务看板与每次派发的摘要索引（含 Session ID）
  - `runs/*.md`：每次子任务执行的完整提示词、命令与输出结果

如需在终端手动检查生效配置或查看当前项目的看板，可以运行：

```bash
# 查看合并后的配置与看板目录路径
python3 scripts/maestro.py roster --workspace "$PWD"

# 查看当前工作区的看板内容
python3 scripts/maestro.py board show --workspace "$PWD"
```

## 开发与测试

```bash
python3 -m unittest discover -s tests -v
```

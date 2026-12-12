# guide

[English](README.md) | [简体中文](README.zh-CN.md)

不管你是写代码、做 PPT / 表格、写文案、做调研，还是脑子一片空白完全没思路；也不管你用的是哪个 Agent 工具——只要有纠结、卡顿，或者想把效果拉满，直接跟 `/guide` 像聊天一样随便说就行。它会从你真正拥有的技能里挑出最合适的那个，把模型和思考深度配到位，最后递给你一段复制就能用的精准指令。

**零配置开箱即用，说人话就能交互。** 不需要 API Key，不需要配置文件，也不需要提前录入模型列表。`guide` 有什么用什么，绝不会因为缺配置把你卡在半路。

## 六个最日常的使用场景

1. **空白页、没灵感、不知从哪下手。** 脑子里的想法很模糊、手边一堆文件，或者干脆什么都没有。`guide` 会直接给你三个具体方向并标明推荐，你回个数字就行，一两句话就能把模糊念头变成一个真正能开工的计划——绝不甩问卷审问。
2. **准备开工，纠结用哪个技能、模型或思考深度。** 它会先看清你机器上实际装了什么、能用什么，选出最省力的打法，并直说当前模型够不够用、到底值不值得换。
3. **AI 开始兜圈子、越改越乱。** 死循环、忘掉前面的要求、“怎么越聊越笨”、上下文快满了。它会诊断卡住的真正原因，给你一个止损动作和一段干净的重启指令。
4. **换模型、开新窗口，或者把活交给另一个 Agent。** 它会把进度打包成一张紧凑的接力清单：哪些已经做完并验证过、哪些约束不能碰、哪些弯路别再走、下一步具体做什么。
5. **“做完了”但总觉得还差点意思。** 它会对照最初的目标逐项验收，指出真正的缺口，再给 2–3 个高杠杆升级建议——去掉 AI 味，把上限拉高。
6. **工具用起来乱糟糟，或者想让它记住你的习惯。** 它会体检已安装的技能（包括藏起来的手动技能）、发现抢触发的冲突和过大的规则文件、只列出 MCP 工具名称（绝不打开凭据文件，也绝不展示任何配置值），还能用一句话记住你的模型和偏好。

## 实战示例

### 1. 办公场景：一摞文件，完全没头绪

**你输入：**

```text
/guide 老板丢给我 5 个 Excel 和 3 个 PDF，让我明天交一份季度汇报 PPT，我完全没头绪
```

**`guide` 回复：**

> 你大概想要下面三种方向里的一个：
>
> 1. **稳妥速成版（推荐）**——一版干净的 10 页季度汇报：先讲结论，再摆数据，明天直接能上场。
> 2. **眼前一亮差异化版**——整场汇报围绕“三个意外发现”展开，让老板记住重点。
> 3. **最小试水版**——先做 1 页核心结论加 1 张图表，确认方向后再展开整套。
>
> 回个数字就行——也可以说“第 2 个，但再轻一点”，我来调整。
>
> 选定后我会顺手给你：该用的技能、该选的模型和思考深度，以及一段复制就能开工的指令。

### 2. 编程救场：改到深夜，越改越乱

**你输入：**

```text
/guide 登录接口的 bug 改了一晚上，越改越乱，现在测试也挂了，这个对话也快满了
```

**`guide` 回复：**

> 这不是“再打一个补丁”的问题，而是**盲目打补丁 + 上下文腐烂**：没人先停下来找根因，会话拖得越长，真正有用的事实被埋得越深。
>
> **止损动作：**先冻结改动，不要在这个会话里继续。我把已经确认正确的信息、走过的死胡同和下一步唯一动作打包成了一段重启指令——粘贴到一个新会话就行：
>
> ```text
> Goal: 让并发登录测试通过，且不改变现有登录行为。
> Confirmed correct: `tests/test_auth.py::test_login_concurrent` 能稳定复现失败；`src/auth/session.py` 的会话写入顺序确实乱了。
> Dead ends (do NOT retry): 给 refresh 加锁没用；重试整个请求只会掩盖竞争。
> Hard boundaries: 不改数据库 schema；不删除任何现有测试。
> Next single action: 在最小复现里打印两次并发写入的时序，确认覆盖发生在哪一步。
> ```
>
> 新会话用 `high` 推理档就够；如果当前模型你用得顺手，就别折腾——没必要为榜单上的一两分换来换去。

### 3. 给“AI 味”很重的稿子做验收和精修

**你输入：**

```text
/guide 这份产品介绍 AI 味太重了，帮我验收一下，顺便改得像人写的
```

**`guide` 回复：**

> 验收：6 项要求里 4 项通过。两个缺口——目标读者一直没写清楚，另外有三处结论没有任何证据支撑。
>
> 它之所以读起来像模板：每句都是抽象判断，没有一个具体场景，而且句子长度全都一样。
>
> 三个最值得改的地方：
>
> 1. 开头换成一位真实客户会认出的具体时刻。
> 2. 每个卖点后面补一个数字或一句客户原话。
> 3. 删掉“在当今快速发展的时代”“值得一提的是”这类填充句。
>
> 想要那段能直接复制的精修指令？跟我说一声就行。

## 快速安装

### 方式一：一行命令安装

```bash
npx skills add strange978/guide
```

### 方式二：Git Clone 或手动复制（任意 Agent 通用）

将本仓库克隆或复制到对应 Agent 的 Skills 目录即可：

```bash
git clone https://github.com/strange978/guide.git ~/.agents/skills/guide
```

常见 Agent 的 Skills 目录路径：

| Agent | 全局路径 | 项目路径 |
| :--- | :--- | :--- |
| **通用 / 共享** | `~/.agents/skills/guide` | `.agents/skills/guide` |
| **Claude Code** | `~/.claude/skills/guide` | `.claude/skills/guide` |
| **Codex** | `~/.codex/skills/guide` | `.codex/skills/guide` |
| **Cursor** | `~/.cursor/skills/guide` | `.cursor/skills/guide` |
| **Antigravity** | `~/.agents/skills/guide` 或 `~/.gemini/skills/guide` | `.agents/skills/guide` |
| **Gemini CLI** | `~/.gemini/skills/guide` | `.gemini/skills/guide` |
| **OpenCode** | `~/.config/opencode/skills/guide` 或 `~/.opencode/skills/guide` | `.opencode/skills/guide` |
| **Windsurf** | `~/.codeium/windsurf/skills/guide` 或 `~/.windsurf/skills/guide` | `.windsurf/skills/guide` |
| **Cline / Roo Code** | `~/.cline/skills/guide` 或 `~/.roo/skills/guide` | `.cline/skills/guide` 或 `.roo/skills/guide` |
| **GitHub Copilot CLI** | `~/.copilot/skills/guide` | `.github/skills/guide` |
| **任意其他 Agent** | `~/.agents/skills/guide` | `.agents/skills/guide` |

## 日常用法

直接说人话就行，斜杠命令只是可选项——任何支持的 Agent 都能用自然语言触发：

```text
/guide 给 webhook 接口加上限流保护，并确保重试请求具备幂等性。
```

也可以直接说：

> 「帮我看看这个任务用哪个技能、哪个模型和思考深度最合适，顺便把提示词写出来。」

### 偏好模式

- **`balanced`（默认）**——效果与效率的最佳平衡。
- **`quality`**——极致质量优先，适合高难度、高风险或架构级任务。
- **`fast`**——极速低延迟优先，适合小改动、快速排查和高频迭代。

需要切换时，在提问里顺手带上 `quality` 或 `fast` 即可。

## 为什么它永远不会卡住你

- **没有 API Key？** 自动回退到免 Key 公共编程基准、LMArena 和本地缓存。`ARTIFICIAL_ANALYSIS_API_KEY` 只是可选的增强项，用来获取 Artificial Analysis 的最新实时数据。
- **没有模型列表？** 先把任务顺利完成，再顺口提出帮你记住 App 里实际能选的模型——全程对话式，不用改 JSON。
- **不想装依赖？** 纯 Python 3.10+ 标准库实现，不需要额外安装任何第三方包。
- **不是代码项目？** 办公文档、表格、演示文稿、创作素材目录和空白文件夹都能用，`guide` 会根据目录里的东西调整建议。
- **不说黑话，不做审问。** 用你的语言、最平常的词交流，直接把活干起来。真正关键时才问一道带推荐选项的选择题，总数最多三道；每道都带默认项，不回答也能按安全默认继续。

## 进阶 CLI 用法

<details>
<summary><strong>面向进阶用户的脚本直调命令</strong>（全部可选）</summary>

```bash
# 一体化本地盘点：技能、模型与工作区上下文，按任务预排
python scripts/discover_env.py --all --context --compact --task "fix OAuth race condition" --json

# 救场/接力/验收用的只读变更摘要（敏感路径自动脱敏）
python scripts/discover_env.py --diff-summary --json

# 一次性只读环境体检：技能、项目规则、模型与 MCP
python scripts/discover_env.py --audit --compact --json

# MCP 服务器清单：只输出名称，绝不暴露配置体
python scripts/discover_env.py --mcp --compact --json

# 跨所有已知 Agent 目录审计全部技能
python scripts/discover_env.py --agent all --skills --compact --json

# 对话式记住你的可用模型，无需手改 JSON
python scripts/discover_env.py --agent codex --profile-upsert '{"id": "gpt-5.2", "reasoning_levels": ["low", "medium", "high"], "cost_tier": "medium"}' --json

# 查看可选的偏好账本（绝不自动创建文件）
python scripts/discover_env.py --prefs --json

# 记住默认偏好或一条模型使用经验
python scripts/discover_env.py --prefs-set '{"default_preference": "quality"}'
python scripts/discover_env.py --prefs-add-note "优先给出简洁的要点总结" --note-model gpt-5.2 --note-domain coding --note-sentiment positive

# 真正的推荐：把盘点结果里你自己的模型清单当作"已核实候选"传进去。
# 只有你实际拥有的模型才可能被推荐——绝不会推荐榜单上的名字。
python scripts/discover_env.py --agent codex --all --context --compact --json |
  python scripts/fetch_benchmarks.py --candidates-json - --task "fix the auth race" --complexity high --preference balanced --budget low --current-model "gpt-5.2" --session-depth deep --compact --explain --json

# 纯榜单查询（不传候选）：只报排名，不给任何切换建议
python scripts/fetch_benchmarks.py --task "fix the auth race" --complexity high --preference balanced --budget low --current-model "gpt-5.2" --session-depth deep --compact --explain --json

# 显式指定任务域（coding、writing、office_docs、ideation、decision 等）
python scripts/fetch_benchmarks.py --task-domain coding --json

# 只读本地缓存，完全离线
python scripts/fetch_benchmarks.py --cache-only --compact --explain --json
```

`--candidates-json` 接受模型数组、`{"models": [...]}` 或单宿主发现输出；直接传原始多宿主 `models.json` 会被拒绝，并提示先对当前宿主执行发现。不传候选时只是榜单查询（`recommendation.candidate_source` 为 `query` 或 `leaderboard`），不会建议切换。

未确认模板自身的条目只供查看，绝不参与个人推荐；但同一宿主的原生目录独立发现的模型仍可推荐，即使与模板条目同 ID，也不会混入模板别名、档位、成本或显示名。没有可信候选时返回显式空结果：`basis: none`、无首选与备选、`switch_decision: null`，绝不回退榜单。显式确认档案后，其条目才恢复推荐资格。

模型可选与推理档有证据是两件事。档位为推测或缺失时，`effort_source: target_unverified` 只表示期望深度，不代表本机一定可选；榜单中某个档位变体也不能证明本机支持它。精简发现会保留别名与档位证据标记，因此通过别名匹配得到的切换建议与完整输出一致。

缓存有效期与请求超时可通过 `--aa-ttl-hours`、`--lmarena-ttl-hours`、`--public-ttl-hours` 和 `--timeout` 调整。使用 `--prefs-file <path>` 指定偏好文件，或使用 `--use-prefs` 读取默认偏好账本。

</details>

## 运行测试

```bash
python -m unittest discover -s tests -v
```

所有测试均在离线环境下运行，使用隔离临时目录与 Mock HTTP 响应，不依赖网络，也不会改动你的真实主目录。

## 开源协议

MIT

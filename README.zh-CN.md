<div align="center">

# Feynman Agent

**开源、轻量、本地运行的论文与教程交互式精读及费曼学习法助教。**

[← 返回项目主页 (English)](https://github.com/kethermetatron/feynman-agent) · [中文产品主页](https://kethermetatron.github.io/feynman-agent/?lang=zh) · **简体中文文档**

[产品主页](https://kethermetatron.github.io/feynman-agent/?lang=zh) · [快速开始](#快速开始3-步上手) · [MCP 插件接入](#mcp-插件接入指南deepseek-harness--cursor--claude-desktop) · [架构与开发](#架构与开发测试开发者参考)

</div>

---

导入一份 PDF（学术论文、课程讲义或技术教程），Feynman Agent 会按你的阅读目标提炼核心知识点大纲，陪你完成 **「带页码溯源的提问答疑 → 用自己的话费曼复述 → 针对性纠偏与掌握度追踪」** 的完整闭环。

---

## 界面预览

### 1. 提问答疑：自主检索原文，句句带 `[Page X]` 出处

![提问答疑界面](docs/screenshots/ui-qa.png)

### 2. 费曼复述：多轮追问互动、实时反馈与进度追踪

![费曼复述界面](docs/screenshots/ui-feynman.png)

---

## 核心功能

### 1. 论文与教程，采用不同的阅读标尺（6 档阅读模式）

论文和教程的学习目标完全不同：教程可以细究定义与推导，而论文更关注研究动机、方法脉络与实验证据，不应陷入抠字眼式阅读理解。同一份 PDF 导入一次即可随时切换阅读模式，各模式独立保存大纲与学习进度：

| 文档类型 | 模式 | 适合什么场景 | 重点关注 |
| :--- | :--- | :--- | :--- |
| **📄 学术论文** | **粗读** (`paper_skim`) | 快速筛选论文、组会速览 | 任务背景、研究空白、核心动机、高层思路与整体效果（不纠缠公式细节） |
| **📄 学术论文** | **审阅** (`paper_review`) | 精读汇报、评估论文含金量 | 方法模块与动机的对应关系、实验设计、Baseline 对比与消融证据 |
| **📄 学术论文** | **复现与改进** (`paper_reproduce`) | 代码复现、找科研灵感 | 关键实现逻辑与“为什么这样设计”；批判与改进由你自主发起，不强求挑刺 |
| **📘 教程 / 课件** | **概念入门** (`tutorial_intuition`) | 初学预习、跨领域扫盲 | 通俗直觉、生活类比与概念间的上下游关系，跳过繁琐推导 |
| **📘 教程 / 课件** | **精读与推导** (`tutorial_rigor`) | 专业核心课、备考与面试 | 严格定义、成立前提与边界条件、核心推导逻辑及易错辨析 |
| **📘 教程 / 课件** | **实战与应用** (`tutorial_practice`) | 框架文档、工程指南 | 操作流程、关键参数与方案选型、常见坑点与排查思路 |

### 2. 有据可查的提问答疑（支持多轮自主检索）

- **语义 + 精确词双路检索**：不仅能用中文跨语种检索英文论文概念，还能精准定位缩写（如 `SDCL`、`CWCL`）、公式变量（如 `√d_k`）与图表编号（如 `Table 1`、`Figure 2`）。
- **多轮自主补充检索**：遇到需要跨页对照的问题时，助教会自主执行最多 3 轮检索补齐证据，并在 **「🔍 查阅过程」** 中透明展示每一步。
- **防幻觉与来源隔离**：所有来自文档的结论均附带 `[Page X]` 页码并可展开核对原文；文档未提及的内容会明确拒答。独立 Web 模式下可按需开启 **「🌐 联网补充背景」**，外部资料单独标注 `[Web]`，绝不与论文原文混淆。

### 3. 多轮费曼复述与掌握度追踪

- **严守知识点边界**：每个知识点只考核其自身的核心主干，不跨界拿其他章节细节扣分，不要求逐字背诵英文原句。
- **多轮对话记忆**：首轮未达 80 分时，下一轮可直接顺着助教的思考追问补充回答，系统会结合你此前已讲对的内容综合评分；也可随时点击 **「🔄 重新练习」** 清空记录重新闭卷复述。
- **进度可视化**：侧边栏实时展示 `已掌握 / 待巩固 / 未开始` 统计、总进度条、各知识点待补要点与历史练习记录。

### 4. 安全便捷的本地加密配置（无需明文 `.env`）

- 无需维护明文 `.env` 文件，在 Web 界面左侧 **「⚙️ 模型与密钥设置」**（或 CLI）即可直接配置任意 OpenAI 兼容模型（DeepSeek / OpenAI / Qwen / 本地 Ollama / vLLM）。
- API Key 默认使用当前系统账号绑定的加密方式（Windows DPAPI + Fernet，也支持可选自定义主密码）保存在本地 `./data/secrets.enc.json`（已被 `.gitignore` 严格忽略，永不进入 Git 提交）。

### 5. 三种使用方式自由选择

- **独立 Web 界面（Streamlit）**：开箱即用的双栏精读与费曼练习空间。
- **Agent Harness 插件（MCP Server）**：一键接入 **DeepSeek Harness (DSH)**、Cursor、Claude Desktop 等宿主；在 MCP 模式下，本地 PDF 精读与学习状态由 `Feynman Agent` 负责，外部联网检索自动交由宿主自身工具完成。
- **命令行工具（CLI）**：适合脚本化批处理与终端快速检索。

---

## 快速开始（3 步上手）

### 方式 A：Windows 绿色便携包（推荐，免装 Python 与 Git）

1. 前往 [GitHub Releases](https://github.com/kethermetatron/feynman-agent/releases/latest) 下载最新版本：
   - **`FeynmanAgent-vX.Y.Z-win64-full.zip`** *（推荐）*：内置独立 Python 3.12 运行时 + 离线多语言 ONNX 向量模型，解压即用，无需连 HuggingFace。
   - **`FeynmanAgent-vX.Y.Z-win64-lite.zip`**：体积更小（不含 220 MB 向量模型，首次运行自动下载或配置在线 Embedding API）。
2. 解压至任意目录，**双击 `Start-Feynman.bat`** 即可自动弹出浏览器界面。
3. 展开左侧 **「⚙️ 模型与密钥设置」** 保存 API Key（本地 DPAPI 加密），拖入 PDF 即可开始精读！
   - *（如需挂载 MCP：在 DSH / Cursor / Claude Desktop 中直接指向 `<解压目录>\feynman-mcp.bat` 即可。）*

### 方式 B：源码运行（Windows / macOS / Linux）

推荐使用本地 Python 3.11+（可直接复用本机 Conda 或在项目目录下创建 `.venv`）：

```powershell
git clone https://github.com/kethermetatron/feynman-agent.git
cd feynman-agent

# 一键自动初始化并启动：
# Windows：直接双击 Start-Feynman.bat
# macOS / Linux：运行 ./start.sh

# 或手动创建虚拟环境：
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\feynman-ui.exe
```

> **离线多语言 Embedding 模型（源码安装可选）**：默认使用本地轻量多语言模型 `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`。如首次运行无法直连 HuggingFace，可手动下载 `Qdrant/paraphrase-multilingual-MiniLM-L12-v2-onnx-Q` 的 5 个文件放入 `./models/paraphrase-multilingual-MiniLM-L12-v2-onnx-Q/` 自动离线识别。

### 命令行工具（可选）

```powershell
# 加密配置模型 API Key
.\.venv\Scripts\feynman-cli.exe config set --base-url https://api.deepseek.com/v1 --model deepseek-chat --api-key "sk-your-key"
.\.venv\Scripts\feynman-cli.exe config show   # 脱敏查看配置
.\.venv\Scripts\feynman-cli.exe config test   # 测试连接

# 导入、检索、问答与费曼练习
.\.venv\Scripts\feynman-cli.exe profiles
.\.venv\Scripts\feynman-cli.exe ingest "path/to/paper.pdf" --profile paper_review
.\.venv\Scripts\feynman-cli.exe list
.\.venv\Scripts\feynman-cli.exe search <doc_id> "Table 1" --mode text
.\.venv\Scripts\feynman-cli.exe ask <doc_id> "为什么要除以 sqrt(d_k)？"
.\.venv\Scripts\feynman-cli.exe feynman <doc_id> concept_1 "用你自己的话复述..."
```

---

## MCP 插件接入指南（DeepSeek Harness / Cursor / Claude Desktop）

> **说明**：在 MCP 模式下，服务会自动读取本地加密配置（无需在 JSON/YAML 中填写明文 API Key），并自动禁用内置网页搜索，将外部背景检索职责交由宿主（Host Harness）自带的联网工具完成。

### 1. DeepSeek Harness (DSH) 配置方式

DSH 通过 `@deepseek-ai/dsh-mcp-manager`（组件 ID：`mcp-manager`）管理 MCP 服务，支持以下三种挂载方式（均已通过 `dsh web --dump-config` Schema 校验）：

- **方式 A：写入指定 Profile 的 `cordis.patch.yml`（持久化生效，推荐）**
  打开 `%USERPROFILE%\.dsh\profiles\<profile名称>\cordis.patch.yml`（例如 `web`、`tui` 或 `headless`），追加如下 YAML 补丁（将路径替换为你的实际项目目录）：

  ```yaml
  - id: mcp-manager
    config:
      servers:
        feynman-agent:
          transport: stdio
          command: /path/to/feynman-agent/.venv/Scripts/python.exe
          args:
            - -m
            - feynman_agent.adapters.mcp_server
          cwd: /path/to/feynman-agent
          env:
            DATA_DIR: /path/to/feynman-agent/data
          enabled: true
  ```

- **方式 B：通过 `--patch` 临时加载（不改动全局 Profile）**
  将上述 YAML 保存为 `feynman-dsh.patch.yml`，启动 DSH 时附加 `--patch`：

  ```powershell
  dsh web --patch .\feynman-dsh.patch.yml --dump-config
  dsh web --patch .\feynman-dsh.patch.yml
  ```

- **方式 C：DSH 图形界面配置**
  在 DSH 桌面/Web 界面进入 **Settings → MCP**，新建 `stdio` 服务，填入上方对应的 `command`、`args`、`cwd` 与 `env.DATA_DIR`。

### 2. Cursor / Claude Desktop 配置方式

在 Cursor（`.cursor/mcp.json`）或 Claude Desktop（`%APPDATA%\Claude\claude_desktop_config.json`）中加入：

```json
{
  "mcpServers": {
    "feynman-agent": {
      "command": "/path/to/feynman-agent/.venv/Scripts/python.exe",
      "args": ["-m", "feynman_agent.adapters.mcp_server"],
      "env": {
        "DATA_DIR": "/path/to/feynman-agent/data"
      }
    }
  }
}
```

### 3. 暴露的 7 个 MCP 工具

1. `ingest_document(file_path, profile="paper_review")`：解析本地 PDF 并按指定阅读模式提取核心知识点。
2. `list_documents()`：列出已导入文档的 `doc_id`、阅读模式与掌握概览。
3. `switch_document_profile(doc_id, profile)`：为同一文档切换阅读模式并生成独立大纲与进度。
4. `get_learning_state(doc_id, profile=None)`：获取知识点大纲、掌握状态、待补要点与历史练习记录。
5. `search_document(doc_id, query, top_k=4, mode="hybrid")`：支持 `hybrid`（混合）/ `vector`（语义）/ `text`（精确词）检索带 `page` 溯源的原文片段。
6. `submit_feynman_explanation(doc_id, concept_id, explanation, profile=None)`：提交费曼复述，返回结构化批改结果并更新进度。
7. `reset_feynman_concept(doc_id, concept_id, profile=None)`：清空指定知识点的练习记录重新开始。

---

## 架构与开发测试（开发者参考）

```mermaid
flowchart LR
    subgraph Adapters["薄壳适配层 (Adapters)"]
        UI["Streamlit Web UI<br/>app_streamlit.py"]
        CLI["Typer CLI<br/>cli.py"]
        MCP["FastMCP Server (stdio)<br/>mcp_server.py"]
    end

    subgraph Core["无头核心引擎 (Headless Core)"]
        AC["FeynmanAgentCore<br/>多轮混合检索 QA + 多轮费曼状态机"]
        PF["StudyProfiles<br/>论文 3 档 × 教程 3 档"]
        LLM["LLMClient<br/>OpenAI SDK + JSON 校验重试"]
        RAG["RAGEngine<br/>PyMuPDF + fastembed + ChromaDB + BM25"]
        WEB["WebSearchClient<br/>独立模式联网（MCP 禁用）"]
        MEM["MemoryStore<br/>原子 JSON 长期记忆"]
        SEC["EncryptedConfigStore<br/>DPAPI / PBKDF2 + Fernet"]
    end

    UI --> AC
    CLI --> AC
    MCP --> AC
    AC --> PF
    AC --> LLM
    AC --> RAG
    AC --> WEB
    AC --> MEM
    AC -.-> SEC
```

### 运行测试

```powershell
# 运行全部自动化测试
.\.venv\Scripts\pytest.exe -v

# 在线校验（完成本地加密 API 配置后）
.\.venv\Scripts\pytest.exe -v -m live
```

### 开源协议

MIT License — 详见 [LICENSE](LICENSE)。

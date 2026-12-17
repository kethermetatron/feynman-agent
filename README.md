<div align="center">

# Feynman Agent

**Local-first, lightweight AI tutor for interactive paper & tutorial reading and Feynman Technique mastery.**

**English** · [简体中文产品页](https://kethermetatron.github.io/feynman-agent/?lang=zh) · [简体中文完整文档](README.zh-CN.md)

[Product Page](https://kethermetatron.github.io/feynman-agent/) · [Quick Start](#quick-start) · [MCP Integration](#mcp-plugin-integration) · [Architecture](#architecture--development)

</div>

---

Import any PDF (research paper, lecture deck, or technical tutorial) and Feynman Agent extracts a goal-tailored concept outline, guiding you through a verifiable learning loop: **page-cited Q&A → explain in your own words (Feynman recall) → targeted feedback & mastery tracking**.

<details>
<summary><strong>🇨🇳 简体中文速览（点击在当前项目页原地展开，无需跳转）</strong></summary>

<br>

**Feynman Agent** 是一款开源、轻量、本地运行的 **论文与教程交互式精读及费曼学习法助教**。导入任意 PDF 后，助教会按你的阅读目标提炼核心知识点大纲，陪你完成 **「带 `[Page X]` 溯源的提问答疑 → 用自己的话费曼复述 → 针对性纠偏与掌握度追踪」** 闭环。

- **论文 × 教程 6 档阅读模式**：论文支持 **粗读 / 审阅 / 复现与改进**（不抠字眼、批判自主）；教程支持 **概念入门 / 精读与推导 / 实战与应用**；同一文档随时免重索引切换。
- **多轮混合检索 + 严格溯源**：自主结合语义向量与 BM25 精确文字检索，精准定位 `Table 1`、公式与缩写，句句标注 `[Page X]`；独立模式支持可选 `[Web]` 联网补充并严格隔离来源。
- **多轮费曼复述 + 本地加密密钥**：支持顺着追问多轮补充评分、严守知识点边界；API Key 直接在 Web UI 中通过 Windows DPAPI / 主密码加密保存，无需明文 `.env`。
- **三种运行方式**：Windows 绿色便携包（免装 Python/Git，解压双击 `Start-Feynman.bat`）、源码运行、以及 **DeepSeek Harness (DSH) / Cursor / Claude Desktop** 的 `stdio` MCP 插件（MCP 模式下自动交由宿主联网）。

**3 步快速开始（Windows 绿色便携包）**：
1. 前往右侧 **[Releases](https://github.com/kethermetatron/feynman-agent/releases/latest)** 下载 `FeynmanAgent-vX.Y.Z-win64-full.zip`（内置独立 Python 3.12 与离线多语言向量模型）；
2. 解压至任意目录，双击 `Start-Feynman.bat` 自动打开浏览器；
3. 在左侧 **「⚙️ 模型与密钥设置」** 保存 API Key，拖入 PDF 即可开始精读。

👉 完整中文交互主页：**[Feynman Agent 中文产品页](https://kethermetatron.github.io/feynman-agent/?lang=zh)** ｜ 完整中文文档与 DSH MCP 配置：**[README.zh-CN.md](README.zh-CN.md)**

</details>

---

## Interface Preview

### 1. Grounded Q&A — Multi-round retrieval with strict `[Page X]` citations

![Grounded Q&A interface](docs/screenshots/ui-qa.png)

### 2. Multi-Turn Feynman Recall — Fair rubrics, conversation memory & live progress

![Feynman recall interface](docs/screenshots/ui-feynman.png)

---

## Key Features

### 1. Tailored Reading Rubrics: 6 Modes for Papers & Tutorials

Papers and tutorials serve very different learning goals: tutorials reward strict definitions and derivations, whereas research papers should be read for motivation, methodology, and evidence — not nitpicked like trivia. Import a PDF once and switch modes anytime without re-indexing; each mode maintains its own outline and mastery history:

| Type | Mode | Best For | Primary Focus |
| :--- | :--- | :--- | :--- |
| **Paper** | **Skim** (`paper_skim`) | Fast triage, reading-group prep | Task, research gap, motivation, core intuition, and headline results (no formula nitpicking) |
| **Paper** | **Review** (`paper_review`) | Peer review, deep talks | Method-to-motivation alignment, experimental design, baselines, and ablation evidence |
| **Paper** | **Reproduce & Extend** (`paper_reproduce`) | Implementation, research ideation | Key algorithmic details & design rationales (*why this design?*). Critical extensions are voluntary, never forced |
| **Tutorial** | **Intuition & Map** (`tutorial_intuition`) | First exposure, mental models | Clear analogies, intuition, and relationships between concepts (skips tedious proofs) |
| **Tutorial** | **Rigor & Proofs** (`tutorial_rigor`) | Core coursework, exams, interviews | Formal definitions, preconditions, boundary cases, step-by-step derivations, and counterexamples |
| **Tutorial** | **Practice & Apply** (`tutorial_practice`) | Framework docs, engineering guides | End-to-end workflows, parameter trade-offs, scenario selection, and debugging pitfalls |

### 2. Verifiable Q&A with Autonomous Multi-Round Hybrid Retrieval

- **Vector + Lexical Hybrid Search**: Combines multilingual semantic embeddings with exact BM25 keyword/symbol matching so both cross-lingual questions and exact acronyms/tables (`SDCL`, `√d_k`, `Table 1`, `Figure 2`) resolve accurately.
- **Bounded Multi-Round Planning**: Runs up to 3 autonomous retrieval rounds to close evidence gaps, streaming every step cleanly into the UI's collapsible lookup log.
- **Anti-Hallucination & Provenance Isolation**: Every document claim cites `[Page X]` with expandable source excerpts; unsupported questions are refused. In standalone mode, an optional **Web Background** toggle supplements external context tagged strictly as `[Web]`.

### 3. Multi-Turn Feynman Recall & Mastery Tracking

- **Strict Concept Boundaries**: Grades only the core logic of the active concept — never penalizing you for details that belong to neighboring chapters or demanding verbatim wording.
- **Multi-Turn Memory**: Follow up naturally on the tutor's Socratic questions across turns; prior explanations are carried forward automatically, and you can reset any concept anytime for a fresh closed-book retell.
- **Live Mastery Dashboard**: Sidebar tracks `Mastered / Struggling / Unstarted` counts, overall progress bar, active gaps, and per-concept history.

### 4. OS-Encrypted Local Settings (No Plaintext `.env`)

- Configure any OpenAI-compatible model (DeepSeek, OpenAI, Qwen, Ollama, vLLM) directly in the Streamlit sidebar (**Model & Key Settings**) or via CLI.
- Credentials are encrypted locally into gitignored `./data/secrets.enc.json` using **Windows DPAPI + Fernet** (bound to your OS account, zero password friction) or an optional custom **PBKDF2-SHA256 passphrase** — never written to plaintext `.env` files or Git history.

### 5. Three Ways to Run

- **Standalone Web UI (Streamlit)**: Two-column interactive reading & Feynman workspace.
- **MCP Server (Agent Harness Plugin)**: Plugs into **DeepSeek Harness (DSH)**, Cursor, and Claude Desktop over `stdio`. In MCP mode, internal web search is automatically disabled so your host harness handles external web lookup.
- **CLI (Typer)**: Fast terminal workflow for ingestion, hybrid search, Q&A, Feynman checks, and encrypted config management.

---

## Quick Start

### Option A: Windows Portable ZIP (Recommended — Zero Python / Git Required)

1. Download the latest package from [GitHub Releases](https://github.com/kethermetatron/feynman-agent/releases/latest):
   - **`FeynmanAgent-vX.Y.Z-win64-full.zip`** *(Recommended)*: Bundles standalone Python 3.12 + pre-packaged offline multilingual ONNX model — works completely offline for PDF indexing.
   - **`FeynmanAgent-vX.Y.Z-win64-lite.zip`**: Smaller download (downloads the embedding model on first run, or use an OpenAI-compatible embedding API).
2. Unzip anywhere and **double-click `Start-Feynman.bat`** — your browser opens automatically.
3. Expand **Model & Key Settings** in the sidebar, save your API Key (encrypted locally via Windows DPAPI), and drop a PDF to begin!
   - *(Need MCP? Point DSH / Cursor / Claude Desktop straight to `<unzipped-folder>\feynman-mcp.bat`.)*

### Option B: Run from Source (Windows / macOS / Linux)

Requires Python 3.11+ (use a local `.venv` or Conda environment):

```powershell
git clone https://github.com/kethermetatron/feynman-agent.git
cd feynman-agent

# 1-click bootstrap & launch:
# Windows: double-click Start-Feynman.bat
# macOS / Linux: ./start.sh

# Or manual virtual environment:
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\feynman-ui.exe
```

> **Offline Multilingual Embedding Model (Source Installs)**: Uses `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` locally via ONNX. If HuggingFace is unreachable on first run, download `model_optimized.onnx`, `tokenizer.json`, `tokenizer_config.json`, `config.json`, and `special_tokens_map.json` from `Qdrant/paraphrase-multilingual-MiniLM-L12-v2-onnx-Q` into `./models/paraphrase-multilingual-MiniLM-L12-v2-onnx-Q/` for automatic offline discovery.

### CLI Usage (Optional)

```powershell
# Save encrypted LLM configuration
.\.venv\Scripts\feynman-cli.exe config set --base-url https://api.deepseek.com/v1 --model deepseek-chat --api-key "sk-your-key"
.\.venv\Scripts\feynman-cli.exe config show
.\.venv\Scripts\feynman-cli.exe config test

# Ingest, search, ask, and run Feynman checks
.\.venv\Scripts\feynman-cli.exe profiles
.\.venv\Scripts\feynman-cli.exe ingest "path/to/paper.pdf" --profile paper_review
.\.venv\Scripts\feynman-cli.exe list
.\.venv\Scripts\feynman-cli.exe search <doc_id> "Table 1" --mode text
.\.venv\Scripts\feynman-cli.exe ask <doc_id> "Why divide by sqrt(d_k) in scaled dot-product attention?"
.\.venv\Scripts\feynman-cli.exe feynman <doc_id> concept_1 "Explain the concept in your own words..."
```

---

## MCP Plugin Integration

> **Host-Aware Design**: In MCP mode, Feynman Agent automatically loads your local encrypted config (no plaintext API keys in JSON/YAML) and disables its built-in web search so external web queries are cleanly delegated to your host harness.

### 1. DeepSeek Harness (DSH)

DSH manages MCP servers via `@deepseek-ai/dsh-mcp-manager` (`id: mcp-manager`, verified with `dsh web --dump-config`):

- **Option A — Persist in your Profile (`~/.dsh/profiles/<profile>/cordis.patch.yml`)**:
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
- **Option B — One-off launch with `--patch`**:
  ```powershell
  dsh web --patch .\feynman-dsh.patch.yml --dump-config
  dsh web --patch .\feynman-dsh.patch.yml
  ```
- **Option C — DSH UI**: Open **Settings → MCP**, add a `stdio` server with the same `command`, `args`, `cwd`, and `env.DATA_DIR`.

### 2. Cursor / Claude Desktop

Add to `.cursor/mcp.json` or `%APPDATA%\Claude\claude_desktop_config.json`:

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

### Exposed MCP Tools (7)

1. `ingest_document(file_path, profile="paper_review")` — Parse PDF, index locally, and extract profile-tailored concepts.
2. `list_documents()` — List ingested documents, active study profiles, and mastery counts.
3. `switch_document_profile(doc_id, profile)` — Switch reading modes without re-embedding.
4. `get_learning_state(doc_id, profile=None)` — Retrieve concept outline, status, active gaps, and Feynman turn history.
5. `search_document(doc_id, query, top_k=4, mode="hybrid")` — Search via `hybrid`, `vector`, or `text` (BM25/exact).
6. `submit_feynman_explanation(doc_id, concept_id, explanation, profile=None)` — Evaluate multi-turn Feynman recall and persist progress.
7. `reset_feynman_concept(doc_id, concept_id, profile=None)` — Clear a concept's recall history for a fresh attempt.

---

## Architecture & Development

```mermaid
flowchart LR
    subgraph Adapters["Thin Adapters"]
        UI["Streamlit Web UI<br/>app_streamlit.py"]
        CLI["Typer CLI<br/>cli.py"]
        MCP["FastMCP Server (stdio)<br/>mcp_server.py"]
    end

    subgraph Core["Headless Core"]
        AC["FeynmanAgentCore<br/>Multi-Round Hybrid QA + Multi-Turn Feynman"]
        PF["StudyProfiles<br/>3 Paper × 3 Tutorial Modes"]
        LLM["LLMClient<br/>OpenAI SDK + JSON Retry"]
        RAG["RAGEngine<br/>PyMuPDF + fastembed + ChromaDB + BM25"]
        WEB["WebSearchClient<br/>Standalone Only (Off in MCP)"]
        MEM["MemoryStore<br/>Atomic JSON Persistence"]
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

### Run Tests

```powershell
# Full automated test suite (encryption, 6 modes, hybrid retrieval, MCP stdio handshake, UI smoke test)
.\.venv\Scripts\pytest.exe -v

# Live API check (once configured via UI or CLI)
.\.venv\Scripts\pytest.exe -v -m live
```

### License

MIT License — see [LICENSE](LICENSE).

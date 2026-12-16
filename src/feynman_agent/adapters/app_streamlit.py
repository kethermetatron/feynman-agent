"""Standalone 2-column Streamlit Web UI (strictly thin shell over FeynmanAgentCore)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Tuple

import streamlit as st

from feynman_agent import configure_logging
from feynman_agent.agent_core import FeynmanAgentCore
from feynman_agent.config import (
    get_secret_store,
    reload_settings,
    save_encrypted_settings,
)
from feynman_agent.profiles import (
    DocumentType,
    StudyProfileId,
    get_profile_spec,
    list_profiles,
)
from feynman_agent.schemas import AgentResponse, ConceptNode, DocumentState
from feynman_agent.secret_store import PassphraseRequiredError, mask_secret

configure_logging()

st.set_page_config(
    page_title="Feynman Agent — 论文与教程精读助教",
    page_icon="🎓",
    layout="wide",
)


@st.cache_resource
def get_core() -> FeynmanAgentCore:
    return FeynmanAgentCore()


def _chat_history_key(
    doc_id: str,
    study_profile: str,
    mode: str,
    concept_id: str | None = None,
) -> Tuple[str, str, str, str]:
    """Isolate QA chat history from per-concept Feynman chat history."""
    if mode == "feynman":
        return (doc_id, study_profile, "feynman", concept_id or "")
    return (doc_id, study_profile, "qa", "")


def _status_badge(status: str) -> str:
    return {
        "mastered": "🟢 已掌握",
        "struggling": "🟡 待巩固",
        "unstarted": "⚪ 未开始",
    }.get(status, status)


def _render_citations(citations: List[Dict[str, Any]]) -> None:
    if not citations:
        return
    with st.expander(f"📚 原文参考 ({len(citations)} 处)", expanded=False):
        for idx, chunk in enumerate(citations, start=1):
            st.markdown(f"**{idx}. 第 {chunk['page']} 页**")
            st.caption(chunk["text"])
            if idx < len(citations):
                st.divider()


def _render_web_citations(web_citations: List[Dict[str, Any]]) -> None:
    if not web_citations:
        return
    with st.expander(f"🌐 网络参考 ({len(web_citations)} 处)", expanded=False):
        for idx, item in enumerate(web_citations, start=1):
            st.markdown(f"**{idx}. [{item['title']}]({item['url']})**")
            if item.get("snippet"):
                st.caption(item["snippet"])
            if idx < len(web_citations):
                st.divider()


def _render_tool_logs(tool_logs: List[str]) -> None:
    if not tool_logs:
        return
    with st.status("🔍 查阅过程", state="complete", expanded=False):
        for log in tool_logs:
            st.markdown(f"- {log}")


def _render_evaluation_card(evaluation: Dict[str, Any]) -> None:
    cols = st.columns(3)
    cols[0].metric("本次得分", f"{evaluation['score']} / 100")
    cols[1].metric("当前状态", "已掌握" if evaluation["is_mastered"] else "待巩固")
    cols[2].metric("待补充", f"{len(evaluation.get('missing_points', []))} 项")


def _render_persisted_feynman_history(concept: ConceptNode) -> None:
    if not concept.feynman_history:
        return
    with st.expander(
        f"📜 历史练习记录（{len(concept.feynman_history)} 轮）",
        expanded=False,
    ):
        for idx, turn in enumerate(concept.feynman_history, start=1):
            badge = "🟢 已掌握" if turn.is_mastered else "🟡 待巩固"
            st.markdown(f"**第 {idx} 轮 · {turn.score} 分（{badge}）**")
            st.markdown(f"- **你的复述**：{turn.user_explanation}")
            st.markdown(f"- **助教反馈**：{turn.correction}")
            if turn.follow_up_question:
                st.markdown(f"- **思考追问**：{turn.follow_up_question}")
            if idx < len(concept.feynman_history):
                st.divider()


def _handle_upload(
    core: FeynmanAgentCore,
    uploaded_file: Any,
    profile_id: StudyProfileId,
) -> None:
    file_sig = (uploaded_file.name, uploaded_file.size, profile_id)
    if st.session_state.get("last_uploaded_sig") == file_sig:
        return

    save_path: Path = core.settings.uploads_dir / uploaded_file.name
    save_path.write_bytes(uploaded_file.getvalue())
    spec = get_profile_spec(profile_id)

    with st.sidebar.status(
        f"正在整理《{uploaded_file.name}》的知识大纲（{spec.label}）...",
        expanded=True,
    ) as status:
        try:
            doc_state = core.ingest_document(
                save_path,
                profile=profile_id,
                on_log=lambda msg: status.write(f"• {msg}"),
            )
            status.update(label=f"《{doc_state.filename}》导入完成", state="complete")
            st.session_state["last_uploaded_sig"] = file_sig
            st.session_state["active_doc_id"] = doc_state.doc_id
            st.session_state["active_profile"] = doc_state.study_profile
            if doc_state.concepts:
                st.session_state["active_concept_id"] = doc_state.concepts[0].id
        except Exception as exc:
            status.update(label="文档导入失败", state="error")
            st.sidebar.error(f"无法解析该 PDF：{exc}")


def _render_upload_section(core: FeynmanAgentCore) -> None:
    with st.sidebar.expander("📤 导入 PDF 文档", expanded=False):
        upload_doc_type: DocumentType = st.radio(
            "文档类型",
            options=["paper", "tutorial"],
            format_func=lambda t: "📄 论文" if t == "paper" else "📘 教程 / 课件",
            horizontal=True,
            key="upload_doc_type",
        )
        type_profiles = list_profiles(upload_doc_type)
        profile_map = {p.id: p for p in type_profiles}
        upload_profile: StudyProfileId = st.selectbox(
            "阅读模式",
            options=[p.id for p in type_profiles],
            format_func=lambda pid: profile_map[pid].label,
            key=f"upload_profile_{upload_doc_type}",
        )
        st.caption(profile_map[upload_profile].short_description)

        uploaded_file = st.file_uploader(
            "拖入或选择 PDF 文件",
            type=["pdf"],
            help="导入后会自动提取核心知识点，后续随时可以切换其他阅读模式。",
        )
        if uploaded_file is not None:
            _handle_upload(core, uploaded_file, upload_profile)


def _render_encrypted_settings_section(core: FeynmanAgentCore) -> None:
    """User-friendly encrypted model & API settings panel."""
    store = get_secret_store(core.settings.data_dir)
    enc_mode = store.get_encryption_mode()
    needs_key = not bool(core.settings.llm_api_key)

    status_text = {
        "dpapi_fernet": "🔒 已加密保存于本机",
        "passphrase_fernet": "🔐 已启用主密码加密保护",
        "local_key_fernet": "🔒 已加密保存于本机",
    }.get(enc_mode or "", "⚠️ 尚未配置模型 API Key")

    with st.sidebar.expander(
        "⚙️ 模型与密钥设置" + ("（请先配置）" if needs_key else ""),
        expanded=needs_key,
    ):
        st.caption(f"{status_text} · 当前密钥：`{mask_secret(core.settings.llm_api_key)}`")

        if enc_mode == "passphrase_fernet" and needs_key:
            unlock_pass = st.text_input(
                "请输入主密码解锁配置",
                type="password",
                key="unlock_passphrase_input",
            )
            if st.button("🔓 解锁", use_container_width=True):
                try:
                    store.load(passphrase=unlock_pass)
                    reload_settings(passphrase=unlock_pass)
                    get_core.clear()
                    st.toast("已解锁模型配置。")
                    st.rerun()
                except Exception as exc:
                    st.error(f"解锁失败：{exc}")
            st.divider()

        with st.form("encrypted_settings_form", clear_on_submit=False):
            llm_base_url = st.text_input(
                "接口地址 (Base URL)",
                value=core.settings.llm_base_url,
                help="支持 DeepSeek、OpenAI、Qwen 或本地 Ollama 等兼容接口。",
            )
            llm_model = st.text_input(
                "模型名称 (Model)",
                value=core.settings.llm_model,
                help="例如 deepseek-chat、gpt-4o-mini、qwen2.5:7b。",
            )
            llm_api_key = st.text_input(
                "API Key（留空保持不变）",
                value="",
                type="password",
                placeholder="sk-...（仅加密保存在本地）",
            )
            llm_temperature = st.slider(
                "回答发散度 (Temperature)",
                min_value=0.0,
                max_value=1.0,
                value=float(core.settings.llm_temperature),
                step=0.05,
            )

            st.caption("高级选项（联网搜索与主密码，均可选）")
            web_provider_opts = ["auto", "tavily", "bocha", "arxiv", "wikipedia", "duckduckgo"]
            web_provider_labels = {
                "auto": "自动选择（推荐）",
                "tavily": "Tavily",
                "bocha": "博查 (Bocha)",
                "arxiv": "arXiv 学术检索",
                "wikipedia": "Wikipedia",
                "duckduckgo": "DuckDuckGo",
            }
            web_provider = st.selectbox(
                "联网来源",
                options=web_provider_opts,
                index=web_provider_opts.index(core.settings.web_search_provider),
                format_func=lambda p: web_provider_labels.get(p, p),
            )
            web_proxy = st.text_input(
                "网络代理（可选）",
                value=core.settings.web_search_proxy or "",
                placeholder="例如 http://127.0.0.1:7890",
            )
            tavily_key = st.text_input(
                f"Tavily Key（{mask_secret(core.settings.tavily_api_key)}）",
                value="",
                type="password",
                placeholder="留空保持不变",
            )
            bocha_key = st.text_input(
                f"博查 Key（{mask_secret(core.settings.bocha_api_key)}）",
                value="",
                type="password",
                placeholder="留空保持不变",
            )
            custom_passphrase = st.text_input(
                "主密码保护（可选）",
                value="",
                type="password",
                placeholder="留空则绑定当前系统账号自动加密",
                help="留空时由系统自动加密且免密使用；设置后下次启动需输入主密码解锁。",
            )

            submitted = st.form_submit_button("💾 保存设置", use_container_width=True)
            if submitted:
                updates: Dict[str, Any] = {
                    "llm_base_url": llm_base_url.strip(),
                    "llm_model": llm_model.strip(),
                    "llm_temperature": llm_temperature,
                    "web_search_provider": web_provider,
                }
                clear_fields: set[str] = set()
                if llm_api_key.strip():
                    updates["llm_api_key"] = llm_api_key.strip()
                if web_proxy.strip():
                    updates["web_search_proxy"] = web_proxy.strip()
                else:
                    clear_fields.add("web_search_proxy")
                if tavily_key.strip():
                    updates["tavily_api_key"] = tavily_key.strip()
                if bocha_key.strip():
                    updates["bocha_api_key"] = bocha_key.strip()

                try:
                    save_encrypted_settings(
                        updates,
                        passphrase=custom_passphrase.strip() or None,
                        clear_fields=clear_fields,
                        data_dir=core.settings.data_dir,
                    )
                    get_core.clear()
                    st.toast("设置已加密保存并生效。")
                    st.rerun()
                except PassphraseRequiredError as exc:
                    st.error(str(exc))
                except Exception as exc:
                    st.error(f"保存失败：{exc}")

        c1, c2 = st.columns(2)
        with c1:
            if st.button("🔌 测试连接", use_container_width=True):
                ok, msg = core.test_llm_connection()
                if ok:
                    st.success(msg)
                else:
                    st.error(msg)
        with c2:
            if st.button("🗑️ 清除密钥", use_container_width=True):
                store.clear()
                reload_settings()
                get_core.clear()
                st.toast("已清除本地保存的密钥。")
                st.rerun()


def _render_sidebar(core: FeynmanAgentCore) -> DocumentState | None:
    st.sidebar.title("🎓 Feynman Agent")
    st.sidebar.caption("论文与教程交互式精读助教")

    _render_encrypted_settings_section(core)
    _render_upload_section(core)

    all_states = core.list_documents()
    if not all_states:
        st.sidebar.info("展开上方「📤 导入 PDF 文档」即可开始学习。")
        return None

    unique_docs: Dict[str, DocumentState] = {}
    for state in all_states:
        if state.doc_id not in unique_docs:
            unique_docs[state.doc_id] = state

    doc_ids = list(unique_docs.keys())
    default_doc_id = st.session_state.get("active_doc_id")
    if default_doc_id not in unique_docs:
        default_doc_id = doc_ids[0]
        st.session_state["active_doc_id"] = default_doc_id
        st.session_state["active_profile"] = unique_docs[default_doc_id].study_profile

    selected_doc_id = st.sidebar.selectbox(
        "📚 当前文档",
        options=doc_ids,
        index=doc_ids.index(default_doc_id),
        format_func=lambda did: f"{unique_docs[did].filename} ({unique_docs[did].total_pages}页)",
    )
    if selected_doc_id != st.session_state.get("active_doc_id"):
        st.session_state["active_doc_id"] = selected_doc_id
        st.session_state["active_profile"] = unique_docs[selected_doc_id].study_profile
        st.session_state.pop("active_concept_id", None)

    saved_profiles = core.list_document_profiles(selected_doc_id)
    active_profile: StudyProfileId = st.session_state.get(
        "active_profile",
        unique_docs[selected_doc_id].study_profile,
    )
    if active_profile not in saved_profiles:
        active_profile = saved_profiles[0]
        st.session_state["active_profile"] = active_profile

    doc_state = core.get_learning_state(selected_doc_id, profile=active_profile)
    active_spec = get_profile_spec(doc_state.study_profile)

    st.sidebar.divider()
    st.sidebar.subheader("🎯 阅读模式")
    switch_doc_type: DocumentType = st.sidebar.radio(
        "文档类型",
        options=["paper", "tutorial"],
        index=0 if active_spec.doc_type == "paper" else 1,
        format_func=lambda t: "📄 论文" if t == "paper" else "📘 教程 / 课件",
        horizontal=True,
        key=f"switch_type_{selected_doc_id}",
    )
    candidate_profiles = list_profiles(switch_doc_type)
    cand_ids = [p.id for p in candidate_profiles]
    cand_map = {p.id: p for p in candidate_profiles}
    default_cand_idx = cand_ids.index(active_profile) if active_profile in cand_ids else 0

    chosen_profile: StudyProfileId = st.sidebar.selectbox(
        "选择模式（✓ 表示已有进度）",
        options=cand_ids,
        index=default_cand_idx,
        format_func=lambda pid: (
            f"{'✓ ' if pid in saved_profiles else '＋ '}{cand_map[pid].label}"
        ),
        key=f"switch_profile_{selected_doc_id}_{switch_doc_type}",
    )
    st.sidebar.caption(cand_map[chosen_profile].short_description)

    if chosen_profile != active_profile:
        if chosen_profile in saved_profiles:
            if st.sidebar.button(
                f"切换到「{cand_map[chosen_profile].label}」",
                use_container_width=True,
            ):
                st.session_state["active_profile"] = chosen_profile
                st.session_state.pop("active_concept_id", None)
                st.rerun()
        else:
            if st.sidebar.button(
                f"✨ 开启「{cand_map[chosen_profile].label}」模式",
                use_container_width=True,
            ):
                with st.sidebar.status(
                    f"正在整理「{cand_map[chosen_profile].label}」知识大纲...",
                    expanded=True,
                ) as status:
                    try:
                        new_state = core.switch_document_profile(
                            selected_doc_id,
                            chosen_profile,
                            on_log=lambda msg: status.write(f"• {msg}"),
                        )
                        status.update(label="知识大纲已准备就绪", state="complete")
                        st.session_state["active_profile"] = new_state.study_profile
                        if new_state.concepts:
                            st.session_state["active_concept_id"] = new_state.concepts[0].id
                        st.rerun()
                    except Exception as exc:
                        status.update(label="切换失败", state="error")
                        st.sidebar.error(f"切换模式失败：{exc}")

    st.sidebar.divider()
    total = len(doc_state.concepts)
    mastered = sum(1 for c in doc_state.concepts if c.status == "mastered")
    struggling = sum(1 for c in doc_state.concepts if c.status == "struggling")
    progress = (mastered / total) if total > 0 else 0.0

    st.sidebar.subheader("📊 学习进度")
    st.sidebar.progress(progress, text=f"已掌握 {mastered} / {total} 个知识点")
    m1, m2, m3 = st.sidebar.columns(3)
    m1.metric("已掌握", mastered)
    m2.metric("待巩固", struggling)
    m3.metric("未开始", total - mastered - struggling)

    st.sidebar.divider()
    st.sidebar.subheader("🧩 核心知识点")
    if not doc_state.concepts:
        st.sidebar.warning("暂无知识点大纲，请重新导入文档或切换模式生成。")
    else:
        for concept in doc_state.concepts:
            _render_concept_sidebar_card(concept)

    return doc_state


def _render_concept_sidebar_card(concept: ConceptNode) -> None:
    pages_label = ", ".join(f"P{p}" for p in concept.source_pages)
    turns_badge = f" · {len(concept.feynman_history)}轮" if concept.feynman_history else ""
    header = f"{_status_badge(concept.status)} · {concept.name} ({pages_label}){turns_badge}"
    with st.sidebar.expander(header, expanded=False):
        st.write(concept.summary)
        if concept.misconceptions:
            st.markdown("**待补充要点：**")
            for item in concept.misconceptions:
                st.markdown(f"- {item}")
        if st.button(
            "🧠 开始费曼复述",
            key=f"pick_{concept.id}",
            use_container_width=True,
        ):
            st.session_state["active_mode"] = "feynman"
            st.session_state["active_concept_id"] = concept.id
            st.rerun()


def main() -> None:
    core = get_core()
    doc_state = _render_sidebar(core)

    st.header("📖 精读空间")
    if doc_state is None:
        st.markdown(
            """
            ### 开始精读只需三步
            1. **配置模型**：在左侧 **「⚙️ 模型与密钥设置」** 填入你的模型接口与 API Key。
            2. **导入文档**：在左侧 **「📤 导入 PDF 文档」** 上传论文或教程，并选择适合你的阅读模式。
            3. **提问与复述**：用 **📖 提问答疑** 查原文、解疑惑；用 **🧠 费曼复述** 检验自己是否真正读懂。
            """
        )
        return

    spec = get_profile_spec(doc_state.study_profile)
    st.caption(f"当前文档：**{doc_state.filename}** ｜ 模式：**{spec.label}**")

    if "active_mode" not in st.session_state:
        qp_mode = st.query_params.get("mode")
        st.session_state["active_mode"] = qp_mode if qp_mode in {"qa", "feynman"} else "qa"

    mode_col, concept_col, action_col = st.columns([1.2, 2.2, 1.1])
    with mode_col:
        mode = st.radio(
            "学习方式",
            options=["qa", "feynman"],
            index=0 if st.session_state["active_mode"] == "qa" else 1,
            format_func=lambda m: "📖 提问答疑" if m == "qa" else "🧠 费曼复述",
            horizontal=True,
        )
        st.session_state["active_mode"] = mode

    use_web_search = st.toggle(
        "🌐 联网补充背景",
        value=st.session_state.get("allow_web_search", core.settings.web_search_enabled),
        key="allow_web_search",
        help="开启后可在需要时联网查找文档外的前置概念或背景资料，并与原文出处分开标注。",
    )

    active_concept: ConceptNode | None = None
    with concept_col:
        if mode == "feynman" and doc_state.concepts:
            concept_ids = [c.id for c in doc_state.concepts]
            concept_map = {c.id: c for c in doc_state.concepts}
            current_cid = st.session_state.get("active_concept_id")
            if current_cid not in concept_map:
                current_cid = concept_ids[0]
            selected_cid = st.selectbox(
                "选择知识点",
                options=concept_ids,
                index=concept_ids.index(current_cid),
                format_func=lambda cid: (
                    f"{_status_badge(concept_map[cid].status)} · {concept_map[cid].name}"
                ),
            )
            st.session_state["active_concept_id"] = selected_cid
            active_concept = concept_map[selected_cid]

    with action_col:
        if mode == "feynman" and active_concept is not None:
            st.markdown("<div style='height: 28px;'></div>", unsafe_allow_html=True)
            if st.button(
                "🔄 重新练习",
                help="清空当前知识点的练习记录，重新用自己的话完整复述。",
                use_container_width=True,
            ):
                core.reset_feynman_concept(
                    doc_state.doc_id,
                    active_concept.id,
                    profile=doc_state.study_profile,
                )
                histories = st.session_state.setdefault("chat_histories", {})
                histories.pop(
                    _chat_history_key(
                        doc_state.doc_id,
                        doc_state.study_profile,
                        "feynman",
                        active_concept.id,
                    ),
                    None,
                )
                st.toast(f"已清空「{active_concept.name}」的练习记录。")
                st.rerun()

    if mode == "feynman" and active_concept is not None:
        pages_str = "、".join(f"第 {p} 页" for p in active_concept.source_pages)
        turn_count = len(active_concept.feynman_history)
        guide_note = (
            f"已记录前 **{turn_count} 轮** 练习，你可以直接顺着上一轮的追问继续补充。"
            if turn_count > 0
            else "试着用自己的话讲清核心要点，不用逐字背诵；达到 80 分即视为掌握。"
        )
        st.info(
            f"**{active_concept.name}**（对应原文：{pages_str}）\n\n"
            f"{spec.feynman_prompt_hint}\n\n"
            f"{guide_note}"
        )
        _render_persisted_feynman_history(active_concept)

    history_key = _chat_history_key(
        doc_state.doc_id,
        doc_state.study_profile,
        mode,
        active_concept.id if active_concept is not None else None,
    )
    histories: Dict[Tuple[str, str, str, str], List[Dict[str, Any]]] = (
        st.session_state.setdefault("chat_histories", {})
    )
    doc_history = histories.setdefault(history_key, [])

    for msg in doc_history:
        with st.chat_message(msg["role"]):
            if msg["role"] == "assistant":
                _render_tool_logs(msg.get("tool_logs", []))
                if msg.get("evaluation"):
                    _render_evaluation_card(msg["evaluation"])
            st.markdown(msg["content"])
            if msg["role"] == "assistant":
                _render_citations(msg.get("citations", []))
                _render_web_citations(msg.get("web_citations", []))

    if mode == "qa":
        placeholder = "围绕这篇文档提问，回答会附带原文页码..."
    elif active_concept is not None and active_concept.feynman_history:
        placeholder = "回应上一轮追问，或继续补充你的理解..."
    else:
        placeholder = "用自己的话解释这个知识点，回车提交..."

    user_input = st.chat_input(placeholder)
    if not user_input:
        return

    if mode == "feynman" and active_concept is None:
        st.warning("当前文档暂无知识点大纲，请先使用「📖 提问答疑」或切换阅读模式生成大纲。")
        return

    doc_history.append({"role": "user", "content": user_input})
    with st.chat_message("user"):
        st.markdown(user_input)

    with st.chat_message("assistant"):
        with st.status("🔍 正在查阅文档并思考...", expanded=True) as status:
            try:
                response: AgentResponse
                if mode == "qa":
                    response = core.answer_question(
                        doc_state.doc_id,
                        user_input,
                        profile=doc_state.study_profile,
                        use_web_search=use_web_search,
                        on_log=lambda msg: status.write(f"• {msg}"),
                    )
                else:
                    assert active_concept is not None
                    response = core.evaluate_feynman(
                        doc_state.doc_id,
                        active_concept.id,
                        user_input,
                        profile=doc_state.study_profile,
                        use_web_search=use_web_search,
                        on_log=lambda msg: status.write(f"• {msg}"),
                    )
                status.update(label="🔍 查阅完成", state="complete", expanded=False)
            except Exception as exc:
                status.update(label="处理失败", state="error")
                st.error(f"请求出错：{exc}")
                return

        eval_dict = response.evaluation.model_dump() if response.evaluation else None
        citations_dicts = [c.model_dump() for c in response.citations]
        web_citations_dicts = [w.model_dump() for w in response.web_citations]

        if eval_dict:
            _render_evaluation_card(eval_dict)
        st.markdown(response.answer)
        _render_citations(citations_dicts)
        _render_web_citations(web_citations_dicts)

        doc_history.append(
            {
                "role": "assistant",
                "content": response.answer,
                "mode": response.mode,
                "evaluation": eval_dict,
                "citations": citations_dicts,
                "web_citations": web_citations_dicts,
                "tool_logs": response.tool_logs,
            }
        )

    if mode == "feynman":
        st.rerun()


if __name__ == "__main__":
    main()

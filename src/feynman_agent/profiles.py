"""Study profiles differentiating Paper vs. Tutorial reading & Feynman rubrics."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Literal, Optional

DocumentType = Literal["paper", "tutorial"]

StudyProfileId = Literal[
    "paper_skim",
    "paper_review",
    "paper_reproduce",
    "tutorial_intuition",
    "tutorial_rigor",
    "tutorial_practice",
]

DEFAULT_PROFILE: StudyProfileId = "paper_review"

_PAPER_ANTI_TRIVIA_RULE = (
    "【论文防抠字眼铁律】绝对禁止把作者随手写的修辞性语句、过渡举例或无关紧要的边角表述"
    "当成阅读理解考点；只围绕研究主干、核心动机、因果逻辑、证据链与关键设计取舍展开。"
)


@dataclass(frozen=True)
class StudyProfileSpec:
    """Strategy bundle governing outline extraction, QA tone, and Feynman grading."""

    id: StudyProfileId
    doc_type: DocumentType
    label: str
    short_description: str
    outline_guidance: str
    qa_guidance: str
    feynman_rubric: str
    feynman_prompt_hint: str


STUDY_PROFILES: Dict[StudyProfileId, StudyProfileSpec] = {
    "paper_skim": StudyProfileSpec(
        id="paper_skim",
        doc_type="paper",
        label="📄 论文 · 粗读",
        short_description="快速把握研究问题、核心思路与主要结论。",
        outline_guidance=(
            f"{_PAPER_ANTI_TRIVIA_RULE}\n"
            "当前为【论文·粗读模式】，请严格围绕以下主线提炼 5-6 个宏观知识点：\n"
            "1. 针对的任务与核心问题；\n"
            "2. 现有方法的局限 / 研究空白（Research Gap）；\n"
            "3. 本文核心动机与关键洞察（Motivation & Insight）；\n"
            "4. 主要方法的高层思想（抓直觉与框架，不要拆成琐碎公式）；\n"
            "5. 核心实验结论与主要贡献。"
        ),
        qa_guidance=(
            "当前为【论文·粗读模式】：请用凝练、直观的语言回答，突出“问题-动机-核心思路-效果”主干，"
            "避免堆砌次要超参数或冗长推导。"
        ),
        feynman_rubric=(
            f"{_PAPER_ANTI_TRIVIA_RULE}\n"
            "当前为【论文·粗读模式】评分标尺：\n"
            "- 重点考察：用户能否用通俗直觉讲清该概念对应的核心问题、研究空白/动机、高层思路或核心结论。\n"
            "- **不扣分项**：不要因用户遗漏公式符号、矩阵维度、具体超参数或次要实验数字而扣分。\n"
            "- 追问方向：聚焦“旧方法卡在哪里？”“作者的核心直觉是什么？”“带来了什么整体效果？”。"
        ),
        feynman_prompt_hint="用自己的话讲清这篇论文要解决什么问题、核心思路和大致效果即可，不必背公式细节。",
    ),
    "paper_review": StudyProfileSpec(
        id="paper_review",
        doc_type="paper",
        label="📄 论文 · 审阅",
        short_description="重点梳理核心方法、实验设计与消融对比。",
        outline_guidance=(
            f"{_PAPER_ANTI_TRIVIA_RULE}\n"
            "当前为【论文·审阅模式】，请提炼 6-8 个适合审稿/精读汇报的核心知识点，覆盖：\n"
            "1. 问题定义与核心假设；\n"
            "2. 核心方法的关键模块及各自作用；\n"
            "3. 实验设置、数据集与主要 Baseline 对比；\n"
            "4. 主实验结果及其能否支撑核心论点；\n"
            "5. 关键消融实验（Ablation Study）或分析实验所验证的因果结论。"
        ),
        qa_guidance=(
            "当前为【论文·审阅模式】：回答时注重方法模块与动机之间的对应关系，主动关联原文中的实验设计、"
            "对比结果与消融证据。"
        ),
        feynman_rubric=(
            f"{_PAPER_ANTI_TRIVIA_RULE}\n"
            "当前为【论文·审阅模式】评分标尺：\n"
            "- 重点考察：方法核心逻辑是否闭环、各组件如何呼应问题假设、实验/消融结果是否支撑结论。\n"
            "- **不扣分项**：不要苛求背诵次要文本细节或精确到小数点后两位的指标，重在因果证据链是否说清。\n"
            "- 追问方向：聚焦“这个模块解决了哪个具体痛点？”“哪组消融或对比实验证明了它真的有效？”。"
        ),
        feynman_prompt_hint="重点讲清方法是如何回应研究动机的，以及实验与消融结果如何支撑结论。",
    ),
    "paper_reproduce": StudyProfileSpec(
        id="paper_reproduce",
        doc_type="paper",
        label="📄 论文 · 复现与改进",
        short_description="深入理解关键实现细节与设计原因。",
        outline_guidance=(
            f"{_PAPER_ANTI_TRIVIA_RULE}\n"
            "当前为【论文·复现与改进模式】，请提炼 6-8 个面向代码复现与深入理解的核心知识点，覆盖：\n"
            "1. 核心算法/损失函数/架构的关键计算细节与数据流；\n"
            "2. 关键设计选择背后的原因（Why this design，而非其他替代方案）；\n"
            "3. 关键训练/推理设置与工程实现要点；\n"
            "4. 仅当原文明确讨论了适用前提或局限性时，才可将其单独列为一个知识点，严禁替作者编造局限。"
        ),
        qa_guidance=(
            "当前为【论文·复现与改进模式】：优先给出准确的计算逻辑、设计动机（Why）与实现要点；"
            "如果用户主动询问局限性或改进方向，再结合原文客观分析，并明确区分【原文事实 [Page X]】与【延伸思考】。"
        ),
        feynman_rubric=(
            f"{_PAPER_ANTI_TRIVIA_RULE}\n"
            "当前为【论文·复现与改进模式】评分标尺：\n"
            "- 重点考察：当前知识点本身的关键实现/计算逻辑是否准确、能否说清作者“为什么这样设计”。\n"
            "- **【批判性自主原则】**：批判性思考、局限分析或改进方案完全由用户**自主判断、自愿提出**，"
            "**绝对不作为必考项或扣分项**！严禁 AI 无中生有地编造论文缺陷，或强迫用户提出“在什么场景会失效/从哪一步改代码”才给通过。\n"
            "- 若用户主动提出有依据的质疑或改进想法，应客观结合原文探讨并给予肯定；若未提出，只要讲清方法本身的设计与动机即可高分通过。"
        ),
        feynman_prompt_hint="重点讲清关键实现逻辑与这样设计的原因；如果有疑问或改进想法也欢迎随时探讨。",
    ),
    "tutorial_intuition": StudyProfileSpec(
        id="tutorial_intuition",
        doc_type="tutorial",
        label="📘 教程 · 概念入门",
        short_description="建立直观理解与概念之间的联系，跳过繁琐推导。",
        outline_guidance=(
            "当前为【教程·概念入门模式】，面向初学预习与建立心智模型，请提炼 5-7 个最核心的基础概念：\n"
            "1. 每个概念解决什么直观问题、在知识体系中的位置；\n"
            "2. 概念之间的上下游联系或对比关系；\n"
            "3. 避免抽取过于偏门的定理推论或繁琐推导步骤。"
        ),
        qa_guidance=(
            "当前为【教程·概念入门模式】：多用通俗语言、直观类比和清晰结构解释原理，先讲“是什么和为什么重要”，"
            "避免一上来堆砌复杂符号推导。"
        ),
        feynman_rubric=(
            "当前为【教程·概念入门模式】评分标尺：\n"
            "- 重点考察：用户能否用自己通俗的话或贴切类比讲清核心直觉、用途以及与相邻概念的关系。\n"
            "- **不扣分项**：允许非形式化表达，不要因缺少严格数学推导或边界特例而扣分。\n"
            "- 追问方向：聚焦“能不能用一个具体例子说明它怎么起作用？”或“它和 XX 概念的核心区别是什么？”。"
        ),
        feynman_prompt_hint="像给初学者讲解一样，用直觉或例子说清它是什么、解决什么问题即可。",
    ),
    "tutorial_rigor": StudyProfileSpec(
        id="tutorial_rigor",
        doc_type="tutorial",
        label="📘 教程 · 精读与推导",
        short_description="理清严谨定义、适用条件与核心推导步骤。",
        outline_guidance=(
            "当前为【教程·精读与推导模式】，面向核心课程深读、面试或考试复习，请提炼 6-8 个高含金量知识点：\n"
            "1. 关键定义、定理及其成立的前提/边界条件；\n"
            "2. 核心公式或算法的关键推导与证明逻辑；\n"
            "3. 极易混淆的概念对比或典型反例。"
        ),
        qa_guidance=(
            "当前为【教程·精读与推导模式】：严格忠实于原文定义、条件与推导步骤，清晰指出前提假设与易错点。"
        ),
        feynman_rubric=(
            "当前为【教程·精读与推导模式】评分标尺：\n"
            "- 重点考察：定义要素是否完整准确、关键前提与边界条件是否遗漏、核心推导因果链条是否严密无误。\n"
            "- 对概念混淆、偷换条件或跳步推导应温和但明确地指出。\n"
            "- 追问方向：聚焦“如果去掉某个前提条件，结论还成立吗？”“这一步推导为什么能成立？”。"
        ),
        feynman_prompt_hint="重点讲清准确定义、成立条件以及关键的推导逻辑或易错点。",
    ),
    "tutorial_practice": StudyProfileSpec(
        id="tutorial_practice",
        doc_type="tutorial",
        label="📘 教程 · 实战与应用",
        short_description="关注操作步骤、方案选型与常见问题排查。",
        outline_guidance=(
            "当前为【教程·实战与应用模式】，面向动手实践与工程迁移，请提炼 5-8 个可落地的实战知识点：\n"
            "1. 端到端操作步骤或核心工作流；\n"
            "2. 关键参数/配置项的作用与调优取舍；\n"
            "3. 不同方法/工具的适用场景选型标准；\n"
            "4. 常见坑点、报错原因与最佳实践。"
        ),
        qa_guidance=(
            "当前为【教程·实战与应用模式】：回答突出可执行步骤、参数影响、适用边界与排错建议，结合原文示例说明。"
        ),
        feynman_rubric=(
            "当前为【教程·实战与应用模式】评分标尺：\n"
            "- 重点考察：用户能否讲清实际应用时的关键步骤顺序、核心参数/策略如何选型、以及需要避开哪些常见坑。\n"
            "- **不扣分项**：不要考死记硬背 API 函数名拼写，重在理解“何时用、怎么用、出错怎么查”。\n"
            "- 追问方向：聚焦“如果实际项目中遇到 XX 现象/约束，你会怎么调整参数或切换方案？”。"
        ),
        feynman_prompt_hint="重点讲清使用步骤、关键选择依据以及常见注意事项。",
    ),
}


def get_profile_spec(profile_id: str | None) -> StudyProfileSpec:
    """Resolve a StudyProfileId to its specification (defaults to paper_review)."""
    if not profile_id:
        return STUDY_PROFILES[DEFAULT_PROFILE]
    if profile_id not in STUDY_PROFILES:
        valid = ", ".join(STUDY_PROFILES.keys())
        raise ValueError(f"Unknown study profile {profile_id!r}. Valid options: {valid}")
    return STUDY_PROFILES[profile_id]  # type: ignore[index]


def list_profiles(doc_type: Optional[DocumentType] = None) -> List[StudyProfileSpec]:
    """Return ordered list of study profiles, optionally filtered by document type."""
    profiles = list(STUDY_PROFILES.values())
    if doc_type is not None:
        return [p for p in profiles if p.doc_type == doc_type]
    return profiles

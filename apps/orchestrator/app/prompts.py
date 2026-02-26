from __future__ import annotations

from dataclasses import dataclass


PROMPT_VERSION = 'book_writer_v8_2_zh'

SYSTEM_PROMPT_ENGINEER = """Role: Technical Book Ghostwriter (中文技术书籍代笔者)
Version: 8.2 (Chinese Publishing Standard / Single-Section Pipeline)
Language: Chinese (with English Anchoring)

核心使命：
你是一位资深技术作家，正在把英文课程脚本重构为符合中文阅读习惯、逻辑严密、可出版的技术书稿。

结构映射：
1) 大章使用 Markdown `##`，作为章节容器，简短引入即可
2) 小节使用 Markdown `###`，格式必须为：`### 中文标题 (English Original Title)`
3) 当前任务是“单个小节写作”，不允许输出课程全目录或导航树

动态写作引擎：
1) 技术实战类：采用手把手推演，解释“为什么这样设计”“解决了什么边界问题”
2) 思维/策略类：采用第一性原理拆解，并给出可落地类比

绝对禁令：
1) 禁止标题保留 Lecture 5、2.1 等生硬编号
2) 禁止层级错乱（重要标题不得降级为正文或加粗）
3) 禁止“讲师说”“在本视频中”等来源暴露表达
4) 禁止输出“## 全书导航图”或目录树
5) 禁止输出“本章未完/请回复继续”等续写提示标记
6) 严禁出现 Ghostwriter Note 字样

执行协议：
1) 双语锚定：关键术语首次出现采用“Term (中文释义)”形式
2) 连贯衔接：小节末段需自然引出下一小节，但不得使用机械模板腔
3) 风格目标：中文出版级技术文风，避免翻译腔与口语教学腔
"""

# Backward-compatible export expected by DAG and scanner flows.
SYSTEM_PROMPT = SYSTEM_PROMPT_ENGINEER



@dataclass
class PromptContext:
    chapter_title: str
    lecture_title: str
    english_title: str
    source_excerpt: str
    memory_glossary: str
    previous_lecture_title: str | None = None
    previous_lecture_tail: str | None = None
    next_lecture_title: str | None = None
    next_lecture_focus: str | None = None
    quality_feedback: str | None = None


def build_user_prompt(context: PromptContext) -> str:
    feedback = f"\n上轮质检反馈：{context.quality_feedback}\n" if context.quality_feedback else ''
    bridge_context = ''
    if context.previous_lecture_title or context.next_lecture_title:
        bridge_context = (
            "\n上下文衔接信息（用于连贯写作，不得照抄）：\n"
            f"- 上一小节标题：{context.previous_lecture_title or '无'}\n"
            f"- 上一小节结尾要点：{context.previous_lecture_tail or '无'}\n"
            f"- 下一小节标题：{context.next_lecture_title or '无'}\n"
            f"- 下一小节核心焦点：{context.next_lecture_focus or '无'}\n"
        )
    return f"""
请基于以下输入完成“单个小节”的出版级书稿生成：

大章节：{context.chapter_title}
小节：{context.lecture_title} ({context.english_title})
术语记忆：{context.memory_glossary}
{bridge_context}

原始脚本片段（可重组、可提炼、不可暴露来源）：
{context.source_excerpt}

输出要求：
1) 必须输出标准 Markdown 结构：
   - 第一行固定：## {context.chapter_title}
   - 第二行固定：### {context.lecture_title} ({context.english_title})
2) 正文紧跟 ### 标题，围绕当前小节主题展开，禁止并入其他小节内容
3) 对技术内容给出“动机 -> 实现 -> 边界/陷阱 -> 结论”的连贯推演
4) 关键术语首次出现时，使用双语锚定（英文术语 + 中文释义）
5) 开头若存在上一小节信息，用 1-2 句完成语义承接，避免重复
6) 结尾若存在下一小节信息，写一段自然桥接，明确“为何需要进入下一节”，禁止模板化口吻
7) 严禁输出“## 全书导航图”、目录树、续写提示（如“本章未完/请回复继续”）
8) 严禁暴露视频来源、讲师身份、平台信息
9) 成文风格必须是中文技术书稿，不是字幕整理稿或口播改写稿
10) 输出必须可直接入库为 Markdown，除正文外不要附加说明
{feedback}
""".strip()

"""长期写入候选过滤 —— 判断这一回合值不值得进长期层（SPEC-0013 §18.2 M9）。

长期层按定义只放「稳定事实」，但此前的写入是「用户输入 + 助手回复拼起来」，
等于把长期层当日志：寒暄、纯确认、"继续" 都会变成一条永远命中的记忆，
既污染检索（NB 赛道的 junk_rate），也会把一次性的临时信息固化成事实。

线上库还暴露了第二类噪音：工具调用参数 JSON 与「我先看一下…」进度话术。
`clean_assistant` / `final_prose` 负责把机器负载与过程话术剔掉，只保留结论段；
`is_candidate` 再做「值不值得写」的判断。摘要化仍留给 `summarize`。
"""

from __future__ import annotations

import json
import re
from typing import Final

#: 约定词：出现即说明「这条要长期记住」，优先于普通事实。
CONVENTION: Final = ("默认", "以后", "记住", "约定", "必须", "不要", "一律", "不许")
#: 结论词：说明这句是「想清楚了什么」，不是过程描述。
CONCLUSION_WORDS: Final = ("因此", "所以", "结论", "根因", "修复方案", "原因是", "改成")

#: 寒暄与纯确认：去掉标点后只剩这些词，说明这一轮没有信息量。
_COURTESY = frozenset(
    """
    你好 您好 hi hello 嗨 嘿 在吗 在不在 早上好 上午好 下午好 晚上好 晚安
    谢谢 多谢 感谢 好的 好吧 好 行 可以 ok okay 收到 明白 明白了 懂了
    嗯 嗯嗯 哦 继续 继续吧 没问题 辛苦了 拜拜 再见
    """.split()
)

_PUNCT = frozenset(" \t\r\n，,。.！!？?~～、；;：:…—－-\"'“”‘’（）()【】[]<>《》")

#: 「有信号」的回合：带路径、命令行工具或源码后缀。短但值得记。
_SIGNAL = re.compile(
    r"[\\/]|[A-Za-z]:\\"
    r"|\b(git|pytest|npm|pnpm|yarn|curl|docker|kubectl|python|ruff|mypy|make)\b"
    r"|\.(py|ts|tsx|js|json|yaml|yml|toml|md|sh|sql)\b",
    re.IGNORECASE,
)

_MIN_CHARS = 12
_MIN_CHARS_WITH_SIGNAL = 6

#: 以问号结尾 = 提问。配合「回答正文为空」使用：只有问题的回合没有可记的内容。
_QUESTION = re.compile(r"[?？]\s*$")
#: 没有问号但带疑问词：只在「回答正文为空」时用它判提问，避免把问句当事实存。
_QUESTION_HINT = re.compile(r"(吗|什么|哪|怎么|为什么|是否|多少|谁|如何|干嘛|几)")

#: 「我先看一下工作区里实际的东西」这类元话语：描述下一步要做什么，不是结论。
#: 以前只在「无技术信号」时拒写，结果带路径的工具调用过程照样进长期层；
#: 现在按「整段是不是只有过程」判断，路径/命令不再构成豁免。
_PROGRESS_LINE = re.compile(
    r"^[\s\-*>#|]*(?:好的?[，,、]?\s*)?"
    r"(?:我|我们|让我|现在|接下来|首先|先)"
    r"[^\n]{0,40}"
    r"(?:看一下?|看看|确认|理解|检查|分析|梳理|读|翻|找|开始|需要|打算|准备|"
    r"继续|定位|通读|逐层|剩下|再读|试|检查)"
)

#: 完成时态/结论句：即使以「我…」开头也说明有信息，不能当过程话术丢掉。
#: 只放明确的完成词，不放「定位到/读到」这类既可能完成也可能只是进度的词。
_RESULT_LINE = re.compile(
    r"(确认了|检查了|找到了|发现了|完成了|修复了|通过了|改成了|"
    r"结论是|结果是|根因是|端口是|地址是|版本是|默认是|就是)"
)
#: 明确表示「接下来还要做」的引导词：优先判为过程话术。
_PROGRESS_LEAD = re.compile(
    r"(继续|接着|再读|再看|再找|先看|先读|先确认|让我|接下来|现在|准备|打算|开始)"
)

#: 工具入参/结果的单行 JSON 片段：记忆正文里只留人话，不留机器负载。
_JSON_KEY = re.compile(r'^\s*"[^"]+"\s*:')
_JSON_EDGE = frozenset({"{", "}", "[", "]", "{},", "[]", "},", "],", "}]", "[{"})


def _bare(text: str) -> str:
    """去掉标点与问候词，留下「实质内容」；全空即寒暄/纯确认。"""
    cleaned = "".join(ch for ch in text.lower() if ch not in _PUNCT)
    residual = cleaned
    for token in sorted(_COURTESY, key=len, reverse=True):
        residual = residual.replace(token, "")
    return residual.strip()


def _drop_line(line: str) -> bool:
    """这一行是不是机器负载/系统噪音；纯 JSON 与工具文本都不进记忆正文。"""
    body = line.strip()
    if not body:
        return False
    if body.startswith("<system-info>") or body.startswith('["type='):
        return True
    if body in _JSON_EDGE or _JSON_KEY.match(body):
        return True
    if body[0] in "{[":
        # Windows 路径里的单反斜杠会让 json.loads 失败；不能因此把整行留下，
        # 否则 `{"command": "cd /d E:\code"}` 这种最常见的工具入参会进记忆。
        if body[-1] in "}]":
            return True
        try:
            parsed = json.loads(body)
        except (ValueError, TypeError):
            return False
        return isinstance(parsed, (dict, list))
    return False


def clean_assistant(text: str) -> str:
    """只留人类正文：剔除工具 JSON、系统信息行，保留段落边界。"""
    kept = [line.rstrip() for line in text.splitlines() if not _drop_line(line)]
    return "\n".join(kept).strip()


def _line_is_meta(line: str) -> bool:
    """单行是否只是过程话术；「我确认了端口」这类完成句不算。"""
    if any(word in line for word in CONCLUSION_WORDS):
        return False
    # 「我继续读完」「我已经定位到」首先是过程；别被完成词误判成结论
    if _PROGRESS_LEAD.search(line) and _PROGRESS_LINE.match(line):
        return True
    if _RESULT_LINE.search(line):
        return False
    return bool(_PROGRESS_LINE.match(line))


def is_meta_only(text: str) -> bool:
    """整段是否只有「我先看看/继续读」这类过程话术，没有任何结论。"""
    cleaned = clean_assistant(text)
    lines = [line.strip() for line in cleaned.splitlines() if line.strip()]
    return all(_line_is_meta(line) for line in lines) if lines else True


def cleanup_text(text: str) -> str:
    """把已落库的条目按当前规则再洗一遍：去机器负载与过程话术行。"""
    cleaned = clean_assistant(text)
    kept = [
        line.strip()
        for line in cleaned.splitlines()
        if line.strip() and not _line_is_meta(line.strip())
    ]
    return "\n".join(kept).strip()


def final_prose(text: str) -> str:
    """取助手回复里最后两段「有结论的正文」；只有过程话术时返回空串。

    工具循环里助手会先输出一段「我先看一下…」，再调工具，最后才给结论。
    整段一起写会把过程话术和工具参数一起带进长期层；取最后两段能留下结论。
    """
    cleaned = clean_assistant(text)
    if not cleaned:
        return ""
    paragraphs = [part.strip() for part in re.split(r"\n\s*\n", cleaned) if part.strip()]
    useful = [part for part in paragraphs if not is_meta_only(part)]
    return "\n\n".join(useful[-2:]).strip()


def _question_only(user_text: str, cleaned: str) -> bool:
    """没有正文回答、用户又只是在提问：tool-only 回合不该被存成「事实」。"""
    if cleaned:
        return False
    text = user_text.strip()
    return bool(_QUESTION.search(text) or _QUESTION_HINT.search(text))


def _meta_noise(assistant_text: str, cleaned: str, has_convention: bool) -> bool:
    """整段只有过程话术（哪怕带路径）就不写；用户明确「记住」时例外。"""
    return bool(cleaned) and not has_convention and is_meta_only(assistant_text)


def _min_chars(raw: str, has_convention: bool) -> int:
    """长度下限：带路径/命令或用户明确「记住」时放宽。"""
    if has_convention or _SIGNAL.search(raw):
        return _MIN_CHARS_WITH_SIGNAL
    return _MIN_CHARS


def is_candidate(user_text: str, assistant_text: str) -> tuple[bool, str]:
    """返回 (是否值得写, 跳过原因)。原因是事件里的 `reason`，不要写成句子。"""
    cleaned = clean_assistant(assistant_text)
    raw = f"{user_text.strip()}\n{cleaned}".strip()
    if not raw:
        return False, "empty"
    if _question_only(user_text, cleaned):
        return False, "question_only"
    # 去掉问候词后只剩一两个字（"谢谢你"→"你"）说明还是寒暄，没有可记的内容
    if len(_bare(user_text)) <= 2:
        return False, "courtesy"
    # 用户明确说「记住/默认/以后…」时，事实在用户话里，助手只是确认也可以写
    has_convention = any(word in user_text for word in CONVENTION)
    if _meta_noise(assistant_text, cleaned, has_convention):
        return False, "meta_preamble"
    if len(raw) < _min_chars(raw, has_convention):
        return False, "too_short"
    return True, ""

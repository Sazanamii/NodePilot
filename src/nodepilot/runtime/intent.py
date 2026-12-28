"""Pure local intent normalization for routing. No I/O, model calls or permission grants."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

_QUOTES = re.compile(r'"[^"\n]*"|\'[^\'\n]*\'|“[^”]*”|‘[^’]*’|「[^」]*」|『[^』]*』|`[^`]*`')
_EXT = r"\.(?:json|png|jpe?g|webp|bmp|safetensors)(?![a-z0-9])"
_PATH = re.compile(
    r"(?:[A-Za-z]:[\\/]|[\\/])(?:[\w.-]+[\\/])*[\w.-]+" + _EXT
    + r"|(?:[A-Za-z0-9_.-]+[\\/])*[A-Za-z0-9_.-]+" + _EXT
    + r"|[\w.-]+" + _EXT, re.IGNORECASE,
)
_OUTPUT = re.compile(
    r"(?:保存为|保存成|保存到|另存为|另存|存为|存成|输出到|导出到|save\s+as|save\s+to|"
    r"write\s+to|output\s+to)\s*$",
    re.IGNORECASE,
)
_NEGATED = re.compile(
    r"(?:不需要|不要|不用|不能|不|别|无需|禁止|勿|避免|不打算|暂时不|先不)"
    r"(?:\s*(?:直接|马上|立刻|进行|真的|实际|自动|要|能|需要|用|重新|再次))*\s*"
    r"(?:运行|跑图|出图|提交|执行工作流|执行|生图|生成图片|生成|渲染|排队|跑|"
    r"render(?:ing)?|generate(?:\s+images?)?|run(?:\s+workflow)?|submit|queue|execute)"
    r"(?:\s*测试)?",
    re.IGNORECASE,
)
_NEGATED_PROBE = re.compile(
    r"(?:不要|不|别|无需|禁止|勿)(?:\s*(?:要|需|进行|重新))?\s*(?:探测|probe|分段解码)",
    re.IGNORECASE,
)
_NO_RENDER = re.compile(
    r"\b(?:do not|don't|never|without|no|not)\s+(?:actually\s+)?(?:run|execut|render|submit|queue|generat)\w*|"
    r"(?:不出图|不要出图|不跑图|不跑|不提交|不执行|别跑|别提交|禁止提交|无需出图|"
    r"没有跑图|without\s+rendering|do\s+not\s+run|don't\s+run|no\s+render|not\s+submit|"
    r"without\s+running|do\s+not\s+submit)",
    re.IGNORECASE,
)
_ONLY_BUILD = re.compile(
    r"(?:只搭建|仅搭建|只需要?生成工作流|只生成工作流|只要工作流|只做工作流|只设计工作流|"
    r"build\s*only|build-only|only\s+build)",
    re.IGNORECASE,
)
_PREVIEW_ONLY = re.compile(
    r"(?:只预览|仅预览|预览一下|预览模式|先预览|不落盘|不要写入|不需要写入|不要保存|不保存|只读|"
    r"read[- ]only|preview\s+only|just\s+preview|dry\s*run|without\s+saving|inspect\s+only|"
    r"只看|只查看|仅查看|只检查|只看已有|只检查已有)",
    re.IGNORECASE,
)
_NO_OVERWRITE = re.compile(
    r"(?:不要覆盖|不覆盖|别覆盖|勿覆盖|保留原文件|do\s+not\s+overwrite|"
    r"without\s+overwriting|no\s+overwrite|not\s+overwrite)",
    re.IGNORECASE,
)
_PLAN_ONLY = re.compile(
    r"(?:先给|只给|只要|仅给|先出|只出|先看|先做)[^，。,.!?]{0,8}计划|"
    r"(?:只|仅|先)(?:规划|计划)|不要开始|别开始|不启动|不要启动|暂时不启动|先不启动|"
    r"train\s+plan\s+only|plan\s+only|only\s+plan|preview\s+(?:the\s+)?plan|"
    r"just\s+(?:a\s+)?plan|without\s+starting|don't\s+start",
    re.IGNORECASE,
)
_NEGATED_TRAIN = re.compile(
    r"(?:不要|不|别|无需|禁止|勿|不打算|暂时不|先不)(?:\s*(?:开始|启动|进行|执行|要|需))*\s*"
    r"(?:训练|train(?:ing)?)",
    re.IGNORECASE,
)
_NEGATED_SUBMIT = re.compile(
    r"(?:不需要|不要|不用|不|别|无需|禁止|勿)(?:\s*(?:直接|马上|立刻|进行|真的|实际|自动|要|能|需要|用))*\s*"
    r"(?:跑图|出图|提交|执行|生图|生成图片|渲染|排队|跑)",
    re.IGNORECASE,
)
_REQUEST = re.compile(
    r"(?:^|[，,。;；!！\s]|并且|并|再|然后|后|请|帮我|直接|立即|现在|开始|马上|给我)"
    r"(?:运行|跑图|跑|执行|提交|出图|生图|生成图片|渲染|排队)"
    r"(?=$|[\s,，。;；!！<]|一下|一遍|工作流|图片|出图|生图|生成|这个|该|到队列|\d)"
    r"|<path>\s*(?:跑|运行)一下"
    r"|(?:^|[,;.!]\s*|\b(?:and|then|please)\s+)(?:run|execute|submit|queue|render|generate images?)\b",
    re.IGNORECASE,
)
_QUESTION = re.compile(
    r"能不能|可不可以|是否|能否|可以.{0,12}吗|[?？]|\b(?:can|could|would|should|will)\b"
)
_START_TRAIN = re.compile(r"启动训练|开始训练|执行训练|\bstart training\b")
_BATCH = re.compile(
    r"(?:\d+\s*(?:轮|张)|每轮|多轮|轮次|批量|batch(?!\s*size)|rounds?|"
    r"images?\s+per\s+round)",
    re.IGNORECASE,
)
_CANVAS = re.compile(
    r"(?:当前画布|实时画布|画布当前|这个画布|当前标签页|实时标签页|current\s+canvas|"
    r"live\s+canvas|current\s+tab|active\s+canvas|可见画布)",
    re.IGNORECASE,
)
_IMAGE = re.compile(
    r"(?:已有图片|现有图片|已有成图|成图|这张图|该图|图片质量|图片审查|图片审核|"
    r"检查图片|看图|existing\s+image|this\s+image|input\s+image|output\s+image)",
    re.IGNORECASE,
)


def normalize(text: str) -> str:
    value = unicodedata.normalize("NFKC", text).casefold()
    return re.sub(r"\s+", " ", value).strip()


def term_pattern(term: str) -> str:
    value = normalize(term)
    if re.fullmatch(r"[a-z0-9_ ]+", value):
        words = [re.escape(word) for word in value.split() if word]
        return r"(?<![a-z0-9_])" + r"\s+".join(words) + r"(?![a-z0-9_])"
    return re.escape(value)


def contains(text: str, *terms: str) -> bool:
    return any(re.search(term_pattern(term), text) for term in terms)


def position(text: str, *terms: str) -> int:
    found = [match.start() for term in terms if (match := re.search(term_pattern(term), text))]
    return min(found) if found else -1


@dataclass(frozen=True)
class Analysis:
    goal: str
    text: str
    source_files: tuple[str, ...]
    output_files: tuple[str, ...]
    canvas: bool
    image: bool
    build_only: bool
    only_build: bool
    run: bool
    start_training: bool
    uncertain: bool
    preview: bool
    no_submit: bool
    no_training: bool
    no_overwrite: bool
    plan_only: bool

    def has(self, *terms: str) -> bool:
        return contains(self.text, *terms)

    def first(self, *terms: str) -> int:
        return position(self.text, *terms)

    @property
    def files(self) -> tuple[str, ...]:
        return self.source_files

    @property
    def constraints(self) -> tuple[str, ...]:
        ordered: list[str] = []
        if self.preview:
            ordered.append("preview_only")
        if self.no_submit:
            ordered.append("no_submit")
        if self.no_training:
            ordered.append("no_training")
        if self.no_overwrite:
            ordered.append("no_overwrite")
        return tuple(ordered)


def _leading_verb(match: re.Match) -> str:
    # Only split verbs attached directly to an unquoted filename.
    if match.start() and match.string[match.start()-1].isspace():
        return ""
    verb = re.match(
        r"^(?:请|帮我)?(?:把|将|修改|校验|验证|运行|提交|另存为|保存为|另存|检查)(?=[\w-])",
        match.group(),
    )
    return verb.group() if verb else ""


def _mask(text: str) -> str:
    masked = normalize(text)
    masked = _QUOTES.sub(" <quote> ", masked)
    masked = _PATH.sub(lambda m: _leading_verb(m) + " <path> ", masked)
    return re.sub(r"\s+", " ", masked).strip()


def _paths(goal: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    source: list[str] = []
    outputs: list[str] = []
    # Preserve original path spelling. A quoted prompt may contain a filename.
    plain = _QUOTES.sub(lambda m: " " * len(m.group()), goal)
    for match in _QUOTES.finditer(goal):
        token = match.group()[1:-1]
        if re.search(_EXT + "$", token, re.I):
            prefix = goal[:match.start()].rstrip()
            if not re.search(r"提示词|prompt", prefix[-10:], re.I):
                bucket = outputs if _OUTPUT.search(prefix) else source
                if token not in bucket:
                    bucket.append(token)
    for match in _PATH.finditer(plain):
        start = match.start() + len(_leading_verb(match))
        token = goal[start:match.end()]
        prefix = unicodedata.normalize("NFKC", goal[max(0, start - 18):start])
        bucket = outputs if _OUTPUT.search(prefix.casefold()) else source
        if token not in bucket:
            bucket.append(token)
    return tuple(source), tuple(outputs)


def analyze(goal: str, build_only: bool = False) -> Analysis:
    raw = unicodedata.normalize("NFKC", goal)
    text = _mask(raw)  # normalized casefolded copy for matching; raw paths stay preserved
    sources, outputs = _paths(goal)
    only_build = bool(build_only or _ONLY_BUILD.search(text))
    no_render = bool(_NO_RENDER.search(text) or _NEGATED.search(text))
    no_training = bool(_NEGATED_TRAIN.search(text)) or bool(_PLAN_ONLY.search(text))
    no_overwrite = bool(_NO_OVERWRITE.search(text))
    preview_only = bool(_PREVIEW_ONLY.search(text))
    # Remove negated action phrases from the action copy, keeping the positive intent.
    action = _NEGATED.sub(" ", text)
    action = _NEGATED_TRAIN.sub(" ", action)
    action = _NEGATED_SUBMIT.sub(" ", action)
    action = _NEGATED_PROBE.sub(" ", action)
    action = re.sub(r"\s+", " ", action).strip()
    no_submit = bool(build_only or only_build or no_render)
    requested = bool(_REQUEST.search(action)) and not re.search(
        r"(?:请勿|不要|别|无需|禁止|不能|不必|不应|不要再)\s*(?:再|直接|自动|立即|马上|实际|去|帮我)*\s*"
        r"(?:提交|出图|生图|运行|执行|跑|排队|渲染)", text
    )
    uncertain = bool(_QUESTION.search(text) and (requested or _START_TRAIN.search(action)))
    run = requested and not (only_build or no_render or preview_only or uncertain)
    start_training = bool(_START_TRAIN.search(action)) and not (
        uncertain or no_training or only_build or preview_only or no_render
        or re.search(r"不要|禁止|别|do not|never", text)
    )
    return Analysis(
        goal=goal,
        text=action,
        source_files=sources,
        output_files=outputs,
        canvas=bool(_CANVAS.search(text)),
        image=bool(_IMAGE.search(text)),
        build_only=bool(build_only or only_build or no_render),
        only_build=only_build,
        run=run,
        start_training=start_training,
        uncertain=uncertain,
        preview=preview_only,
        no_submit=no_submit or preview_only,
        no_training=no_training or only_build or bool(build_only),
        no_overwrite=no_overwrite,
        plan_only=no_training,
    )

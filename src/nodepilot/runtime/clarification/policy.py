"""Bound the questions, not the user's ability to provide missing inputs."""
import re

from ..intent import analyze

OPTIONS = {
    "style": ("想要哪种画风？", "Which visual style?", ("清晰赛璐璐", "厚涂", "水彩", "自由发挥"),
              ("Cel shading", "Painterly", "Watercolor", "Choose for me")),
    "composition": ("人物画到哪里？", "How should the subject be framed?",
                    ("头像", "半身", "全身", "人物与环境同等重要"),
                    ("Portrait", "Half body", "Full body", "Subject and environment")),
    "enhancement": ("还有哪些特殊要求？", "Any additional requirements?", (), ()),
}


def question(key, english):
    zh, en, cn_options, en_options = OPTIONS[key]
    choices = en_options if english else cn_options
    result = dict(id=key, type="single" if choices else "text", text=en if english else zh)
    if choices:
        result["options"] = [[letter, value] for letter, value in zip("ABCD", choices)]
    return result


def missing(brief, state):
    info = analyze(brief)
    has = info.has
    english = not re.search("[一-龥]", brief)
    if (has("复刻姿态", "还原姿态", "严格复刻", "严格参考", "match reference pose")
            and not state.answers.get("reference")
            and not any(p.lower().endswith((".jpg", ".png", ".jpeg", ".webp")) for p in info.files)):
        text = "Which reference image should I use?" if english else "请提供要严格参照的图片路径。"
        return [dict(id="reference", text=text, type="text")], True
    if (state.mode == "autonomous" or state.round >= 2
            or has("自由发挥", "自行决定", "随意", "choose for me", "surprise me")):
        return [], False
    person = has("人物", "人像", "角色", "少女", "男孩", "女孩", "少年", "portrait", "character",
                 "girl", "boy", "woman", "man", "person", "半身", "全身")
    keys = []
    if person or state.mode == "interactive":
        if not has("赛璐璐", "水彩", "厚涂", "写实", "油画", "线稿", "像素风", "素描",
                   "画风", "风格", "watercolor", "realistic", "cel shading", "painterly"):
            keys.append("style")
        if person and not has("头像", "全身", "半身", "特写", "远景", "近景", "胸像",
                              "full body", "half body", "close-up", "full-body"):
            keys.append("composition")
    if state.mode == "interactive" and not has("比耶", "姿态", "增强", "重绘", "放大", "无需增强"):
        keys.append("enhancement")
    return [question(k, english) for k in keys if k not in state.answers][:3], False


def clarify(route, brief, state):
    result = dict(route)
    ready = route["route_status"] == "ready"
    questions, required = ([], False)
    if ready and route["task"] in ("compose", "custom_graph"):
        questions, required = missing(brief, state)
    if questions:
        exhausted = state.round >= 2
        result.update(route_status="needs_input", reason_code="missing_reference" if required
                      else "creative_choices", next_tool=None, steps=[],
                      missing_fields=[q["id"] for q in questions],
                      questions=[] if exhausted else questions,
                      hint="已达提问上限，等待补充必要信息。" if exhausted else questions[0]["text"])
        if not exhausted:
            result["question"] = questions[0]["text"]
            state = state.model_copy(update={"round": state.round + 1})
    elif route["route_status"] == "needs_input" and route.get("question"):
        if state.round >= 2:
            result.pop("question")
            result.update(questions=[], hint="已达提问上限，请补充目标和操作范围。")
        else:
            result["questions"] = [dict(id="goal", text=route["question"], type="text")]
            state = state.model_copy(update={"round": state.round + 1})
    elif ready and (state.answers or state.additional_requirements or state.mode != "auto"):
        result["resolved_requirements"] = {"brief": brief, **state.answers}
        result["assumptions"] = ["未指定的创意项由 Agent 决定"] if state.mode == "autonomous" else []
    result["can_proceed"] = result["route_status"] == "ready"
    if state.round or questions or state.answers or state.mode != "auto":
        result["clarification"] = state.model_dump()
    return result

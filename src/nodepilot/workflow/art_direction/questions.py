"""Choose at most three open questions. The agent supplies scene-specific ideas."""
from .analyzer import SKIP

# This controls differences between images, independently of creative freedom.
VARIATIONS = {
    "consistent": ("一致", "保持构图、姿态与光线，只微调细节", "Keep framing, pose and lighting stable. Vary fine details."),
    "balanced": ("均衡", "保留主体和主要构图，适度变化动作与光线", "Keep subject and framing. Vary gesture and light moderately."),
    "diverse": ("多样", "保留主题，放开姿态、镜头和构图", "Keep the theme. Vary pose, camera and composition."),
    "exploratory": ("探索", "在提示词范围内组合不同构图、场景细节、色彩和光影", "Explore combinations of framing, scenery, palette and light within the brief."),
}


def variation_question(english):
    return dict(id="variation", type="single_choice",
                text="How much should images vary across runs?" if english else "同一提示词多次出图时，希望画面变化多大？",
                options=[dict(value=key, label=key.title() if english else zh,
                              description=en if english else desc)
                         for key, (zh, desc, en) in VARIATIONS.items()])


QUESTIONS = {
    "theme": ("希望画面传达什么情绪，或讲述怎样的故事？", "What should the scene make us feel?"),
    "subject": ("最想让人第一眼看到什么？", "What should draw the eye first?"),
    "composition": ("主体与周围环境如何安排，哪里需要留白？", "How should the subject and surrounding space share the frame?"),
    "environment": ("背景中有什么，怎样体现空间层次？", "What surrounds the subject and creates depth?"),
    "lighting": ("光从哪里来，希望哪里最亮、哪里隐入阴影？", "Where should light fall and shadows gather?"),
    "color": ("想用怎样的主色和冷暖关系？", "What palette and temperature contrast would you like?"),
    "style": ("对画面的表现手法有什么想法？", "How would you like the scene rendered?"),
    "details": ("有哪些材质或细节需要特别表现？", "Which textures or details matter most?"),
}


def questions(art, state, info, english):
    def ask(key, text=None):
        return dict(id=key, type="text", text=text or QUESTIONS[key][int(english)])

    scene = art["environment"].get("value")
    subject = art["subject"].get("value")
    hard = []
    for key, item in art.items():
        if item["state"] == "required":
            hard.append(ask(key))
        if item["state"] == "conflict":
            name = QUESTIONS[key][int(english)]
            hard.append(ask(key, ("Please resolve the conflicting directions. " if english
                                  else "这部分要求有冲突，请确认取舍。") + name))
    if hard:
        return hard[:3], True
    if (state.mode == "autonomous" or state.round >= 2 or state.creative_freedom == "strict"
            or info.has("自由发挥", "自主发挥", "随意", "自行决定", "你决定", "严格按照",
                        "choose for me", "surprise me", "不同风格", "不同画风")):
        return [], False

    def available(key):
        return art[key]["state"] == "open" and key not in state.answers and key not in state.controls

    interactive = state.mode == "interactive" or info.has("帮我选", "给我几个方向", "不知道", "给我建议")
    if not interactive:
        if state.round and state.answers and all(v.casefold() in SKIP for v in state.answers.values()):
            return [], False
        if not art["subject"].get("value") and not art["environment"].get("value"):
            return [], False
        if art["composition"].get("value") or (
                not state.round and sum(bool(v.get("value")) for v in art.values()) >= 5):
            return [], False

    groups = []
    if interactive and available("subject") and not art["environment"].get("value"):
        groups.append(ask("subject"))
    if available("theme"):
        groups.append(ask("theme"))
    if available("composition"):
        framing = None
        if scene and subject:
            framing = (f"How much space should {subject} occupy in {scene}?" if english else
                       f"在{scene}的画面中，主体应占多大比例，想给环境留多少空间？")
        groups.append(ask("composition", framing))
    elif interactive and available("environment"):
        groups.append(ask("environment"))
    if available("color") and available("lighting"):
        q = ask("color", "How should color and light work together?" if english else
                "想用怎样的主色和明暗关系？光线落在哪里？")
        q["fields"] = ["color", "lighting"]
        groups.append(q)
    elif available("color") or available("lighting"):
        groups.append(ask("color" if available("color") else "lighting"))
    if interactive and not groups and not state.round:
        groups.extend(ask(k) for k in ("style", "details") if available(k))
    # A required reference or conflict may have occupied the first round.
    after_required = "reference" in state.answers or any(
        state.controls.get(k) == "locked" for k in state.answers
    )
    if (not state.round or after_required) and "variation" not in state.answers and (groups or interactive):
        by_id = {q["id"]: q for q in groups}
        if "theme" in by_id and "color" in by_id:
            theme, color = by_id["theme"], by_id["color"]
            theme["text"] += " " + color["text"]
            theme["fields"] = ["theme", *color.get("fields", ["color"])]
            groups.remove(color)
        groups = groups[:2] + [variation_question(english)]
    return groups[:3], False

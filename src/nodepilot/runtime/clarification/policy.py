"""Bound the questions, not the user's ability to provide missing inputs."""
import re

from ..intent import analyze

from ...workflow.art_direction.analyzer import SKIP, analyze_art
from ...workflow.art_direction.questions import VARIATIONS, questions as art_questions


def missing(brief, state, art):
    info = analyze(brief)
    has = info.has
    english = not re.search("[一-龥]", brief)
    if (has("复刻姿态", "还原姿态", "严格复刻", "严格参考", "match reference pose")
            and (not state.answers.get("reference") or state.answers["reference"].casefold() in SKIP)
            and not any(p.lower().endswith((".jpg", ".png", ".jpeg", ".webp")) for p in info.files)):
        text = "Which reference image should I use?" if english else "请提供要严格参照的图片路径。"
        return [dict(id="reference", text=text, type="text")], True
    return art_questions(art, state, info, english)


def clarify(route, brief, state):
    result = dict(route)
    ready = route["route_status"] == "ready"
    questions, required = ([], False)
    if ready and route["task"] in ("compose", "custom_graph"):
        art = analyze_art(analyze(brief).text, state.answers, state.controls)
        result.update(art_direction=art, creative_freedom=state.creative_freedom)
        questions, required = missing(brief, state, art)
        result["art_instruction"] = {
            "strict": "Keep only stated creative elements. Preserve all explicit constraints.",
            "balanced": "Add subtle supporting details consistent with the brief.",
            "creative": "Invent a cohesive visual direction for open fields.",
            "experimental": "Explore unconventional framing, lighting and node combinations within constraints.",
        }[state.creative_freedom]
        variation = state.answers.get("variation")
        if variation in VARIATIONS:
            result["art_instruction"] += (
                " Across runs, preserve all explicit constraints including fixed seeds. "
                + VARIATIONS[variation][2]
                + " Apply this when designing prompts and pose controls. Random seeds alone cannot ensure variety."
            )
        if questions and not required:
            result["creative_guidance"] = (
                "Tailor questions to the scene. Offer original, mixable ideas only if helpful. "
                "Present all four variation options when returned. Store the chosen value in answers.variation. Accept skip. For combined questions map each answered field separately."
            )
    if questions:
        exhausted = state.round >= 2
        result.update(route_status="needs_input", reason_code=("missing_reference" if questions[0]["id"] == "reference"
                      else "art_constraint" if required else "creative_choices"), next_tool=None, steps=[],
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
    if state.round or questions or state.answers or state.mode != "auto" or state.controls:
        result["clarification"] = state.model_dump()
    return result

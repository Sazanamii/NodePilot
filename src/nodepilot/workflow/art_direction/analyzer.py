"""Extract evidence, not a style whitelist. Always retain the original brief."""
import re
from typing import Literal

Dimension = Literal["theme", "subject", "composition", "lighting", "color",
                    "environment", "style", "details"]
Control = Literal["locked", "preferred", "open", "conflict", "required"]

# A small vocabulary for local evidence. Agents can provide arbitrary values.
PATTERNS = {
    "theme": r"治愈|宁静|孤独|孤单|忧伤|温柔|梦幻|欢快|浪漫|压抑|紧张|自由感|serene|joyful|lonely|melancholy",
    "subject": r"拥抱自然|张开双臂|少女|少年|人物|人像|女孩|男孩|女生|男生|角色|站立|比耶|机器人|建筑|小猫|小狗|花束|静物|\b(?:woman|man|girl|boy|person|character|portrait|cat|dog|robot|still life)\b",
    "composition": r"全身|半身|特写|头像|远景|近景|留白|俯视|仰视|低机位|居中|三分法|胸像|全景|full[- ]body|half[- ]body|close[- ]up|wide shot",
    "lighting": r"逆光|侧光|顶光|轮廓光|柔光|晨光|月光|阳光|霓虹|明暗对比|顺光|背光|backlit|backlight|soft light|moonlight|sunlight",
    "color": r"冷暖对比|冷色调?|暖色调?|黑白|低饱和|高饱和|[橙红蓝绿紫金银粉灰青]色调?|蓝橙|莫兰迪|monochrome|warm tones|cool tones|pastel",
    "environment": r"春天|春日|春季|花田|花海|鲜花盛开|花朵盛开|草原|草地|田野|樱花林|flower field|springtime|meadow|海边|海岸|沙滩|海面|森林|城市|街头|街道|雨夜|黄昏|清晨|夜晚|日落|雪山|室内|天空|花园|沙漠|山谷|背景虚化|beach|seaside|forest|city|street|sunset|garden",
    "style": r"动漫|二次元|赛璐璐|水彩|厚涂|写实|油画|素描|线稿|水墨|像素风|anime|watercolou?r|realistic|cel shading|painterly",
    "details": r"发丝|纹理|笔触|胶片颗粒|雨滴|反射|质感|线条清晰|清晰线条|texture|film grain|reflections",
}
SOFT = re.compile(r"倾向|最好|尽量|偏好|可以考虑|偏向|prefer|ideally", re.I)
SKIP = {"随意", "自由发挥", "跳过", "你决定", "skip", "choose for me"}


def analyze_art(text, answers, controls):
    result = {}
    for key, pattern in PATTERNS.items():
        evidence = []
        for clause in re.split(r"[,，。;；\n]", text):
            for match in re.finditer(pattern, clause, re.I):
                # Keep negative constraints intact instead of making them positive tags.
                prefix = clause[:match.start()]
                negative = re.search(r"(?:不要|禁止|避免|不用|拒绝|without |no |not )[^，,]{0,6}$", prefix, re.I)
                value = clause[negative.start():match.end()] if negative else match.group()
                evidence.append((value, bool(SOFT.search(prefix))))
        value = answers.get(key)
        if value and value.casefold() in SKIP:
            value = None
        if value:
            status = "locked"
        elif evidence:
            status = "preferred" if all(soft for _, soft in evidence) else "locked"
            value = "、".join(dict.fromkeys(v for v, _ in evidence))
        else:
            status = "open"
        status = controls.get(key, status)
        # Only flag mutually exclusive instructions for one frame, not deliberate blends.
        if (key == "composition" and not answers.get(key) and not controls.get(key)
                and re.search(r"全身.{0,6}(?:同时|又要|且要|必须).{0,3}(?:脸部|面部|眼部)特写", text)
                and not re.search(r"分镜|多图|分屏|分别|拼贴", text)):
            status = "conflict"
        if status in ("preferred", "locked") and not value:
            status = "required"
        result[key] = {"state": status}
        if value and status != "open":
            result[key]["value"] = value
    return result

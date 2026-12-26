MAX_RETRIES = 3


def recovery_plan(route: dict[str, str], retry_count: int) -> dict[str, str]:
    """限制修复建议次数。计数由调用方在同一任务的多轮审查间维护。"""
    if retry_count >= MAX_RETRIES:
        return {"strategy": "manual", "target": "user", "action": "已达到修复上限，停止重试并人工检查"}
    return route

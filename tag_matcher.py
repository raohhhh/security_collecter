"""标签库定义与匹配逻辑。

标签库可在此处扩展。每个一级类别包含若干子标签；匹配时同时返回一级类别和命中的子标签。
"""

# 标签库结构：{ 一级类别: [子标签, ...] }
TAG_LIBRARY = {
    "信令安全": ["信令攻击"],
    "通信安全": ["5G安全", "4G安全", "3G安全", "2G安全", "核心网安全"],
    "主机安全": [
        "主机威胁检测", "APT攻击", "无文件攻击", "LotL攻击", "防御规避",
        "恶意进程检测", "横向移动", "权限提升", "持久化",
    ],
    "密码学": ["后量子"],
    "AI安全": ["AI攻击", "提示词注入", "AI Agent安全"],
}

# 扁平化的所有子标签，用于在文本中做关键词命中
_ALL_SUBTAGS = [sub for subs in TAG_LIBRARY.values() for sub in subs]


def all_subtags() -> list[str]:
    """返回标签库中所有子标签列表。"""
    return list(_ALL_SUBTAGS)


def tag_library_text() -> str:
    """生成标签库的文字描述，供大模型提示词使用。"""
    lines = []
    idx = 1
    for category, subs in TAG_LIBRARY.items():
        lines.append(f"{idx}. {category}：{', '.join(subs)}")
        idx += 1
    return "\n".join(lines)


def category_of(subtag: str) -> str | None:
    """根据子标签反查所属一级类别。"""
    for category, subs in TAG_LIBRARY.items():
        if subtag in subs:
            return category
    return None


def group_tags(tags: list[str]) -> dict[str, list[str]]:
    """按标签库顺序归类，每篇文章在同一类别下只计一次。"""
    matched = set(tags)
    groups = {}
    for category, subtags in TAG_LIBRARY.items():
        hits = [tag for tag in subtags if tag in matched]
        if hits or category in matched:
            groups[category] = hits
    return groups


def parse_model_tags(raw: str | list) -> list[str]:
    """将大模型返回的标签文本规整为子标签列表。

    模型可能返回 "5G安全, 信令攻击" 这样的字符串，或已经是列表。
    """
    if isinstance(raw, list):
        items = [str(x).strip() for x in raw]
    else:
        items = [s.strip() for s in str(raw).replace("，", ",").split(",")]
    result = []
    for item in items:
        if not item:
            continue
        # 尝试与库中子标签做模糊匹配（包含关系）
        for sub in _ALL_SUBTAGS:
            if sub in item or item in sub:
                if sub not in result:
                    result.append(sub)
                break
        else:
            # 未命中库内子标签，保留原始文本（可能是一级类别或自定义类型）
            if item not in result:
                result.append(item)
    return result

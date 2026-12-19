from pixelpet.models import Analysis


def sections(result: Analysis) -> list[tuple[str, str]]:
    fields = [
        ("Тема документа", result.title),
        ("Краткое содержание", result.summary),
        ("Ключевые тезисы", result.key_points),
        ("Выводы", result.conclusions),
        ("Задачи и требования", result.tasks),
    ]
    return [
        (heading, value if isinstance(value, str) else "\n".join(f"•  {s}" for s in value))
        for heading, value in fields
        if value
    ]


def as_text(result: Analysis, *, demo: bool) -> str:
    blocks = [f"{heading}\n{body}" for heading, body in sections(result)]
    if demo:
        blocks.insert(0, "Демонстрационный результат · без обращения к LLM")
    return "\n\n".join(blocks)

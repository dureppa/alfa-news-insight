"""Safe messages shared by full analysis, chat and compatible explanations."""


def model_failure_message(code: str | None) -> str | None:
    return {
        "model_access": "Сервис моделей отклонил доступ. Обратитесь к администратору сервиса.",
        "model_unavailable": "Модель временно недоступна. Попробуйте позже.",
        "budget_exceeded": "Лимит расходов на запросы к моделям исчерпан. Обратитесь к администратору сервиса.",
        "timeout": "Модель не ответила вовремя. Можно повторить запрос.",
        "invalid_response": "Ответ модели не прошёл проверку. Можно повторить запрос.",
    }.get(code or "")

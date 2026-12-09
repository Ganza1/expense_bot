from states.constants import CATEGORIES, CRYPTO_CURRENCIES, FIAT_CURRENCIES, STATUSES


STATUS_EMOJI = {
    "Оплачен": "✅",
    "На рассмотрении": "⏳",
    "Согласован в оплату": "👍",
    "Отказ": "❌",
}


def button(text, callback_data):
    return {"text": text, "callback_data": callback_data}


def inline_keyboard(rows):
    return {"inline_keyboard": rows}


def main_menu_keyboard():
    return {
        "keyboard": [
            [{"text": "➕ Добавить расход"}, {"text": "📊 Отчет"}],
            [{"text": "📜 История"}, {"text": "🔁 Статус"}],
            [{"text": "✏️ Изменить"}, {"text": "🗑️ Удалить"}],
            [{"text": "ℹ Помощь"}],
        ],
        "resize_keyboard": True,
        "is_persistent": True,
        "one_time_keyboard": False,
    }


def payment_keyboard():
    return inline_keyboard(
        [
            [button("💵 Наличные", "payment:cash")],
            [button("🏦 Безналичные", "payment:card")],
            [button("₿ Крипта", "payment:crypto")],
            [button("❌ Отмена", "flow:cancel")],
        ]
    )


def crypto_keyboard():
    return inline_keyboard(
        [
            [button("₿ BTC", "crypto:BTC"), button("⟠ ETH", "crypto:ETH"), button("💵 USDT", "crypto:USDT")],
            [button("❌ Отмена", "flow:cancel")],
        ]
    )


def currency_keyboard():
    emoji = {
        "RUB": "₽",
        "USD": "$",
    }
    rows = [[button(f"{emoji.get(currency, '')} {currency}".strip(), f"currency:{currency}")] for currency in FIAT_CURRENCIES]
    rows.append([button("❌ Отмена", "flow:cancel")])
    return inline_keyboard(rows)


def category_keyboard():
    emoji = {
        "Подписки": "💳",
        "Зарплата": "💰",
        "Офис": "🏢",
        "Обучение": "🎓",
        "Маркетинг": "📢",
        "Прочее": "📁",
    }
    rows = [[button(f"{emoji.get(category, '')} {category}".strip(), f"category:{category}")] for category in CATEGORIES]
    rows.append([button("❌ Отмена", "flow:cancel")])
    return inline_keyboard(rows)


def status_keyboard(prefix="status"):
    rows = [[button(f"{STATUS_EMOJI[status]} {status}", f"{prefix}:{status}")] for status in STATUSES]
    rows.append([button("❌ Отмена", "flow:cancel")])
    return inline_keyboard(rows)


def status_records_keyboard(items, page, page_count, in_group=False):
    rows = []
    for item in items:
        record = item["record"]
        date_time = record.get("Дата и время", "")
        amount = record.get("Сумма", "")
        currency = record.get("Валюта", "") or record.get("Криптовалюта", "") or "RUB"
        description = record.get("Описание", "")
        status = record.get("Статус", "") or "без статуса"
        label = f"{STATUS_EMOJI.get(status, '▫️')} {date_time} | {amount} {currency} | {description}"
        if not in_group and record.get("Chat ID"):
            label += f" | {record['Chat ID']}"
        if len(label) > 60:
            label = label[:57] + "..."
        rows.append([button(label, f"status_row:{page}:{item['row_number']}:{item['reference']}")])
    navigation = []
    if page > 2:
        navigation.append(button("⏮ 1", "status_page:1"))
    if page > 1:
        navigation.append(button("◀️ Назад", f"status_page:{page - 1}"))
    if page < page_count:
        navigation.append(button("Далее ▶️", f"status_page:{page + 1}"))
    if page < page_count - 1:
        navigation.append(button(f"{page_count} ⏭", f"status_page:{page_count}"))
    if navigation:
        rows.append(navigation)
    if not in_group:
        rows.append([button("❌ Отмена", "flow:cancel")])
    return inline_keyboard(rows)


def status_page_button(page):
    return button(f"↩️ К странице {page}", f"status_page:{page}")


def status_update_keyboard(page, row_number, reference):
    rows = [
        [button(f"{STATUS_EMOJI[status]} {status}", f"status_update:{page}:{row_number}:{reference}:{index}")]
        for index, status in enumerate(STATUSES)
    ]
    rows.append([status_page_button(page)])
    return inline_keyboard(rows)


def records_keyboard(items, prefix):
    rows = []
    for index, item in enumerate(items, start=1):
        record = item["record"]
        date_time = record.get("Дата и время", "")
        amount = record.get("Сумма", "")
        currency = record.get("Валюта", "") or record.get("Криптовалюта", "") or "RUB"
        description = record.get("Описание", "")
        status = record.get("Статус", "") or "без статуса"
        owner = record.get("Chat ID", "")
        label = f"{index}. {date_time} | {amount} {currency} | {description} | {status} | {owner}"
        if len(label) > 60:
            label = label[:57] + "..."
        rows.append([button(label, f"{prefix}:{item['row_number']}")])
    rows.append([button("❌ Отмена", "flow:cancel")])
    return inline_keyboard(rows)


def delete_records_keyboard(items):
    return records_keyboard(items, "delete_row")


def edit_records_keyboard(items):
    return records_keyboard(items, "edit_row")


def edit_field_keyboard(record, allow_status=True):
    rows = [
        [button("💰 Сумма", "edit_field:amount"), button("📝 Описание", "edit_field:description")],
        [button("🏷️ Категория", "edit_field:category")],
    ]
    if allow_status:
        rows[1].append(button("🔄 Статус", "edit_field:status"))
    if record.get("Тип оплаты") != "Крипта":
        rows.append([button("💱 Валюта", "edit_field:currency")])
    else:
        rows.append([button("👛 Кошелек", "edit_field:crypto_wallet")])
    rows.append([button("❌ Отмена", "flow:cancel")])
    return inline_keyboard(rows)


def confirm_keyboard():
    return inline_keyboard(
        [
            [button("✅ Сохранить", "confirm:save")],
            [button("❌ Отмена", "confirm:cancel")],
        ]
    )


def saved_keyboard():
    return inline_keyboard(
        [
            [button("↩️ Отменить запись", "undo:saved")],
            [button("➕ Добавить еще", "cmd:add")],
        ]
    )


def report_keyboard():
    return inline_keyboard(
        [
            [button("Сегодня", "report:today"), button("7 дней", "report:week")],
            [button("Месяц", "report:month")],
        ]
    )


def delete_confirm_keyboard():
    return inline_keyboard(
        [
            [button("✅ Удалить", "delete:confirm")],
            [button("❌ Отмена", "delete:cancel")],
        ]
    )


def delete_approval_keyboard(requester_chat_id, row_number):
    return inline_keyboard(
        [
            [button("✅ Разрешить удаление", f"delete_approve:{requester_chat_id}:{row_number}")],
            [button("❌ Отказать", f"delete_reject:{requester_chat_id}:{row_number}")],
        ]
    )


def payment_approval_keyboard(row_number, approval_reference, page=None):
    target = f"{row_number}:{approval_reference}"
    if page is not None:
        target += f":{page}"
    rows = [
        [button("✅ Да, согласовать", f"payment_approve:{target}")],
        [button("❌ Нет, отказать", f"payment_reject:{target}")],
    ]
    if page is not None:
        rows.append([status_page_button(page)])
    return inline_keyboard(rows)

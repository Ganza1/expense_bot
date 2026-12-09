import hashlib
import json
import os
import re
import traceback
from decimal import Decimal, InvalidOperation
from datetime import datetime
from http.server import BaseHTTPRequestHandler

from keyboards.inline import (
    category_keyboard,
    confirm_keyboard,
    currency_keyboard,
    crypto_keyboard,
    delete_approval_keyboard,
    delete_confirm_keyboard,
    delete_records_keyboard,
    edit_field_keyboard,
    edit_records_keyboard,
    inline_keyboard,
    main_menu_keyboard,
    payment_approval_keyboard,
    payment_keyboard,
    report_keyboard,
    saved_keyboard,
    status_page_button,
    status_records_keyboard,
    status_keyboard,
    status_update_keyboard,
)
from services import reports, sheets
from services.telegram import TelegramClient, TelegramError
from states.constants import (
    CURRENCY_RUB,
    FIAT_CURRENCIES,
    PAYMENT_CARD,
    PAYMENT_CASH,
    PAYMENT_CRYPTO,
    STATE_CURRENCY,
    STATE_AMOUNT,
    STATE_CATEGORY,
    STATE_CONFIRM,
    STATE_CRYPTO_CURRENCY,
    STATE_CRYPTO_WALLET,
    STATE_DELETE_CONFIRM,
    STATE_DELETE_PENDING,
    STATE_DELETE_SELECT,
    STATE_DESCRIPTION,
    STATE_EDIT_FIELD,
    STATE_EDIT_SELECT,
    STATE_EDIT_VALUE,
    STATE_PAYMENT_TYPE,
    STATE_STATUS,
    STATE_UNDO_SAVED,
    STATUSES,
)


APPROVAL_GROUP_SETTING = "approval_group_chat_id"
STATUS_PAGE_SIZE = 10


def env_timezone():
    return os.environ.get("TIMEZONE", "Europe/Moscow")


def admin_chat_ids():
    raw_values = []
    for key in sorted(os.environ):
        if key == "ADMIN_CHAT_ID" or key.startswith("ADMIN_CHAT_ID"):
            raw_values.append(str(os.environ.get(key) or ""))

    result = []
    for raw in raw_values:
        for value in raw.replace(";", ",").split(","):
            value = value.strip()
            if value and value not in result:
                result.append(value)
    return result


def is_admin_chat(chat_id):
    return str(chat_id) in admin_chat_ids()


def approval_group_chat_id():
    configured = str(os.environ.get("APPROVAL_CHAT_ID") or "").strip()
    return configured or str(sheets.get_setting(APPROVAL_GROUP_SETTING, "")).strip()


def is_approval_group(chat_id):
    configured = approval_group_chat_id()
    return bool(configured and str(chat_id) == configured)


def report_chat_id(chat_id):
    return None if is_admin_chat(chat_id) else chat_id


def json_response(handler, status, payload):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def text_from_message(message):
    return (message or {}).get("text", "").strip()


def telegram_owner_value(chat_id, telegram_user=None):
    username = str((telegram_user or {}).get("username") or "").strip().lstrip("@")
    if username:
        return f"@{username} ({chat_id})"
    return str(chat_id)


def telegram_user_label(telegram_user):
    user = telegram_user or {}
    username = str(user.get("username") or "").strip().lstrip("@")
    if username:
        return f"@{username}"
    full_name = " ".join(
        value.strip()
        for value in (str(user.get("first_name") or ""), str(user.get("last_name") or ""))
        if value.strip()
    )
    return full_name or str(user.get("id") or "участник группы")


def parse_amount(text):
    try:
        value = Decimal(text.replace(" ", "").replace(",", "."))
    except (InvalidOperation, AttributeError):
        return None
    if value <= 0:
        return None
    formatted = format(value, "f")
    if "." in formatted:
        formatted = formatted.rstrip("0").rstrip(".")
    return formatted


def row_number_from_append_result(result):
    updated_range = (result or {}).get("updates", {}).get("updatedRange", "")
    if "!" in updated_range:
        updated_range = updated_range.split("!", 1)[1]
    row_part = updated_range.split(":", 1)[0]
    digits = "".join(char for char in row_part if char.isdigit())
    return int(digits) if digits else None


def start_add_flow(chat_id, telegram, telegram_user=None):
    data = {"telegram_username": (telegram_user or {}).get("username", "")}
    sheets.set_state(chat_id, STATE_PAYMENT_TYPE, data)
    telegram.send_message(chat_id, "💳 Выберите способ оплаты:", reply_markup=payment_keyboard())


def start_status_update_flow(chat_id, telegram, page_text="", telegram_user=None, chat_type=None):
    in_group = chat_type in ("group", "supergroup")
    admin_id = (telegram_user or {}).get("id") if in_group else chat_id
    if not is_admin_chat(admin_id):
        if in_group:
            text = "Согласуйте выплату кнопками «Да, согласовать» или «Нет, отказать» под заявкой в группе согласования."
        else:
            text = "⛔ Просматривать все записи и менять их статус через /status может только администратор."
        telegram.send_message(chat_id, text)
        return
    if page_text and not re.fullmatch(r"[1-9][0-9]{0,8}", page_text):
        telegram.send_message(chat_id, "Введите номер страницы, например /status 3.")
        return
    page = int(page_text or "1")
    if not in_group:
        sheets.clear_state(chat_id)
        show_status_page(chat_id, telegram, page)
        return

    try:
        show_status_page(admin_id, telegram, page)
    except TelegramError:
        command = f"/status {page}" if page_text else "/status"
        telegram.send_message(chat_id, f"Откройте личный чат с ботом, нажмите «Старт» и отправьте {command}.")
    else:
        telegram.send_message(chat_id, "📩 Список операций отправлен вам в личный чат с ботом.")


def status_record_reference(record):
    snapshot = json.dumps(record, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(snapshot.encode("utf-8")).hexdigest()[:16]


def show_status_page(chat_id, telegram, page, message_id=None):
    items, page, page_count, record_count = sheets.expense_rows_page(page, STATUS_PAGE_SIZE)
    if items:
        for item in items:
            item["reference"] = status_record_reference(item["record"])
        text = f"🔄 Выберите операцию для смены статуса.\nВсего записей: {record_count}\nСтраница {page} из {page_count}"
        markup = status_records_keyboard(items, page, page_count)
    else:
        text = "📭 Нет операций для изменения статуса."
        markup = None
    if message_id is None:
        telegram.send_message(chat_id, text, reply_markup=markup)
    else:
        telegram.edit_message_text(chat_id, message_id, text, reply_markup=markup)


def handle_status_callback(chat_id, message_id, data, telegram):
    page_match = re.fullmatch(r"status_page:([1-9][0-9]{0,8})", data)
    if page_match:
        show_status_page(chat_id, telegram, int(page_match[1]), message_id)
        return

    match = re.fullmatch(
        r"status_(row|update):([1-9][0-9]{0,8}):([1-9][0-9]{0,8}):([a-f0-9]{16})(?::([0-9]{1,2}))?",
        data,
    )
    if not match or (match[1] == "update") != (match[5] is not None):
        telegram.edit_message_text(chat_id, message_id, "⚠️ Меню устарело. Откройте /status заново.")
        return

    action, page_text, row_text, reference, status_index = match.groups()
    page, row_number = int(page_text), int(row_text)
    back_markup = inline_keyboard([[status_page_button(page)]])
    record = sheets.get_expense_row(row_number) if row_number > 1 else None
    stale_text = "⚠️ Запись изменилась или переместилась. Выберите её заново."
    if not record or status_record_reference(record) != reference:
        telegram.edit_message_text(chat_id, message_id, stale_text, reply_markup=back_markup)
        return

    if action == "row":
        telegram.edit_message_text(
            chat_id,
            message_id,
            "🔄 Выберите новый статус:\n" + operation_summary(record) + f"\n🆔 Chat ID: {record.get('Chat ID')}",
            reply_markup=status_update_keyboard(page, row_number, reference),
        )
        return

    index = int(status_index)
    if index >= len(STATUSES):
        telegram.edit_message_text(chat_id, message_id, "⚠️ Неизвестный статус.", reply_markup=back_markup)
        return
    status = STATUSES[index]
    ok, updated = sheets.update_expense_fields(
        row_number, chat_id, {"Статус": status}, allow_any=True, expected_record=record
    )
    if ok:
        notify_admin_about_change(telegram, "🔄 Статус оплаты изменен", updated, chat_id, row_number=row_number)
        notify_owner_about_status_change(telegram, updated, chat_id, row_number=row_number)
        text = f"✅ Статус обновлен: {status}"
    else:
        text = stale_text
    telegram.edit_message_text(chat_id, message_id, text, reply_markup=back_markup)


def operation_summary(record):
    currency = record.get("Валюта", "") or record.get("Криптовалюта", "") or "RUB"
    parts = [
        record.get("Дата и время", ""),
        record.get("Тип оплаты", ""),
        record.get("Категория", ""),
        f"{record.get('Сумма', '')} {currency}".strip(),
        record.get("Описание", ""),
        f"Статус: {record.get('Статус', '') or 'без статуса'}",
    ]
    return " | ".join(str(part) for part in parts if part)


def start_delete_flow(chat_id, telegram):
    include_all = is_admin_chat(chat_id)
    items = sheets.recent_expense_rows(chat_id, limit=10, include_all=include_all)
    if not items:
        telegram.send_message(chat_id, "📭 Нет операций для удаления.")
        return
    sheets.set_state(chat_id, STATE_DELETE_SELECT, {})
    title = "🗑️ Выберите операцию для удаления:" if not include_all else "🗑️ Выберите операцию для удаления по всей таблице:"
    telegram.send_message(chat_id, title, reply_markup=delete_records_keyboard(items))


def start_edit_flow(chat_id, telegram):
    include_all = is_admin_chat(chat_id)
    items = sheets.recent_expense_rows(chat_id, limit=20, include_all=include_all)
    if not items:
        telegram.send_message(chat_id, "📭 Нет операций для изменения.")
        return
    sheets.set_state(chat_id, STATE_EDIT_SELECT, {})
    title = "✏️ Выберите операцию для изменения:" if not include_all else "✏️ Выберите операцию для изменения по всей таблице:"
    telegram.send_message(chat_id, title, reply_markup=edit_records_keyboard(items))


def expense_change_notification_text(action, record, changed_by_chat_id, row_number=None):
    lines = [action]
    if row_number:
        lines.append(f"📌 Строка: {row_number}")
    lines.extend(
        [
            operation_summary(record),
            f"🆔 Изменил Chat ID: {changed_by_chat_id}",
        ]
    )
    return "\n".join(lines)


def notify_admin_about_change(telegram, action, record, changed_by_chat_id, row_number=None, exclude_chat_id=None):
    text = expense_change_notification_text(action, record, changed_by_chat_id, row_number=row_number)
    for admin_id in admin_chat_ids():
        if exclude_chat_id is not None and str(admin_id) == str(exclude_chat_id):
            continue
        try:
            telegram.send_message(admin_id, text)
        except TelegramError as exc:
            print(f"Admin change notification failed for {admin_id}: {exc}", flush=True)


def expense_owner_chat_id(record):
    value = str((record or {}).get("Chat ID", "")).strip()
    if re.fullmatch(r"-?\d+", value):
        return value
    match = re.search(r"\((-?\d+)\)\s*$", value)
    return match.group(1) if match else None


def expense_approval_reference(record):
    identity = "|".join(
        [
            str((record or {}).get("Дата и время", "")).strip(),
            str((record or {}).get("Chat ID", "")).strip(),
        ]
    )
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()[:12]


def notify_owner_about_status_change(telegram, record, changed_by_chat_id, row_number=None):
    owner_chat_id = expense_owner_chat_id(record)
    if not owner_chat_id or owner_chat_id == str(changed_by_chat_id):
        return

    lines = ["🔄 Статус вашей оплаты изменен"]
    if row_number:
        lines.append(f"📌 Строка: {row_number}")
    lines.extend(
        [
            f"✅ Новый статус: {record.get('Статус', '') or 'без статуса'}",
            operation_summary(record),
        ]
    )
    try:
        telegram.send_message(owner_chat_id, "\n".join(lines))
    except TelegramError as exc:
        print(f"Owner status notification failed for {owner_chat_id}: {exc}", flush=True)


def request_delete_approval(telegram, requester_chat_id, row_number, record):
    sheets.set_state(
        requester_chat_id,
        STATE_DELETE_PENDING,
        {"row_number": int(row_number), "record": record},
    )
    text = "\n".join(
        [
            "🗑️ Запрос на удаление операции",
            f"👤 Chat ID пользователя: {requester_chat_id}",
            f"📌 Строка: {row_number}",
            operation_summary(record),
        ]
    )
    delivered = False
    for admin_id in admin_chat_ids():
        try:
            telegram.send_message(
                admin_id,
                text,
                reply_markup=delete_approval_keyboard(requester_chat_id, row_number),
            )
            delivered = True
        except TelegramError as exc:
            print(f"Delete approval request failed for {admin_id}: {exc}", flush=True)
    return delivered


def send_start(chat_id, telegram):
    telegram.send_message(
        chat_id,
        "👋 Привет! Я помогу учитывать расходы в Google Sheets.",
        reply_markup=main_menu_keyboard(),
    )


def send_help(chat_id, telegram):
    telegram.send_message(
        chat_id,
        "\n".join(
            [
                "📋 Команды:",
                "➕ /add - добавить расход",
                "📅 /today - отчет за сегодня",
                "🗓️ /week - отчет за последние 7 дней",
                "📆 /month - отчет за текущий месяц",
                "📜 /history - последние 20 операций",
                "🔄 /status - изменить статус любой операции (администратор, по 10 записей на странице)",
                "✏️ /edit - изменить одну из последних 20 операций",
                "🗑️ /delete - удалить одну из последних 10 операций",
                "🗑️ /delete_last - удалить последнюю запись",
                "🕒 /time - текущее время Europe/Moscow",
                "👥 /approval_here - назначить текущую группу для согласования (админ)",
                "🆔 /id - показать chat_id",
            ]
        ),
    )


def build_expense(data, chat_id):
    tz_name = env_timezone()
    try:
        now = datetime.strptime(data.get("created_at", ""), "%Y-%m-%d %H:%M:%S").replace(tzinfo=reports.timezone(tz_name))
    except ValueError:
        now = reports.now_in_timezone(tz_name)
    return {
        "Дата": now.strftime("%Y-%m-%d"),
        "Время": now.strftime("%H:%M:%S"),
        "Дата и время": now.strftime("%Y-%m-%d %H:%M:%S"),
        "Категория": data.get("category", ""),
        "Описание": data.get("description", ""),
        "Сумма": data.get("amount", ""),
        "Тип оплаты": data.get("payment_type", ""),
        "Криптовалюта": data.get("crypto_currency", ""),
        "Статус": data.get("status", ""),
        "Chat ID": telegram_owner_value(chat_id, {"username": data.get("telegram_username", "")}),
        "Timezone": tz_name,
        "Кошелек": data.get("crypto_wallet", ""),
        "Валюта": data.get("currency", CURRENCY_RUB) if data.get("payment_type") != PAYMENT_CRYPTO else "",
    }


def expense_notification_text(expense, row_number=None):
    lines = ["🆕 Создана новая оплата"]
    if row_number:
        lines.append(f"📌 Строка: {row_number}")
    lines.extend(
        [
            f"🕒 Дата и время: {expense.get('Дата и время')}",
            f"💳 Тип оплаты: {expense.get('Тип оплаты')}",
        ]
    )
    if expense.get("Криптовалюта"):
        lines.append(f"💱 Криптовалюта: {expense.get('Криптовалюта')}")
    if expense.get("Кошелек"):
        lines.append(f"👛 Кошелек: {expense.get('Кошелек')}")
    if expense.get("Валюта"):
        lines.append(f"💱 Валюта: {expense.get('Валюта')}")
    lines.extend(
        [
            f"🏷️ Категория: {expense.get('Категория')}",
            f"🔄 Статус: {expense.get('Статус')}",
            f"💰 Сумма: {expense.get('Сумма')}",
            f"📝 Описание: {expense.get('Описание')}",
            f"🆔 Chat ID: {expense.get('Chat ID')}",
        ]
    )
    return "\n".join(lines)


def notify_admin_about_expense(telegram, expense, row_number=None, approval_row_number=None):
    text = expense_notification_text(expense, row_number=row_number)
    approval_markup = None
    approval_delivery = None
    if approval_row_number:
        approval_markup = payment_approval_keyboard(approval_row_number, expense_approval_reference(expense))
        group_chat_id = approval_group_chat_id()
        if group_chat_id:
            try:
                telegram.send_message(
                    group_chat_id,
                    text + "\n\n❓ Согласовать выплату?",
                    reply_markup=approval_markup,
                )
                approval_delivery = "group"
            except TelegramError as exc:
                print(f"Approval group notification failed for {group_chat_id}: {exc}", flush=True)

    if approval_delivery == "group":
        text += "\n\n📣 Запрос на согласование отправлен в группу."
        approval_markup = None
    elif approval_markup:
        text += "\n\n❓ Согласовать выплату?"

    for admin_id in admin_chat_ids():
        try:
            telegram.send_message(admin_id, text, reply_markup=approval_markup)
            if approval_markup:
                approval_delivery = "admin"
        except TelegramError as exc:
            print(f"Admin notification failed for {admin_id}: {exc}", flush=True)
    return approval_delivery


def handle_command(chat_id, command, telegram, telegram_user=None, chat_type=None, argument=""):
    tz_name = env_timezone()
    if command == "/start":
        send_start(chat_id, telegram)
        try:
            sheets.ensure_sheets()
        except sheets.SheetsError as exc:
            print(f"Sheets setup failed on /start: {exc}", flush=True)
            telegram.send_message(
                chat_id,
                "⚠️ Бот запущен, но Google Sheets пока не настроен. Проверьте переменные GOOGLE_SERVICE_ACCOUNT_JSON, GOOGLE_SHEET_ID и доступ service account к таблице.",
            )
    elif command == "/help":
        send_help(chat_id, telegram)
    elif command == "/add":
        start_add_flow(chat_id, telegram, telegram_user=telegram_user)
    elif command == "/today":
        rows = sheets.all_expenses()
        start, end = reports.today_range(tz_name)
        telegram.send_message(
            chat_id,
            reports.build_period_report(rows, "Отчет за сегодня", start, end, tz_name, report_chat_id(chat_id)),
        )
    elif command == "/week":
        rows = sheets.all_expenses()
        start, end = reports.last_7_days_range(tz_name)
        telegram.send_message(
            chat_id,
            reports.build_period_report(rows, "Отчет за последние 7 дней", start, end, tz_name, report_chat_id(chat_id)),
        )
    elif command == "/month":
        rows = sheets.all_expenses()
        start, end = reports.current_month_range(tz_name)
        telegram.send_message(
            chat_id,
            reports.build_period_report(rows, "Отчет за текущий месяц", start, end, tz_name, report_chat_id(chat_id)),
        )
    elif command == "/history":
        telegram.send_message(chat_id, reports.history_text(sheets.all_expenses(), chat_id, include_all=is_admin_chat(chat_id)))
    elif command == "/status":
        start_status_update_flow(chat_id, telegram, argument, telegram_user=telegram_user, chat_type=chat_type)
    elif command == "/edit":
        start_edit_flow(chat_id, telegram)
    elif command == "/delete":
        start_delete_flow(chat_id, telegram)
    elif command == "/delete_last":
        row_number, record = sheets.find_last_expense_row(chat_id)
        if not row_number:
            telegram.send_message(chat_id, "📭 Нет записей для удаления.")
            return
        sheets.set_state(chat_id, STATE_DELETE_CONFIRM, {"row_number": row_number, "record": record})
        telegram.send_message(
            chat_id,
            "🗑️ Удалить последнюю запись?\n" + operation_summary(record),
            reply_markup=delete_confirm_keyboard(),
        )
    elif command == "/time":
        now = reports.now_in_timezone(tz_name)
        telegram.send_message(chat_id, f"{now.strftime('%Y-%m-%d %H:%M:%S')} {tz_name}")
    elif command == "/approval_here":
        actor_chat_id = (telegram_user or {}).get("id")
        if not is_admin_chat(actor_chat_id):
            telegram.send_message(chat_id, "⛔ Назначить группу согласования может только администратор бота.")
        elif chat_type not in ("group", "supergroup"):
            telegram.send_message(chat_id, "ℹ️ Отправьте команду /approval_here внутри нужной группы.")
        else:
            sheets.set_setting(APPROVAL_GROUP_SETTING, chat_id)
            telegram.send_message(chat_id, "✅ Эта группа назначена для согласования выплат.")
    elif command == "/id":
        telegram.send_message(chat_id, f"🆔 Chat ID: {chat_id}")
    else:
        telegram.send_message(chat_id, "❓ Неизвестная команда. Нажмите /help.")


def show_report_menu(chat_id, telegram):
    telegram.send_message(chat_id, "📊 Выберите отчет:", reply_markup=report_keyboard())


def handle_message(message, telegram):
    chat = message["chat"]
    chat_id = chat["id"]
    text = text_from_message(message)
    if text.startswith("/"):
        command_and_argument = text.split(maxsplit=1)
        command = command_and_argument[0].split("@", 1)[0].lower()
        handle_command(
            chat_id,
            command,
            telegram,
            telegram_user=message.get("from"),
            chat_type=chat.get("type"),
            argument=command_and_argument[1] if len(command_and_argument) == 2 else "",
        )
        return

    menu_commands = {
        "➕ Добавить расход": "/add",
        "📜 История": "/history",
        "🔁 Статус": "/status",
        "✏️ Изменить": "/edit",
        "🗑️ Удалить": "/delete",
        "ℹ Помощь": "/help",
    }
    if text == "📊 Отчет":
        sheets.clear_state(chat_id)
        show_report_menu(chat_id, telegram)
        return
    if text in menu_commands:
        command = menu_commands[text]
        if command != "/status":
            sheets.clear_state(chat_id)
        handle_command(chat_id, command, telegram, telegram_user=message.get("from"), chat_type=chat.get("type"))
        return

    current = sheets.get_state(chat_id)
    state = current["state"]
    data = current["data"]

    if state == STATE_EDIT_VALUE:
        field = data.get("field")
        row_number = data.get("row_number")
        if not row_number:
            sheets.clear_state(chat_id)
            telegram.send_message(chat_id, "⚠️ Не удалось найти операцию для изменения.")
            return

        if field == "amount":
            amount = parse_amount(text)
            if amount is None:
                telegram.send_message(chat_id, "💰 Введите положительную сумму числом. Например: 2500")
                return
            fields = {"Сумма": amount}
        elif field == "description":
            if not text:
                telegram.send_message(chat_id, "📝 Описание не должно быть пустым.")
                return
            fields = {"Описание": text[:500]}
        elif field == "crypto_wallet":
            if not text:
                telegram.send_message(chat_id, "👛 Номер кошелька не должен быть пустым.")
                return
            fields = {"Кошелек": text[:200]}
        else:
            sheets.clear_state(chat_id)
            telegram.send_message(chat_id, "⚠️ Это поле нельзя изменить текстом. Начните заново: /edit")
            return

        ok, updated = sheets.update_expense_fields(int(row_number), chat_id, fields, allow_any=is_admin_chat(chat_id))
        sheets.clear_state(chat_id)
        if ok:
            notify_admin_about_change(telegram, "✏️ Оплата изменена", updated, chat_id, row_number=row_number)
            telegram.send_message(chat_id, "✅ Оплата изменена:\n" + operation_summary(updated))
        else:
            telegram.send_message(chat_id, "⚠️ Не удалось изменить оплату: операция не найдена или нет доступа.")
        return

    if state == STATE_AMOUNT:
        amount = parse_amount(text)
        if amount is None:
            telegram.send_message(chat_id, "💰 Введите положительную сумму числом. Например: 2500")
            return
        data["amount"] = amount
        sheets.set_state(chat_id, STATE_DESCRIPTION, data)
        telegram.send_message(chat_id, "📝 Введите описание.\nПример: Яндекс Директ")
    elif state == STATE_DESCRIPTION:
        if not text:
            telegram.send_message(chat_id, "📝 Описание не должно быть пустым.")
            return
        data["description"] = text[:500]
        sheets.set_state(chat_id, STATE_CATEGORY, data)
        telegram.send_message(chat_id, "🏷️ Выберите категорию:", reply_markup=category_keyboard())
    elif state == STATE_CRYPTO_WALLET:
        if not text:
            telegram.send_message(chat_id, "👛 Номер кошелька не должен быть пустым.")
            return
        data["crypto_wallet"] = text[:200]
        sheets.set_state(chat_id, STATE_AMOUNT, data)
        telegram.send_message(chat_id, "💰 Введите сумму.\nПример: 25")
    else:
        telegram.send_message(chat_id, "👇 Выберите действие в меню или отправьте /add.", reply_markup=main_menu_keyboard())


def handle_callback(callback, telegram):
    callback_id = callback["id"]
    message = callback.get("message", {})
    chat = message.get("chat", {})
    chat_id = chat.get("id")
    message_id = message.get("message_id")
    data_value = callback.get("data", "")
    if data_value.startswith(("status_page:", "status_row:", "status_update:")):
        if chat.get("type") in ("group", "supergroup") or not is_admin_chat(chat_id):
            telegram.answer_callback_query(callback_id, "Откройте /status в личном чате с ботом как администратор.", show_alert=True)
            return
        telegram.answer_callback_query(callback_id)
        handle_status_callback(chat_id, message_id, data_value, telegram)
        return
    telegram.answer_callback_query(callback_id)

    if data_value == "cmd:status":
        start_status_update_flow(chat_id, telegram, telegram_user=callback.get("from"), chat_type=chat.get("type"))
        return

    current = sheets.get_state(chat_id)
    state = current["state"]
    data = current["data"]

    if data_value == "flow:cancel" or data_value == "confirm:cancel":
        sheets.clear_state(chat_id)
        telegram.edit_message_text(chat_id, message_id, "❌ Действие отменено.")
        return

    if data_value.startswith("cmd:"):
        command = data_value.split(":", 1)[1]
        if command == "add":
            start_add_flow(chat_id, telegram, telegram_user=callback.get("from"))
        elif command == "history":
            telegram.send_message(chat_id, reports.history_text(sheets.all_expenses(), chat_id, include_all=is_admin_chat(chat_id)))
        elif command == "help":
            send_help(chat_id, telegram)
        elif command == "report":
            show_report_menu(chat_id, telegram)
        elif command == "edit":
            start_edit_flow(chat_id, telegram)
        elif command == "delete":
            start_delete_flow(chat_id, telegram)
        return

    if data_value.startswith("report:"):
        tz_name = env_timezone()
        rows = sheets.all_expenses()
        report_type = data_value.split(":", 1)[1]
        if report_type == "today":
            start, end = reports.today_range(tz_name)
            text = reports.build_period_report(rows, "Отчет за сегодня", start, end, tz_name, report_chat_id(chat_id))
        elif report_type == "week":
            start, end = reports.last_7_days_range(tz_name)
            text = reports.build_period_report(
                rows, "Отчет за последние 7 дней", start, end, tz_name, report_chat_id(chat_id)
            )
        else:
            start, end = reports.current_month_range(tz_name)
            text = reports.build_period_report(
                rows, "Отчет за текущий месяц", start, end, tz_name, report_chat_id(chat_id)
            )
        telegram.send_message(chat_id, text)
        return

    if data_value.startswith("payment:") and state == STATE_PAYMENT_TYPE:
        selected = data_value.split(":", 1)[1]
        payment_map = {"cash": PAYMENT_CASH, "card": PAYMENT_CARD, "crypto": PAYMENT_CRYPTO}
        data["payment_type"] = payment_map.get(selected)
        if not data["payment_type"]:
            telegram.send_message(chat_id, "Не удалось распознать способ оплаты. Попробуйте /add заново.")
            sheets.clear_state(chat_id)
            return
        if data["payment_type"] == PAYMENT_CRYPTO:
            sheets.set_state(chat_id, STATE_CRYPTO_CURRENCY, data)
            telegram.edit_message_text(chat_id, message_id, "💱 Уточните валюту:", reply_markup=crypto_keyboard())
        else:
            sheets.set_state(chat_id, STATE_CURRENCY, data)
            telegram.edit_message_text(chat_id, message_id, "💱 Выберите валюту:", reply_markup=currency_keyboard())
        return

    if data_value.startswith("crypto:") and state == STATE_CRYPTO_CURRENCY:
        currency = data_value.split(":", 1)[1]
        data["crypto_currency"] = currency
        sheets.set_state(chat_id, STATE_CRYPTO_WALLET, data)
        telegram.edit_message_text(chat_id, message_id, "👛 Введите номер кошелька.")
        return

    if data_value.startswith("currency:") and state == STATE_CURRENCY:
        currency = data_value.split(":", 1)[1].upper()
        if currency not in FIAT_CURRENCIES:
            telegram.send_message(chat_id, "Не удалось распознать валюту. Попробуйте /add заново.")
            sheets.clear_state(chat_id)
            return
        data["currency"] = currency
        sheets.set_state(chat_id, STATE_AMOUNT, data)
        telegram.edit_message_text(chat_id, message_id, "💰 Введите сумму.\nПример: 2500")
        return

    if data_value.startswith("category:") and state == STATE_CATEGORY:
        category = data_value.split(":", 1)[1]
        data["category"] = category
        if not is_admin_chat(chat_id):
            data["status"] = "На рассмотрении"
            tz_name = env_timezone()
            created_at = reports.now_in_timezone(tz_name)
            data["created_at"] = created_at.strftime("%Y-%m-%d %H:%M:%S")
            sheets.set_state(chat_id, STATE_CONFIRM, data)
            telegram.edit_message_text(
                chat_id,
                message_id,
                reports.format_expense_confirmation(data, tz_name, created_at),
                reply_markup=confirm_keyboard(),
            )
            return
        sheets.set_state(chat_id, STATE_STATUS, data)
        telegram.edit_message_text(chat_id, message_id, "🔄 Выберите статус:", reply_markup=status_keyboard())
        return

    if data_value.startswith("status:") and state == STATE_STATUS:
        status = data_value.split(":", 1)[1] if is_admin_chat(chat_id) else "На рассмотрении"
        data["status"] = status
        tz_name = env_timezone()
        created_at = reports.now_in_timezone(tz_name)
        data["created_at"] = created_at.strftime("%Y-%m-%d %H:%M:%S")
        sheets.set_state(chat_id, STATE_CONFIRM, data)
        telegram.edit_message_text(
            chat_id,
            message_id,
            reports.format_expense_confirmation(data, tz_name, created_at),
            reply_markup=confirm_keyboard(),
        )
        return


    if data_value.startswith("delete_row:"):
        row_number = data_value.split(":", 1)[1]
        record = sheets.get_expense_row(row_number)
        if not record or (not is_admin_chat(chat_id) and not sheets.chat_id_matches(record.get("Chat ID", ""), chat_id)):
            sheets.clear_state(chat_id)
            telegram.edit_message_text(chat_id, message_id, "⚠️ Не удалось найти эту операцию или нет доступа.")
            return
        sheets.set_state(chat_id, STATE_DELETE_CONFIRM, {"row_number": int(row_number), "record": record})
        telegram.edit_message_text(
            chat_id,
            message_id,
            "🗑️ Удалить эту оплату?\n" + operation_summary(record),
            reply_markup=delete_confirm_keyboard(),
        )
        return

    if data_value.startswith("edit_row:"):
        row_number = data_value.split(":", 1)[1]
        record = sheets.get_expense_row(row_number)
        if not record or (not is_admin_chat(chat_id) and not sheets.chat_id_matches(record.get("Chat ID", ""), chat_id)):
            sheets.clear_state(chat_id)
            telegram.edit_message_text(chat_id, message_id, "⚠️ Не удалось найти эту операцию или нет доступа.")
            return
        sheets.set_state(chat_id, STATE_EDIT_FIELD, {"row_number": int(row_number), "record": record})
        telegram.edit_message_text(
            chat_id,
            message_id,
            "✏️ Что изменить?\n" + operation_summary(record),
            reply_markup=edit_field_keyboard(record, allow_status=is_admin_chat(chat_id)),
        )
        return

    if data_value.startswith("edit_field:") and state == STATE_EDIT_FIELD:
        field = data_value.split(":", 1)[1]
        row_number = data.get("row_number")
        record = data.get("record", {})
        if field in ("amount", "description", "crypto_wallet"):
            data["field"] = field
            sheets.set_state(chat_id, STATE_EDIT_VALUE, data)
            prompts = {
                "amount": "💰 Введите новую сумму.",
                "description": "📝 Введите новое описание.",
                "crypto_wallet": "👛 Введите новый номер кошелька.",
            }
            telegram.edit_message_text(chat_id, message_id, prompts[field])
            return
        if field == "category":
            data["field"] = field
            sheets.set_state(chat_id, STATE_EDIT_FIELD, data)
            telegram.edit_message_text(chat_id, message_id, "🏷️ Выберите новую категорию:", reply_markup=category_keyboard())
            return
        if field == "status":
            if not is_admin_chat(chat_id):
                telegram.edit_message_text(chat_id, message_id, "⛔ Менять статус может только администратор.")
                return
            data["field"] = field
            sheets.set_state(chat_id, STATE_EDIT_FIELD, data)
            telegram.edit_message_text(chat_id, message_id, "🔄 Выберите новый статус:", reply_markup=status_keyboard(prefix="edit_status"))
            return
        if field == "currency" and record.get("Тип оплаты") != PAYMENT_CRYPTO:
            data["field"] = field
            sheets.set_state(chat_id, STATE_EDIT_FIELD, data)
            telegram.edit_message_text(chat_id, message_id, "💱 Выберите новую валюту:", reply_markup=currency_keyboard())
            return
        sheets.clear_state(chat_id)
        telegram.edit_message_text(chat_id, message_id, "⚠️ Это поле нельзя изменить.")
        return

    if data_value.startswith("category:") and state == STATE_EDIT_FIELD and data.get("field") == "category":
        category = data_value.split(":", 1)[1]
        row_number = data.get("row_number")
        ok, updated = sheets.update_expense_fields(int(row_number), chat_id, {"Категория": category}, allow_any=is_admin_chat(chat_id)) if row_number else (False, None)
        sheets.clear_state(chat_id)
        if ok:
            notify_admin_about_change(telegram, "✏️ Оплата изменена", updated, chat_id, row_number=row_number)
            telegram.edit_message_text(chat_id, message_id, "✅ Категория изменена:\n" + operation_summary(updated))
        else:
            telegram.edit_message_text(chat_id, message_id, "⚠️ Не удалось изменить категорию.")
        return

    if data_value.startswith("currency:") and state == STATE_EDIT_FIELD and data.get("field") == "currency":
        currency = data_value.split(":", 1)[1].upper()
        row_number = data.get("row_number")
        if currency not in FIAT_CURRENCIES:
            sheets.clear_state(chat_id)
            telegram.edit_message_text(chat_id, message_id, "⚠️ Не удалось распознать валюту.")
            return
        ok, updated = sheets.update_expense_fields(int(row_number), chat_id, {"Валюта": currency}, allow_any=is_admin_chat(chat_id)) if row_number else (False, None)
        sheets.clear_state(chat_id)
        if ok:
            notify_admin_about_change(telegram, "✏️ Оплата изменена", updated, chat_id, row_number=row_number)
            telegram.edit_message_text(chat_id, message_id, "✅ Валюта изменена:\n" + operation_summary(updated))
        else:
            telegram.edit_message_text(chat_id, message_id, "⚠️ Не удалось изменить валюту.")
        return

    if data_value.startswith("edit_status:") and state == STATE_EDIT_FIELD and data.get("field") == "status":
        if not is_admin_chat(chat_id):
            sheets.clear_state(chat_id)
            telegram.edit_message_text(chat_id, message_id, "⛔ Менять статус может только администратор.")
            return
        status = data_value.split(":", 1)[1]
        row_number = data.get("row_number")
        ok, updated = sheets.update_expense_fields(int(row_number), chat_id, {"Статус": status}, allow_any=is_admin_chat(chat_id)) if row_number else (False, None)
        sheets.clear_state(chat_id)
        if ok:
            notify_admin_about_change(telegram, "✏️ Оплата изменена", updated, chat_id, row_number=row_number)
            notify_owner_about_status_change(telegram, updated, chat_id, row_number=row_number)
            telegram.edit_message_text(chat_id, message_id, f"✅ Статус изменен: {status}\n" + operation_summary(updated))
        else:
            telegram.edit_message_text(chat_id, message_id, "⚠️ Не удалось изменить статус.")
        return

    if data_value.startswith("payment_approve:") or data_value.startswith("payment_reject:"):
        actor = callback.get("from", {})
        actor_chat_id = actor.get("id")
        approval_in_group = is_approval_group(chat_id)
        if not is_admin_chat(actor_chat_id) and not approval_in_group:
            telegram.edit_message_text(chat_id, message_id, "⛔ Согласование доступно только в назначенной группе.")
            return
        approval_parts = data_value.split(":", 2)
        if len(approval_parts) != 3 or not approval_parts[1].isdigit():
            telegram.edit_message_text(chat_id, message_id, "⚠️ Некорректный запрос согласования.")
            return
        action, row_number, expected_reference = approval_parts
        record = sheets.get_expense_row(row_number)
        if not record:
            telegram.edit_message_text(chat_id, message_id, "⚠️ Выплата не найдена или удалена.")
            return
        if expense_approval_reference(record) != expected_reference:
            telegram.edit_message_text(chat_id, message_id, "⚠️ Запрос устарел: строка платежа была изменена или перемещена.")
            return
        current_status = str(record.get("Статус", "")).strip()
        if current_status != "На рассмотрении":
            telegram.edit_message_text(
                chat_id,
                message_id,
                f"ℹ️ Выплата уже обработана. Текущий статус: {current_status or 'без статуса'}.",
            )
            return
        approved = action == "payment_approve"
        status = "Согласован в оплату" if approved else "Отказ"
        ok, updated = sheets.update_expense_fields(
            int(row_number),
            actor_chat_id,
            {"Статус": status},
            allow_any=True,
        )
        if not ok:
            telegram.edit_message_text(chat_id, message_id, "⚠️ Не удалось сохранить решение.")
            return
        decision = "👍 Выплата согласована в оплату" if approved else "❌ В выплате отказано"
        telegram.edit_message_text(
            chat_id,
            message_id,
            decision + f"\n👤 Решение: {telegram_user_label(actor)}\n" + operation_summary(updated),
        )
        notify_admin_about_change(
            telegram,
            decision + (" участником группы" if approval_in_group else " одним из администраторов"),
            updated,
            actor_chat_id,
            row_number=row_number,
            exclude_chat_id=actor_chat_id,
        )
        notify_owner_about_status_change(telegram, updated, actor_chat_id, row_number=row_number)
        return

    if data_value == "confirm:save" and state == STATE_CONFIRM:
        expense = build_expense(data, chat_id)
        result = sheets.append_expense(expense)
        row_number = row_number_from_append_result(result)
        if not row_number:
            row_number, _ = sheets.find_last_expense_row(chat_id)
        print(
            f"Expense saved: chat_id={chat_id}, amount={expense.get('Сумма')}, "
            f"category={expense.get('Категория')}, updated_range={result.get('updates', {}).get('updatedRange')}",
            flush=True,
        )
        if row_number:
            sheets.set_state(chat_id, STATE_UNDO_SAVED, {"row_number": row_number, "expense": expense})
        else:
            sheets.clear_state(chat_id)
        needs_approval = expense.get("Статус") == "На рассмотрении"
        approval_delivery = notify_admin_about_expense(
            telegram,
            expense,
            row_number=row_number,
            approval_row_number=row_number if needs_approval else None,
        )
        if approval_delivery == "group":
            saved_text = "⏳ Запись сохранена. Заявка отправлена в группу согласования."
        elif approval_delivery == "admin":
            saved_text = "⏳ Запись сохранена. Заявка отправлена администраторам в личные сообщения."
        elif needs_approval:
            saved_text = "⚠️ Запись сохранена, но отправить заявку на согласование не удалось."
        else:
            saved_text = "✅ Запись сохранена в лист Expenses."
        telegram.edit_message_text(chat_id, message_id, saved_text, reply_markup=saved_keyboard())
        return

    if data_value == "undo:saved" and state == STATE_UNDO_SAVED:
        row_number = data.get("row_number")
        expense = data.get("expense", {})
        if row_number and expense and sheets.delete_expense_row_if_matches(int(row_number), expense):
            sheets.clear_state(chat_id)
            telegram.edit_message_text(chat_id, message_id, "↩️ Запись отменена и удалена из Expenses.")
        else:
            sheets.clear_state(chat_id)
            telegram.edit_message_text(chat_id, message_id, "⚠️ Не удалось отменить запись: она уже изменена или удалена.")
        return

    if data_value == "delete:confirm" and state == STATE_DELETE_CONFIRM:
        row_number = data.get("row_number")
        record = data.get("record", {})
        if not row_number or not record:
            sheets.clear_state(chat_id)
            telegram.edit_message_text(chat_id, message_id, "⚠️ Не удалось найти операцию для удаления.")
        elif is_admin_chat(chat_id) and sheets.delete_expense_row_if_matches(int(row_number), record):
            sheets.clear_state(chat_id)
            notify_admin_about_change(telegram, "🗑️ Оплата удалена", record, chat_id, row_number=row_number)
            telegram.edit_message_text(chat_id, message_id, "🗑️ Оплата удалена.")
        elif is_admin_chat(chat_id):
            sheets.clear_state(chat_id)
            telegram.edit_message_text(chat_id, message_id, "⚠️ Не удалось удалить запись: она уже изменена или удалена.")
        elif not sheets.chat_id_matches(record.get("Chat ID", ""), chat_id):
            sheets.clear_state(chat_id)
            telegram.edit_message_text(chat_id, message_id, "⛔ Нельзя удалить чужую операцию.")
        elif request_delete_approval(telegram, chat_id, row_number, record):
            telegram.edit_message_text(chat_id, message_id, "⏳ Запрос отправлен администратору. Ожидайте решения.")
        else:
            sheets.clear_state(chat_id)
            telegram.edit_message_text(chat_id, message_id, "⚠️ Не удалось отправить запрос администратору.")
        return

    if data_value.startswith("delete_approve:") or data_value.startswith("delete_reject:"):
        if not is_admin_chat(chat_id):
            telegram.send_message(chat_id, "⛔ Это действие доступно только администратору.")
            return
        action, requester_chat_id, requested_row = data_value.split(":", 2)
        requester_state_info = sheets.get_state(requester_chat_id)
        requester_state = requester_state_info.get("state", "")
        requester_data = requester_state_info.get("data", {})
        row_number = requester_data.get("row_number")
        record = requester_data.get("record", {})
        if (
            requester_state != STATE_DELETE_PENDING
            or str(row_number) != str(requested_row)
            or not sheets.chat_id_matches(record.get("Chat ID", ""), requester_chat_id)
        ):
            telegram.edit_message_text(chat_id, message_id, "⚠️ Запрос уже обработан или устарел.")
            return
        if action == "delete_reject":
            sheets.clear_state(requester_chat_id)
            telegram.edit_message_text(chat_id, message_id, "❌ Удаление отклонено.")
            telegram.send_message(requester_chat_id, "❌ Администратор отклонил удаление операции:\n" + operation_summary(record))
            return
        if sheets.delete_expense_row_if_matches(int(row_number), record):
            sheets.clear_state(requester_chat_id)
            telegram.edit_message_text(chat_id, message_id, "✅ Удаление разрешено. Операция удалена.")
            telegram.send_message(requester_chat_id, "✅ Администратор разрешил удаление. Операция удалена:\n" + operation_summary(record))
            notify_admin_about_change(telegram, "🗑️ Оплата удалена по запросу пользователя", record, chat_id, row_number=row_number)
        else:
            sheets.clear_state(requester_chat_id)
            telegram.edit_message_text(chat_id, message_id, "⚠️ Операция уже изменена или удалена.")
            telegram.send_message(requester_chat_id, "⚠️ Операцию не удалось удалить: она уже изменена или удалена.")
        return

    if data_value == "delete:cancel":
        sheets.clear_state(chat_id)
        telegram.edit_message_text(chat_id, message_id, "❌ Удаление отменено.")
        return

    telegram.send_message(chat_id, "⏳ Состояние устарело. Начните заново: /add")
    sheets.clear_state(chat_id)


def process_update(update):
    telegram = TelegramClient()
    if "message" in update:
        handle_message(update["message"], telegram)
    elif "callback_query" in update:
        handle_callback(update["callback_query"], telegram)


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        json_response(self, 200, {"ok": True, "message": "Telegram expense bot webhook is running"})

    def do_POST(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
            raw_body = self.rfile.read(length).decode("utf-8")
            update = json.loads(raw_body or "{}")
            process_update(update)
            json_response(self, 200, {"ok": True})
        except (TelegramError, sheets.SheetsError) as exc:
            print(f"Handled webhook error: {type(exc).__name__}: {exc}", flush=True)
            json_response(self, 200, {"ok": False, "error": str(exc)})
        except Exception as exc:
            print(f"Unhandled webhook error: {type(exc).__name__}: {exc}", flush=True)
            traceback.print_exc()
            json_response(self, 200, {"ok": False, "error": f"Unhandled error: {exc}"})

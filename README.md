# Telegram Expense Bot for Vercel

Production-ready Telegram-бот для учета расходов в Google Sheets.

Стек:

- Python
- Vercel Serverless Functions
- Telegram Bot API через webhook
- FSM с хранением состояния в Google Sheets
- Inline-кнопки Telegram
- Google Sheets как основное хранилище
- `requests`, `gspread`, `google-auth`
- Таймзона `Europe/Moscow`

## Структура

```text
expense-bot/
├── api/
│   ├── bot.py
│   ├── weekly_report.py
│   └── monthly_report.py
├── services/
│   ├── telegram.py
│   ├── sheets.py
│   └── reports.py
├── keyboards/
│   └── inline.py
├── states/
│   └── constants.py
├── requirements.txt
├── vercel.json
├── .env.example
└── README.md
```

## Возможности

- Пошаговое добавление расхода через `/add`
- FSM для обычных и крипто-расходов
- Inline-кнопки для выбора способа оплаты, валюты RUB/USD, криптовалюты, категории и подтверждения
- Запрос номера кошелька для крипто-расходов
- Согласование выплат одним из участников назначенной Telegram-группы кнопками `Да, согласовать` и `Нет, отказать`
- Уведомление создателя платежа о решении администратора
- Хранение расходов в листе `Expenses`
- Хранение текущих состояний пользователей в листе `States`
- Хранение настроек бота в листе `Settings`
- Автоматическое создание заголовков при первом запуске
- Отчеты за сегодня, последние 7 дней и текущий месяц
- История последних 20 операций
- Удаление последней операции с подтверждением
- Уведомление всем администраторам из `ADMIN_CHAT_ID` после создания новой оплаты
- Автоматический еженедельный отчет по пятницам в 17:00 МСК
- Автоматический ежемесячный отчет 1 числа в 17:00 МСК за прошлый месяц

## Переменные окружения

Создайте переменные в Vercel Project Settings → Environment Variables:

```env
BOT_TOKEN=123456789:telegram_bot_token
GOOGLE_SERVICE_ACCOUNT_JSON={"type":"service_account","project_id":"..."}
GOOGLE_SHEET_ID=google_sheet_id
ADMIN_CHAT_ID=123456789
ADMIN_CHAT_ID2=987654321
ADMIN_CHAT_ID3=555555555
TIMEZONE=Europe/Moscow
```

Опционально, но рекомендуется:

```env
CRON_SECRET=long_random_secret
```

Если `CRON_SECRET` задан, cron-endpoints требуют заголовок:

```http
Authorization: Bearer long_random_secret
```

Vercel Cron обычно добавляет этот заголовок автоматически, если переменная `CRON_SECRET` настроена в проекте.

## Создание бота через BotFather

1. Откройте Telegram и найдите `@BotFather`.
2. Отправьте команду `/newbot`.
3. Укажите имя бота.
4. Укажите username, который заканчивается на `bot`.
5. Скопируйте токен. Это значение переменной `BOT_TOKEN`.

## Создание Google Sheets

1. Создайте новую таблицу в Google Sheets.
2. Скопируйте ID таблицы из URL.

Пример URL:

```text
https://docs.google.com/spreadsheets/d/1abcDEFghiJKLmnopQRstuVWxyz/edit
```

В этом примере:

```text
GOOGLE_SHEET_ID=1abcDEFghiJKLmnopQRstuVWxyz
```

Бот сам создаст листы:

- `Expenses`
- `States`

## Создание Service Account

1. Откройте [Google Cloud Console](https://console.cloud.google.com/).
2. Создайте проект или выберите существующий.
3. Включите API:
   - Google Sheets API
   - Google Drive API
4. Откройте IAM & Admin → Service Accounts.
5. Создайте Service Account.
6. Перейдите во вкладку Keys.
7. Создайте JSON key.
8. Скачайте JSON-файл.

## Доступ Service Account к таблице

1. Откройте скачанный JSON.
2. Найдите поле `client_email`.
3. Откройте вашу Google Sheets-таблицу.
4. Нажмите Share.
5. Добавьте `client_email` с правом Editor.

## Подготовка `GOOGLE_SERVICE_ACCOUNT_JSON`

Вставьте весь JSON service account в переменную `GOOGLE_SERVICE_ACCOUNT_JSON` одной строкой.

Пример:

```env
GOOGLE_SERVICE_ACCOUNT_JSON={"type":"service_account","project_id":"my-project","private_key_id":"...","private_key":"-----BEGIN PRIVATE KEY-----\n...\n-----END PRIVATE KEY-----\n","client_email":"bot@my-project.iam.gserviceaccount.com","client_id":"...","auth_uri":"https://accounts.google.com/o/oauth2/auth","token_uri":"https://oauth2.googleapis.com/token","auth_provider_x509_cert_url":"https://www.googleapis.com/oauth2/v1/certs","client_x509_cert_url":"...","universe_domain":"googleapis.com"}
```

Важно: не удаляйте `\n` внутри `private_key`.

## Деплой через GitHub и Vercel

1. Создайте GitHub-репозиторий.
2. Загрузите содержимое папки `expense-bot` в репозиторий.
3. Откройте [Vercel Dashboard](https://vercel.com/dashboard).
4. Нажмите Add New → Project.
5. Импортируйте GitHub-репозиторий.
6. Framework Preset оставьте `Other`.
7. Добавьте переменные окружения.
8. Нажмите Deploy.

После деплоя Vercel выдаст production URL:

```text
https://your-project.vercel.app
```

## Установка webhook

Замените:

- `<BOT_TOKEN>` на токен из BotFather
- `<VERCEL_URL>` на production URL проекта

Откройте в браузере:

```text
https://api.telegram.org/bot<BOT_TOKEN>/setWebhook?url=<VERCEL_URL>/api/bot
```

Пример:

```text
https://api.telegram.org/bot123456789:ABC/setWebhook?url=https://expense-bot.vercel.app/api/bot
```

Проверить webhook:

```text
https://api.telegram.org/bot<BOT_TOKEN>/getWebhookInfo
```

## Vercel Cron

В `vercel.json` настроены два cron-задания:

```json
{
  "crons": [
    {
      "path": "/api/weekly_report",
      "schedule": "0 14 * * 5"
    },
    {
      "path": "/api/monthly_report",
      "schedule": "0 14 1 * *"
    }
  ]
}
```

Vercel Cron работает в UTC.

- `0 14 * * 5` = каждую пятницу в 14:00 UTC = 17:00 МСК
- `0 14 1 * *` = 1 числа каждого месяца в 14:00 UTC = 17:00 МСК

Еженедельный отчет отправляет данные за последние 7 дней.
Ежемесячный отчет отправляет данные за прошлый месяц.

Автоматические отчеты и уведомления о новых оплатах отправляются всем администраторам. Можно указать несколько переменных: `ADMIN_CHAT_ID`, `ADMIN_CHAT_ID2`, `ADMIN_CHAT_ID3`. Внутри каждой переменной также можно перечислять ID через запятую или точку с запятой.

## Команды

```text
/start - приветствие и главное меню
/help - инструкция
/add - добавить расход
/today - отчет за сегодня
/week - отчет за последние 7 дней
/month - отчет за текущий месяц
/history - последние 20 операций
/status - изменить статус одной из последних 20 операций (только администратор)
/edit - изменить одну из последних 20 операций
/delete - удалить одну из последних 10 операций
/delete_last - удалить последнюю запись
/time - текущее время Europe/Moscow
/approval_here - назначить текущую группу для согласования (только администратор)
/id - показать chat_id
```

Если `/history` вызывает пользователь из списка `ADMIN_CHAT_ID`, бот показывает последние 20 операций по всей таблице.
Команда `/status` доступна только пользователям из списка `ADMIN_CHAT_ID` и позволяет менять статус последних 20 операций по всей таблице.

## Сценарий `/add`

Обычный расход:

1. Выбор способа оплаты:
   - Наличные
   - Безналичные
   - Крипта
2. Выбор валюты:
   - RUB
   - USD
3. Ввод суммы
4. Ввод описания
5. Выбор категории
6. Подтверждение
7. Сохранение со статусом `На рассмотрении`
8. Согласование или отказ одним из участников назначенной группы

Крипто-расход:

1. Выбор `Крипта`
2. Выбор валюты:
   - BTC
   - ETH
   - USDT
3. Ввод номера кошелька
4. Ввод суммы
5. Ввод описания
6. Выбор категории
7. Подтверждение
8. Сохранение со статусом `На рассмотрении`
9. Согласование или отказ одним из участников назначенной группы

Если оплату создает администратор, он может выбрать статус перед подтверждением, и дополнительное согласование не требуется.

## Смена статуса после сохранения

Команда `/status` доступна только администратору и показывает последние 20 операций по всей таблице.

1. Выберите нужную операцию.
2. Выберите новый статус:
   - На рассмотрении
   - Согласован в оплату
   - Оплачен
   - Отказ
3. Бот обновит колонку `Статус` в листе `Expenses`.

Чтобы назначить группу, добавьте в нее бота и отправьте `/approval_here` от имени действующего администратора бота. После создания оплаты бот публикует в этой группе сообщение с кнопками согласования. Положительное решение устанавливает статус `Согласован в оплату`, а отказ — статус `Отказ`. Статус `Оплачен` администратор устанавливает отдельно после фактической выплаты. Решение первого ответившего участника группы фиксируется в таблице; повторное решение невозможно. Результат виден всей группе, а создатель оплаты и администраторы получают отдельное уведомление.

## Формат Google Sheets

Лист `Expenses`:

```text
Дата
Время
Дата и время
Категория
Описание
Сумма
Тип оплаты
Криптовалюта
Статус
Chat ID
Timezone
Кошелек
Валюта
```

Лист `States`:

```text
Chat ID
State
Data JSON
Updated At
```

Лист `Settings`:

```text
Key
Value
Updated At
```

## Проверка работы

1. Откройте бота в Telegram.
2. Отправьте `/start`.
3. Отправьте `/id` и проверьте chat_id.
4. Если нужно, вставьте этот chat_id в `ADMIN_CHAT_ID`. Для дополнительных админов используйте `ADMIN_CHAT_ID2`, `ADMIN_CHAT_ID3` и так далее.
5. Добавьте бота в группу согласования и отправьте в ней `/approval_here` от имени администратора.
6. Отправьте `/add` боту в личном чате.
7. Добавьте тестовый расход.
8. Проверьте, что запрос с кнопками появился в группе, а строка — в листе `Expenses`.
9. Нажмите кнопку решения от имени любого участника группы.
10. Проверьте новый статус и уведомление создателю платежа.
11. Отправьте `/today` и проверьте отчет.

## Локальная проверка синтаксиса

```bash
python -m compileall api services keyboards states
```

## Безопасность

- Токен Telegram не хранится в коде.
- JSON service account не хранится в коде.
- Google Sheet ID и Admin Chat ID берутся из environment variables.
- Cron endpoint можно защитить через `CRON_SECRET`.
- Некорректный ввод суммы не роняет бота.
- Ошибки API возвращаются как JSON и не ломают webhook Telegram.

## Примечания

- SQLite и локальный Excel не используются.
- FSM хранится в Google Sheets, поэтому состояние не теряется между serverless-вызовами.
- Для production используйте только production URL Vercel при установке webhook.


## Изменение и удаление операций

- `/edit` показывает последние 20 операций. Администратор видит операции по всей таблице, обычный пользователь только свои.
- В `/edit` можно изменить сумму, описание, категорию, валюту для наличных/безналичных и кошелек для крипты. Статус может менять только администратор.
- `/delete` показывает обычному пользователю его последние 10 операций. После выбора бот отправляет запрос администраторам; запись удаляется только после одобрения. Администратор может удалять операции сразу.
- `/delete_last` по-прежнему удаляет последнюю запись пользователя после подтверждения.
- Если строка изменилась или была удалена между выбором и подтверждением, бот не удалит другую запись.

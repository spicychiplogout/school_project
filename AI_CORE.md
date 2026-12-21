# AI-ядро

AI-ядро анализирует объединённый контекст собеседования и публикует подсказки через главную шину событий. Реализация находится в `core/ai.py`, а запуск ядра выполняется в `core/main.py`.

Ядро не обращается к Electron напрямую. Оно получает контекст через канал `context.updated` и возвращает данные через каналы `ai.hint_update`, `agent.state` и `telemetry.metrics`.

## Режимы работы

В ручном режиме (`manual`) анализ запускается только командой `analyze`.

В автоматическом режиме (`auto`) анализ запускается автоматически при каждом новом событии `context.updated`.

Команды `pause` и `reset` отменяют обработку активного шага. Если в процессе ответа уже был отправлен сетевой запрос к провайдеру, он может завершиться в фоне, но поздний ответ не публикуется в шину.

## Подключение внешнего провайдера

Для провайдера используется совместимый с OpenAI API формата Chat Completions.

Переменные окружения:

| Переменная | Назначение | Значение по умолчанию |
|---|---|---|
| `AI_API_URL` | URL endpoint для Chat Completions | `https://api.openai.com/v1/chat/completions` |
| `AI_API_KEY` | Ключ API провайдера | Не задан |
| `AI_MODEL` | Имя модели | `gpt-4o-mini` |

Ключ хранится только в процессе Python и не публикуется в шину или интерфейс.

Пример запуска с OpenAI-совместимым провайдером:

```bash
export AI_API_URL="https://api.openai.com/v1/chat/completions"
export AI_API_KEY="ваш-api-ключ"
export AI_MODEL="gpt-4o-mini"

cd frontend
npm start
```

Пример запуска с локальным совместимым провайдером:

```bash
export AI_API_URL="http://127.0.0.1:8080/v1/chat/completions"
export AI_API_KEY="local"
export AI_MODEL="local-model"

python3 -u -m core.main
```

## Каналы шины

### Входной контекст

AI-ядро подписано на `context.updated`.

Пример полезной нагрузки:

```json
{
  "question": "Объясните принцип работы HTTP-сессий",
  "transcript": "Интервьюер: чем сессия отличается от токена?",
  "screen": "Текст задачи не доступен",
  "profile": {
    "role": "Backend Developer",
    "skills": ["Python", "REST", "PostgreSQL"]
  }
}
```

Публикация через JSON-Lines мост:

```json
{
  "type": "publish",
  "channel": "context.updated",
  "payload": {
    "question": "Объясните принцип работы HTTP-сессий",
    "transcript": "Интервьюер: чем сессия отличается от токена?"
  }
}
```

### Ручной запуск анализа

Сначала включите ручной режим, запустите агент и отправьте команду анализа:

```json
{"type":"publish","channel":"agent.control","payload":{"action":"set_mode","mode":"manual"}}
```

```json
{"type":"publish","channel":"agent.control","payload":{"action":"start"}}
```

```json
{"type":"publish","channel":"agent.control","payload":{"action":"analyze"}}
```

Команда `analyze` игнорируется, если агент не находится в состоянии `listening`.

### Автоматический запуск

```json
{"type":"publish","channel":"agent.control","payload":{"action":"set_mode","mode":"auto"}}
```

```json
{"type":"publish","channel":"agent.control","payload":{"action":"start"}}
```

После включения режима `auto` любое обновление `context.updated` запускает генерацию подсказки.

### Подсказка

Успешный ответ публикуется в `ai.hint_update`:

```json
{
  "status": "ready",
  "text": "Сессия хранится на сервере или в распределённом хранилище, а клиент идентифицирует её через cookie или другой идентификатор.",
  "model": "gpt-4o-mini"
}
```

Предупреждение при отсутствии контекста:

```json
{
  "status": "warning",
  "text": "Пока нет контекста для анализа."
}
```

Ошибка провайдера:

```json
{
  "status": "error",
  "text": "Не удалось получить подсказку: AI_API_KEY is not configured"
}
```

### Состояние агента

Состояние публикуется в `agent.state`:

```json
{"status":"idle","mode":"manual"}
```

```json
{"status":"generating","mode":"manual"}
```

```json
{"status":"listening","mode":"manual"}
```

При ошибке полезная нагрузка дополнительно содержит текст ошибки:

```json
{"status":"error","mode":"manual","error":"AI_API_KEY is not configured"}
```

### Телеметрия

Метрики публикуются в `telemetry.metrics`.

Пример успешного шага:

```json
{
  "connected": true,
  "latency_ms": 842,
  "tokens_step": 96,
  "tokens_session": 256,
  "tokens_remaining": null
}
```

Пример недоступного провайдера:

```json
{
  "connected": false,
  "latency_ms": 125,
  "tokens_step": 0,
  "tokens_session": 256,
  "tokens_remaining": null
}
```

## Управление шагом

Для паузы и отмены активного запроса:

```json
{"type":"publish","channel":"agent.control","payload":{"action":"pause"}}
```

Для сброса состояния и отмены запроса:

```json
{"type":"publish","channel":"agent.control","payload":{"action":"reset"}}
```

## Формат запроса провайдеру

`ChatCompletionsProvider` отправляет POST-запрос с заголовками:

```http
Authorization: Bearer <AI_API_KEY>
Content-Type: application/json
```

Тело запроса содержит модель и два сообщения: системную инструкцию и JSON-сериализованный контекст пользователя.

```json
{
  "model": "gpt-4o-mini",
  "messages": [
    {
      "role": "system",
      "content": "Ты помощник для подготовки ответа на собеседовании."
    },
    {
      "role": "user",
      "content": "Проанализируй контекст и предложи подсказку:\n{\"question\":\"Объясните HTTP-сессии\"}"
    }
  ]
}
```

Ожидаемый минимальный формат ответа провайдера:

```json
{
  "choices": [
    {
      "message": {
        "content": "Краткая подсказка"
      }
    }
  ],
  "usage": {
    "prompt_tokens": 40,
    "completion_tokens": 20
  }
}
```

Поля `usage.prompt_tokens` и `usage.completion_tokens` необязательны. Если их нет или они некорректны, ядро использует нулевые значения.

## Типовые ошибки

| Ошибка | Причина | Поведение ядра |
|---|---|---|
| `AI_API_KEY is not configured` | Не задан `AI_API_KEY` | Публикует ошибку в подсказке и переводит агента в `error` |
| HTTP-ошибка провайдера | Endpoint вернул HTTP-ошибку | Публикует код ответа и отключает телеметрическое подключение |
| `Could not connect to AI provider` | Провайдер недоступен | Публикует ошибку сети |
| `AI provider request timed out` | Превышен таймаут запроса | Публикует сообщение о таймауте |
| `AI provider returned an invalid response` | Некорректный JSON или отсутствует `choices[0].message.content` | Публикует ошибку формата ответа |

## Подключение нового провайдера

Для провайдера с другим способом вызова можно реализовать объект с интерфейсом:

```python
class CustomProvider:
    model = "custom-model"

    async def generate(self, context: dict) -> AIResponse:
        ...
```

Затем передать экземпляр в `AICore`:

```python
from core.ai import AICore

ai_core = AICore(bus, CustomProvider())
```

Метод `generate()` должен принимать словарь контекста и возвращать `AIResponse`:

```python
from core.ai import AIResponse

async def generate(context: dict) -> AIResponse:
    return AIResponse(
        text="Подсказка",
        prompt_tokens=30,
        completion_tokens=12,
    )
```

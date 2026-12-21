# Главная шина событий и состояний

Шина связывает Python-модули ядра и интерфейс Electron. Реализация находится в [`core/bus.py`](core/bus.py), а обмен с Electron выполняется через JSON-Lines-мост [`core/bridge.py`](core/bridge.py).

Шина хранит последнее состояние каждого канала и уведомляет подписчиков о новых событиях. Историю публикаций она не ведёт.

## Каналы

Названия каналов определены в [`core/channels.py`](core/channels.py):

- `media.status`, `media.frame`, `media.audio_chunk` — медиа-состояние и потоки;
- `stt.transcript_update` — распознанная речь;
- `context.updated` — объединённый контекст;
- `agent.control` — команды для агента;
- `agent.state` — состояние агента (`idle`, `listening`, `generating`, `paused`, `error`);
- `ai.hint_update` — подсказки ИИ;
- `telemetry.metrics` — телеметрия;
- `storage.history_event` — события истории;
- `*` — подписка на все каналы.

В коде используются константы `core.channels.Channels`.

## Python: подписка

`BusEvent` описывает одно событие: канал, полезную нагрузку и время создания. `MainBus` хранит подписчиков в `_subscribers` и актуальные данные в `_state`.

```python
async def on_agent_state(event: BusEvent) -> None:
    print(event.payload["status"])

unsubscribe = bus.subscribe(
    Channels.AGENT_STATE,
    on_agent_state,
)
```

Возвращённая функция отменяет подписку. Подписчик может быть асинхронным; шина дождётся его выполнения.

Подписка на `"*"` получает события всех каналов:

```python
bus.subscribe("*", on_any_event)
```

## Python: публикация и состояние

```python
await bus.publish(
    Channels.AGENT_STATE,
    {"status": "listening", "mode": "auto"},
)
```

При публикации шина сохраняет копию полезной нагрузки в `_state[channel]`, создаёт `BusEvent` и последовательно вызывает подписчиков конкретного канала и канала `"*"`.

Актуальное состояние читается методами:

```python
agent = bus.get_state(Channels.AGENT_STATE)
snapshot = bus.get_snapshot()
```

`get_state()` возвращает состояние одного канала, а `get_snapshot()` — последнее состояние всех каналов.

Для публикации без ожидания можно использовать `publish_nowait()`:

```python
bus.publish_nowait(Channels.TELEMETRY_METRICS, payload)
```

## Обработка команды агента

В [`core/main.py`](core/main.py) подписчик канала `agent.control` читает текущее состояние `agent.state`, применяет команду и публикует новое состояние:

```python
async def on_agent_control(event: BusEvent) -> None:
    action = event.payload.get("action")
    current = bus.get_state(Channels.AGENT_STATE) or {
        "status": "idle",
        "mode": "manual",
    }

    if action == "start":
        current["status"] = "listening"
    elif action == "pause":
        current["status"] = "paused"
    elif action == "reset":
        current["status"] = "idle"
    elif action == "set_mode":
        if event.payload.get("mode") in ("auto", "manual"):
            current["mode"] = event.payload["mode"]

    await bus.publish(Channels.AGENT_STATE, current)
```

Модуль ядра не обращается напрямую к UI: он публикует и читает данные через шину.

## Обмен с Electron

`StdioBridge` подписывается на `"*"`, поэтому получает все события шины и записывает их в `stdout` в формате JSON-Lines:

```json
{
  "type": "event",
  "channel": "agent.state",
  "payload": {"status": "listening", "mode": "manual"},
  "timestamp": 1770000000
}
```

Команды Electron приходят построчно через `stdin`:

```json
{
  "type": "publish",
  "channel": "agent.control",
  "payload": {"action": "start"}
}
```

`StdioBridge.handle_line()` вызывает `MainBus.publish(channel, payload)`. Запрос снимка возвращает все актуальные состояния:

```json
{"type":"get_snapshot"}
```

```json
{
  "type": "snapshot",
  "state": {
    "agent.state": {"status": "idle", "mode": "manual"}
  }
}
```

Команда `{"type":"ping"}` получает ответ `{"type":"pong"}`. Некорректный JSON или неизвестный тип возвращают сообщение с `"type": "error"`.

## Взаимодействие со стороны JavaScript

[`frontend/main.js`](frontend/main.js) запускает Python-процесс `python3 -u -m core.main` и читает его `stdout` построчно:

```javascript
pythonProc.stdin.write(`${JSON.stringify(message)}\n`);
```

Сообщения `"ready"` и `"snapshot"` обновляют локальный снимок `latestSnapshot`. Сообщение `"event"` обновляет состояние канала и передается renderer:

```javascript
latestSnapshot[msg.channel] = msg.payload;
mainWindow.webContents.send("bus:event", msg);
```

Команда из renderer приходит в главный процесс через `ipcMain` и затем записывается в `stdin` Python:

```javascript
ipcMain.on("bus:publish", (_event, { channel, payload }) => {
  sendToPython({ type: "publish", channel, payload });
});
```

[`frontend/preload.js`](frontend/preload.js) ограничивает renderer доступом к объекту `window.electronBus`:

- `publish(channel, payload)` — публикует данные;
- `getSnapshot()` — запрашивает снимок;
- `onEvent(callback)` — подписывается на события;
- `onSnapshot(callback)` — подписывается на снимок.

[`frontend/renderer/app.js`](frontend/renderer/app.js) отправляет команды и обрабатывает события:

```javascript
bus.publish("agent.control", { action: "start" });

bus.onEvent((msg) => {
  applyChannelUpdate(msg.channel, msg.payload);
});

bus.onSnapshot(applySnapshot);
bus.getSnapshot().then(applySnapshot);
```

Renderer сопоставляет каналы с элементами интерфейса: `agent.state` обновляет статус агента, `media.status` — медиа-кнопки, `telemetry.metrics` — телеметрия, `stt.transcript_update` — текст речи, а `ai.hint_update` — подсказку.

## Управление AI Core

AI Core подписывается на `context.updated`. В режиме `auto` обновление контекста запускает анализ автоматически; в режиме `manual` отправьте команду:

```json
{"type":"publish","channel":"agent.control","payload":{"action":"analyze"}}
```

Для внешнего провайдера задайте `AI_API_URL`, `AI_API_KEY` и `AI_MODEL` в окружении Python-процесса. Поддерживается формат OpenAI Chat Completions; ключ хранится только в процессе ядра и не передаётся через шину. По завершении обновляются `ai.hint_update`, `agent.state` и `telemetry.metrics`. При `pause` или `reset` обработка шага прекращается, а поздний ответ игнорируется; уже отправленный HTTP-запрос может завершиться в фоне. Ошибки конфигурации или API публикуются в состоянии агента и подсказке.

## Полный цикл команды

1. Renderer публикует `agent.control` через `window.electronBus`.
2. Главный процесс Electron отправляет JSON-команду в `stdin` Python.
3. `StdioBridge` вызывает `MainBus.publish()`.
4. Обработчик `on_agent_control()` обновляет состояние агента.
5. Шина публикует `agent.state`.
6. Мост отправляет событие в `stdout`.
7. Electron передаёт событие renderer через IPC.
8. Renderer обновляет интерфейс.

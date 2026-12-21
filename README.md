# Secure Overlay

Курсовая работа по теме «Защищённая оверлейная сеть передачи данных на основе пиринговых протоколов».

## Текущий статус

Реализованы этапы 1–4:

- Этап 1: базовый транспорт — 24-байтовый заголовок, потоковый декодер, TCP/asyncio, корреляция RPC, устойчивость к ошибкам, сравнение JSON vs MessagePack.
- Этап 2: поиск узлов — Ed25519-идентичность, `NodeID = SHA-256(public_key)`, XOR-метрика и k-bucket, LRU-обновление, `PING`/`FIND_NODE`, итеративный lookup, bootstrap без центра.
- Этап 3: хранение DHT — `NodeRecord` с подписью, `STORE`/`FIND_VALUE`, репликация `R = 3`, TTL и защита от отката.
- Этап 4: защищённая сессия — TLS 1.3 с mTLS, привязка сертификата к `NodeID`, replay-защита (`session_id` + `message_id`), модель угроз.

## Требования

- Python 3.11+
- Linux (WSL)

## Установка

    python3.11 -m venv .venv
    source .venv/bin/activate
    pip install -e ".[dev]"

## Тестирование

    pytest -v

## Проверка TCP-взаимодействия (TLS 1.3)

Терминал 1 (сервер):

    python scripts/ping_server.py

Терминал 2 (клиент):

    python scripts/ping_client.py

## Документация

- `ARCHITECTURE.md` — архитектура, границы этапов, модель угроз.
- `PROTOCOL.md` — спецификация протокола (кадрирование, RPC, `NodeRecord`, replay-префикс).

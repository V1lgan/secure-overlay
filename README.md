# Secure Overlay

Курсовая работа по теме «Защищённая оверлейная сеть передачи данных на основе пиринговых протоколов».

## Текущий статус

Реализованы этапы 1–4:

- Этап 1: базовый транспорт — 24-байтовый заголовок, потоковый декодер, TCP/asyncio, корреляция RPC, устойчивость к ошибкам, сравнение JSON vs MessagePack.
- Этап 2: поиск узлов — Ed25519-идентичность, `NodeID = SHA-256(public_key)`, XOR-метрика и k-bucket, LRU-обновление, `PING`/`FIND_NODE`, итеративный lookup, bootstrap без центра.
- Этап 3: хранение DHT — `NodeRecord` с подписью, `STORE`/`FIND_VALUE`, репликация `R = 3`, TTL и защита от отката.
- Этап 4: защищённая сессия — TLS 1.3 с mTLS, привязка сертификата к `NodeID`, replay-защита (`session_id` + `message_id`), модель угроз.
- Этап 5: туннель — маршрут из ≥2 ретрансляторов, конечный автомат туннеля, реальная ретрансляция, E2E-шифрование X25519/AES-GCM, прикладное сообщение с `message_id` и ACK, восстановление при отказе ретранслятора.
- Этап 6: масштабирование — стенд `N=12` одной командой (`scripts/stage6_run.py`), схемы `star`/`ring`, невырожденность DHT, серия ≥30 lookup, работа без bootstrap, сценарии отказов (`scripts/stage6_failures.py`).
- Этап 7: расширение — передача файлов через туннель (блоки 4096 байт, SHA-256, дедупликация, параметр `features.file_transfer`).
- Этап 8: эксперимент — серии (5 сходимостей, 30 lookup, 5 отказов хранителя, 5 отказов ретранслятора, 30 передач сообщения), `manifest.json`, сырые CSV, `summary_stats.csv`, черновик интерпретации `RESULTS.md`.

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

## Масштабирование (этап 6)

    python scripts/stage6_run.py --n 12 --scheme star --lookups 30
    python scripts/stage6_run.py --n 12 --scheme ring --lookups 30
    python scripts/stage6_failures.py

## Эксперимент (этап 8)

    python scripts/stage8_experiment.py --n 12 --out data/stage8
    python scripts/stage8_stats.py

## Документация

- `ARCHITECTURE.md` — архитектура, границы этапов, модель угроз.
- `PROTOCOL.md` — спецификация протокола (кадрирование, RPC, `NodeRecord`, replay-префикс).


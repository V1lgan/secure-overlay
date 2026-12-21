# Пояснительная записка

## 1. Задача

Построить защищённую оверлейную сеть передачи данных на основе пиринговых протоколов: транспорт, поиск узлов (DHT), хранение подписанных записей, защищённая сессия, туннель через ретрансляторы, масштабирование, эксперимент.

## 2. Архитектура

- Транспорт: TCP + 24-байтовый заголовок кадра (`overlay/protocol/frame.py`), потоковый декодер (`overlay/protocol/stream.py`).
- Идентичность: Ed25519, `NodeID = SHA-256(raw public_key)` (`overlay/identity.py`).
- Маршрутизация: XOR-метрика, k-bucket, LRU (`overlay/routing.py`).
- DHT: `PING`/`FIND_NODE`/`STORE`/`FIND_VALUE`, `NodeRecord` с подписью и TTL (`overlay/record.py`).
- Защищённая сессия: TLS 1.3 + mTLS, привязка `CN = NodeID`, replay-префикс (`overlay/tls.py`, `overlay/transport/connection.py`).
- Туннель: маршрут из ≥2 ретрансляторов, X25519 ECDH + AES-GCM, ACK, восстановление (`overlay/tunnel.py`, `overlay/tunnel_node.py`).
- Расширение: передача файлов блоками с SHA-256 (`overlay/file_transfer.py`).

Подробнее — `ARCHITECTURE.md`, `PROTOCOL.md`.

## 3. Модель угроз

Перехват, MITM, подмена ключа/кадра, replay, подмена/откат DHT-записи. Ограничения: DoS/Sybil, компрометация `NODE_STATE_DIR`, анонимность не заявляется. Подробнее — `ARCHITECTURE.md`, раздел 8.

## 4. Стенд и методика

- `N = 12` логических узлов в одном процессе, раздельные `state_dir`/ключи/сертификаты/порты/журналы.
- Bootstrap `star` и `ring`.
- Серии этапа 8: 5 сходимостей, 30 lookup, 5 отказов хранителя, 5 отказов ретранслятора, 30 передач сообщения.
- Метаданные: `data/stage8/manifest.json`; сырые данные: `data/stage8/*.csv`; статистика: `summary_stats.csv`.

## 5. Результаты

- Lookup: 30/30 найдено, `rpc_count` среднее 1.1, `duration_ms` среднее 2.14.
- Сходимость: среднее 42.348, медиана 42.09 мс.
- Отказ хранителя: 5/5 восстановлено.
- Отказ ретранслятора: 5/5 новый маршрут.
- Передача сообщения: 30/30 доставлено, `latency_ms` среднее 6.11.

Подробнее — `RESULTS.md`.

## 6. Угрозы валидности и ограничения

- Один процесс на `127.0.0.1`; сетевые задержки/потери не моделируются.
- `N = 12`; выводы не экстраполируются на большие сети.
- Bootstrap `star`; для `ring` результаты отличаются.
- Анонимность не заявляется.

## 7. Воспроизводимость

    python3.11 -m venv .venv
    source .venv/bin/activate
    pip install -e ".[dev]"
    pytest -v
    python scripts/stage8_experiment.py --n 12 --out data/stage8
    python scripts/stage8_stats.py

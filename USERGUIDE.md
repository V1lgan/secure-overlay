# Руководство пользователя

## Установка

    python3.11 -m venv .venv
    source .venv/bin/activate
    pip install -e ".[dev]"

## Проверка

    pytest -v

## Запуск узла (TCP/TLS)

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

## Конфигурация

`configs/node_a.yaml`, `configs/node_b.yaml`:

- `protocol.version`, `protocol.max_frame_payload`
- `transport.connect_timeout`, `transport.write_timeout`
- `node.host`, `node.port`, `node.state_dir`
- `logging.level`
- `dht.k_bucket_size`, `dht.alpha`, `dht.r`, `dht.r_confirm`
- `features.file_transfer`
- `tls.enabled`, `tls.cert_file`, `tls.key_file`, `tls.ca_file`, `tls.verify_peer`

## Где лежат результаты

- `data/stage6/` — результаты стенда этапа 6 (`lookups.csv`, `buckets.json`, `summary.json`, `failures/failures.json`).
- `data/stage8/` — результаты эксперимента этапа 8 (`convergence.csv`, `lookups.csv`, `storage_failures.csv`, `relay_failures.csv`, `messages.csv`, `summary_stats.csv`, `manifest.json`).

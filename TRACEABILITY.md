# Матрица прослеживаемости

| Требование | Реализация | Тест | Данные/подтверждение |
|---|---|---|---|
| E1-1 проектное решение | `ARCHITECTURE.md` | — | `ARCHITECTURE.md` |
| E1-2 конфигурация | `overlay/config.py`, `configs/*.yaml` | `tests/test_config.py` | конфиги |
| E1-3 TCP-взаимодействие | `overlay/transport/*` | `tests/test_rpc.py`, `scripts/ping_*.py` | журналы ping |
| E1-4 кадрирование | `overlay/protocol/frame.py` | `tests/test_frame.py` | — |
| E1-5 потоковый декодер | `overlay/protocol/stream.py` | `tests/test_stream.py` | — |
| E1-6 ограничения RPC | `overlay/protocol/stream.py`, `overlay/transport/rpc.py` | `tests/test_stream.py`, `tests/test_rpc.py` | — |
| E1-7 ошибки | `overlay/transport/connection.py` | `tests/test_errors.py` | — |
| E1-8 сравнение форматов | `scripts/` (бенчмарк) | — | таблица в `ARCHITECTURE.md` |
| E2-1 идентичность | `overlay/identity.py` | `tests/test_identity.py` | `identity.key/pub` |
| E2-2 NodeID | `overlay/identity.py` | `tests/test_identity.py` | — |
| E2-3 XOR/k-bucket | `overlay/routing.py` | `tests/test_routing.py` | `buckets.json` |
| E2-4 LRU | `overlay/routing.py` | `tests/test_lru.py` | — |
| E2-5 PING/FIND_NODE | `overlay/node.py` | `tests/test_node.py` | — |
| E2-6 lookup | `overlay/lookup.py` | `tests/test_lookup.py` | трасса lookup |
| E2-7 bootstrap | `overlay/bootstrap.py` | `tests/test_bootstrap.py` | — |
| E3-1 NodeRecord | `overlay/record.py`, `PROTOCOL.md` | `tests/test_record.py` | — |
| E3-2 валидация | `overlay/record.py` | `tests/test_record.py` | — |
| E3-3 STORE/FIND_VALUE | `overlay/node.py` | `tests/test_storage.py` | — |
| E3-4 репликация | `overlay/node.py`, `overlay/record.py` | `tests/test_storage.py` | `storage_failures.csv` |
| E3-5 отказ хранителя | `tests/test_storage.py` | `tests/test_storage.py` | `storage_failures.csv` |
| E3-6 TTL/откат | `overlay/record.py` | `tests/test_record.py` | — |
| E4-1 модель угроз | `ARCHITECTURE.md` | — | раздел 8 |
| E4-2 mTLS | `overlay/tls.py`, `overlay/transport/connection.py` | `tests/test_tls.py` | — |
| E4-3 конфиденциальность | `overlay/tls.py` | `tests/test_tls.py` | — |
| E4-4 целостность | TLS | `tests/test_tls.py` | — |
| E4-5 replay | `overlay/transport/connection.py` | `tests/test_replay.py` | — |
| E4-6 регрессия DHT | `overlay/tls.py` | `tests/test_tls.py` | — |
| E5-1 маршрут | `overlay/tunnel.py` | `tests/test_tunnel.py` | — |
| E5-2 состояния | `overlay/tunnel.py` | `tests/test_tunnel.py` | — |
| E5-3 ретрансляция | `overlay/tunnel_node.py` | `tests/test_tunnel_relay.py` | — |
| E5-4 E2E | `overlay/tunnel.py` | `tests/test_tunnel_e2e.py` | — |
| E5-5 message_id/ACK | `overlay/tunnel_node.py` | `tests/test_tunnel_e2e.py` | — |
| E5-6 восстановление | `overlay/tunnel_node.py` | `tests/test_tunnel_recovery.py` | `relay_failures.csv` |
| E6-1 стенд | `scripts/stage6_run.py` | — | `data/stage6/` |
| E6-2 star/ring | `scripts/stage6_run.py` | — | `data/stage6/{star,ring}/` |
| E6-3 невырожденность | `scripts/stage6_run.py` | — | `summary.json` |
| E6-4 ≥30 lookup | `scripts/stage6_run.py` | — | `lookups.csv` |
| E6-5 без bootstrap | `scripts/stage6_run.py` | — | `after_seed_down/` |
| E6-6 отказы | `scripts/stage6_failures.py` | — | `failures.json` |
| E7-1 регрессия | `pytest -v` | все тесты | — |
| E7-2 план | `EXPERIMENT_PLAN.md` | — | — |
| E7-3 параметр | `overlay/config.py`, `configs/*.yaml` | `tests/test_file_transfer.py` | — |
| E7-4 файлы | `overlay/file_transfer.py` | `tests/test_file_transfer.py` | — |
| E8-1 план | `EXPERIMENT_PLAN.md` | — | — |
| E8-2 manifest | `scripts/stage8_experiment.py` | — | `manifest.json` |
| E8-3 серии | `scripts/stage8_experiment.py` | — | `*.csv` |
| E8-4 сырые данные | `data/stage8/` | — | CSV/JSON |
| E8-5 статистика | `scripts/stage8_stats.py` | — | `summary_stats.csv` |
| E8-6 интерпретация | `RESULTS.md` | — | — |

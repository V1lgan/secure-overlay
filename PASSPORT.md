# Паспорт реализации SecureOverlay

| Параметр | Значение | Где в коде или данных |
|---|---|---|
| tag, хэш коммита | v1.0, 474e92f | git describe --tags; git rev-parse HEAD |
| Конфигурируемые параметры | N=12, k=20, alpha=3, R=3, R_confirm=2, timeouts | configs/*.yaml |
| Язык, стек, библиотеки | Python 3.11+, asyncio, cryptography, PyYAML | pyproject.toml |
| Формат сериализации | !BBH16sI (24 байта, big-endian); payload JSON | overlay/protocol/frame.py |
| Формула NodeID | SHA-256(raw public_key Ed25519) | overlay/identity.py:node_id_from_public_key |
| Защита канала | TLS 1.3 + mTLS; X25519 + HKDF + AES-GCM | overlay/tls.py; overlay/tunnel.py |
| Проверка ключа и NodeID | CN = NodeID.hex(); owner_id == SHA-256(public_key) | overlay/tls.py:verify_peer_node_id; overlay/record.py:is_valid |
| Защита от повтора | session_id + message_id; _seen; дедупликация | overlay/transport/connection.py; overlay/tunnel_node.py |
| Остановка lookup | пул исчерпан или max_iterations=20; ALPHA=3 | overlay/lookup.py:iterative_lookup |
| Выбор ретрансляторов | select_relays, без петель, max_hops | overlay/tunnel.py:select_relays; overlay/tunnel_node.py:build_tunnel |
| Порог DEGRADED | по факту отказа ретранслятора | overlay/tunnel_node.py:rebuild_tunnel |
| TTL, republish | valid_until; sequence_number + 1 | overlay/record.py |
| Расширение | файлы: блоки 4096, SHA-256 | overlay/file_transfer.py |

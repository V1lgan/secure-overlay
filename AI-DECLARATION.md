# Декларация использования ИИ

Инструменты: ChatGPT (разбор ТЗ, объяснения, черновики кода), Codex/DeepSeek (проверка файлов, запуск тестов, исправления).

Степень участия ИИ по модулям:
- overlay/identity.py, routing.py, record.py, tunnel.py — черновики и правки с участием ИИ.
- overlay/protocol/frame.py, stream.py, transport/* — черновики, проверены тестами.
- tests/* — ИИ помогал создавать тесты; проверка — pytest.
- scripts/stage6_*, stage8_*, stage10_demo.py — ИИ помогал; запуск и сверка — вручную.

Три случая ошибок ИИ:
1. peer_x25519_pub не передавался получателю → test_tunnel_e2e (AttributeError) → добавили поле в build_tunnel/payload; TUNNEL_BUILD_ACK возвращает x25519_pub.
2. stage6_failures → relay count exceeds max_hops → rebuild_tunnel передавал 11 кандидатов при max_hops=5 → ограничили remaining[:max_hops].
3. test_file_transfer: одинаковые блоки схлопывались дедупликацией → is_complete=false → дедупликация по block_index, тест на разных данных.

Решение вопреки ИИ:
- ИИ предлагал оставить дедупликацию по хешу блока; принято решение по block_index — чтобы не терять индексы и сохранить сборку.

Без ИИ:
- финальная сборка, запуск тестов, опыты, сверка чисел с summary_stats.csv, оформление презентации.

Не могу объяснить пошагово:
- как cryptography выводит сессионные ключи X25519 + HKDF — эту операцию выполняет библиотека.

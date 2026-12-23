# Доказательство конфиденциальности (pcap)

Файл: `stage10_demo.pcap` — захват трафика на `lo` во время `scripts/stage10_demo.py`.

## Проверка

    strings stage10_demo.pcap | grep -E "secret for defense|after recovery|PING|PONG" || echo "plaintext not found"

Результат: `plaintext not found` — открытый текст сообщений в pcap отсутствует.

## Воспроизведение

    sudo tcpdump -i lo -w /tmp/overlay_demo.pcap 'tcp'
    python scripts/stage10_demo.py
    # Ctrl+C для остановки tcpdump
    strings /tmp/overlay_demo.pcap | grep -E "secret for defense|after recovery" || echo "plaintext not found"

## Связанные требования

- E4-3 (конфиденциальность: payload только в защищённом виде).
- E5-4 (E2E: ретранслятор видит только служебные данные и ciphertext).
- E10-3 (на защите: pcap не содержит открытого текста).

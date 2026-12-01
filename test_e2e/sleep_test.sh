#!/bin/bash
# Тестовый скрипт с задержкой 3 минуты (180 секунд)
# Для тестирования асинхронных операций

set -euo pipefail

DURATION_SECONDS=180  # 3 минуты

echo "Начало теста: $(date)"
echo "Задержка: ${DURATION_SECONDS} секунд (${DURATION_SECONDS/60/60} мин)"

# Проверяем наличие команды sleep (платформозависимый вариант)
if command -v sleep &>/dev/null; then
    echo "Используем стандартный sleep"
    sleep "$DURATION_SECONDS"
elif command -v python3 &>/dev/null; then
    echo "Используем Python для задержки (fallback)"
    python3 -c "import time; time.sleep($DURATION_SECONDS)"
else
    echo "Ошибка: команда sleep не найдена!"
    exit 1
fi

echo "Конец теста: $(date)"
echo "Тест успешно пройден!"

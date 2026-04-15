# Примеры запуска тестов

Ключ OpenAI не храните в файлах: задайте переменную окружения `OPENAI_API_KEY`, затем передайте её в скрипт.

```bash
export OPENAI_API_KEY="…"   # ключ только здесь, в оболочке

python3 test/run_tests.py --mode dialog --openai-key "$OPENAI_API_KEY"

python3 test/run_tests.py --mode all --runs 1 --openai-key "$OPENAI_API_KEY"

python3 test/run_tests.py --mode dialog --dialog-case dialog_orders_clarify_and_refine

python3 test/run_tests.py --openai-key "$OPENAI_API_KEY" --base-url http://localhost:8080 --runs 3
```

Скрипт также подхватывает `OPENAI_API_KEY` из окружения, если не передавать `--openai-key` (см. `python3 test/run_tests.py --help`).

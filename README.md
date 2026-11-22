# Информационный поиск

| Работа | Реализация | Отчёт | Исходник |
| --- | --- | --- | --- |
| 3–5. Токенизация, стемминг и закон Ципфа | [Токенизатор](lab3/main.py), [стеммер](lab4/stemmer.py), [частоты](lab5/main.py) | [PDF](lab3-5/lab3-5_report.pdf) | [LaTeX](lab3-5/report/report.tex) |
| 6. Оценка качества поиска | [evaluate.py](lab6/evaluate.py) | [PDF](lab6/lab6_report.pdf) | [LaTeX](lab6/report/report.tex) |
| 7–8. Булев индекс и булев поиск | [lab7-8](lab7-8/) | [PDF](lab7-8/lab7-8_report.pdf) | [LaTeX](lab7-8/report/report.tex) |

## Сборка и тесты

Команды выполняются из корня репозитория. Для тестов нужны компиляторы
C11 и C++17 на POSIX little-endian, Make, Python 3.10+ с заголовками и
библиотекой CPython, а также `curl` для HTTP-проверки. `make setup`
создаёт окружения для приложения и тестов. `make test` собирает и
запускает все 39 сценариев C++17 через CTest.

```sh
make setup
make test
make test TEST_LABEL='Поисковый робот'
```

Юнит-тесты вызывают функции напрямую. Для работ с реализацией на Python
тестовые программы на C++ вызывают исходные модули через CPython C API
или запускают их CLI. Робот проверяется на подставных ответах HTTP и базе
`mongomock`. Для HTTP-проверки поиска CTest запускает локальный сервис на
свободном порту. Docker и доступ к Интернету для прогона не нужны.

В таблице указаны названия меток CTest и исходники тестов.

| Метка CTest | Исходники |
| --- | --- |
| ЛР 1. Добыча корпуса документов | [crawler_test.cpp](tests/crawler_test.cpp#L6) |
| ЛР 2. Поисковый робот | [crawler_test.cpp](tests/crawler_test.cpp#L65) |
| ЛР 3. Токенизация | [analysis_test.cpp](tests/analysis_test.cpp#L10) |
| ЛР 4. Стемминг | [analysis_test.cpp](tests/analysis_test.cpp#L54) |
| ЛР 5. Закон Ципфа | [analysis_test.cpp](tests/analysis_test.cpp#L80) |
| ЛР 6. Оценка качества поиска | [analysis_test.cpp](tests/analysis_test.cpp#L133) |
| ЛР 7. Булев индекс | [Юнит-тесты ядра](lab7-8/tests/index_test.cpp), [тесты CLI](tests/search_cli_test.cpp#L137) |
| ЛР 8. Булев поиск | [Юнит-тесты ядра](lab7-8/tests/index_test.cpp), [тесты CLI и HTTP](tests/search_cli_test.cpp#L169) |

Общий [протокол CTest](tests/test_results.txt) охватывает все работы. Команда `make -C lab7-8 unit` запускает только
юнит-тесты ядра, а `make -C lab7-8 test` проверяет ЛР 7–8 целиком.

## База и поиск на полном корпусе

`make database` поднимает MongoDB 8.0 в Docker, регистрирует два шарда
с хешированием по `_id` и загружает полный корпус. Кластер состоит из
`mongos`, конфигурационного реплика-сета и двух реплика-сетов с данными.
Снаружи Docker опубликован только маршрутизатор на `127.0.0.1:27118`.
Compose-файл и инициализация находятся в [lab7-8/mongo](lab7-8/mongo/).

В исходной папке `lab1/corpus/wikipedia` доступно 25 054 статьи. До
30 000 записей выборка дополнена 4 946 детерминированными сокращениями
этих статей. Генератор сохраняет варианты в `lab7-8/build/synthetic`
с пометкой `synthetic` и ссылкой на исходную статью. При измерении
релевантности совпадения с одним идентификатором страницы занимают
одну строку.

```sh
make database
make indexes
lab7-8/build/venv/bin/python lab7-8/database.py stats
printf '%s\n' 'музей московского авиационного института' '"лунный кратер" && !марс' |
  python3 lab7-8/main.py search --prefer-exact lab7-8/build/exact.idx
python3 lab7-8/main.py serve --prefer-exact lab7-8/build/exact.idx
```

`make indexes` читает полную коллекцию через `mongos` и строит точный
и стеммированный бинарные индексы в `lab7-8/build`. Измеренные количества
записей, размер индекса и время поиска находятся в
[index_results.json](lab7-8/index_results.json) и
[search_results.json](lab7-8/search_results.json).

Веб-форма доступна по адресу [localhost:8080](http://127.0.0.1:8080/).
Пробел между операндами означает И. Поддерживаются `&&`, `||`, `!`,
`AND`, `OR`, `NOT`, скобки, прямые и угловые кавычки для фраз.
CLI принимает запросы из stdin, возвращает JSONL и поддерживает
`--limit` и `--offset`. `--index lab7-8/build/exact.idx` включает
поиск по точным словоформам. `--prefer-exact` поднимает точные совпадения
в выдаче по основам.

```sh
printf '%s\n' 'Берёза берёзы берёзой' | python3 lab4/stemmer.py
python3 lab7-8/benchmark.py
```

## Воспроизведение графика, метрик и отчётов

```sh
lab7-8/build/venv/bin/python lab5/main.py \
  --corpus lab1/corpus/wikipedia --corpus lab7-8/build/synthetic \
  --csv lab5/build/frequencies.csv --plot lab5/report/zipf.pdf
lab7-8/build/venv/bin/python lab6/evaluate.py pool > /tmp/mai-ir-pool.json
python3 lab6/evaluate.py score --pool /tmp/mai-ir-pool.json
make reports
```

`python3 lab6/evaluate.py score` пересчитывает метрики по сохранённому
пулу и разметке, даже когда кластер выключен. Для сборки PDF нужен
XeLaTeX с `fontspec`, `babel` и русской локалью, `amsmath`, `geometry`,
`booktabs`, `caption`, `graphicx`, `hyperref`, `indentfirst`, `setspace` и Times New Roman.

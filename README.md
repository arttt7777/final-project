# Сервис бронирования переговорок

Backend-сервис, через который сотрудники бронируют переговорки компании.
Реализует контракт [`openapi.yaml`](openapi.yaml) и расширение «Отчёт по загрузке».
Решения и упрощения — в [`DECISIONS.md`](DECISIONS.md).

## Что умеет

- **Переговорки** — список с фильтром по активности, создание (только admin),
  свободные интервалы на дату.
- **Брони** — создание в статусе `pending`, подтверждение, отмена. Неподтверждённая
  бронь отменяется фоновой задачей через 15 минут.
- **Правила** — полуоткрытый интервал `[начало, конец)`, без пересечений,
  15 минут – 8 часов, начало кратно 15 минутам, только будущее время, только
  рабочие дни (по производственному календарю), не больше 5 активных броней,
  менять бронь может только владелец, создание идемпотентно по `Idempotency-Key`.
- **Расширение «Отчёт по загрузке»** — сколько часов занята каждая переговорка
  за период: просмотр на лету (`/utilization-reports/preview`) и сохранённые
  снимки, которые администратор утверждает. Бронь на границе периода
  засчитывается только своей частью, отменённые не учитываются.
  Конфликтные правила (409): один отчёт на период, утвердить можно только
  черновик, утверждённый отчёт нельзя удалить.

## Стек

Python 3.13, FastAPI, SQLAlchemy 2 (async) + asyncpg, PostgreSQL 16, Alembic,
pydantic-settings, httpx, PyJWT, bcrypt. Docker, docker compose.

## Запуск

```bash
cp .env.example .env        # необязательно: без .env используются dev-значения
docker compose up -d        # сервис :8000, PostgreSQL, заглушка календаря :9000
```

Миграции применяются при старте контейнера (`entrypoint.sh`). Отдельно:
`docker compose run --rm app alembic upgrade head`.

Документация API: <http://localhost:8000/api/v1/docs>.

Пользователи (создаёт миграция `0002_seed_users`):

| Логин | Пароль | Роль |
| --- | --- | --- |
| `alice` | `alice-secret` | сотрудник |
| `bob` | `bob-secret` | сотрудник |
| `admin` | `admin-secret` | администратор |

### Без Docker

```bash
pip install -r requirements-dev.txt
# в .env: DATABASE_URL, JWT_SECRET, CALENDAR_BASE_URL=http://localhost:9000
alembic upgrade head
uvicorn stub_calendar.main:app --port 9000 &
uvicorn app.main:app --port 8000
```

## Тесты

```bash
# юнит-тесты: без базы и сети
pytest tests/own -v

# приёмочные и тесты расширения: по HTTP против поднятого сервиса
BASE_URL=http://localhost:8000/api/v1 \
CALENDAR_STUB_URL=http://localhost:9000 \
pytest tests/acceptance tests/extension -v
```

| Набор | Что проверяет | Тестов |
| --- | --- | --- |
| `tests/acceptance` | контракт, бизнес-правила, гонки, идемпотентность, сбои календаря | 43 |
| `tests/extension` | расширение «Отчёт по загрузке»: подсчёт часов, обрезка по границам периода, все три правила 409 | 12 |
| `tests/own` | клиент календаря (ретраи, кеш, тайм-аут, 4xx), валидация брони, хеш идемпотентности | 11 |

Ни один тест не ходит в интернет: календарь — заглушка или `httpx.MockTransport`.

## Устройство

```
app/
  main.py            сборка приложения, lifespan (пул БД, клиент календаря, фоновая задача)
  core/              настройки (pydantic-settings), безопасность, доменные исключения
  api/               зависимости FastAPI, перевод исключений в HTTP (одно место)
  routers/           HTTP-слой: только разбор параметров и вызов сервиса
  services/          бизнес-логика и границы транзакций; про HTTP не знает
  repositories/      запросы к базе; commit() не делают
  clients/calendar   httpx.AsyncClient: тайм-ауты, ретраи с jitter, кеш, запасное правило
  workers/           фоновая отмена неподтверждённых броней
alembic/versions/    0001 схема ядра (EXCLUDE-ограничение), 0002 пользователи, 0003 отчёты по загрузке
stub_calendar/       заглушка производственного календаря
```

Непересечение броней гарантирует ограничение PostgreSQL
`EXCLUDE USING gist (resource_id WITH =, tstzrange(starts_at, ends_at, '[)') WITH &&)
WHERE status IN ('pending', 'confirmed')`.

## Сдача

```bash
git tag final && git push origin final
```

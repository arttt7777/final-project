#!/bin/sh
set -e

# Секрет для подписи токенов не хранится в репозитории. Если он не передан
# через окружение (.env), генерируем случайный — токены переживут только
# этот запуск контейнера. Для продакшена JWT_SECRET задаётся явно.
if [ -z "$JWT_SECRET" ]; then
  JWT_SECRET="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
  export JWT_SECRET
  echo "WARNING: JWT_SECRET не задан, сгенерирован временный" >&2
fi

if [ "${RUN_MIGRATIONS:-1}" = "1" ]; then
  alembic upgrade head
fi

exec "$@"

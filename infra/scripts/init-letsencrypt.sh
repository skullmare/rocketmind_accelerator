#!/usr/bin/env sh
# ---------------------------------------------------------------------------
# Первый выпуск TLS-сертификата Let's Encrypt.
#
#   make prod-cert EMAIL=admin@example.com
#   DOMAIN=example.com EMAIL=admin@example.com infra/scripts/init-letsencrypt.sh
#
# Домен берётся из FRONTEND_URL в .env.production, если не передан явно.
# Дополнительные имена (например www) перечисляются аргументами:
#   make prod-cert EMAIL=admin@example.com ARGS="www.example.com"
#
# Скрипт различает две ситуации:
#   * стек ещё не поднят — порт 80 свободен, проверка идёт режимом standalone;
#   * nginx уже работает — проверка идёт через webroot, простоя нет.
#
# Продлевать сертификат вручную не нужно: этим занимается сервис `certbot`
# из docker-compose.prod.yml.
# ---------------------------------------------------------------------------
set -eu

cd "$(dirname "$0")/../.."

ENV_FILE=.env.production
CERT_NAME=raccel
CERTS_DIR=infra/nginx/certs

COMPOSE="docker compose --env-file $ENV_FILE -f docker-compose.yml -f docker-compose.prod.yml"

if [ ! -f "$ENV_FILE" ]; then
    echo "Нет $ENV_FILE — выполните make setup-prod" >&2
    exit 1
fi

# Домен: аргумент DOMAIN важнее значения из окружения production.
if [ -z "${DOMAIN:-}" ]; then
    DOMAIN=$(grep -E '^FRONTEND_URL=' "$ENV_FILE" | tail -1 | cut -d= -f2- | \
        sed -e 's#^https\{0,1\}://##' -e 's#/.*##' -e 's/[[:space:]]*$//')
fi

if [ -z "$DOMAIN" ]; then
    echo "Не удалось определить домен: задайте DOMAIN или FRONTEND_URL в $ENV_FILE" >&2
    exit 1
fi

if [ -z "${EMAIL:-}" ]; then
    echo "Укажите EMAIL — на него Let's Encrypt пришлёт предупреждение об истечении срока" >&2
    exit 1
fi

# Основной домен плюс дополнительные имена из аргументов.
DOMAIN_ARGS="-d $DOMAIN"
for extra in "$@"; do
    DOMAIN_ARGS="$DOMAIN_ARGS -d $extra"
done

echo "Домен:  $DOMAIN${*:+ (+ $*)}"
echo "Почта:  $EMAIL"

mkdir -p "$CERTS_DIR"

# nginx уже работает — значит порт 80 занят им, и проверку нужно проводить
# через каталог, который он отдаёт, а не поднимая собственный сервер.
if [ -n "$($COMPOSE ps -q nginx 2>/dev/null)" ]; then
    echo "nginx работает — проверка домена через webroot"
    # shellcheck disable=SC2086
    $COMPOSE run --rm --entrypoint certbot certbot certonly \
        --webroot -w /var/www/certbot \
        --cert-name "$CERT_NAME" $DOMAIN_ARGS \
        --email "$EMAIL" --agree-tos --non-interactive
else
    echo "Стек не запущен — проверка домена в режиме standalone (нужен свободный порт 80)"
    # shellcheck disable=SC2086
    $COMPOSE run --rm --publish 80:80 --entrypoint certbot certbot certonly \
        --standalone \
        --cert-name "$CERT_NAME" $DOMAIN_ARGS \
        --email "$EMAIL" --agree-tos --non-interactive
fi

# nginx читает сертификат по фиксированному пути, поэтому свежие файлы
# копируются в общий каталог. То же самое делает deploy-hook при продлении.
$COMPOSE run --rm --entrypoint sh certbot -c \
    "cp -L /etc/letsencrypt/live/$CERT_NAME/fullchain.pem /certs/fullchain.pem &&
     cp -L /etc/letsencrypt/live/$CERT_NAME/privkey.pem /certs/privkey.pem"

echo "Сертификат готов: $CERTS_DIR/{fullchain,privkey}.pem"

if [ -n "$($COMPOSE ps -q nginx 2>/dev/null)" ]; then
    $COMPOSE exec nginx nginx -s reload
    echo "nginx перечитал конфигурацию"
else
    echo "Дальше: make prod-up"
fi

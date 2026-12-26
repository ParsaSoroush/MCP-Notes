#!/bin/sh
set -eu

script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
env_file="$script_dir/.env"

if ! command -v docker >/dev/null 2>&1; then
    echo "Docker is required. Install Docker Desktop, then retry." >&2
    exit 1
fi

if ! docker compose version >/dev/null 2>&1; then
    echo "Docker Compose is required. Update Docker Desktop, then retry." >&2
    exit 1
fi

if ! docker info >/dev/null 2>&1; then
    echo "Docker is installed, but its engine is not running. Start Docker Desktop, then retry." >&2
    exit 1
fi

if [ ! -f "$env_file" ]; then
    if ! command -v openssl >/dev/null 2>&1; then
        echo "OpenSSL is required to generate local Langfuse secrets." >&2
        exit 1
    fi

    umask 077
    postgres_password=$(openssl rand -hex 16)
    minio_password=$(openssl rand -hex 16)
    salt=$(openssl rand -hex 16)
    encryption_key=$(openssl rand -hex 32)
    nextauth_secret=$(openssl rand -hex 32)
    clickhouse_password=$(openssl rand -hex 16)
    redis_password=$(openssl rand -hex 16)

    cat > "$env_file" <<EOF
DATABASE_URL=postgresql://postgres:${postgres_password}@postgres:5432/postgres
POSTGRES_PASSWORD=${postgres_password}
SALT=${salt}
ENCRYPTION_KEY=${encryption_key}
NEXTAUTH_SECRET=${nextauth_secret}
CLICKHOUSE_PASSWORD=${clickhouse_password}
REDIS_AUTH=${redis_password}
MINIO_ROOT_PASSWORD=${minio_password}
LANGFUSE_S3_EVENT_UPLOAD_SECRET_ACCESS_KEY=${minio_password}
LANGFUSE_S3_MEDIA_UPLOAD_SECRET_ACCESS_KEY=${minio_password}
LANGFUSE_S3_BATCH_EXPORT_SECRET_ACCESS_KEY=${minio_password}
EOF
    chmod 600 "$env_file"
    echo "Generated local service secrets in infra/langfuse/.env (ignored by Git)."
fi

cd "$script_dir"
# Docker Compose gives exported shell variables precedence over .env. These
# variables belong to this local stack, so don't let unrelated shell settings
# override the generated local service credentials and database URL.
unset DATABASE_URL POSTGRES_PASSWORD SALT ENCRYPTION_KEY NEXTAUTH_SECRET
unset CLICKHOUSE_PASSWORD REDIS_AUTH MINIO_ROOT_PASSWORD
unset LANGFUSE_S3_EVENT_UPLOAD_SECRET_ACCESS_KEY
unset LANGFUSE_S3_MEDIA_UPLOAD_SECRET_ACCESS_KEY
unset LANGFUSE_S3_BATCH_EXPORT_SECRET_ACCESS_KEY
docker compose up -d
echo "Langfuse is starting. Open http://localhost:3000 after its health check passes."

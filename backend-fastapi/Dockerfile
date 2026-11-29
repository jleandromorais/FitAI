# Imagem de produção do backend FastAPI (Railway). Build a partir desta pasta:
#   docker build -t fitai-fastapi .
#
# Dois estágios: o primeiro instala as dependências de runtime num venv (sem o extra [dev]);
# o segundo copia só o venv e os arquivos que a app e a migration precisam. Nada de pip,
# cache ou código-fonte de build sobra na imagem final.

FROM python:3.11-slim AS build

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

WORKDIR /src
COPY pyproject.toml ./
COPY app ./app
# Instalação normal (não editável): o pacote `app` vai para o site-packages do venv.
RUN pip install .


FROM python:3.11-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH"

# Usuário sem privilégio e sem shell de login; a app só lê arquivos da imagem.
RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin app

COPY --from=build /opt/venv /opt/venv

WORKDIR /app
# O alembic roda daqui (`alembic upgrade head` no pre-deploy do Railway): precisa do
# alembic.ini e da pasta alembic/; o env.py importa `app.*` do venv.
COPY alembic.ini ./
COPY alembic ./alembic

USER app

EXPOSE 8000

# Forma shell para expandir $PORT (o Railway injeta a porta) e `exec` para o uvicorn ser o
# PID 1 e receber o SIGTERM do deploy (encerra o lifespan e o Kafka de forma limpa).
# --proxy-headers + --forwarded-allow-ips: o Railway não publica os IPs do edge e o container
# só recebe HTTP pelo edge (ou pela rede privada do projeto), então confiamos em qualquer
# origem ("*") para o uvicorn aceitar o X-Forwarded-Proto (esquema https correto). Efeito
# colateral: o scope.client passa a ser o 1º valor do X-Forwarded-For, que o cliente controla;
# por isso o rate limit não usa o scope.client com TRUST_PROXY_HEADERS=true (lê o último
# valor do header). FORWARDED_ALLOW_IPS permite restringir sem rebuild.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port \"${PORT:-8000}\" --proxy-headers --forwarded-allow-ips \"${FORWARDED_ALLOW_IPS:-*}\""]

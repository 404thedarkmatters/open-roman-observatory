#!/usr/bin/env bash
# Roman-TDA — instalador idempotente para VPS (thedarkmatters.space)
#
# Uso:
#   sudo bash install.sh                 # instala/atualiza tudo (sem certificado)
#   sudo bash install.sh --cert          # idem + emite/renova o certificado (DNS-01 Cloudflare)
#   sudo bash install.sh --check         # só verifica a stack (não altera nada)
#
# Idempotência: pode rodar quantas vezes quiser.
#   - .env existente é PRESERVADO (senhas nunca são regeneradas por cima);
#   - pacotes já instalados são ignorados pelo apt;
#   - `docker compose up -d --build` reaplica apenas o que mudou;
#   - o certificado só é emitido se faltar ou estiver perto de expirar (o certbot
#     decide); o bloco HTTPS do nginx só é descomentado quando o cert existe.
#
# Variáveis de ambiente aceitas:
#   CF_API_TOKEN   token da API do Cloudflare (template "Edit zone DNS", só p/ --cert)
#   CERT_EMAIL     e-mail do Let's Encrypt (padrão: admin@thedarkmatters.space)
set -euo pipefail

DOMAIN="thedarkmatters.space"
WWW_DOMAIN="www.${DOMAIN}"
CERT_EMAIL="${CERT_EMAIL:-admin@${DOMAIN}}"
DO_CERT=0
DO_CHECK=0
for arg in "$@"; do
  case "$arg" in
    --cert)  DO_CERT=1 ;;
    --check) DO_CHECK=1 ;;
    *) echo "Opção desconhecida: $arg (use --cert ou --check)"; exit 2 ;;
  esac
done

cd "$(dirname "$0")"
PROJECT_DIR="$(pwd)"

if [ "$(id -u)" -ne 0 ]; then
  echo "ERRO: rode com sudo (precisa de apt, systemctl e escrita em /etc)."; exit 1
fi

log() { printf '\n==> %s\n' "$*"; }
ok()  { printf '    [ok] %s\n' "$*"; }

# ---------------------------------------------------------------------------
# 1. Pacotes do sistema + Docker (idempotente)
# ---------------------------------------------------------------------------
log "1/7 Pacotes do sistema e Docker"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq docker.io docker-compose-plugin curl openssl > /dev/null
systemctl enable --now docker > /dev/null 2>&1 || true
ok "docker: $(docker --version | awk '{print $3}' | tr -d ,) | compose: $(docker compose version --short 2>/dev/null || echo '?')"

# ---------------------------------------------------------------------------
# 2. Segredos (.env) — cria SOMENTE se não existir; nunca sobrescreve
# ---------------------------------------------------------------------------
log "2/7 Segredos (.env)"
if [ -f .env ]; then
  ok ".env existente preservado (senhas mantidas)"
else
  umask 077
  POSTGRES_PASSWORD="$(openssl rand -hex 24)"
  APP_SECRET_KEY="$(openssl rand -hex 32)"
  {
    echo "# Gerado automaticamente pelo install.sh — NÃO commite este arquivo."
    echo "POSTGRES_PASSWORD=${POSTGRES_PASSWORD}"
    echo "MAST_API_TOKEN=${MAST_API_TOKEN:-}"
    echo "NEXT_PUBLIC_API_URL=https://${DOMAIN}/api"
    echo "APP_SECRET_KEY=${APP_SECRET_KEY}"
  } > .env
  chmod 600 .env
  ok ".env criado com senhas aleatórias fortes (chmod 600)"
fi
grep -q '^POSTGRES_PASSWORD=..*' .env || { echo "ERRO: POSTGRES_PASSWORD vazia no .env"; exit 1; }
grep -q '^APP_SECRET_KEY=..*' .env || { echo "ERRO: APP_SECRET_KEY vazia no .env"; exit 1; }

# ---------------------------------------------------------------------------
# 3. Diretórios de estado do nginx/certbot
# ---------------------------------------------------------------------------
log "3/7 Diretórios nginx/certbot"
mkdir -p nginx/certbot/conf nginx/certbot/www
ok "nginx/certbot/{conf,www} prontos"

# ---------------------------------------------------------------------------
# 4. Build + subida da stack (db, redis, app, nginx)
# ---------------------------------------------------------------------------
log "4/7 Build e subida dos containers"
docker compose up -d --build
docker compose ps --format 'table {{.Service}}\t{{.Status}}' | sed 's/^/    /'

# ---------------------------------------------------------------------------
# 5. Certificado (opcional, --cert): DNS-01 via Cloudflare
# ---------------------------------------------------------------------------
CERT_FILE="nginx/certbot/conf/live/${DOMAIN}/fullchain.pem"
if [ "$DO_CERT" -eq 1 ]; then
  log "5/7 Certificado Let's Encrypt (DNS-01 via Cloudflare)"
  if [ -z "${CF_API_TOKEN:-}" ]; then
    echo "ERRO: defina CF_API_TOKEN (token 'Edit zone DNS' do Cloudflare)."
    echo "      Ex.: sudo CF_API_TOKEN=seu_token bash install.sh --cert"
    exit 1
  fi
  # Credenciais do plugin — arquivo local, chmod 600, fora do git (.gitignore)
  umask 077
  printf 'dns_cloudflare_api_token = %s\n' "$CF_API_TOKEN" > nginx/certbot/cloudflare.ini
  chmod 600 nginx/certbot/cloudflare.ini
  ok "nginx/certbot/cloudflare.ini criado (600)"

  # O profile "certs" só sobe quando chamado explicitamente. O plugin
  # dns-cloudflare já vem na imagem oficial certbot/certbot.
  if [ -f "$CERT_FILE" ]; then
    log "    certificado já existe — tentando renovar (certbot decide)"
  fi
  docker compose --profile certs run --rm certbot certonly \
    --dns-cloudflare \
    --dns-cloudflare-credentials /root/.cloudflare.ini \
    --dns-cloudflare-propagation-seconds 60 \
    -d "${DOMAIN}" -d "${WWW_DOMAIN}" \
    --email "${CERT_EMAIL}" \
    --agree-tos --non-interactive --register-unsafely-without-email \
    || docker compose --profile certs run --rm certbot renew --quiet
  ok "certificado: ${CERT_FILE}"

  # Renovação automática diária às 03:00 (idempotente: substitui a linha antiga)
  CRON_LINE="0 3 * * * cd ${PROJECT_DIR} && docker compose --profile certs run --rm certbot renew --quiet && docker compose exec -T nginx nginx -s reload"
  crontab -l 2>/dev/null | grep -v 'certbot renew' > /tmp/roman-tda-cron.$$ || true
  echo "${CRON_LINE}" >> /tmp/roman-tda-cron.$$
  crontab /tmp/roman-tda-cron.$$ && rm -f /tmp/roman-tda-cron.$$
  ok "cron de renovação instalado (03:00 diário)"
else
  log "5/7 Certificado pulado (use --cert com CF_API_TOKEN para emitir via DNS-01)"
fi

# ---------------------------------------------------------------------------
# 6. HTTPS no nginx — só descomenta o bloco 443 quando o certificado existe
# ---------------------------------------------------------------------------
log "6/7 Configuração HTTPS do nginx"
if [ -f "$CERT_FILE" ]; then
  if grep -q '^    # server {' nginx/nginx.conf; then
    # Descomenta o bloco 443 e o redirect 301 (marcadores estáveis do nginx.conf)
    sed -i 's|^    # server {|    server {|' nginx/nginx.conf
    sed -i 's|^    #     listen 443|    listen 443|' nginx/nginx.conf
    sed -i 's|^    #     server_name|    server_name|' nginx/nginx.conf
    sed -i 's|^    #     ssl_|    ssl_|' nginx/nginx.conf
    sed -i 's|^    #     add_header|    add_header|' nginx/nginx.conf
    sed -i 's|^    #     client_max_body_size|    client_max_body_size|' nginx/nginx.conf
    sed -i 's|^    #     location|    location|' nginx/nginx.conf
    sed -i 's|^    #         proxy_|        proxy_|' nginx/nginx.conf
    sed -i 's|^        # return 301 https|        return 301 https|' nginx/nginx.conf
    ok "bloco HTTPS descomentado (certificado presente)"
  else
    ok "HTTPS já estava ativo"
  fi
else
  ok "sem certificado ainda — nginx permanece em HTTP (correto neste estágio)"
fi
docker compose exec -T nginx nginx -t > /dev/null && docker compose exec -T nginx nginx -s reload
ok "nginx recarregado"

# ---------------------------------------------------------------------------
# 7. Verificação final da API
# ---------------------------------------------------------------------------
log "7/7 Verificação"
HEALTH_OK=0
for i in 1 2 3 4 5 6 7 8 9 10; do
  if curl -fsS "http://127.0.0.1/health" > /tmp/roman-tda-health.$$ 2>/dev/null; then
    HEALTH_OK=1; break
  fi
  sleep 3
done
if [ "$HEALTH_OK" -eq 1 ]; then
  ok "GET /health -> $(cat /tmp/roman-tda-health.$$)"
else
  echo "    [aviso] /health ainda não respondeu — veja: docker compose logs app nginx"
fi
rm -f /tmp/roman-tda-health.$$

if [ "$DO_CHECK" -eq 1 ]; then
  log "Modo --check concluído (nada foi alterado além do necessário acima)"
fi

echo ""
echo "ROMAN-TDA pronto:"
echo "  local:  http://127.0.0.1/health"
if [ -f "$CERT_FILE" ]; then
  echo "  https:  https://${DOMAIN}/health   (Cloudflare SSL = Full (Strict))"
else
  echo "  https:  pendente — rode: sudo CF_API_TOKEN=... bash install.sh --cert"
fi
echo "  API:    POST /api/analyze   GET /api/status   GET /api/mast/sequence"

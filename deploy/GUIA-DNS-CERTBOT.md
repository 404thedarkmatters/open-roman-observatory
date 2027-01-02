# Roman-TDA na VPS — DNS (Cloudflare) + Certbot + subida

Guia para o domínio **thedarkmatters.space** registrado no Cloudflare, com a VPS rodando Docker.
O método recomendado aqui é **DNS-01 via Cloudflare**: funciona com o proxy do Cloudflare ligado
(nuvem laranja) e não exige abrir a porta 80 para o desafio. O método HTTP-01 (`certbot --nginx`
do comando original) **não funciona** quando o domínio está atrás do proxy do Cloudflare, porque
o desafio do Let's Encrypt bate no Cloudflare, não na sua VPS.

---

## 0. Pré-requisitos na VPS

```bash
sudo apt-get update && sudo apt-get install -y docker.io docker-compose-plugin git curl
sudo systemctl enable --now docker
docker --version && docker compose version
```

Descubra o IP público da VPS (anote, você vai usar no Cloudflare):

```bash
curl -4 ifconfig.me
```

Libere as portas **80 e 443** no firewall da VPS/provedor (22 para o SSH).

## 1. DNS no Cloudflare

No painel do Cloudflare → **thedarkmatters.space** → **DNS → Records**:

| Tipo | Nome | Conteúdo | Proxy | TTL |
|------|------|----------|-------|-----|
| A | `@` | `<IP público da VPS>` | **Ligado** (nuvem laranja) ou desligado | Auto |
| A | `www` | `<IP público da VPS>` | **Ligado** ou desligado | Auto |

Observações importantes:

- Com o proxy **ligado**, o Cloudflare termina o TLS dele e repassa em HTTP para a origem —
  nesse modo o certificado da VPS ainda é útil (conexão Cloudflare→origem criptografada),
  e você deve colocar o SSL do Cloudflare em **SSL/TLS → Overview → Full (Strict)**.
- Com o proxy **desligado** (só DNS), o navegador fala direto com o nginx da VPS —
  o certificado do Certbot é obrigatório nesse modo.
- Não crie registro AAAA (IPv6) a menos que a VPS tenha IPv6 configurado.

Propagação: aguarde até `getent hosts thedarkmatters.space` na VPS retornar o IP da VPS
(com proxy ligado, retornará IPs do Cloudflare — nesse caso teste com
`curl -H "Host: thedarkmatters.space" http://<IP-da-VPS>`).

## 2. Token da API do Cloudflare (para o desafio DNS-01)

1. Cloudflare → **My Profile → API Tokens → Create Token**.
2. Use o template **"Edit zone DNS"** (permissões: Zone / DNS / Edit) restrito à zona
   `thedarkmatters.space`. Copie o token **uma única vez**.
3. Na VPS, guarde em arquivo protegido (não cole em chat nem em repositório):

```bash
mkdir -p ~/.cloudflare
printf 'dns_cloudflare_api_token = SEU_TOKEN_AQUI\n' > ~/.cloudflare/cloudflare.ini
chmod 600 ~/.cloudflare/cloudflare.ini
```

## 3. Preparar o projeto na VPS

```bash
# Envie esta pasta thedarkmatters_tda para a VPS (scp/rsync) e entre nela:
cd thedarkmatters_tda

# Segredos: gere senhas fortes, NUNCA use a senha hardcoded do comando original
cp .env.example .env
chmod 600 .env
# Edite o .env e preencha POSTGRES_PASSWORD e APP_SECRET_KEY:
#   openssl rand -hex 24   (Postgres)     openssl rand -hex 32   (app)
nano .env

mkdir -p nginx/certbot/conf nginx/certbot/www
```

Opcional — ligar o pipeline real já validado (Report 05):

```bash
# Copie o pacote src/oar/ do repositório open-roman-observatory para app/pipeline/
# (time_domain.py, report_flags.py, mast_loader.py etc.) e conecte os endpoints.
```

## 4. Subir a stack (sem TLS ainda)

```bash
docker compose up -d --build
docker compose ps
curl http://localhost/health        # deve responder {"status":"ok"} via nginx local
```

Neste estágio o `nginx/nginx.conf` está no modo HTTP (bloco 443 comentado) — correto
antes de existir certificado.

## 5. Emitir o certificado (DNS-01 via Cloudflare)

Com o plugin do Certbot para Cloudflare:

```bash
sudo apt-get install -y python3-certbot-dns-cloudflare
# ou via container, sem instalar na VPS:
docker compose --profile certs run --rm certbot certonly \
  --dns-cloudflare \
  --dns-cloudflare-credentials /root/.cloudflare.ini \
  --dns-cloudflare-propagation-seconds 60 \
  -d thedarkmatters.space -d www.thedarkmatters.space \
  --email admin@thedarkmatters.space \
  --agree-tos --non-interactive --register-unsafely-without-email
```

> No modo container, monte o arquivo de credenciais como volume read-only:
> `-v ~/.cloudflare/cloudflare.ini:/root/.cloudflare.ini:ro` e ajuste o caminho.
> O certificado fica em `nginx/certbot/conf/live/thedarkmatters.space/`.

Renovação automática (instale uma vez):

```bash
sudo crontab -e
# Adicione (ajuste o caminho para onde você está):
# 0 3 * * * cd /caminho/the-darkmatters_tda && docker compose --profile certs run --rm certbot renew && docker compose restart nginx
```

## 6. Ativar HTTPS no nginx

1. Em `nginx/nginx.conf`: descomente o bloco `server { listen 443 ssl ... }` e a linha
   `return 301 https://thedarkmatters.space$request_uri;` no server da porta 80.
2. Recarregue:

```bash
docker compose exec nginx nginx -t && docker compose exec nginx nginx -s reload
```

3. No Cloudflare: **SSL/TLS → Overview → Full (Strict)** (se o proxy estiver ligado).

## 7. Verificação final

```bash
curl -I https://thedarkmatters.space          # 200/301 para https, certificado válido
curl https://thedarkmatters.space/health       # {"status":"ok"}
docker compose ps                              # todos "running"/"healthy"
```

---

## Correções de segurança aplicadas vs. comando original

| Problema original | Correção |
|---|---|
| Senha `astro_password_2027` hardcoded no `.env` | Senhas só via `.env` (600), geradas com `openssl rand` |
| Postgres/Redis com portas publicadas | Sem `ports:` — só rede interna do Compose |
| `docker-compose` (v1, descontinuado) | `docker compose` (plugin v2) |
| `certbot --nginx` (HTTP-01) incompatível com proxy Cloudflare | DNS-01 via Cloudflare, com/s em proxy |
| Sem healthchecks/limites | Healthchecks + limites de memória por serviço |
| `curl` de config de repo inexistente (404) | `nginx/nginx.conf` versionado na pasta do projeto |
| ZIP ausente continuava a instalação | Falhe cedo: sem `app/` com código, o build nem começa |

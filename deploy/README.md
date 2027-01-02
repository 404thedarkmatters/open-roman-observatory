# Roman-TDA — pacote de deploy para VPS (thedarkmatters.space)

Pipeline time-domain real (`src/oar/time_domain.py`, Report 05) servido como API
FastAPI atrás de nginx, com Postgres e Redis na rede interna do Docker Compose.
Guia completo de DNS/Certbot: [GUIA-DNS-CERTBOT.md](GUIA-DNS-CERTBOT.md).

## Instalação (VPS)

```bash
unzip thedarkmatters_tda_pipeline.zip
cd thedarkmatters_tda
sudo bash install.sh                 # instala/atualiza (idempotente, sem certificado)
sudo CF_API_TOKEN=<token> bash install.sh --cert   # + certificado DNS-01 via Cloudflare
sudo bash install.sh --check         # só verifica
```

O `install.sh` é idempotente: preserva um `.env` existente (nunca regenera senhas
por cima), ignora pacotes já instalados, só descomenta o bloco HTTPS do nginx quando
o certificado existe, e instala a renovação diária por cron.

## Testar os endpoints

Com a stack no ar (`https://thedarkmatters.space`) ou localmente
(`python3 -m uvicorn main:app --port 8010` dentro de `app/`):

```bash
B=http://127.0.0.1:8010   # troque pela URL pública na VPS

# Health e status
curl -s $B/health
curl -s $B/api/status

# Análise completa (seed simulada determinística)
curl -s -X POST $B/api/analyze/simulated \
  -H 'Content-Type: application/json' -d '{"seed":2407}'

# Análise com parâmetros (live=true consulta só METADADOS no MAST/STScI)
curl -s -X POST $B/api/analyze \
  -H 'Content-Type: application/json' \
  -d '{"seed":2407,"live":false,"ra_deg":266.4,"dec_deg":-29.0,"mast_radius_arcmin":28}'

# Busca real de observações repetidas no MAST (metadados, sem pixels)
curl -s "$B/api/mast/sequence?ra_deg=266.4&dec_deg=-29.0&radius_arcmin=28"

# Baixar um asset (GIF) de uma execução: use o run_id retornado pelo POST
curl -s "$B/api/assets/<run_id>/difference.gif" -o difference.gif
```

Resposta esperada do `POST /api/analyze/simulated` (seed 2407):
`source="simulated"`, flag `yellow` (dado simulado nunca é vermelho),
`counts={raw_detections:383, kept_detections:19, candidates:3}` e candidatos
TD-001 `fixed_brightening`, TD-002 `accelerating_mover`, TD-003 `linear_mover`,
TD-004 `artifact` — os mesmos valores do Report 05 publicado.

Em Python:

```python
import requests

B = "http://127.0.0.1:8010"
r = requests.post(f"{B}/api/analyze/simulated", json={"seed": 2407})
r.raise_for_status()
d = r.json()
print(d["source"], d["report_flag"]["level"], d["counts"])
print([(c["candidate_id"], c["classification"]) for c in d["candidates"]])

gif = [u for u in d["asset_urls"] if u.endswith("difference.gif")][0]
open("difference.gif", "wb").write(requests.get(B + gif).content)
```

Validações que retornam erro (nada é inventado): raio MAST > 30 arcmin → HTTP 422;
asset de `run_id` expirado → 404; sem astroquery, `/api/mast/sequence` responde
`available: false` com o motivo explícito no payload.

## Profile `certs` (Certbot + plugin Cloudflare)

O serviço `certbot` no `docker-compose.yml` usa `profiles: ["certs"]`, ou seja,
**ele não sobe** com `docker compose up` normal — só quando chamado explicitamente
com `--profile certs`. Isso evita um container de renovação rodando à toa 24/7.

- A imagem oficial `certbot/certbot` já inclui o plugin `dns-cloudflare`
  (desafio DNS-01): o Certbot cria um registro TXT temporário na zona via API do
  Cloudflare, o Let's Encrypt valida por DNS, e o registro é removido depois.
  Funciona com o proxy do Cloudflare ligado — diferente do HTTP-01.
- As credenciais ficam em `nginx/certbot/cloudflare.ini` (conteúdo:
  `dns_cloudflare_api_token = ...`, `chmod 600`, fora do git), montadas como
  volume read-only em `/root/.cloudflare.ini` dentro do container.
- Emissão/renovação manual:

```bash
docker compose --profile certs run --rm certbot certonly \
  --dns-cloudflare \
  --dns-cloudflare-credentials /root/.cloudflare.ini \
  --dns-cloudflare-propagation-seconds 60 \
  -d thedarkmatters.space -d www.thedarkmatters.space \
  --email admin@thedarkmatters.space \
  --agree-tos --non-interactive
```

- O `install.sh --cert` automatiza exatamente isso (gera o `cloudflare.ini` a partir
  de `CF_API_TOKEN`, roda o `certonly`, instala o cron de renovação às 03:00 e ativa
  o bloco HTTPS do nginx quando o certificado aparece em
  `nginx/certbot/conf/live/thedarkmatters.space/`).
- No Cloudflare, mantenha **SSL/TLS → Full (Strict)** para o proxy validar o
  certificado da origem.

## Estrutura

```
thedarkmatters_tda/
├── install.sh            # instalador idempotente (VPS)
├── docker-compose.yml    # db + redis (internos) · app · nginx (único público) · certbot (profile)
├── .env.example          # modelo de segredos (o .env real nunca vai para git/zip)
├── GUIA-DNS-CERTBOT.md   # passo a passo Cloudflare + Certbot
├── nginx/nginx.conf      # HTTP primeiro; bloco HTTPS ativado após o certificado
└── app/
    ├── Dockerfile · requirements.txt · main.py   # API FastAPI
    └── pipeline/         # time_domain.py + report_flags.py + mast_loader.py (cópia fiel de src/oar/)
```

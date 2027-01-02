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

## Monitorar logs e status dos containers (VPS)

```bash
cd thedarkmatters_tda   # pasta do deploy na VPS

# Status de todos os serviços (running/healthy, portas, uptime)
docker compose ps
docker compose ps --format 'table {{.Service}}\t{{.Status}}\t{{.Ports}}'

# Logs agregados (todos os serviços) e por serviço
docker compose logs -f                    # segue tudo (Ctrl+C sai sem derrubar nada)
docker compose logs -f app nginx          # só API + nginx
docker compose logs --tail=200 app        # últimas 200 linhas da API
docker compose logs -f --since=10m db     # banco nos últimos 10 minutos
docker compose logs app 2>&1 | grep -iE 'error|traceback|exception'   # só erros

# Saúde e recursos
docker compose exec app python -c "import urllib.request; print(urllib.request.urlopen('http://localhost:8000/health').read().decode())"
docker stats --no-stream                  # CPU/RAM por container (respeita os limites do Compose)
curl -s https://thedarkmatters.space/health

# Se um container cair: reinicia só ele e mostra o motivo
docker compose restart app
docker compose logs --tail=50 app
docker inspect --format '{{.State.ExitCode}} {{.State.Error}}' $(docker compose ps -q app)
```

Notas: o `certbot` **não aparece** no `docker compose ps` normal — ele só existe sob o
profile `certs` (ver acima). Os logs do nginx de acesso/erro ficam dentro do container
nginx (`docker compose exec nginx cat /var/log/nginx/error.log`).

## Parâmetros de análise do pipeline (`src/oar/time_domain.py`)

O pipeline roda 5 estágios sobre uma sequência de frames da mesma região do céu:
busca no MAST → alinhamento WCS → subtração (referência mediana, OIS) → detecção
na diferença → veto de ruído (raios cósmicos/hot pixels) → ligação em tracklets
com classificação (`fixed_brightening`, `linear_mover`, `accelerating_mover`,
`artifact`). A flag segue a regra do projeto: simulado/provisório com candidatos →
**yellow**; verde = nada suspeito; vermelho só com dado real validado.

Ajustáveis via API (`POST /api/analyze/simulated` aplica todos; `POST /api/analyze`
usa os padrões internos 8.0σ / 0.11″/px e ecoa os valores em `parameters`):

| Parâmetro | Padrão | Efeito |
|---|---|---|
| `seed` | 2407 | Seed da sequência simulada (determinística; outro seed = outra sequência) |
| `snr_threshold` | 8.0σ | Limiar de detecção na diferença: `mediana + snr_threshold × MADσ`. Maior → menos detecções/ruído, mas pode perder fontes fracas |
| `pixel_scale_arcsec` | 0.11 | Escala de placa (″/pixel, Roman WFI ≈ 0.11) — converte velocidades para ″/dia no payload |
| `live` | false | Se true, consulta **metadados** reais no MAST antes dos estágios de pixel (nunca baixa pixels em silêncio) |
| `ra_deg` / `dec_deg` | 266.4 / −29.0 | Centro do cone de busca no MAST |
| `mast_radius_arcmin` | 28.0 | Raio do cone (máx. 30 arcmin, limite do MAST; acima disso → HTTP 422) |

Exemplo medido (seed 2407): com `snr_threshold=8.0` → `raw=383, kept=19, candidates=3`
(TD-001 fixo, TD-002 acelerando, TD-003 linear). Com `snr_threshold=20.0` → menos
ruído bruto (`raw=130`) mas a ligação muda (`candidates=4`, mais artefatos) — ou seja,
o limiar muda o resultado de forma não trivial e deve ser escolhido por região/ruído,
não "no escuro". Com `pixel_scale_arcsec=0.22`, as velocidades em ″/dia dobram
(ex.: TD-003 linear de (−1.14, 3.55) ″/dia) sem mudar a classificação.

Parâmetros internos (só no código, de propósito): `max_link_px=25` (distância máxima
para ligar detecções em tracklet) e os limiares dos vetos/classificação em
`filter_noise`/`link_tracklets`. Para sequências reais (FITS), os estágios de pixel
usam os mesmos defaults até existir download explícito de pixels do MAST.

## Webhook de alerta para falhas do pipeline

Configure por ambiente (nunca por payload do cliente) e reinicie o serviço `app`:

```bash
# .env (mesmo arquivo dos segredos) ou export no shell antes do compose up:
ALERT_WEBHOOK_URL=https://discord.com/api/webhooks/<id>/<token>   # ou Slack/genérico
ALERT_ON=error,flag_red            # padrão; opções: error, flag_red, flag_yellow, flag_green, info
docker compose up -d app
```

Eventos: `error` (exceção do pipeline → HTTP 500 com o motivo), `flag_red` /
`flag_yellow` / `flag_green` (flag do relatório de cada execução) e `info` (testes).
O corpo é JSON genérico com `content` (Discord) e `text` (Slack) já preenchidos,
mais `event`, `level`, `service`, `pipeline_version`, `timestamp_utc` e o detalhe.
Timeout de 5 s: se o destino falhar, a resposta da API continua normal e o campo
`alert` do payload registra `sent:false` + o erro — alerta nunca derruba análise.
Sem `ALERT_WEBHOOK_URL`, nenhum POST sai (explícito em `GET /api/status`:
`alert_webhook_configured: false`).

Testar (retorna `sent:true` + status do destino quando configurado):

```bash
curl -s -X POST https://thedarkmatters.space/api/alerts/test
curl -s https://thedarkmatters.space/api/status | python3 -m json.tool | grep -A2 alert
```

Verificado localmente com um receptor HTTP real: `POST /api/alerts/test` e uma
análise com flag yellow dispararam POSTs capturados com `event`, `level`,
`timestamp_utc` e o texto corretos; sem configuração, `sent:false` com
`reason:"disabled_or_not_configured"` e a API seguindo normal.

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

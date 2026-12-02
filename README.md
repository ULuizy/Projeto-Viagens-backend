# TripRoteiro — Backend (`travel-backend`)

API REST do planejador de viagens, um **monólito modular Django** com DRF, PostgreSQL, Redis, Celery e
OpenAPI/Swagger. A interface fica no projeto separado [`travel-frontend`](../travel-frontend) (Nuxt).

> **Situação dos dados:** sem credenciais, as pesquisas usam **provedores de demonstração** (dados fictícios,
> `data_kind: "demo"`, sem link de compra, sinalizados na API e na interface). Cada integração real ativada
> (OpenStreetMap, Google Places, SerpApi) substitui a demonstração do seu serviço. Rotas, fotos, cotas
> e termos dos fornecedores: [Integrações](#integrações-e-provedores).

## Tecnologias

Python 3.12+ (testado com 3.13/3.14) · Django 6.1 · DRF 3.18 · SimpleJWT · drf-spectacular · django-cors-headers ·
PostgreSQL 17 · Redis 7 · Celery 5.7 · Gunicorn. As versões estão fixadas em `requirements.txt`.

## Executar com Docker (recomendado)

```bash
cp .env.example .env     # defina DJANGO_SECRET_KEY e POSTGRES_PASSWORD
docker compose up --build
```

O Compose sobe quatro serviços:

| Serviço | Função |
|---|---|
| `api` | Django em `http://localhost:8010`; roda as migrations ao subir |
| `worker` | Celery, que executa as pesquisas |
| `db` | PostgreSQL |
| `redis` | Cache e broker do Celery |

Comandos úteis:

```bash
docker compose exec api python manage.py createsuperuser
docker compose exec api python manage.py test
docker compose exec api python manage.py makemigrations
```

## Executar sem Docker (desenvolvimento)

```bash
python -m venv .venv
.venv\Scripts\activate            # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

No `.env` local, deixe `POSTGRES_DB=` vazio para usar SQLite e `REDIS_URL=` vazio para que as pesquisas rodem de
forma síncrona, com cache em memória. Não é preciso instalar Redis nem PostgreSQL para desenvolver. Com eles
instalados, preencha as variáveis e rode também o worker:

```bash
python manage.py migrate
python manage.py runserver 8010                  # API em http://localhost:8010
celery -A config worker --loglevel=info          # apenas se REDIS_URL estiver definido
```

**Redis no Windows sem Docker (WSL):** `wsl -u root -- apt-get install -y redis-server` e
`wsl -u root -- systemctl enable --now redis-server`; depois use `REDIS_URL=redis://127.0.0.1:6379/0`. O worker do
Celery no Windows precisa do pool `solo`: `celery -A config worker --pool=solo --loglevel=info`. Com `REDIS_URL`
definido, a pesquisa só termina se o worker estiver rodando.

`manage.py` usa `config.settings.local`. Em produção, use `DJANGO_SETTINGS_MODULE=config.settings.production`,
que é o padrão do `wsgi.py` e da imagem Docker com Gunicorn. Esse modo exige `DJANGO_SECRET_KEY`, PostgreSQL e Redis.

## Testes

```bash
python manage.py test
```

Os testes cobrem autenticação (cookie, rotação e revogação do refresh, origem), permissões entre usuários, cálculos
financeiros (unidade de preço, valores desconhecidos, orçamento), geração e edição de roteiros, deslocamento
estimado, adaptadores (erros definitivos e transitórios, retries, cache, links inseguros), a tarefa Celery
(idempotência e tempo limite) e o fluxo principal pela API. APIs externas são sempre simuladas.

## Documentação da API

- Swagger UI: `http://localhost:8010/api/v1/docs/`
- Schema OpenAPI: `http://localhost:8010/api/v1/schema/`. Uma cópia fica em `openapi.yaml`; regenere com
  `python manage.py spectacular --file openapi.yaml --validate`.

O frontend gera os tipos TypeScript a partir desse schema, então mudanças no contrato devem ser refletidas lá
(`npm run generate:types`).

| Método | Endpoint | Descrição |
|---|---|---|
| POST | `/api/v1/auth/register/` | Cadastro; devolve `access` e define o cookie de refresh |
| POST | `/api/v1/auth/login/` | Login; devolve `access` e define o cookie de refresh |
| POST | `/api/v1/auth/refresh/` | Renova o `access` usando o cookie (com rotação) |
| POST | `/api/v1/auth/logout/` | Revoga o refresh e apaga o cookie |
| GET/DELETE | `/api/v1/auth/me/` | Dados do usuário / exclusão da conta e dos dados (LGPD) |
| POST/PUT/DELETE | `/api/v1/auth/me/avatar/` | Enviar (multipart, campo `file`) ou remover a foto de perfil; devolve o usuário com `avatar` (3 tamanhos) |
| GET/POST | `/api/v1/trips/` | Listar (paginado) / criar viagens |
| GET/PUT/PATCH/DELETE | `/api/v1/trips/{id}/` | Detalhar / editar / excluir |
| POST | `/api/v1/trips/{id}/search/` | Iniciar pesquisa → **202** com o `SearchJob` |
| GET | `/api/v1/trips/{id}/search/` | Última pesquisa da viagem |
| GET | `/api/v1/search/{id}/` | Status, provedores, contagem por categoria (resultados parciais) |
| GET | `/api/v1/search/{id}/offers/?category=…` | Comparar ofertas: `sort` (`best_value`, `price`, `-rating`, `duration`, `departure`), `kind`, `direction`, `max_price`, `min_rating` |
| GET/POST | `/api/v1/trips/{id}/itineraries/` | Listar / criar roteiro (`generate: true` = automático) |
| GET/PATCH/DELETE | `/api/v1/itineraries/{id}/` | Roteiro com dias, itens, `summary` e `alerts` / renomear / excluir |
| POST | `/api/v1/itineraries/{id}/items/` | Adicionar oferta a um dia |
| POST | `/api/v1/itineraries/{id}/ai-suggestions/` | Sugestões da IA (OpenAI) para personalizar o roteiro (`message` opcional). **Não altera o roteiro.** 503 sem `OPENAI_API_KEY`, 502 se a OpenAI falhar; limite `ai` (10/hora por usuário) |
| PATCH/DELETE | `/api/v1/itinerary-items/{id}/` | Editar (dia, horários, quantidade, notas) / remover |
| GET/POST | `/api/v1/favorites/` | Favoritos do usuário / favoritar oferta (`{"offer": id}`, idempotente) |
| GET | `/api/v1/favorites/ids/` | IDs das ofertas favoritadas (corações na interface) |
| DELETE | `/api/v1/favorites/{offer_id}/` | Desfavoritar |
| GET | `/api/v1/routes/` | Distância e tempo entre dois pontos (`mode=drive\|walk`; `estimated` = estimativa) |
| GET | `/api/v1/offers/{id}/photo/?t=…` | Redireciona à foto do fornecedor (link assinado, público e limitado) |
| GET | `/api/v1/notifications/` | Notificações recentes e contagem de não lidas (ex.: pesquisa concluída) |
| POST | `/api/v1/notifications/read/` | Marcar todas como lidas |
| POST | `/api/v1/itinerary-items/{id}/move/` | Reordenar (`up`/`down`) |

**Erros** seguem sempre o formato `{"code": "...", "message": "...", "fields": {"campo": ["mensagem"]}}`.

### Autenticação

- **Access token** JWT de 10 minutos (`JWT_ACCESS_MINUTES`), enviado em `Authorization: Bearer`. O frontend o
  guarda só em memória.
- **Refresh token** de 7 dias, em cookie `HttpOnly`, `SameSite=Lax`, `Secure` em produção, restrito a
  `/api/v1/auth/`. É rotacionado a cada uso, e o anterior vai para a blacklist.
- **Proteção contra CSRF:** a API não usa sessão nem cookie para autenticar, só o header. Nas rotas que leem o
  cookie (refresh e logout), além do `SameSite`, o backend recusa origens fora de `CORS_ALLOWED_ORIGINS`.
- O frontend e a API devem ficar no mesmo *site* (ex.: `app.dominio.com.br` e `api.dominio.com.br`). Em
  desenvolvimento, `localhost:3010` e `localhost:8010` atendem a esse requisito.
- **App Android/iOS (Capacitor):** com o header `X-Client-Platform: native`, login, cadastro e renovação devolvem o
  `refresh` no corpo, sem cookie. A renovação e o logout recebem `{"refresh": "..."}`. O app guarda o token no
  Keychain/Keystore. A rotação e a revogação são as mesmas da web. `CORS_ALLOWED_ORIGINS` deve incluir
  `https://localhost` (Android) e `capacitor://localhost` (iOS), que já estão no padrão.

## Arquitetura

```text
config/
  settings/{base,local,production}.py   Configuração por ambiente (variáveis de ambiente)
  celery.py, urls.py                     Celery e rotas /api/v1/ + Swagger
common/                                  Somente o que é compartilhado: env, erros, paginação, base de testes
apps/
  accounts/      Usuário, JWT e cookie de refresh (services.py), exclusão de conta
  trips/         Viagem, preferências e orçamento
  search/
    models.py            SearchJob (estado da pesquisa) e Offer (oferta padronizada)
    providers/           base.py (contrato), registry.py, um pacote por categoria:
                         flights/ buses/ accommodations/ restaurants/ attractions/
    services/            search_jobs.py (execução, retries, resultados parciais), cache.py, offers.py
    selectors.py         Comparação, filtros, ordenação e destaques
    pricing.py           Custo por unidade de preço (diária × noites, por pessoa × viajantes)
    tasks.py             Tarefa Celery run_search_job
  itineraries/
    services/            generation.py (regras), editing.py, costs.py, alerts.py, travel.py
  favorites/     Ofertas salvas pelo usuário (preservadas em novas pesquisas)
  notifications/ Avisos do app (sino), criados quando uma pesquisa termina
```

Views e serializers apenas validam e delegam para `services/` e `selectors.py`.

### Pesquisa assíncrona

1. `POST /trips/{id}/search/` cria o `SearchJob` no PostgreSQL e agenda `run_search_job` após o commit.
2. O worker consulta cada provedor aplicável, isoladamente. Falhas transitórias (`TemporaryProviderError`, timeout)
   são repetidas até `SEARCH_PROVIDER_MAX_ATTEMPTS` vezes, com backoff exponencial. Falhas definitivas
   (`ProviderError`) não são repetidas.
3. Os resultados de cada provedor são gravados assim que chegam, então o polling já mostra **resultados parciais**.
   O status final é `completed`, `partial` (algum provedor falhou) ou `failed`.
4. A tarefa é **idempotente**: pesquisas finalizadas não são reprocessadas, e reexecuções substituem as ofertas do
   provedor sem duplicar. Há tempo limite (`CELERY_TASK_SOFT_TIME_LIMIT`) e retry com backoff para erros de banco.
5. **Cache Redis** por provedor, com TTL de `SEARCH_CACHE_TTL` segundos. A chave considera rota, datas, viajantes,
   preferências e categorias, nunca dados do usuário. A data original da consulta é preservada, e ofertas mais
   antigas que `SEARCH_STALE_AFTER_HOURS` saem marcadas com `is_stale`.

O PostgreSQL é a fonte de verdade. O Redis guarda apenas cache e a fila.

### Regras de preço e custos

- `DecimalField` para dinheiro. Cada oferta guarda moeda, unidade (`per_person`, `per_night`, `per_stay`,
  `per_group`), fonte, data da consulta, link, foto do fornecedor (`image_url`, só HTTPS) e tipo de dado
  (`real`, `estimate` ou `demo`).
- O custo estimado da viagem segue a unidade do preço. Por exemplo, a diária é multiplicada pelas noites e nunca é
  tratada como total.
- **Valores desconhecidos não viram zero:** ficam fora do total, são contados em `unknown_items`, e
  `is_complete=false` mais um alerta deixam isso visível.
- Ofertas usadas em roteiros não são apagadas por novas pesquisas (`on_delete=RESTRICT`). Isso preserva a fonte,
  o preço e a data da oferta selecionada.

### Destaques (critérios transparentes)

Calculados entre os resultados da pesquisa (por trecho, no transporte):

- `cheapest`: menor custo estimado.
- `best_value`: menor custo entre as opções com avaliação ≥ 4,0.
- `fastest`: menor duração.

Os critérios são devolvidos em `highlight_criteria`. Não prometemos o menor preço do mercado.

### Roteiro automático (regras, sem IA)

O gerador escolhe a ida e a volta mais baratas conforme a preferência de transporte. A hospedagem é a de melhor
avaliação que caiba em metade do orçamento restante. O saldo é dividido entre os dias, e cada dia recebe atração →
almoço → atração → jantar, com prioridade para os interesses do usuário. O gerador respeita a chegada, a partida,
o horário de funcionamento e o **deslocamento estimado** entre locais (`travel.py`: distância em linha reta a
20 km/h + 10 min; 30 min quando faltam coordenadas). Os alertas indicam conflitos de horário, deslocamento
insuficiente, itens fora do horário, itens sem preço ou estimados, dados de demonstração e preços antigos.

## Integrações e provedores

Cada fornecedor é um **provedor independente** em `apps/search/providers/<categoria>/<fornecedor>.py`, registrado
com um apelido em `providers/catalog.py` e ligado/desligado em `SEARCH_PROVIDERS` (lista no `.env`). Trocar ou
remover um fornecedor não altera views, serviços nem o frontend: todos devolvem o mesmo `OfferData`.

### Como a pesquisa escolhe as fontes

- Provedor real **sem credenciais é ignorado** (não aparece como erro).
- Provedor de **demonstração só roda para os serviços (`flight`, `bus`, `accommodation`, `restaurant`,
  `attraction`) que nenhum provedor real ativo cobre**. Ao ativar uma integração, os dados fictícios daquele
  serviço somem sozinhos; nunca se misturam com dados reais.
- Cada oferta traz `provider_label` (fonte), `retrieved_at` (data da consulta) e `data_kind`:
  `real` (dado do fornecedor), `estimate` (faixa de preço ou preço em cache da fonte) ou `demo` (fictício).
  Preço desconhecido fica `null`; nunca é inventado nem tratado como zero.
- `GET /api/v1/search/{id}/` informa, por fonte, `ok`/`error`/`skipped`, a contagem e se veio do cache.
  Se uma fonte falha, as demais continuam (status `partial`).

### Fornecedores

| Categoria | Provedor (apelido) | Situação | Credenciais (`.env`) |
|---|---|---|---|
| Restaurantes / atrações / hospedagem | Google Places API (New) (`google_places_*`) | **Integrado** | `GOOGLE_MAPS_API_KEY`, `GOOGLE_PLACES_TIER` |
| Restaurantes / atrações / hospedagem | **Nominatim** (`nominatim_*`): busca grátis, sem cartão; **reserva do Google** | **Integrado, ligado por padrão** (sem nota, preço nem foto na maioria) | `OSM_CONTACT` |
| Restaurantes / atrações / hospedagem | OpenStreetMap: Overpass (`osm_*`) | **Integrado, desligado por padrão** (o Overpass público recusa uso automatizado; veja *Overpass próprio*) | `OSM_CONTACT`, `OVERPASS_URL` |
| Passagens aéreas | SerpApi (`serpapi_flights`): resultados do Google Flights | **Integrado** para comparação de voos disponíveis; compra externa quando houver link | `SERPAPI_API_KEY` |
| Hospedagem | SerpApi (`serpapi_hotels`): Google Hotels, com diária por site de reservas | **Integrado**; substitui o Google Places de hospedagens (sem preço) quando ativo | `SERPAPI_API_KEY` |
| Hospedagem (afiliados) | Hoteis.com, Expedia Group Travel Creator Program (`apps/affiliates`) | **Integrado** ("Reservar/Consultar na Hoteis.com"); precisa do seu modelo de link ou de links cadastrados | `AFFILIATE_PARTNERS`, `HOTEIS_COM_LINK_TEMPLATE` |
| Hospedagem | Booking.com Demand API (`booking_accommodations`) | Estrutura pronta, **pendente de contrato** | `BOOKING_API_KEY`, `BOOKING_AFFILIATE_ID` |
| Ônibus | Busbud (`busbud_buses`) | Estrutura pronta, **pendente de acesso de parceiro** | `BUSBUD_TOKEN` |
| Ônibus | ClickBus (`clickbus_buses`) | Estrutura pronta, **pendente de acesso comercial** | `CLICKBUS_API_KEY` |
| Ônibus | Buson (`buson_buses`) | Estrutura pronta, **pendente de acesso comercial** | `BUSON_API_KEY` |
| Rotas e deslocamentos | Google Routes API (`google_routes`) | **Integrado** | `GOOGLE_MAPS_API_KEY` |
| Geocodificação (endereço → coordenadas) | Google Geocoding API (`google_geocoding`); sem chave, usa o Nominatim | **Integrado** (opcional; `GEOCODING_PROVIDER` escolhe) | `GOOGLE_MAPS_API_KEY` |
| Fotos de lugares | Google Places Photos (`google_places_photos`) | **Integrado** (cota própria) | `GOOGLE_MAPS_API_KEY` |
| Mapa interativo | Google Maps JavaScript API (no **frontend**) | **Integrado**; sem chave, o front usa Leaflet/OpenStreetMap | `NUXT_PUBLIC_GOOGLE_MAPS_KEY` (frontend) |
| Roteiro personalizado com IA | OpenAI API (`openai`), Chat Completions | **Integrado** (sugestões; nada é alterado sozinho) | `OPENAI_API_KEY`, `OPENAI_MODEL` |
| Rotas e deslocamentos | OSRM sobre OpenStreetMap (`osrm`) | **Integrado** | `OSRM_URL` |

Os provedores "pendentes" não fazem nenhuma chamada: ainda não há documentação pública nem acesso, e não inventamos
endpoints. Se a credencial for preenchida antes da implementação, a pesquisa mostra a falha daquela fonte com uma
mensagem clara e as outras seguem.

### Como ativar cada um

1. **Google (Places + Routes), o caminho para dados reais agora:** siga o *Guia de teste do Google Places* abaixo.
2. **OpenStreetMap (preparado, desligado):** veja *Overpass próprio* abaixo. Hoje não é usado.
3. **SerpApi:** crie uma conta e configure `SERPAPI_API_KEY` no `.env` do backend.
4. Reinicie a API e o worker (`docker compose up -d`) e pesquise uma viagem. Acompanhe no admin
   (`/admin/` → Search → **Estado das APIs**), descrito abaixo.

Em `.env` use apelidos para ligar/desligar fornecedores: `SEARCH_PROVIDERS=google_places_restaurants,demo_flights,...`.

### Guia de teste do Google Places

O perfil padrão é `PROVIDER_PROFILE=test`: limites **baixos** (30 buscas/dia, 30 fotos/dia, 30 rotas/dia), pensados para
ficar dentro das cotas gratuitas mensais (30 × 30 = 900 por tipo; confirme a cota vigente na
[página de preços](https://developers.google.com/maps/billing-and-pricing/pricing)). Cada pesquisa de viagem usa 3 buscas
de lugares (restaurantes, atrações e hospedagens) e cada foto exibida usa 1 consulta de foto, com cota própria.

1. No [Google Cloud](https://console.cloud.google.com), crie um projeto e **ative o faturamento** (o Google exige cartão,
   mesmo dentro da cota gratuita).
2. Em *APIs e serviços → Biblioteca*, ative **Places API (New)** e, se for usar rotas, **Routes API**. Para a
   geocodificação pelo Google, ative também a **Geocoding API**; para o mapa interativo do frontend, a **Maps JavaScript API**
   (veja *Google Maps no mapa do roteiro* abaixo).
3. Em *Faturamento → Orçamentos e alertas*, crie um **orçamento baixo com alertas por e-mail** (ex.: R$ 20). Em
   *APIs e serviços → Cotas*, você também pode fixar um teto diário de requisições por API no próprio Google.
4. Em *Credenciais*, crie uma **chave de API** e restrinja-a à **Places API (New)**, à **Routes API** e à **Geocoding API**. A restrição por
   IP/servidor é obrigatória em produção; no teste local o IP de saída muda, então use só a restrição por API.
5. No `travel-backend/.env`: `GOOGLE_MAPS_API_KEY=<sua chave>` (nunca versione o `.env`). Mantenha `PROVIDER_PROFILE=test`.
6. `docker compose up -d`. No admin (**Search → Estado das APIs**), clique em **Testar conexão** em *Google Places*: usa uma
   busca que pede só o ID (SKU gratuito) e confirma a chave.
7. Pesquise uma viagem. Restaurantes, atrações e hospedagens passam a vir do Google (a demonstração desses serviços some),
   com nota, faixa de preço quando existir, horários, site e foto com crédito. O consumo aparece no mesmo painel.

Ao atingir o limite do dia, a fonte aparece como indisponível ("cota diária atingida") e o custo para. Para mudar, ajuste
`PROVIDER_DAILY_LIMITS` (ex.: `google_places=50,google_places_photos=50`).

### Preparando o Google para produção

Nada de código muda: troque a configuração.

- [ ] `PROVIDER_PROFILE=production` (limites de operação: 300 buscas e 1.500 fotos por dia; ajuste em `PROVIDER_DAILY_LIMITS`).
- [ ] Chave **nova e exclusiva** de produção, restrita por **API** e por **IP do servidor**; guardada no gerenciador de
      segredos/variáveis do host, não em arquivo no repositório. Rotacione a chave de teste.
- [ ] Orçamento e alertas no Google Cloud, e teto diário de cotas por API no console do Google.
- [ ] `GOOGLE_PLACES_TIER`: `enterprise` (nota, faixa de preço, site, horários) ou `pro` (mais barato, sem nota). O padrão
      é `enterprise`.
- [ ] Agendar `python manage.py purge_provider_data` uma vez por dia (o Google limita por 30 dias o que pode ser mantido).
- [ ] Revisar com o jurídico os [termos do Google Places](https://developers.google.com/maps/documentation/places/web-service/policies)
      (atribuição "Google Maps" e crédito das fotos já são exibidos; confirme o formato exigido para a sua tela).
- [ ] Conferir no admin: *Testar conexão* verde, consumo diário e proporção de falhas.

### Overpass próprio (preparado, desligado)

O código do OpenStreetMap (Nominatim + Overpass) está pronto e **desligado**: `osm_*` não está na lista padrão de
`SEARCH_PROVIDERS`, nada é baixado e nenhuma chamada é feita. No admin, essas APIs aparecem como "Desligada". Motivo: o
servidor público do Overpass recusa uso automatizado (HTTP 502), e a própria equipe do OpenStreetMap manda rodar uma
instância própria. Para usar no futuro:

1. Suba uma instância própria do Overpass (ex.: a imagem Docker comunitária [wiktorn/overpass-api](https://github.com/wiktorn/Overpass-API),
   com o extrato do Brasil em [Geofabrik](https://download.geofabrik.de/south-america/brazil.html)). **Atenção:** são alguns
   GB de download e horas de importação inicial; siga a documentação da imagem, que não foi testada aqui.
2. Defina `OVERPASS_URL=http://<seu-servidor>/api/interpreter` (aceita vários, separados por vírgula) e `OSM_CONTACT`.
3. Inclua `osm_restaurants,osm_attractions,osm_accommodations` em `SEARCH_PROVIDERS`, reinicie, use *Testar conexão* nas
   linhas do OpenStreetMap e pesquise uma viagem.

Se o Google e o OSM estiverem ligados ao mesmo tempo, os dois aparecem como fontes e as ofertas se somam por fornecedor
(cada oferta mostra a sua fonte).

### Estado das APIs no admin

`/admin/` → Search → **Estado das APIs** (só para staff) mostra, por API: se está **funcionando, instável, com falha,
sem credenciais, desligada, com cota esgotada ou pendente de integração**; quais variáveis de credencial estão
definidas (nunca o valor); consumo do dia contra o limite; chamadas ok/com falha nas últimas 24 h; a última chamada
(operação, HTTP, duração) e o último erro. É calculado só pela configuração e pelo log (`ProviderCall`), então abrir a
página **não gasta cota**.

O botão **Testar conexão** (por linha) faz **uma única chamada mínima** e mostra o resultado no topo da página; fica no
log como operação `ping` e conta na cota diária. Chamadas escolhidas para custar o mínimo: Google Places com máscara só de
IDs (SKU gratuito), SerpApi consultando a conta, Overpass com uma
consulta vazia, Nominatim/OSRM/Google Routes com 1 consulta simples. Limite de 1 teste por API a cada 10 s. APIs pendentes
de contrato não têm teste (nenhuma chamada). Mensagens nunca incluem credenciais. O log completo fica em *Chamadas a fornecedores*. Um estado "Funcionando" significa que a
última chamada real deu certo; uma API recém-configurada aparece como "sem chamadas" até a primeira pesquisa.

### Controle de custos e segurança

- **Chaves só no backend**, lidas de variáveis de ambiente; o frontend nunca as recebe. Fotos do Google chegam por
  link assinado e temporário (veja abaixo), sem expor a chave.
- **Cliente HTTP único** (`services/http.py`): timeout, tentativas limitadas com backoff e `Retry-After`, tradução
  de HTTP 401/403 (credencial), 429/5xx (temporário) e JSON inválido, sem vazar credenciais em mensagens ou logs.
- **Cota diária por fornecedor** (`PROVIDER_DAILY_LIMITS`; o padrão vem do `PROVIDER_PROFILE`: `test` = 30/dia nas APIs do
  Google e valores baixos nas demais; `production` = `google_places=300,google_places_photos=1500,google_routes=300,
  serpapi=200`) e intervalo mínimo entre chamadas (Nominatim: 1/s para todo o app). Estourou a cota, a fonte
  é informada como indisponível e o custo para.
- **Log de consumo** (`ProviderCall`): fornecedor, operação, status HTTP, duração e erro; nunca URL com
  parâmetros, cabeçalhos nem dados do usuário.
- **Cache só quando permitido** (`cache_ttl` por provedor): Google = sem cache;
  OSM 24 h; geocodificação 30 dias. Pesquisas idênticas dentro do TTL não repetem chamadas.
- Limites de uso da API pública: busca 20/min, fotos 120/min, rotas 60/min, assistente de IA 10/hora por usuário.

### Termos dos fornecedores que o código respeita

- **Google Places:** só o `place_id` pode ser guardado sem limite; o restante do conteúdo não é cacheado. As ofertas
  ficam no banco só por conta do histórico do usuário: rode **`python manage.py purge_provider_data`** (agende uma
  vez por dia) para apagar ofertas do Google com mais de 30 dias e anonimizar (sem coordenadas e foto) as que estão
  em roteiros ou favoritos. A atribuição do autor da foto é guardada e exibida. **Valide estes termos com o
  jurídico antes de publicar**, pois mudam com o tempo.
- **Nominatim:** 1 requisição/s para o app todo, User-Agent identificado e **proibido autocompletar** ao digitar;
  por isso o destino só é geocodificado ao pesquisar e fica em cache por 30 dias.
- **OpenStreetMap:** dados © colaboradores, licença ODbL; a fonte é exibida na oferta.
- **Google Geocoding e Maps JavaScript:** coordenadas ficam em cache por no máximo 30 dias (limite dos termos do Google); o mapa
  exibe a atribuição do Google automaticamente. A chave do mapa é de navegador, separada da do servidor.
- **OpenAI:** só dados do roteiro e da viagem são enviados, sem identificação do usuário. Confirme a política de retenção e
  de uso de dados da sua conta OpenAI antes de publicar.

### Fotos (galeria de 1 a 3 por lugar)

Cada oferta tem `images`: lista de fotos (`url`, `credit`, `credit_url`) em ordem de exibição; `image_url` é só o atalho da
primeira. O máximo por lugar é `PLACE_PHOTOS_MAX` (padrão 3). Fontes, da mais completa à gratuita:

- **Google Places:** até 3 fotos por lugar, para todos os tipos (restaurantes, hotéis, atrações). A oferta guarda só as
  referências; a API devolve links assinados e temporários (`/api/v1/offers/{id}/photo/?t=…&i=<índice>`) e o backend
  redireciona para a imagem do Google quando ela é vista (carregamento preguiçoso: só fotos exibidas custam uma consulta,
  com cota própria `google_places_photos`). Larguras limitadas a 320/640/960 px. Reduza `PLACE_PHOTOS_MAX=1` para gastar menos.
- **Wikimedia Commons (grátis, sem chave), para lugares do OpenStreetMap/Nominatim**, do mais ao menos preciso: (1) a foto
  da tag `wikimedia_commons`/`image` do próprio lugar; (2) a categoria do Commons do lugar; (3) só para **atrações**,
  arquivos geolocalizados a até 60 m **cujo título cita o nome do lugar**. Sem citar o nome, a foto é descartada (melhor
  nenhuma foto do que a de outro lugar). Limites: `WIKIMEDIA_LOOKUPS_PER_SEARCH` (padrão 20 lugares por pesquisa, 1 chamada
  cada), cache de 7 dias por lugar, cota diária própria e `WIKIMEDIA_PHOTOS=False` desliga.
- **Limite real do que é grátis:** restaurantes e hospedagens quase nunca têm foto no OpenStreetMap/Commons; só o Google
  cobre todos. Sem foto, o frontend mostra a ilustração e o selo "Imagem ilustrativa".
- Toda foto traz o crédito (autor e licença no Commons; autor no Google), exibido na galeria.

### Geocodificação (Google Geocoding API ou Nominatim)

`services/geocoding.geocode()` converte o nome do destino em coordenadas. Com `GOOGLE_MAPS_API_KEY` usa a **Google Geocoding
API** (`google_geocoding`, restrita ao Brasil, em português); sem chave, o **Nominatim**. `GEOCODING_PROVIDER=google|nominatim`
força um deles. Passa por `services/http.py` (timeout, retry, cota `google_geocoding` em `PROVIDER_DAILY_LIMITS` e log em
`ProviderCall`) e o resultado fica em cache por 30 dias, o máximo que os termos do Google permitem para coordenadas.
A Geocoding API é opcional: hoje só os provedores OpenStreetMap precisam das coordenadas do destino.

### Google Maps no mapa do roteiro (Maps JavaScript API)

O mapa roda no navegador, então usa uma chave **separada**, de navegador (pública por natureza), definida no **frontend**
em `NUXT_PUBLIC_GOOGLE_MAPS_KEY`. Nunca reutilize a chave do servidor (`GOOGLE_MAPS_API_KEY`) ali. No Google Cloud, crie
uma segunda chave, restrinja-a por **referenciador HTTP** (o domínio do app) e só à **Maps JavaScript API**. Sem a chave,
ou se o Google a recusar, o mapa usa Leaflet com OpenStreetMap automaticamente. Detalhes no README do frontend.

### Roteiro personalizado com IA (OpenAI)

`POST /api/v1/itineraries/{id}/ai-suggestions/` pede à OpenAI **sugestões** para o roteiro (reordenar, horários,
orçamento, ideias novas e dicas). Regras de segurança do código (`apps/itineraries/services/ai.py`):

- **Só sugere, nunca altera**: o usuário aplica o que quiser pelas telas de edição (confirmação explícita).
- A chave (`OPENAI_API_KEY`) fica só no backend; a chamada passa por `services/http.py` (timeout, retry, cota diária
  `openai` em `PROVIDER_DAILY_LIMITS` e log de consumo em `ProviderCall`) e por um limite próprio de **10/hora por usuário**.
- Vai para a OpenAI só o roteiro e a viagem (destino, datas, viajantes, orçamento, interesses, itens). **Nada que
  identifique o usuário** (nome, e-mail, conta). Textos de fornecedores e do usuário são limpos, limitados e tratados
  como dados (defesa contra injeção de prompt).
- O modelo é instruído a **não inventar** preços, horários, avaliações nem lugares; preço desconhecido continua
  desconhecido. A resposta é validada (tipos, tamanhos, dia e item existentes) e o que não passa é descartado.
- Sem `OPENAI_API_KEY` o endpoint responde **503** (`ai_unavailable`); falha da OpenAI vira **502** (`ai_failed`).
- `OPENAI_MODEL` (padrão `gpt-4o-mini`) e `OPENAI_TIMEOUT` podem ser trocados no `.env` sem mexer no código.
  Confira preço e modelos atuais em [platform.openai.com](https://platform.openai.com/docs/models).

Para ativar: `OPENAI_API_KEY=<sua chave>` no `.env`, reinicie a API e use **Testar conexão** em *OpenAI* no admin
(lista os modelos, sem gastar tokens).

### Rotas e deslocamentos

`GET /api/v1/routes/?origin_lat=&origin_lng=&destination_lat=&destination_lng=&mode=drive|walk` devolve distância e
tempo (`estimated: true` quando nenhum provedor de rota está ativo: estimativa em linha reta com fator de desvio).
`ROUTING_PROVIDERS` define a ordem (`google_routes,osrm`). Com `ITINERARY_ROUTING=true`, o roteiro automático usa
rotas reais entre atividades (com cota, cache e fallback); o padrão é desligado, para não gastar cota.

### Afiliados e monetização

Para hospedagens, veja *Afiliados (Hoteis.com e outros parceiros)*. Para provedores de API, o ponto único é `BaseProvider.affiliate_url()` + `affiliate = True`: o provedor acrescenta o identificador de
parceiro e a API marca a oferta com `is_affiliate`, que o frontend exibe como "link de parceiro". Nenhum provedor
ativo usa afiliado hoje (os de ônibus e a Booking, quando integrados, usarão). Comissões e relatórios virão com os contratos.

### Serviços reutilizáveis (assistente de IA)

`services/search_jobs.fetch_items(provider, query, categories)` consulta um provedor (cache, retry, cota e log) **sem
gravar nada e sem depender de viagem/`SearchJob`**; `services/routing.get_route()` calcula rotas; `compare_offers`,
`start_search` e os serviços de roteiro já são funções de serviço. O assistente de IA atual (`services/ai.py`) só sugere;
se um dia ele passar a alterar roteiros, deve chamar essas funções e pedir confirmação antes. O chat livre e o Stripe
continuam **não implementados**.

### Como adicionar um novo fornecedor

1. Verifique acesso oficial, custos, limites, licença e **termos de armazenamento/cache**.
2. Crie `providers/<categoria>/<fornecedor>.py` com uma subclasse de `HttpProvider`: `name`, `label`, `categories`,
   `services`, `credential_settings`, `cache_ttl`/`retention_days` conforme os termos, e `search()` devolvendo
   `OfferData` (use `self.get_json/post_json`, que aplicam timeout, retry, cota e log).
3. Registre o apelido em `providers/catalog.py`, as credenciais em `config/settings/base.py` e `.env.example`.
4. Inclua o apelido em `SEARCH_PROVIDERS`; o provedor de demonstração da categoria sai de cena sozinho.
5. Teste com respostas simuladas (modelo: `apps/search/tests/test_providers.py`); nunca chame a rede nos testes.

### Custos previstos e onde obter acesso

| Fornecedor | Custo (verifique a página, os preços mudam) | Acesso |
|---|---|---|
| OpenStreetMap | Grátis, uso leve nos servidores públicos | [Política do Nominatim](https://operations.osmfoundation.org/policies/nominatim/) · [Overpass](https://wiki.openstreetmap.org/wiki/Overpass_API) |
| OpenAI | Cobrança por tokens, conforme o modelo escolhido | [Preços](https://openai.com/api/pricing/) · [Chat Completions](https://platform.openai.com/docs/api-reference/chat/create) |
| Google Places (New), Routes, Geocoding e Maps JavaScript | Cobrança por consulta e por SKU, com franquia gratuita mensal por SKU (Text Search Pro e Enterprise ≈ US$ 25–35 por mil acima da franquia) | [Preços](https://developers.google.com/maps/billing-and-pricing/pricing) · [Places](https://developers.google.com/maps/documentation/places/web-service) · [Routes](https://developers.google.com/maps/documentation/routes) · [Políticas](https://developers.google.com/maps/documentation/places/web-service/policies) |
| SerpApi | Consultas sujeitas ao plano e à cota contratados | [Google Flights API](https://serpapi.com/google-flights-api) · [Preços](https://serpapi.com/pricing) |
| Booking.com Demand API | Parceria comercial (comissão), sob contrato | [Pré-requisitos](https://developers.booking.com/demand/docs/getting-started/prerequisites) |
| Busbud | Programa de parceiros | [Parceria](https://www.busbud.com/en/distribution) |
| ClickBus | Contato comercial | [clickbus.com.br](https://www.clickbus.com.br) |
| Buson | Contato comercial | [Seja um parceiro](https://www.buson.com.br/seja-um-parceiro) |

## Passagens aéreas (SerpApi)

O provedor `serpapi_flights` consulta o Google Flights pela SerpApi e reúne as opções de todas as companhias retornadas para a rota e as datas pesquisadas, sem filtrar por empresa. Configure `SERPAPI_API_KEY` no `.env`, mantenha `serpapi_flights` em `SEARCH_PROVIDERS` e reinicie a API e o worker. A ida e a volta são pesquisadas separadamente, para um adulto; o total para mais viajantes é estimado e deve ser confirmado para todo o grupo no fornecedor. A disponibilidade depende da rota, data e resultados retornados pelo Google Flights.

A SerpApi não emite passagens. Quando disponível, o link abre a pesquisa geral no Google Flights, e não necessariamente a oferta escolhida; preços e disponibilidade devem ser confirmados no fornecedor. Cada pesquisa pode consumir até duas chamadas, uma por trecho; se uma falhar, a fonte de voos é informada como indisponível. O limite diário padrão é de 50 chamadas no perfil de teste e 200 em produção; o cache é de 30 minutos (a SerpApi também não cobra consultas idênticas em até 1 hora). Sem credencial, o provedor de demonstração continua identificado como fictício. Consulte a [documentação da SerpApi](https://serpapi.com/google-flights-api) e os limites do seu plano.

## Hospedagens (SerpApi Google Hotels)

O provedor `serpapi_hotels` faz **uma** chamada por pesquisa ao Google Hotels (primeira página, cerca de 20 propriedades)
com o destino, o check-in/check-out e o número de hóspedes da viagem. Cada oferta traz a menor diária e o menor total da
estadia (por quarto, não por pessoa), avaliação, fotos, comodidades e a diária de cada site de reservas (`deals`, do mais
barato ao mais caro). Ofertas sem preço ficam com preço desconhecido (`null`), nunca zero. Anúncios patrocinados são
ignorados. A resposta de busca não traz o link de cada site: eles só vêm na consulta de detalhes, que custa outra chamada,
então os botões de reserva são montados pelo módulo de afiliados. Quando o Google Hotels está ativo, o Google Places deixa
de listar hospedagens (`replaced_by`), para não duplicar. Se você definiu `SEARCH_PROVIDERS` no `.env`, inclua
`serpapi_hotels`. Os destaques "mais econômica" e "melhor custo-benefício" seguem os critérios da API.

## Afiliados (Hoteis.com e outros parceiros)

O módulo `apps/affiliates` monta os links de reserva dos parceiros, registra os cliques e informa a comissão. Nada é
vendido nem reservado no TripRoteiro: a compra termina no site do parceiro. A parceira principal é a **Hoteis.com**
(Expedia Group), pelo Travel Creator Program (o Expedia.com.br foi descartado porque o Criador de Links rejeita o domínio).

**Restrições dos Termos do programa (Expedia Group Creator & Affiliate Program).** Conclusões da leitura dos Termos pelo responsável
pelo projeto (confira o texto oficial): a seção 3.2 permite links de afiliado em sites e aplicativos próprios, respeitadas as
condições; a 11.3 permite comparar informações de terceiros compiladas sobre bases equivalentes; as **16.2 e 16.2.1 restringem a
modificação de links gerados pelas ferramentas oficiais sem autorização**; e o Schedule 5 exige divulgação clara da relação comercial.
Em consequência:

1. **Links oficiais, sem nenhuma alteração.** Os links gerados no Creator Toolbox são cadastrados no admin (*Links de afiliado*): um por
   destino (ex.: Porto Seguro) e um **geral** (destino em branco), usado como alternativa para os destinos sem link próprio. Eles são
   entregues exatamente como foram gerados: `landingPage`, `camref`, `creativeref` e `adref` nunca são modificados. Datas, hóspedes e
   hospedagem não seguem (o botão diz "Consultar"). O cadastro vale em até 1 minuto (cache). Sem link para o destino e sem link geral,
   o botão não aparece.
2. **Geração dinâmica desativada (trava `AFFILIATE_DYNAMIC_LINKS=False`).** O código para preencher um link-modelo com destino, datas e
   hóspedes (`HOTEIS_COM_LINK_TEMPLATE` e `HOTEIS_COM_LANDING_TEMPLATE`, marcadores `{destination}`, `{city}`, `{check_in}`,
   `{check_out}`, `{guests}`, `{hotel_name}`, `{nights}`; `{landing}` codificado duas vezes) continua no projeto, mas **fica
   ignorado enquanto a trava estiver desligada**. Só ligue com **autorização por escrito** do Expedia Group (foi solicitado
   esclarecimento ao suporte sobre geração automatizada de deep links). Não use `regionId`/`latLong` de um destino em outro.
3. **Preços:** `AFFILIATE_SHOW_PRICES=False` até validar a comparação de preços e as condições comerciais. Os preços dos outros sites
   aparecem na tabela só como informação, com o nome de cada site, e nunca ao lado do botão da parceira.
4. **Divulgação:** o aviso de comissão aparece junto aos botões de reserva (card e detalhes) e vem da API (`booking_links[].disclosure`);
   os links levam `rel="sponsored"`.

Ligue com `AFFILIATE_PARTNERS=hoteis_com`; para desligar, remova da lista.

**"Reservar" x "Consultar".** Com os links cadastrados, o botão é sempre **"Consultar na Hoteis.com"**. O "Reservar" só existe com a geração
dinâmica ligada: quando o link identifica a hospedagem (o modelo tem `{hotel_name}`) **e** o Google Hotels listou a Hoteis.com entre os sites daquela hospedagem. Nos demais casos (link por destino
ou hospedagem não listada) diz **"Consultar na Hoteis.com"**: abre a busca do destino, sem garantia de que o hotel esteja
lá. A identificação é pelo nome, porque a fonte não informa o código do hotel na Hoteis.com.

- **Preços:** `AFFILIATE_SHOW_PRICES=False` (padrão) não exibe preço no botão nem na linha da Hoteis.com. Com `True`, mostra-se
  só a diária que o Google Hotels informou **para a Hoteis.com**, e só quando o botão for "Reservar" (geração dinâmica ligada).
- **Cliques:** a API entrega um link de saída assinado e temporário (`/api/v1/go/<token>/`, `AFFILIATE_LINK_TTL`). Ao abrir,
  o clique é registrado (`AffiliateClick`: parceiro, oferta, usuário opcional e domínio; sem IP nem URL) e há redirecionamento.
  O link montado não aparece na listagem. Cliques ficam no admin; as comissões você acompanha no painel do programa.
- **Novo parceiro** (Booking.com, ClickBus, Viator...): crie `partners/<parceiro>.py` (estenda `TemplateLinkPartner` se o
  programa só entrega links gerados no painel; roteiro em `partners/base.py`), registre em `partners/__init__.py` e habilite em
  `AFFILIATE_PARTNERS`. As regras de negócio (cliques, avisos, links assinados) não mudam.

## Foto de perfil

`POST /api/v1/auth/me/avatar/` (multipart, campo `file`) recebe uma foto JPEG, PNG ou WebP de até 5 MB (25 megapixels) e
`GET /api/v1/auth/me/` devolve `avatar: {"96": url, "256": url, "512": url}` (ou `null`). Detalhes em `apps/accounts/avatars.py`.

**Otimização**
- O app reduz a foto no aparelho (lado maior de 1024 px) antes de enviar; o servidor reprocessa de qualquer forma.
- O servidor recorta em quadrado e gera **WebP em 96, 256 e 512 px** (poucos KB cada). O frontend usa `srcset`, e o
  navegador baixa só o tamanho necessário para a tela e a densidade.
- Todos os metadados (EXIF, GPS) são apagados no reencode (LGPD).

**Escala**
- A API **não guarda arquivos em disco**: usa o storage padrão do Django. `MEDIA_STORAGE=local` (desenvolvimento, volume
  `media_data` no Docker) ou `MEDIA_STORAGE=s3` para S3, Cloudflare R2 ou MinIO, com `MEDIA_CDN_DOMAIN` para CDN. Com S3, qualquer
  número de réplicas da API compartilha as mesmas fotos (variáveis `AWS_*` no `.env.example`; credenciais só por ambiente).
- Os arquivos têm o **hash do conteúdo no nome** (`avatars/<id>/<hash>-<tamanho>.webp`) e `Cache-Control: public,
  max-age=31536000, immutable`: o CDN e o navegador guardam por 1 ano sem invalidação. Trocar a foto gera outro nome e
  apaga os 3 arquivos antigos.
- O processamento custa ~50–150 ms de CPU por envio, limitado por throttle (`avatar`, 10/min) e por tamanho/pixels. Para volume
  muito alto, mova `avatars.process` para uma tarefa Celery sem mudar o contrato.

**Segurança e privacidade**
- O conteúdo é validado pela decodificação (não pelo nome nem pelo Content-Type), com limites de tamanho, de pixels
  (contra *decompression bomb*) e de formato; o nome do arquivo vem do hash, nunca do usuário. A rota é sempre a do próprio
  usuário autenticado (não há id na URL).
- As URLs são públicas e não adivinháveis (hash do conteúdo). Excluir a conta (ou remover a foto) apaga os arquivos.
- Produção: configure o bucket com leitura pública só do prefixo `avatars/` (ou OAC/CDN) e **sem listagem**. Com
  `MEDIA_STORAGE=local` fora do desenvolvimento, algum servidor web precisa servir `/media/`.
- **A parte S3 não foi testada contra um bucket real** (só o armazenamento local, com testes e ponta a ponta no Docker).

## Preparado para evolução (não implementado)

- **Afiliados:** os links passam por `BaseProvider.affiliate_url()` e `safe_booking_url` (veja Integrações);
  falta só relatório de comissões.
- **Stripe:** planos e webhooks entrarão em um app próprio (ex.: `apps/billing`), com permissões por plano
  aplicadas nas views via DRF. As chaves já estão previstas no `.env.example`, comentadas.
- **OpenAI:** já há a personalização do roteiro por sugestões (`ai-suggestions`). Um chat livre, ou um assistente que
  altere o roteiro, deve chamar os serviços existentes (`start_search`, `compare_offers`, `add_offer`, `update_item`) e
  pedir confirmação do usuário antes de alterar. A chave fica só no backend.

## Segurança e LGPD

- Segredos apenas em variáveis de ambiente. `production.py` falha se faltar segredo, banco ou Redis, e ativa
  cookies seguros, HSTS configurável e redirecionamento para HTTPS.
- Todas as consultas são filtradas pelo usuário autenticado, com testes de isolamento.
- Limites de requisição: login/cadastro 10/min (`auth`), renovação de sessão 60/min (`auth_refresh`, separado
  para não deslogar quem abre o app várias vezes), pesquisa 20/min, assistente de IA 10/hora (`ai`), anônimo 30/min, usuário 300/min.
- Coleta mínima de dados da conta; o usuário pode excluir a conta com seus dados.

## Limitações

- Preços reais de hospedagem e ônibus dependem de contratos (Booking, Busbud, ClickBus, Buson): hoje só
  localização/avaliação (Google, OSM) e voos (SerpApi, quando configurada) podem ser reais.
- OSM não tem avaliações nem preços; o Google só informa faixa de preço de alguns restaurantes.
- Cidades sem aeroporto na tabela `flights/airports.py` não têm voos (a fonte informa, sem adivinhar).
- Sem autocompletar de destino (proibido no Nominatim): exigirá Google Places Autocomplete ou Photon próprio.
- O Docker Compose não foi executado no ambiente de desenvolvimento original (sem Docker instalado). Os testes
  rodaram com SQLite e Celery em modo síncrono.
- O deslocamento do roteiro é estimado em linha reta, a menos que `ITINERARY_ROUTING=true` e haja provedor de rotas; os provedores de demonstração não têm coordenadas.
- O roteiro automático não trata chegadas em dia posterior à partida (ex.: ônibus noturno).
- A reordenação de itens é manual e não segue automaticamente os horários.

## Acesso por túnel (VS Code Dev Tunnels) ou outro host

Se o frontend abrir por um endereço público (ex.: `https://xxxx-3010.brs.devtunnels.ms`) e a API por outro
(`https://xxxx-8010.brs.devtunnels.ms`), o `.env` do backend precisa liberar **os dois** e reiniciar (`docker compose up -d`):

- `DJANGO_ALLOWED_HOSTS` com o host da **API** (sem `https://`). Sem isso o Django recusa a requisição antes de responder e
  o navegador mostra erro de **CORS**, porque a resposta de erro não traz o cabeçalho.
- `CORS_ALLOWED_ORIGINS` com a origem do **frontend** (com `https://`).
- `DJANGO_CSRF_TRUSTED_ORIGINS` com as duas origens, se usar o admin pelo túnel.
- Entre subdomínios diferentes, o cookie de sessão precisa de `JWT_COOKIE_SECURE=True` e `JWT_COOKIE_SAMESITE=None`. No
  frontend, aponte `NUXT_PUBLIC_API_BASE` para a URL da API do túnel (`.../api/v1`).
- O endereço do túnel muda se ele for recriado: atualize as variáveis.

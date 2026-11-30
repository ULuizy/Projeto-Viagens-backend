# TripRoteiro — Backend (`travel-backend`)

API REST do planejador de viagens, um **monólito modular Django** com DRF, PostgreSQL, Redis, Celery e
OpenAPI/Swagger. A interface fica no projeto separado [`travel-frontend`](../travel-frontend) (Nuxt).

> **Situação dos dados:** ainda **não há fonte real de preços integrada**. As pesquisas usam **provedores de
> demonstração**, com dados fictícios marcados como `data_kind: "demo"`, sem link de compra e sinalizados na API e na
> interface. Veja [Integrações](#integrações-e-provedores).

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
| GET/POST | `/api/v1/trips/` | Listar (paginado) / criar viagens |
| GET/PUT/PATCH/DELETE | `/api/v1/trips/{id}/` | Detalhar / editar / excluir |
| POST | `/api/v1/trips/{id}/search/` | Iniciar pesquisa → **202** com o `SearchJob` |
| GET | `/api/v1/trips/{id}/search/` | Última pesquisa da viagem |
| GET | `/api/v1/search/{id}/` | Status, provedores, contagem por categoria (resultados parciais) |
| GET | `/api/v1/search/{id}/offers/?category=…` | Comparar ofertas: `sort` (`best_value`, `price`, `-rating`, `duration`, `departure`), `kind`, `direction`, `max_price`, `min_rating` |
| GET/POST | `/api/v1/trips/{id}/itineraries/` | Listar / criar roteiro (`generate: true` = automático) |
| GET/PATCH/DELETE | `/api/v1/itineraries/{id}/` | Roteiro com dias, itens, `summary` e `alerts` / renomear / excluir |
| POST | `/api/v1/itineraries/{id}/items/` | Adicionar oferta a um dia |
| PATCH/DELETE | `/api/v1/itinerary-items/{id}/` | Editar (dia, horários, quantidade, notas) / remover |
| GET/POST | `/api/v1/favorites/` | Favoritos do usuário / favoritar oferta (`{"offer": id}`, idempotente) |
| GET | `/api/v1/favorites/ids/` | IDs das ofertas favoritadas (corações na interface) |
| DELETE | `/api/v1/favorites/{offer_id}/` | Desfavoritar |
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

Provedores ativos: `SEARCH_PROVIDERS` (vazio = demonstração). **Integrações reais disponíveis: nenhuma.**

Para adicionar um fornecedor real, sem mudar views nem frontend:

1. Verifique acesso oficial ou parceria, custos, limites, licença e **termos de armazenamento/cache** dos dados.
   Não presuma que exista API gratuita.
2. Crie `apps/search/providers/<categoria>/<fornecedor>.py` com uma subclasse de `BaseProvider`. Implemente
   `search()` (e `supports()`, se necessário) devolvendo `OfferData` com a unidade de preço correta, taxas
   conhecidas em `price_note`, `data_kind="real"` (ou `"estimate"` para faixas de preço) e `booking_url`.
3. Leia as credenciais de variáveis de ambiente. Respeite o `timeout` recebido e lance `TemporaryProviderError`
   (HTTP 429/5xx, timeout) ou `ProviderError` (credenciais ausentes ou inválidas).
4. Adicione o caminho da classe em `SEARCH_PROVIDERS`. Se for o caso, remova o provedor de demonstração da categoria.
5. Escreva testes com respostas simuladas (sem rede).

## Preparado para evolução (não implementado)

- **Afiliados:** todos os links de reserva passam por `apps/search/services/offers.py::safe_booking_url`, o ponto
  único para aplicar parâmetros de afiliado e a identificação comercial.
- **Stripe:** planos e webhooks entrarão em um app próprio (ex.: `apps/billing`), com permissões por plano
  aplicadas nas views via DRF. As chaves já estão previstas no `.env.example`, comentadas.
- **OpenAI:** um futuro app de assistente deve chamar os serviços existentes (`start_search`,
  `compare_offers`, `add_offer`, `update_item`) e pedir confirmação do usuário antes de alterar o roteiro. A chave
  fica só no backend.

## Segurança e LGPD

- Segredos apenas em variáveis de ambiente. `production.py` falha se faltar segredo, banco ou Redis, e ativa
  cookies seguros, HSTS configurável e redirecionamento para HTTPS.
- Todas as consultas são filtradas pelo usuário autenticado, com testes de isolamento.
- Limites de requisição: login/cadastro 10/min (`auth`), renovação de sessão 60/min (`auth_refresh`, separado
  para não deslogar quem abre o app várias vezes), pesquisa 20/min, anônimo 30/min, usuário 300/min.
- Coleta mínima (usuário e e-mail), e o usuário pode excluir a conta com todos os dados.

## Limitações

- Sem fontes reais de preços até a escolha e autorização dos fornecedores.
- O Docker Compose não foi executado no ambiente de desenvolvimento original (sem Docker instalado). Os testes
  rodaram com SQLite e Celery em modo síncrono.
- O deslocamento é estimado em linha reta (sem rotas reais), e os provedores de demonstração não têm coordenadas.
- O roteiro automático não trata chegadas em dia posterior à partida (ex.: ônibus noturno).
- A reordenação de itens é manual e não segue automaticamente os horários.

# Planejador de viagens — backend (`travel-backend`)

> Cópia das instruções aplicáveis a este repositório, extraída do `CLAUDE.md` do workspace (`../CLAUDE.md`). Em caso de divergência, atualize as duas cópias.

## 1. Objetivo

Construir uma plataforma web comercial para pesquisar e comparar passagens de avião e ônibus, hotéis, pousadas, restaurantes e atrações turísticas, montando roteiros personalizados de acordo com o orçamento do usuário.

O foco inicial é um MVP funcional, simples, modular e escalável. Priorizar viagens no Brasil, interface em português do Brasil e valores em reais, mantendo suporte a outras moedas no modelo de dados.

## 2. Tecnologias

### Backend
- Python, Django e Django REST Framework (DRF): API e regras de negócio.
- PostgreSQL: banco de dados.
- Redis: cache de pesquisas e broker de tarefas.
- Celery: pesquisas assíncronas e tarefas demoradas.
- drf-spectacular (OpenAPI/Swagger): documentação da API.
- Docker e Docker Compose: ambiente local reproduzível.
- Testes automatizados com Django/DRF.

### Futuro (não implementar no MVP)
- OpenAI API: chat livre do assistente de viagens (a personalização do roteiro por sugestões já existe; veja §6).
- Programas de afiliados, parcerias e publicidade identificada.

## 3. Organização

Este repositório contém apenas o backend (API). A interface fica em `../travel-frontend`, que consome a API pelo contrato OpenAPI (`/api/v1/schema/`). Não usar Django Templates ou Bootstrap para a interface.

## 4. Funcionalidades do MVP

### Usuários e viagens
- Cadastro, login, logout e acesso exclusivo às próprias viagens.
- Informar origem, destino, datas, quantidade de viajantes, orçamento total ou por pessoa e preferências.
- Permitir salvar, editar e excluir viagens e consultar o histórico.

### Pesquisa e comparação
- Avião e ônibus: ida e volta, preço, horários, duração e link de compra. Ônibus ainda não tem fonte real: o usuário
  informa a passagem que encontrou.
- Hotéis e pousadas: preço por diária e total da estadia, localização, avaliação e link de reserva.
- Restaurantes: localização, tipo de comida, avaliações e faixa de preço, quando disponíveis.
- Atrações: localização, horários, atividades gratuitas ou pagas e valores disponíveis.
- Comparar e filtrar opções por preço, duração, avaliação e preferências, quando aplicável.
- Destacar opções econômicas e de melhor custo-benefício por critérios transparentes. Não prometer o menor preço do mercado.

### Roteiro e orçamento
- Gerar sugestões de roteiro por dia utilizando regras simples, sem IA.
- Considerar datas, horários conhecidos, deslocamentos estimados, localização e orçamento.
- Permitir selecionar, remover e reorganizar itens.
- Calcular custos de transporte, hospedagem, alimentação e passeios, total da viagem, custo por pessoa e saldo do orçamento.
- Informar valores desconhecidos, estimativas e conflitos de horário; não tratar custos desconhecidos como zero.
- Salvar e editar o roteiro com links para os fornecedores. As passagens aéreas são comparadas com dados da SerpApi (Google Flights); quando houver link disponível, a compra é concluída no fornecedor.

## 5. Arquitetura do backend

Usar um monólito modular Django, organizado por domínio:
- `accounts`: usuários e autenticação.
- `trips`: viagens, preferências e orçamento.
- `search`: pesquisa, ofertas, cache e integrações externas.
- `itineraries`: roteiros, dias, atividades e cálculo de custos.

Dentro de cada app, separar `models`, `serializers`, `views`, `urls`, `services`, `migrations` e `tests`. Começar com arquivos simples; transformar em subpastas quando houver volume ou responsabilidades distintas. Usar `selectors` para consultas complexas e `tasks` quando necessário.

Regras:
- Views e serializers não devem concentrar regras de negócio; usar serviços.
- Usar ORM, migrations, índices e paginação quando aplicável. Evitar consultas N+1.
- Modelos iniciais: usuário, `Trip`, `SearchJob`, `Offer`, `Itinerary`, `ItineraryDay`, `ItineraryItem`. Ajustar sem duplicar dados.
- Usar DecimalField para dinheiro, moeda, unidade de preço e quantidade. Guardar fonte, data e preço da oferta selecionada no histórico do roteiro.
- Redis para cache com TTL configurável e chaves que considerem datas, viajantes e filtros relevantes; não misturar resultados privados de usuários.
- Celery para buscas demoradas, com timeouts, retries limitados, backoff e tarefas idempotentes quando aplicável. Retornar resultados parciais quando um fornecedor falhar.
- PostgreSQL é a fonte de verdade para dados persistentes e estado das pesquisas; Redis não substitui o banco.
- Docker Compose do backend deve executar API, PostgreSQL, Redis e worker Celery. Não adicionar RabbitMQ, microsserviços ou Kubernetes no MVP.

### API REST

Versionar endpoints em `/api/v1/` e documentar no Swagger. Usar autenticação segura (JWT de curta duração com refresh protegido ou solução equivalente, documentada), permissões por usuário, validação, códigos HTTP e erros consistentes. Configurar CORS para o frontend e CSRF quando aplicável ao modo de autenticação escolhido.

Endpoints iniciais de referência:
- `/api/v1/auth/`: cadastro, login, renovação e logout.
- `/api/v1/trips/`: CRUD de viagens.
- `/api/v1/trips/{id}/search/`: iniciar pesquisa (HTTP 202 para tarefa assíncrona).
- `/api/v1/search/{id}/`: acompanhar status e consultar resultados, inclusive parciais.
- `/api/v1/trips/{id}/itineraries/`: criar, consultar e editar roteiros.

Definir o contrato OpenAPI antes de implementar as telas que o consomem.

## 6. Integrações e dados reais

Criar adaptadores independentes por fornecedor, agrupados por categoria em `search/providers/`. A troca de fornecedor não deve exigir alterações nas views ou no frontend.

- Usar APIs oficiais ou fontes autorizadas. Verificar acesso, custos, limites, licenças e termos antes de integrar. Não presumir que exista uma API gratuita para todas as categorias.
- Padronizar resultados com identificador, categoria, fornecedor, moeda, unidade, preço quando disponível, data da consulta e link quando permitido.
- Distinguir preços consultados, estimativas e dados demonstrativos; sinalizar resultados desatualizados e não inventar preços, avaliações ou disponibilidade.
- Se faltarem credenciais, usar adaptadores de demonstração claramente sinalizados na API e na interface; documentar a limitação e como ativar um provedor real.
- Respeitar limites de chamadas, regras de cache, condições de tarifas, taxas e número de viajantes. Não confundir diária com total.
- Manter chaves exclusivamente no backend, em variáveis de ambiente.

### Integrações implementadas e regras de operação

- **Provedores** (`search/providers/<categoria>/<fornecedor>.py`): subclasses de `HttpProvider` registradas por
  apelido em `providers/catalog.py` e habilitadas individualmente em `SEARCH_PROVIDERS`. Integrados: Google Places
  (New), OpenStreetMap (Nominatim + Overpass), SerpApi (Google Flights), Google Routes e OSRM. Pendentes de contrato
  (estrutura pronta, sem chamadas): Booking.com Demand API, Busbud, ClickBus e Buson. Nunca inventar endpoints,
  respostas ou campos de APIs sem documentação ou acesso.
- **Perfil e fornecedores ligados:** `PROVIDER_PROFILE=test` (padrão) usa limites diários baixos nas APIs pagas, dentro das
  cotas gratuitas; `production` usa os de operação. Google Places tem cota própria para fotos. O OpenStreetMap
  (`osm_*`) está pronto, mas **desligado por padrão** (o Overpass público recusa uso automatizado): só ligar com
  `OVERPASS_URL` próprio. Não baixar nem subir infraestrutura pesada sem pedido do usuário.
- **Real x demonstração:** com alguma fonte real ativa, a demonstração dos serviços em `HIDE_DEMO_WHEN_REAL` (padrão
  `bus`) não roda. Provedor real sem credenciais é ignorado; o de demonstração só atende o serviço (voo,
  ônibus, hospedagem, restaurante, atração) que nenhum provedor real ativo cobre. Dados reais e fictícios não se
  misturam. Toda oferta traz fonte, data da consulta e `data_kind` (`real`, `estimate`, `demo`); preço desconhecido
  é `null`, nunca zero nem inventado.
- **Controle de custo e segurança:** todas as chamadas externas passam por `search/services/http.py` (timeout,
  retry limitado com backoff, tradução de erros, cota diária por fornecedor em `PROVIDER_DAILY_LIMITS`, intervalo
  mínimo e log de consumo em `ProviderCall`, sem credenciais). Chaves só no backend (`.env`, documentadas em
  `.env.example`). Priorizar serviços gratuitos ou com franquia gratuita.
- **Otimização de chamadas:** declarar `cache_keys` (campos que mudam o resultado) e `cache_ttl` conforme os termos; pesquisa
  em andamento é reaproveitada; credencial recusada pausa a fonte (`PROVIDER_AUTH_BLOCK_SECONDS`); ações que gastam API paga
  entram na cota do plano (`PLAN_LIMITS`, `services/usage.py`); no Google Places só pedir campo de categoria
  mais cara se a tela usar (atrações em Enterprise, pela nota e horários; `GOOGLE_PLACES_ATTRACTIONS_TIER`); foto de fornecedor só é pedida quando vista e
  tem link estável; foto do Wikimedia só com licença CC0, domínio público, CC BY ou CC BY-SA e do próprio lugar.
- **Login com Google:** ID token validado no servidor (assinatura, `aud`, `iss`, validade, `nonce` de uso único, e-mail
  verificado) em `apps/accounts/google.py`; identificar pelo `sub`; **nunca** unir contas automaticamente pelo e-mail
  (conectar exige estar logado e confirmar a senha); não guardar tokens do Google; só escopos `openid email profile`.
- **Tokens nunca expostos:** refresh token sem texto no banco/admin, respostas de autenticação com `no-store`, nada de
  token em log, URL, mensagem de erro ou `localStorage`.
- **Termos dos fornecedores:** `cache_ttl` e `retention_days` por provedor refletem o que o fornecedor permite
  (Google: sem cache, retenção de 30 dias via `manage.py purge_provider_data`; Nominatim: 1 req/s, User-Agent
  identificado e **sem autocompletar**; OSM exibe atribuição ODbL). Reconferir os termos antes de cada integração.
- **Fotos:** cada lugar tem uma galeria de 1 a `PLACE_PHOTOS_MAX` fotos (`images` na API), vindas das APIs: Google
  Places (links assinados e temporários em `/api/v1/offers/{id}/photo/?i=`, sem expor a chave) e Wikimedia Commons
  (grátis; só fotos do próprio lugar, nunca de outro). Toda foto exibe o crédito.
- **Fotos pagas em listas:** só as primeiras `LIST_PAID_PHOTOS` (3) fotos que custam consulta carregam sozinhas em cada
  lista de resultados; as demais vêm com `defer_image` e só são pedidas quando o usuário abre os detalhes. Fotos grátis
  (link público) não são adiadas.
- **E-mail e senha** (`accounts/emails.py`): nova senha e confirmação por e-mail, enviados em tarefa Celery; a resposta ao
  pedir nova senha é igual com ou sem conta; links valem 1 h (senha) e 3 dias (confirmação) e levam o código depois de `#`;
  trocar a senha encerra todas as sessões. Limite `email` (5/hora). `EMAIL_VERIFICATION_REQUIRED=True` exige e-mail
  confirmado para pesquisar. Sem `EMAIL_HOST` em produção os envios respondem 503.
- **Roteiro compartilhado** (`itineraries/services/sharing.py`): link secreto, criado só com confirmação do usuário e
  revogável. A versão pública não traz usuário, e-mail, origem, orçamento, observações, links de compra nem fotos, mantém
  fonte, data e tipo do dado e não é indexada. Qualquer campo novo ali precisa respeitar essas regras e ter teste.
- **Passagens aéreas:** comparar todas as companhias retornadas pela SerpApi (sem restringir a companhias específicas; voos diretos e com escalas, sem duplicatas), com destaques de mais barato, mais rápido e melhor custo-benefício, filtros e ordenação, indicando preço, fonte e data. A compra é externa quando houver link disponível; não prometer emissão dentro do sistema.
  A consulta usa o número real de viajantes (preço `per_group`; acima de 9, 1 adulto e total estimado). Vendedores e
  link direto de um voo (`services/flights.py`, 1 chamada, cota `deals`) só quando o usuário pede; o link é assinado,
  vence em 30 min e reenvia o POST do Google pelo navegador, sem alterar o corpo.
- **Ônibus informado pelo usuário** (`services/manual.py`): `provider=manual`, `data_kind=estimate`, rotulado
  "Informado por você". Nunca montar links ou inventar preços de ônibus.
- **Hospedagens e afiliados:** `serpapi_hotels` (Google Hotels via SerpApi, 1 chamada por pesquisa) traz diária, total da
  estadia, avaliação, fotos e comodidades, sem limitar a hospedagens da parceira; o preço e o link de cada site (`deals`) e
  as próximas páginas custam 1 chamada cada e só são consultados quando o usuário pede (`services/hotels.py`); substitui o
  Google Places de hospedagens (`replaced_by`). Os botões de reserva vêm de `apps/affiliates` (parceiros em `partners/`,
  ligados em `AFFILIATE_PARTNERS`; hoje `hoteis_com`), com link de saída assinado que registra o clique (`AffiliateClick`).
  **Regras do Expedia Group Creator & Affiliate Program** (Termos 3.2, 11.3, 16.2, 16.2.1, Schedule 5 e resposta do suporte
  do programa, recebida pelo responsável pelo projeto):
  - o programa **não oferece API, SDK nem geração automática de links**: os links são gerados no Conjunto de Ferramentas do
    Criador, cadastrados no admin (`AffiliateLink`), um por destino e um geral como alternativa, e entregues sem nenhuma
    alteração (botão "Consultar");
  - **não é autorizado modificar parâmetros** (`landingPage`, `camref`, `creativeref`, `adref` etc.) nem inventá-los; não
    montar links por código (a antiga geração por modelo foi removida);
  - links de afiliado são permitidos em sites e nos apps Android e iOS, com o rastreamento padrão (abrir no navegador do
    sistema, pelo link de saída) e experiência fluida;
  - comparação de preços é permitida se justa e equivalente, sem usar de forma contrária aos Termos tarifas não obtidas do
    Expedia Group; `AFFILIATE_SHOW_PRICES=False`, e o preço ao lado do botão, se um dia ligado, é sempre o do próprio parceiro;
  - a relação de afiliação deve ser divulgada de forma clara e visível junto aos botões de reserva, conforme a lei
    brasileira e os Termos. Sem compra dentro do app.
- **Arquivos enviados (foto de perfil):** sempre pelo storage padrão do Django (`local` em desenvolvimento, `s3`/CDN em
  produção), nunca em disco do servidor da API. Reprocessar o upload (WebP em vários tamanhos, sem EXIF), validar por
  decodificação, nomes com hash do conteúdo e cache imutável. Apagar os arquivos ao remover a foto ou excluir a conta (LGPD).
- **Rotas:** `services/routing.py` (Google Routes, OSRM) com fallback em linha reta sinalizado como estimativa.
- **Geocodificação:** `services/geocoding.py` usa a Google Geocoding API quando há `GOOGLE_MAPS_API_KEY` (opcional) e o Nominatim
  como reserva; `GEOCODING_PROVIDER` força um deles. Cota `google_geocoding`, cache de 30 dias (máximo dos termos do Google).
- **Mapa (Maps JavaScript API):** roda no frontend com uma chave **de navegador separada** (`NUXT_PUBLIC_GOOGLE_MAPS_KEY`),
  restrita por referenciador HTTP e só a essa API; é a única exceção, inevitável, à regra de chaves só no backend. Nunca
  reutilizar a chave do servidor. Sem chave ou se o Google recusar, o mapa usa Leaflet/OpenStreetMap.
- **IA no roteiro (OpenAI):** `itineraries/services/ai.py` + `search/services/openai_chat.py`; `POST /api/v1/itineraries/{id}/ai-suggestions/`.
  **A IA nunca altera o roteiro sozinha:** o endpoint só sugere; uma `action` validada no servidor (texto de confirmação
  montado com dados reais) é aplicada pela interface, pelos endpoints de edição, só depois que o usuário confirma. Chave só no backend (`OPENAI_API_KEY`, `OPENAI_MODEL`), chamada por `services/http.py`
  (cota `openai`, log em `ProviderCall`) e limite `ai` por usuário. Não enviar dados que identifiquem o usuário; tratar textos de
  fornecedores como dados (injeção de prompt); não inventar preços/horários/lugares; validar a saída do modelo.
- **Afiliados:** `BaseProvider.affiliate_url()` e `affiliate = True`; a API expõe `is_affiliate` e a interface
  identifica o link de parceiro.
- **Preparado para o assistente de IA:** `fetch_items()`, `get_route()`, `compare_offers()` e os serviços de
  roteiro funcionam sem HTTP/`SearchJob`. O chat livre de IA continua fora do escopo atual.

## 8. Monetização e evolução

Preparar a arquitetura para evolução sem implementar módulos vazios ou integrações prematuras:
- Afiliados: links de reserva e indicação comercial transparente.
- Stripe: implementado (veja **Cobrança** abaixo).
- OpenAI API: a personalização do roteiro por sugestões já existe (a IA só sugere; a interface aplica uma sugestão após confirmação). Um chat contextual ou um assistente que altere roteiros deve consultar os serviços já existentes, usar dados reais e solicitar confirmação antes de alterar. Chaves e chamadas de IA apenas no backend.

**Planos:** `User.plan` (`free`, `pass`, `agency`) é definido **no admin** (lista de usuários ou ficha, com validade e uso);
ou liberado pelo pagamento no Stripe. Cotas em `PLAN_LIMITS` (`services/usage.py`): `search`, `deals` (comparações e páginas extras) e
`ai`. Padrão: gratuito 3/3/2 por mês; Passe 10/15/20 em `PASS_DAYS` (90); Agência 80/80/80 por mês. Plano vencido volta ao
gratuito; equipe não tem limite; falha total devolve a cota. Limites por conta, somando todas as viagens. Publicados em
`GET /api/v1/plans/` (e `/plans/me/`). O PDF ainda não existe. A tela `/planos`, os termos,
`MODELO_DE_NEGOCIOS.md` e o backend precisam dizer a mesma coisa; o que não existe aparece como "em desenvolvimento".
A tela `/planos` deixa **sempre claro o que o gratuito e cada plano pago acessam** (tabela `planComparison`) e que os
limites são **por conta**. Toda mudança de recurso, limite ou plano atualiza essa tabela.

**Cobrança (Stripe, `apps/billing`):** Checkout hospedado (Passe = pagamento único; Agência = assinatura mensal), portal
do cliente e webhooks. Real (BRL) é a moeda principal; dólar e euro opcionais (`BILLING_CURRENCIES`, preços em
`PASS_PRICES`/`AGENCY_PRICES`, sem conversão automática). Regras a manter:
- chaves só no backend; desenvolvimento na área restrita (sandbox); chave `sk_live_` exige `STRIPE_ALLOW_LIVE=True`;
- acesso só é liberado com o que o Stripe confirma (webhook com assinatura verificada sobre o corpo cru, ou consulta da
  sessão), nunca pelo retorno do navegador; eventos processados uma vez e sem depender de ordem;
- chamadas por `services/http.py` com `Idempotency-Key` e `Stripe-Version` fixa; não logar mensagens, chaves nem dados de pagamento;
- plano pago é controlado pelo Stripe (`plan_source=stripe`); plano dado no admin não é retirado por eventos de cancelamento;
- excluir a conta cancela a assinatura antes (falha no Stripe impede a exclusão); registros de pagamento ficam, sem vínculo;
- compra e portal só no site (`BILLING_NATIVE_CHECKOUT=False`): conferir as regras das lojas antes de vender no app;
- conferir a documentação do Stripe antes de mudar a integração; testes sempre com o Stripe simulado.

**Regiões e idiomas (frontend, `app/i18n/`):** o ícone de localização do topo escolhe a região: Brasil (português, R$),
Estados Unidos (inglês, US$) e Europa (espanhol, €). Novas regiões entram em `REGIONS`, para a expansão internacional.
A região muda o idioma e a **moeda dos planos** (não há conversão; sem preço na moeda, cobra em real); preços de viagem
continuam em reais. Regras:
- **leve no servidor, sempre:** a tradução acontece só no navegador/app; o servidor gera as páginas em português, sem API
  de tradução nem chamadas extras, e o dicionário só é baixado por quem usa outro idioma;
- todo texto de interface usa `t('Texto em português')` (o português é a chave) e é acrescentado a `en.ts` e `es.ts`
  (há teste); constantes criadas uma única vez usam getters;
- continuam em português: termos, privacidade e textos vindos da API (erros, notificações, e-mails, fornecedores).

**Categorias sob demanda:** restaurantes e passeios (`SEARCH_ON_DEMAND_CATEGORIES`) só são buscados quando o usuário abre
ou gera o roteiro (`POST /search/{id}/categories/`), dentro da mesma pesquisa e sem gastar cota; viagem editada exige
pesquisa nova (409 `trip_changed`).

## 9. Regras de desenvolvimento

- Código e identificadores em inglês; documentação e interface em português do Brasil.
- Priorizar legibilidade, baixo acoplamento, responsabilidades bem definidas, reutilização e simplicidade. Escalar serviços e workers quando houver demanda; não criar abstrações sem uso concreto.
- Separar ambientes local e produção. Nunca versionar segredos; fornecer `.env.example` sem valores reais (os repositórios são públicos: de ambiente, só os arquivos `*.example` são versionados). Validar entradas, proteger dados pessoais e respeitar a LGPD.
- Preservar código e alterações existentes. Não executar comandos destrutivos nem realizar push sem autorização.
- Usar versões estáveis e compatíveis das dependências, registrando-as nos arquivos de configuração.
- Criar testes de permissões, cálculos financeiros, geração de roteiros, adaptadores, tarefas e fluxo principal. Mockar APIs externas nos testes.
- **Documentação em dia:** toda alteração no projeto atualiza, no mesmo trabalho, o `CLAUDE.md` (todas as cópias
  afetadas) e o `README.md`. O modelo de negócios fica em `travel-backend/MODELO_DE_NEGOCIOS.md`.
- Manter README em cada projeto com comandos de instalação, migrations, Docker, testes, configuração das APIs, limitações e URL de integração entre frontend e backend.
- Analisar o repositório, apresentar um plano breve e implementar em etapas, verificando cada etapa. Informar o que foi executado, o que passou nos testes e o que depende de credenciais ou configuração externa.

## 11. Critérios de conclusão

O usuário consegue se cadastrar, criar uma viagem, pesquisar e comparar opções, montar e editar um roteiro diário, visualizar custos e orçamento, salvar o roteiro e acessar links de reserva disponíveis. Pesquisas sem provedores reais configurados devem estar claramente identificadas como demonstração. Ambos os projetos devem executar localmente conforme seus READMEs, com testes essenciais e documentação da API funcionando. O chat livre de IA fica para uma fase futura.

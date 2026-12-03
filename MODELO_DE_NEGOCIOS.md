# Modelo de negócios — TripRoteiro

Atualizado em 3 de dezembro de 2026. **São estimativas e metas, não garantia de lucro ou de sucesso.** Os planos pagos
descritos aqui **ainda não estão implementados**.

## Proposta

"Sua viagem inteira em um lugar: quanto vai custar, o que fazer em cada dia e onde comprar."

Público inicial: **famílias e grupos de amigos viajando pelo Brasil com orçamento definido**. Eles sentem mais a dor de
somar custos e combinar o roteiro.

## Fontes de receita

| Fonte | Preço sugerido | O que falta |
|---|---|---|
| Grátis (aquisição) | R$ 0: 3 pesquisas e 3 comparações por mês, 2 pedidos à IA (**implementado**) | nada |
| **Passe Viagem** | R$ 29,90, 90 dias, por conta (vale para qualquer viagem): 10 pesquisas, 15 comparações, "onde comprar" ou páginas extras, 20 pedidos à IA, PDF do roteiro | PDF e pagamento (cotas prontas; atribuição no admin) |
| **Plano Agência** | R$ 249/mês: 80 pesquisas, roteiro em PDF com a marca da agência para enviar ao cliente 80 comparações e 80 pedidos à IA; falta PDF (cobrança pronta) |
| Afiliados | comissão do parceiro (Hoteis.com já integrada) | cadastrar links; novos programas |
| Premium anual | R$ 119,90/ano | só depois que muita gente comprar mais de um passe |

O **Plano Agência é o caminho mais provável para o lucro**: poucos clientes pagam todo mês e a venda não depende de
loja de aplicativos. Antes de programá-lo, tente **pré-vender para 3 agências ou agentes de viagem**. Revise com os
fornecedores (Google e SerpApi) se o uso por agências e a exportação em PDF são permitidos.

## O que está implementado

Cotas mensais do gratuito (3 pesquisas, 3 comparações com páginas extras, 2 pedidos à IA), cotas do Passe e da Agência,
plano definido no admin ou pago pelo Stripe (BRL; USD US$ 5,99/49 e EUR € 5,49/45 sugeridos), devolução da cota em falha e restaurantes/passeios buscados só quando abertos. Falta o
PDF. A cobrança está pronta na área restrita do Stripe; antes de vender de verdade, revise termos e questões fiscais e
considere as taxas do Stripe na receita líquida (os valores abaixo supõem taxas de loja, e não as do Stripe).

Pior caso por usuário gratuito: cerca de R$ 3 por mês. Quem não abre restaurantes e passeios custa menos por pesquisa
(as 2 buscas do Google, cerca de R$ 0,39, e parte das fotos deixam de ser feitas). Os cenários abaixo não contam essa economia.

## Custos unitários

Dólar a R$ 5,60, SerpApi no plano de US$ 75, Google acima da franquia grátis.

| Ação | Consumo | Custo |
|---|---|---|
| Pesquisa | 3 SerpApi, 2 buscas Google Enterprise, cerca de 8 fotos (estimativa) | R$ 0,96 |
| Comparar hotel, "onde comprar" um voo, carregar mais | 1 SerpApi | R$ 0,08 |
| Pedido à IA (`gpt-4o-mini`) | cerca de 4 mil tokens (estimativa) | menos de R$ 0,01 |

Receita líquida: passe R$ 23,60 (15% de loja e 6% de imposto); agência R$ 224 (cerca de 10% de taxas e imposto).
Impostos e taxas são suposições: confirme com um contador.

Preços consultados: [SerpApi](https://serpapi.com/pricing) · [Google Maps Platform](https://developers.google.com/maps/billing-and-pricing/pricing) ·
[OpenAI](https://developers.openai.com/api/docs/pricing). Reconfira antes de decidir.

## Cenários por mês

Premissas: usuário grátis ativo faz 1 pesquisa e 2 consultas avulsas; comprador de passe, 5 e 7; agência, 80 pesquisas.
Custo fixo inclui servidor, contas e contador/ferramentas (estimativas). Afiliados e marketing ficaram de fora.

| Cenário | Grátis / passes / agências | Receita | Custo | Resultado | Antes (cerca de 15 fotos por pesquisa) |
|---|---|---|---|---|---|
| Lançamento | 300 / 15 / 0 | R$ 350 | cerca de R$ 1.080 | cerca de −R$ 730 | −R$ 830 |
| Tração sem agências | 1.000 / 100 / 0 | R$ 2.360 | cerca de R$ 2.440 | cerca de −R$ 80 | −R$ 490 |
| Tração com agências | 1.000 / 100 / 10 | R$ 4.600 | cerca de R$ 3.010 | **cerca de +R$ 1.590** | +R$ 960 |
| Crescimento | 3.000 / 300 / 30 | R$ 13.800 | cerca de R$ 7.900 | **cerca de +R$ 5.900** | +R$ 4.000 |

As listas passaram a carregar no máximo 3 fotos pagas por categoria (`LIST_PAID_PHOTOS`). As 8 fotos por pesquisa são uma
estimativa (6 nas listas e 2 em detalhes): confirme em `ProviderCall` com uso real. Com `LIST_PAID_PHOTOS=0` o custo cai
mais, ao preço de listas sem fotos do Google. 10% de compradores é uma meta otimista.

## Como fazer as pessoas se interessarem

1. **Compartilhar o roteiro** por link público, com "monte o seu" (pronto). Cada viagem em grupo traz novos usuários.
2. **Páginas de destino com SEO** ("quanto custa 4 dias em Gramado para 2"), só com dados que os termos permitem publicar.
3. **Divisão de gastos entre viajantes** e controle do gasto real durante a viagem.
4. **PDF e acesso sem internet.**
5. Parcerias com criadores de conteúdo de viagem, com cupom do passe.

## Plano de 6 meses

| Mês | Entrega | Avançar se |
|---|---|---|
| 1 | Publicar grátis; configurar o serviço de e-mail (recuperação e confirmação prontas); textos legais; links de afiliado | app no ar |
| 2 | Medir compartilhamentos e fotos (prontos); conversar com 20 usuários e 10 agências | 30% dos cadastros criam roteiro |
| 3 | Cotas mensais; botão "Quero o Passe" (só registra interesse) | 5% clicam |
| 4 | Pagamento e PDF; venda do passe | 3 agências aceitam pré-venda |
| 5–6 | Plano Agência; divisão de gastos | receita cobre o custo variável |

Acompanhe: cadastros, roteiros criados, retorno em 30 dias, custo por usuário (`ProviderCall`), cliques de afiliado e
compradores. Se o roteiro não fizer as pessoas voltarem de graça, ajuste o produto antes de gastar com marketing.

## Controle de risco

Teto e alertas no Google Cloud, `PROVIDER_DAILY_LIMITS` compatível com o plano contratado (no de 5.000 chamadas,
`serpapi=160`), cotas por usuário e nada de "ilimitado".

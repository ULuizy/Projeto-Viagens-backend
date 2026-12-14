# Projeto Viagens — Back-end

API REST do planejador de viagens: centraliza o planejamento de roteiros em um só lugar, com autenticação, gestão de viagens e documentação aberta da API.

> **Status:** em desenvolvimento.

**Repositório do front-end (Nuxt 3 + Vue 3):** https://github.com/ULuizy/Projeto-Viagens-frontend

## Tecnologias

- Python 3.12
- Django 5
- Django REST Framework
- PostgreSQL 16
- JWT (djangorestframework-simplejwt)
- Google OAuth 2.0
- Docker / Docker Compose
- GitHub Actions (CI)

## O que a API oferece

- Autenticação com Google OAuth 2.0 e JWT
- Gestão de viagens e roteiros
- Documentação OpenAPI (Swagger UI)

## Pré-requisitos

- Docker e Docker Compose
- Python 3.12 (para rodar local sem Docker)
- Chave `GOOGLE_CLIENT_ID` (ver `.env.example`)

## Como rodar com Docker (recomendado)

```bash
cp .env.example .env
docker compose up --build
```

- API: http://localhost:8000/api/v1/
- Admin: http://localhost:8000/admin/

## Como rodar local (sem Docker)

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python manage.py migrate
python manage.py runserver
```

## Variáveis de ambiente

| Variável | Descrição | Obrigatória |
|----------|-----------|-------------|
| `DATABASE_URL` | URL do banco | Não (padrão: sqlite) |
| `SECRET_KEY` | Chave secreta do Django | Sim |
| `DEBUG` | Modo debug | Não |
| `GOOGLE_CLIENT_ID` | Client ID do Google OAuth | Sim |
| `JWT_ACCESS_LIFETIME_MINUTES` | Duração do access token | Não |
| `JWT_REFRESH_LIFETIME_DAYS` | Duração do refresh token | Não |

## Testes

```bash
docker compose exec web pytest
```

## Documentação da API

- OpenAPI: `openapi.yaml`
- Swagger UI: http://localhost:8000/api/docs/

## Estrutura do projeto

```
.
├── apps/
│   ├── accounts/
│   ├── trips/
│   └── ...
├── config/
├── docker-compose.yml
├── Dockerfile
├── manage.py
├── openapi.yaml
├── requirements.txt
└── README.md
```

## CI

GitHub Actions executa testes e lint em cada PR.

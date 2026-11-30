"""Leitura de variáveis de ambiente sem dependências externas."""

import os


def load_env_file(path):
    """Carrega KEY=VALUE de um arquivo .env sem sobrescrever variáveis já definidas."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


def env(name, default=""):
    return os.environ.get(name) or default


def env_bool(name, default=False):
    return env(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


def env_int(name, default):
    return int(env(name, str(default)))


def env_list(name, default=""):
    """Lista separada por vírgulas; variável vazia usa o valor padrão."""
    return [item.strip() for item in env(name, default).split(",") if item.strip()]

"""Base dos provedores que consultam APIs HTTP externas."""

from django.conf import settings

from ..services import http
from .base import BaseProvider, ProviderError


class HttpProvider(BaseProvider):
    """
    Provedor de API HTTP. As tentativas ficam no cliente HTTP (por requisição), para que uma falha
    na segunda chamada de uma pesquisa não repita, e cobre de novo, as chamadas que já deram certo.
    """

    max_attempts = 1
    quota_name = ""  # chave em PROVIDER_DAILY_LIMITS e no log de consumo; padrão: name
    min_interval = 0  # intervalo mínimo entre chamadas (segundos) exigido pelo fornecedor
    credential_settings = ()  # nomes de settings obrigatórios

    @property
    def api_name(self):
        return self.quota_name or self.name

    def is_configured(self):
        return all(getattr(settings, name, "") for name in self.credential_settings)

    def require_configured(self):
        if not self.is_configured():
            raise ProviderError("Fonte sem credenciais configuradas.")

    def ping(self, timeout):
        """
        Teste de conexão do painel de admin: UMA chamada mínima (a mais barata possível) que valida a
        credencial e o acesso. Provedores sem acesso/documentação não implementam e não são testáveis.
        """
        raise NotImplementedError

    def call(self, operation, method, url, **kwargs):
        kwargs.setdefault("min_interval", self.min_interval)
        return http.request_json(self.api_name, operation, method, url, **kwargs)

    def get_json(self, operation, url, **kwargs):
        return self.call(operation, "GET", url, **kwargs)

    def post_json(self, operation, url, **kwargs):
        return self.call(operation, "POST", url, **kwargs)

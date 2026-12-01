"""
Fornecedores cujo acesso depende de contrato ou documentação não pública.

A estrutura (apelido no catálogo, variável de ambiente e categoria) já está pronta, mas nenhuma chamada é feita
enquanto a integração não for implementada com a documentação fornecida pelo parceiro: não inventamos endpoints
nem respostas. Se a credencial for preenchida antes da implementação, a pesquisa registra a falha deste
fornecedor com uma mensagem clara e os demais seguem normalmente.
"""

from .base import ProviderError
from .http import HttpProvider


class PendingProvider(HttpProvider):
    pending_reason = "Integração aguardando documentação e contrato do fornecedor."

    def search(self, query, categories, timeout):
        self.require_configured()
        raise ProviderError(self.pending_reason)

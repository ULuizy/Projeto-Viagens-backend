from django.conf import settings
from django.db import models


class AffiliateLink(models.Model):
    """
    Link de afiliado gerado pelo próprio parceiro (ex.: no Creator Toolbox do Expedia Group, para a Hoteis.com) e cadastrado no admin.

    Usado quando o parceiro não oferece geração automática por parâmetros: o link cadastrado para o destino da
    viagem (ou o link geral, com `destination` vazio) é o que o usuário recebe. Datas e hóspedes não são
    preservados nesse modo.
    """

    partner = models.CharField("parceiro", max_length=40, db_index=True)
    destination = models.CharField(
        "destino", max_length=120, blank=True,
        help_text="Cidade do destino, como na viagem (ex.: Salvador). Vazio = link geral do parceiro.",
    )
    url = models.URLField("link de afiliado", max_length=1000)
    active = models.BooleanField("ativo", default=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["partner", "destination"]
        verbose_name = "link de afiliado"
        verbose_name_plural = "links de afiliado"
        constraints = [models.UniqueConstraint(fields=["partner", "destination"], name="unique_affiliate_link_scope")]

    def __str__(self):
        return f"{self.partner}: {self.destination or 'geral'}"


class AffiliateClick(models.Model):
    """
    Clique em um botão de reserva de parceiro. Guarda só o necessário para medir conversão: parceiro, oferta,
    usuário (opcional; some junto com a conta) e o domínio de destino. Sem endereço IP, sem a URL completa.
    """

    partner = models.CharField(max_length=40, db_index=True)
    offer = models.ForeignKey("search.Offer", null=True, blank=True, on_delete=models.SET_NULL, related_name="affiliate_clicks")
    offer_title = models.CharField(max_length=200, blank=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    target_host = models.CharField(max_length=120, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["partner", "-created_at"])]
        verbose_name = "clique de afiliado"
        verbose_name_plural = "cliques de afiliado"

    def __str__(self):
        return f"{self.partner} → {self.offer_title or self.target_host}"

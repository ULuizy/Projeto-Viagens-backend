"""Formato de erro único para toda a API."""

from django.core.exceptions import PermissionDenied
from django.core.exceptions import ValidationError as DjangoValidationError
from django.http import Http404
from rest_framework import exceptions
from rest_framework.views import exception_handler


def api_exception_handler(exc, context):
    """
    Retorna sempre: {"code": str, "message": str, "fields": {campo: [mensagens]}}.

    Erros de validação do Django (lançados pelos serviços) viram HTTP 400.
    """
    if isinstance(exc, DjangoValidationError):
        exc = exceptions.ValidationError(getattr(exc, "message_dict", None) or {"non_field_errors": exc.messages})
    elif isinstance(exc, Http404):
        exc = exceptions.NotFound()
    elif isinstance(exc, PermissionDenied):
        exc = exceptions.PermissionDenied()

    response = exception_handler(exc, context)
    if response is None:
        return None

    if isinstance(exc, exceptions.ValidationError):
        detail = exc.detail if isinstance(exc.detail, dict) else {"non_field_errors": exc.detail}
        response.data = {
            "code": "validation_error",
            "message": "Verifique os dados informados.",
            "fields": _flatten(detail),
        }
    else:
        detail = exc.detail if isinstance(exc, exceptions.APIException) else str(exc)
        response.data = {
            "code": getattr(detail, "code", None) or getattr(exc, "default_code", "error"),
            "message": str(detail.get("detail", detail)) if isinstance(detail, dict) else str(detail),
            "fields": {},
        }
        # Dados adicionais de erros de negócio (ex.: novo preço em `price_changed`), sempre planos e sem dados pessoais.
        response.data.update(getattr(exc, "extra", None) or {})
    return response


def _flatten(detail):
    result = {}
    for field, errors in detail.items():
        if isinstance(errors, dict):
            for sub, sub_errors in _flatten(errors).items():
                result[f"{field}.{sub}"] = sub_errors
        elif isinstance(errors, list):
            result[field] = [str(e) for e in errors]
        else:
            result[field] = [str(errors)]
    return result

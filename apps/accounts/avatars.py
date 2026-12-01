"""
Foto de perfil: validação, otimização e armazenamento.

Desenho para escala:
- **API sem estado:** a imagem fica no storage padrão do Django (STORAGES["default"]): disco local no desenvolvimento e
  S3/R2/MinIO em produção (MEDIA_STORAGE=s3), atrás de CDN (MEDIA_CDN_DOMAIN). Várias réplicas da API compartilham o
  mesmo storage; nada depende do disco do servidor.
- **Otimização:** o upload é reencodado em WebP quadrado em 3 tamanhos (96, 256 e 512 px), só alguns KB cada, e o app
  escolhe o tamanho por `srcset`. O reencode apaga todos os metadados (EXIF/GPS: LGPD) e neutraliza arquivos malformados.
- **Cache imutável:** o nome do arquivo contém o hash do conteúdo (`avatars/<id>/<hash>-<tamanho>.webp`); trocar a foto
  gera outro nome, então o CDN e o navegador guardam por 1 ano sem invalidação.
- **Segurança:** limite de tamanho, de pixels (decompression bomb) e de formatos (JPEG, PNG, WebP); o conteúdo é
  verificado pela decodificação, nunca pelo nome ou Content-Type; o nome do arquivo vem do hash, nunca do usuário.
- **Custo de CPU limitado:** ~50–150 ms por upload, protegido por throttle; para volume muito alto, mova `process` para
  uma tarefa Celery sem mudar o contrato.
"""

import hashlib
import io

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from PIL import Image, ImageOps, UnidentifiedImageError

SIZES = (96, 256, 512)
MAX_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_PIXELS = 25_000_000  # ~5000x5000: acima disso a decodificação gasta memória demais
ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP"}
WEBP_QUALITY = 82
CACHE_CONTROL = "public, max-age=31536000, immutable"


class AvatarError(ValueError):
    """Foto recusada; a mensagem é segura para mostrar ao usuário."""


def _open(data):
    # O Pillow já recusa imagens com mais do dobro deste limite de pixels (DecompressionBombError).
    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    try:
        probe = Image.open(io.BytesIO(data))
        image_format = probe.format
        if image_format not in ALLOWED_FORMATS:
            raise AvatarError("Formato não suportado. Envie uma foto JPEG, PNG ou WebP.")
        if probe.width * probe.height > MAX_PIXELS:
            raise AvatarError("A imagem é grande demais. Use uma foto de até 25 megapixels.")
        probe.verify()  # checa a integridade sem decodificar tudo
        image = Image.open(io.BytesIO(data))  # verify() invalida o objeto: reabre para decodificar
        image.load()
    except AvatarError:
        raise
    except Image.DecompressionBombError:
        raise AvatarError("A imagem é grande demais. Use uma foto de até 25 megapixels.") from None
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError):
        raise AvatarError("Não foi possível ler a imagem. Tente outra foto.") from None
    return image


def process(upload):
    """Valida o arquivo enviado e devolve {tamanho: bytes WebP}."""
    data = upload.read(MAX_UPLOAD_BYTES + 1)
    if not data:
        raise AvatarError("Arquivo vazio.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise AvatarError("A foto é grande demais. O limite é de 5 MB.")
    image = _open(data)
    image = ImageOps.exif_transpose(image)  # respeita a orientação da câmera antes de apagar o EXIF
    if image.mode in ("RGBA", "LA", "P"):
        rgba = image.convert("RGBA")
        flat = Image.new("RGB", rgba.size, (255, 255, 255))  # PNG transparente sobre fundo branco
        flat.paste(rgba, mask=rgba.getchannel("A"))
        image = flat
    else:
        image = image.convert("RGB")
    base = ImageOps.fit(image, (max(SIZES), max(SIZES)), method=Image.Resampling.LANCZOS, centering=(0.5, 0.5))
    variants = {}
    for size in SIZES:
        resized = base if size == base.width else base.resize((size, size), Image.Resampling.LANCZOS)
        buffer = io.BytesIO()
        resized.save(buffer, format="WEBP", quality=WEBP_QUALITY, method=4)  # sem EXIF: o Pillow não copia metadados
        variants[size] = buffer.getvalue()
    return variants


def _name(user_id, digest, size):
    return f"avatars/{user_id}/{digest}-{size}.webp"


def _delete_files(user_id, digest):
    for size in SIZES:
        name = _name(user_id, digest, size)
        if default_storage.exists(name):
            default_storage.delete(name)


def save(user, upload):
    """Processa e grava a nova foto; apaga a anterior. Devolve o hash novo."""
    variants = process(upload)
    digest = hashlib.sha256(variants[max(SIZES)]).hexdigest()[:20]
    old = user.avatar_hash
    if old != digest:
        for size, content in variants.items():
            name = _name(user.pk, digest, size)
            if not default_storage.exists(name):
                default_storage.save(name, ContentFile(content))
        user.avatar_hash = digest
        user.save(update_fields=["avatar_hash"])
        if old:
            _delete_files(user.pk, old)
    return digest


def remove(user):
    old = user.avatar_hash
    if old:
        user.avatar_hash = ""
        user.save(update_fields=["avatar_hash"])
        _delete_files(user.pk, old)


def urls(user, request=None):
    """{"96": url, "256": url, "512": url} ou None se o usuário não tem foto."""
    if not user.avatar_hash:
        return None
    result = {}
    for size in SIZES:
        url = default_storage.url(_name(user.pk, user.avatar_hash, size))
        if url.startswith("/") and request is not None:
            url = request.build_absolute_uri(url)
        result[str(size)] = url
    return result

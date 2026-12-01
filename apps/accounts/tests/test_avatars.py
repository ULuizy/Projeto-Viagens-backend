import io
import shutil
import tempfile
from pathlib import Path

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from PIL import Image

from apps.accounts import avatars
from apps.accounts.models import User
from common.testing import APITestBase, make_user

URL = "auth-avatar"


def make_image(fmt="JPEG", size=(800, 600), color=(200, 40, 40), mode="RGB", **save):
    buffer = io.BytesIO()
    Image.new(mode, size, color).save(buffer, format=fmt, **save)
    ext = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp", "GIF": "gif"}[fmt]
    return SimpleUploadedFile(f"foto.{ext}", buffer.getvalue(), content_type=f"image/{ext}")


class AvatarTestBase(APITestBase):
    def setUp(self):
        super().setUp()
        self.media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)
        override = override_settings(MEDIA_ROOT=self.media)
        override.enable()
        self.addCleanup(override.disable)
        self.user = self.login(make_user())

    def upload(self, upload, **extra):
        return self.client.post(reverse(URL), {"file": upload}, format="multipart", **extra)

    def files(self, user=None):
        folder = Path(self.media) / "avatars" / str((user or self.user).pk)
        return sorted(p.name for p in folder.glob("*")) if folder.exists() else []


class AvatarUploadTests(AvatarTestBase):
    def test_upload_generates_three_square_webp_sizes_and_returns_immutable_urls(self):
        response = self.upload(make_image("JPEG", (800, 600)))
        self.assertEqual(response.status_code, 200)
        urls = response.json()["avatar"]
        self.assertEqual(set(urls), {"96", "256", "512"})
        self.user.refresh_from_db()
        self.assertEqual(len(self.user.avatar_hash), 20)
        for size, url in urls.items():
            self.assertIn(f"/media/avatars/{self.user.pk}/{self.user.avatar_hash}-{size}.webp", url)
            self.assertTrue(url.startswith("http://testserver/"))  # absoluta, pronta para o app nativo
            with Image.open(Path(self.media) / "avatars" / str(self.user.pk) / f"{self.user.avatar_hash}-{size}.webp") as img:
                self.assertEqual((img.format, img.size), ("WEBP", (int(size), int(size))))

    def test_files_are_small(self):
        self.upload(make_image("PNG", (3000, 2000)))
        sizes = [p.stat().st_size for p in (Path(self.media) / "avatars" / str(self.user.pk)).glob("*")]
        self.assertTrue(all(s < 60_000 for s in sizes), sizes)

    def test_me_endpoint_and_login_expose_the_avatar(self):
        self.upload(make_image())
        me = self.client.get(reverse("auth-me")).json()
        self.assertEqual(set(me["avatar"]), {"96", "256", "512"})

    def test_user_without_photo_has_null_avatar(self):
        self.assertIsNone(self.client.get(reverse("auth-me")).json()["avatar"])

    def test_metadata_is_stripped_including_gps_exif(self):
        exif = Image.Exif()
        exif[0x010F] = "CameraMaker"
        exif[0x8825] = {1: "S", 2: (19.0, 55.0, 0.0)}  # GPS
        self.upload(make_image("JPEG", (400, 400), exif=exif.tobytes()))
        for path in (Path(self.media) / "avatars" / str(self.user.pk)).glob("*"):
            with Image.open(path) as img:
                self.assertEqual(len(img.getexif()), 0, path.name)
                self.assertNotIn("exif", img.info)

    def test_transparent_png_is_flattened_on_white(self):
        self.upload(make_image("PNG", (300, 300), (255, 0, 0, 0), mode="RGBA"))
        self.user.refresh_from_db()
        with Image.open(Path(self.media) / "avatars" / str(self.user.pk) / f"{self.user.avatar_hash}-96.webp") as img:
            r, g, b = img.convert("RGB").getpixel((48, 48))
        self.assertGreater(min(r, g, b), 240)

    def test_all_three_accepted_formats_work(self):
        for fmt in ("JPEG", "PNG", "WEBP"):
            self.assertEqual(self.upload(make_image(fmt, (300, 300), (fmt == "PNG") * 50 + 10)).status_code, 200, fmt)

    def test_replacing_deletes_the_previous_files_and_same_photo_keeps_them(self):
        self.upload(make_image(color=(255, 0, 0)))
        first = self.files()
        self.assertEqual(len(first), 3)
        self.upload(make_image(color=(255, 0, 0)))  # mesma foto: mesmo hash, nada muda
        self.assertEqual(self.files(), first)
        self.upload(make_image(color=(0, 0, 255)))  # outra foto: os 3 arquivos antigos saem
        second = self.files()
        self.assertEqual(len(second), 3)
        self.assertFalse(set(first) & set(second))

    def test_delete_removes_files_and_clears_the_avatar(self):
        self.upload(make_image())
        response = self.client.delete(reverse(URL))
        self.assertEqual((response.status_code, response.json()["avatar"]), (200, None))
        self.assertEqual(self.files(), [])
        self.assertEqual(self.client.delete(reverse(URL)).status_code, 200)  # idempotente


class AvatarValidationTests(AvatarTestBase):
    def assertRejected(self, upload, message=None):
        response = self.upload(upload)
        self.assertEqual(response.status_code, 400, response.content)
        self.assertIn("file", response.json()["fields"])
        if message:
            self.assertIn(message, response.json()["fields"]["file"][0])
        self.assertEqual(self.files(), [])  # nada é gravado em caso de erro

    def test_file_that_is_not_an_image_is_rejected_whatever_its_name_or_content_type(self):
        self.assertRejected(SimpleUploadedFile("foto.jpg", b"<script>alert(1)</script>", content_type="image/jpeg"), "Não foi possível ler")

    def test_unsupported_formats_are_rejected(self):
        self.assertRejected(make_image("GIF", (100, 100)), "Formato não suportado")

    def test_oversized_upload_is_rejected(self):
        big = SimpleUploadedFile("foto.jpg", b"\xff\xd8" + b"0" * (avatars.MAX_UPLOAD_BYTES + 10), content_type="image/jpeg")
        self.assertRejected(big, "5 MB")

    @override_settings()
    def test_decompression_bomb_is_rejected(self):
        original = avatars.MAX_PIXELS
        avatars.MAX_PIXELS = 1_000_000
        self.addCleanup(setattr, avatars, "MAX_PIXELS", original)
        self.assertRejected(make_image("PNG", (1500, 1500)), "grande demais")  # PNG de cor única: poucos KB, 2,25 MP

    def test_truncated_or_corrupt_image_is_rejected(self):
        data = make_image("JPEG", (400, 400)).read()
        self.assertRejected(SimpleUploadedFile("foto.jpg", data[: len(data) // 2], content_type="image/jpeg"))

    def test_empty_file_and_missing_file_are_rejected(self):
        self.assertEqual(self.upload(SimpleUploadedFile("foto.jpg", b"", content_type="image/jpeg")).status_code, 400)
        self.assertEqual(self.client.post(reverse(URL), {}, format="multipart").status_code, 400)


class AvatarPermissionTests(AvatarTestBase):
    def test_login_is_required(self):
        self.client.force_authenticate(None)
        self.assertEqual(self.upload(make_image()).status_code, 401)
        self.assertEqual(self.client.delete(reverse(URL)).status_code, 401)

    def test_each_user_only_changes_their_own_photo(self):
        self.upload(make_image(color=(255, 0, 0)))
        other = make_user("bia")
        self.client.force_authenticate(other)
        self.upload(make_image(color=(0, 255, 0)))
        self.client.delete(reverse(URL))
        self.assertEqual(len(self.files(self.user)), 3)  # a foto do primeiro usuário continua lá
        self.assertEqual(self.files(other), [])

    def test_uploads_are_rate_limited(self):
        codes = [self.upload(make_image("JPEG", (60, 60), (i, i, i))).status_code for i in range(12)]
        self.assertEqual(codes[:10], [200] * 10)
        self.assertEqual(codes[10], 429)

    def test_deleting_the_account_removes_the_photo_files_lgpd(self):
        self.upload(make_image())
        self.assertEqual(len(self.files()), 3)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.delete(reverse("auth-me"))
        self.assertFalse(User.objects.filter(pk=self.user.pk).exists())
        self.assertEqual(self.files(self.user), [])

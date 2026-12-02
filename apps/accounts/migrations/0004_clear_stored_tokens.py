from django.db import migrations


def clear_tokens(apps, schema_editor):
    """Apaga o texto dos refresh tokens já gravados. As sessões continuam válidas: a revogação usa o `jti`."""
    apps.get_model("token_blacklist", "OutstandingToken").objects.exclude(token="").update(token="")


class Migration(migrations.Migration):
    dependencies = [("accounts", "0003_socialaccount"), ("token_blacklist", "__first__")]

    operations = [migrations.RunPython(clear_tokens, migrations.RunPython.noop)]

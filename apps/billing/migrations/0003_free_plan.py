from django.db import migrations

# The free plan (settings.STUDIO_FREE_PLAN = "free"): where workspaces go when
# the trial ends or a paid plan isn't renewed. Limits are a starting point;
# change them in the admin panel (Plans).
FREE = {"accounts": 2, "posts_per_month": 30, "ai_captions_per_month": 0, "seats": 1}


def add(apps, schema_editor):
    Plan = apps.get_model("billing", "Plan")
    Plan.objects.get_or_create(code="free", defaults={"name": "Free", "name_ar": "المجانية", "price_monthly": "0.00",
                                                      "limits": FREE, "sort": 0})


class Migration(migrations.Migration):
    dependencies = [("billing", "0002_default_plans")]
    operations = [migrations.RunPython(add, migrations.RunPython.noop)]

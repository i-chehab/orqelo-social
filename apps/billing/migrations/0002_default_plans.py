from django.db import migrations

# Starting plans. Prices and limits are placeholders: change them in the
# Django admin (Billing > Plans); workspaces get a plan's limits when it's set.
PLANS = [
    ("starter", "Starter", "الأساسية", "19.00", {"accounts": 3, "posts_per_month": 150, "ai_captions_per_month": 50, "seats": 2}, 1),
    ("pro", "Pro", "الاحترافية", "49.00", {"accounts": 10, "posts_per_month": 600, "ai_captions_per_month": 300, "seats": 5}, 2),
    ("business", "Business", "الأعمال", "129.00", {"accounts": 30, "posts_per_month": 2500, "ai_captions_per_month": 1000, "seats": 15}, 3),
]


def add(apps, schema_editor):
    Plan = apps.get_model("billing", "Plan")
    for code, name, name_ar, price, limits, sort in PLANS:
        Plan.objects.get_or_create(code=code, defaults={"name": name, "name_ar": name_ar, "price_monthly": price,
                                                        "limits": limits, "sort": sort})


class Migration(migrations.Migration):
    dependencies = [("billing", "0001_initial")]
    operations = [migrations.RunPython(add, migrations.RunPython.noop)]

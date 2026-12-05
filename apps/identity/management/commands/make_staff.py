from django.core.management.base import BaseCommand, CommandError

from apps.identity.models import User


class Command(BaseCommand):
    help = "Give (or with --remove, take away) access to the staff pages (/staff)."

    def add_arguments(self, parser):
        parser.add_argument("email")
        parser.add_argument("--remove", action="store_true")

    def handle(self, email, remove, **_):
        user = User.objects.filter(email__iexact=email.strip()).first()
        if user is None:
            raise CommandError("No account with that email. Sign up first, then run this again.")
        user.is_staff = not remove  # checked on every request, so it applies at once
        user.save(update_fields=["is_staff"])
        self.stdout.write(f"{user.email}: staff {'off' if remove else 'on'}")

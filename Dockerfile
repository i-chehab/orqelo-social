FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

# Pango + fonts for WeasyPrint (monthly PDF reports, incl. Arabic shaping).
RUN apt-get update \
 && apt-get install -y --no-install-recommends libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 \
      fonts-dejavu-core fonts-noto-core \
 && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
# collectstatic needs settings to import; these placeholders are build-time only.
RUN DJANGO_SECRET_KEY=build DATABASE_URL=sqlite:///tmp/build.db ORQELO_JWT_KEY=build \
    TOKEN_ENCRYPTION_KEYS=AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA= \
    python manage.py collectstatic --noinput
RUN useradd -m app && chown -R app /app
USER app

CMD ["gunicorn", "config.wsgi:application", "-c", "config/gunicorn.py"]

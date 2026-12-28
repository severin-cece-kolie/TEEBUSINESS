#!/usr/bin/env bash
# Render build step. Safe to run again: every command is idempotent.
set -euo pipefail

pip install -r requirements.txt
python manage.py collectstatic --noinput
python manage.py migrate --noinput

# Never email subscribers about the initial catalog.
export PRODUCT_NOTIFICATIONS_ENABLED=False
python manage.py seed_catalog
python manage.py attach_catalog_images

# First deploy only: create the administrator from DJANGO_SUPERUSER_*.
if [ -n "${DJANGO_SUPERUSER_PASSWORD:-}" ]; then
  python manage.py shell -c "
import os
from django.contrib.auth import get_user_model
User = get_user_model()
name = os.environ['DJANGO_SUPERUSER_USERNAME']
if not User.objects.filter(username=name).exists():
    User.objects.create_superuser(name, os.environ['DJANGO_SUPERUSER_EMAIL'], os.environ['DJANGO_SUPERUSER_PASSWORD'])
    print('Administrator created:', name)
"
fi

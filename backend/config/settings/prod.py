from .base import *

DEBUG = False
ALLOWED_HOSTS = required("DJANGO_ALLOWED_HOSTS").split(",")
if "*" in ALLOWED_HOSTS:
    raise ImproperlyConfigured("List explicit production hosts.")
SECURE_SSL_REDIRECT = True
DATABASES["default"]["PASSWORD"] = required("PGPASSWORD")

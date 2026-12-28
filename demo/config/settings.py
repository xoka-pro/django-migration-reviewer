import os

SECRET_KEY = "demo-only"
INSTALLED_APPS = ["shop"]
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "HOST": os.environ.get("PGHOST", "127.0.0.1"),
        "PORT": os.environ.get("PGPORT", "54329"),
        "NAME": os.environ.get("PGDATABASE", "migrev"),
        "USER": os.environ.get("PGUSER", "migrev"),
        "PASSWORD": os.environ.get("PGPASSWORD", "migrev"),
    }
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

"""Settings de El Taller — app de staff."""

import os
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BASE_DIR.parent
for p in (str(REPO_ROOT), str(BASE_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

SECRET_KEY = os.environ["DJANGO_SECRET_KEY"]
DEBUG = os.environ.get("DESPACHO_ENV", "development") != "production"
ALLOWED_HOSTS = [h.strip() for h in os.environ.get("DJANGO_ALLOWED_HOSTS", "*").split(",") if h.strip()]
# Host canónico productivo siempre aceptado, aunque el .env del droplet quede
# desfasado tras un cambio de dominio (defensa contra rollback en deploy).
if "taller.learningcenter.mx" not in ALLOWED_HOSTS and "*" not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append("taller.learningcenter.mx")

import lib.boveda  # noqa: E402, F401  (regla #2 — eager check)

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "cuentas.apps.CuentasConfig",
    "ajustes.apps.AjustesConfig",
    "buzon.apps.BuzonConfig",
    "interfono.apps.InterfonoConfig",
    "auth_google.apps.AuthGoogleConfig",
    "proximamente.apps.ProximamenteConfig",
    "referencias.apps.ReferenciasConfig",
    "chalanes.apps.ChalanesConfig",
    "apps.auth_taller.apps.AuthTallerConfig",
    "apps.taller_home.apps.TallerHomeConfig",
    "apps.legal.apps.LegalConfig",
    "apps.la_cartera.apps.LaCarteraConfig",
    "apps.los_proyectos.apps.LosProyectosConfig",
    "apps.el_pizarron.apps.ElPizarronConfig",
    "apps.calendario.apps.CalendarioConfig",
    "apps.directorio.apps.DirectorioConfig",
    "apps.buzon_empleado.apps.BuzonEmpleadoConfig",
    "apps.perfil_notificaciones.apps.PerfilNotificacionesConfig",
    # Pre-S2b.2: movidos desde La Gerencia.
    "apps.el_catalogo.apps.ElCatalogoConfig",
    "apps.perfil_chalanes.apps.PerfilChalanesConfig",
    # S2b.1
    "apps.recados.apps.RecadosConfig",
    # S2b.2
    "apps.el_dictado.apps.ElDictadoConfig",
    # S2b.3
    "apps.tesoreria.apps.TesoreriaConfig",
    # S2b.cotizaciones-v1
    "apps.cotizaciones.apps.CotizacionesConfig",
    # S2b.facturacion-v1
    "apps.facturacion.apps.FacturacionConfig",
    # S3.contaduria-v1
    "apps.contaduria.apps.ContaduriaConfig",
    # S-Checador: asistencia, visitas y tiempo por proyecto.
    "apps.checador.apps.CheckadorConfig",
    # S-LC-Feedback-V3: página de ayuda con manual de usuario.
    "apps.ayuda.apps.AyudaConfig",
    # Campañas de correo masivo: app raíz compartida; la UI/operación vive aquí.
    "campanas.apps.CampanasConfig",
    "papeleo.apps.PapeleoConfig",
    # La Imprenta (2026-09-29): los ajustes de los PDF, su historial y las
    # plantillas de los documentos (las ve El Taller, que imprime, y La Gerencia,
    # que configura y previsualiza).
    "imprenta.apps.ImprentaConfig",
    # Las órdenes de compra a proveedores (La Imprenta · Deploy 4).
    "apps.compras.apps.ComprasConfig",
    # La Recepción (S5): desde la ficha del cliente se invita y se revoca.
    "portal.apps.PortalConfig",
    # La Caja: links de pago con Stripe y MercadoPago (2026-09-29).
    "apps.caja.apps.CajaConfig",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    # S-LC-Feedback-V8: impersonación de super_admin (después de Auth).
    "apps.taller_home.middleware.ImpersonacionMiddleware",
    # Sprint de pendientes 2026-09-28: última actividad (quién está en línea).
    # Después de la impersonación para leer al super_admin real.
    "cuentas.middleware.PresenciaMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "el_taller.urls"
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "interfono.context_processors.vapid_public_key",
                "interfono.context_processors.notificaciones_no_leidas",
                "auth_google.context_processors.google_oauth_configurado",
                "cuentas.context_processors.permisos_modulos",
                "cuentas.context_processors.sidebar_orden",
                "cuentas.context_processors.novedades_badge",
                "buzon.context_processors.buzon_no_leidos",
                "apps.recados.context_processors.recados_no_leidos",
                "apps.el_pizarron.context_processors.mandados_badge",
                "lib.aviso_deploy.contexto_aviso_deploy",
                "lib.version.contexto_version",
                "apps.taller_home.context_processors.sidebar_grupos",
                "apps.taller_home.context_processors.pestanas",
                "apps.taller_home.context_processors.salud_sistema",
                "cuentas.context_processors.formato_hora",
            ],
            "builtins": ["cuentas.templatetags.horas"],
        },
    },
]

ASGI_APPLICATION = "el_taller.asgi.application"
WSGI_APPLICATION = "el_taller.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ["POSTGRES_DB"],
        "USER": os.environ["POSTGRES_USER"],
        "PASSWORD": os.environ["POSTGRES_PASSWORD"],
        "HOST": os.environ.get("POSTGRES_HOST", "postgres"),
        "PORT": os.environ.get("POSTGRES_PORT", "5432"),
        "CONN_MAX_AGE": 60,
    }
}

AUTH_USER_MODEL = "cuentas.Usuario"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
     "OPTIONS": {"min_length": 10}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
]

LOGIN_URL = "/sign-in"
LOGIN_REDIRECT_URL = "/"
LOGOUT_REDIRECT_URL = "/sign-in"

SESSION_COOKIE_NAME = "taller_session"
CSRF_COOKIE_NAME = "taller_csrftoken"
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG
CSRF_TRUSTED_ORIGINS = [f"https://{h}" for h in ALLOWED_HOSTS if "." in h]

REDIS_URL = os.environ.get("REDIS_URL", "redis://redis:6379/0")
CACHES = {"default": {"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": REDIS_URL}}
SESSION_ENGINE = "django.contrib.sessions.backends.cached_db"

LANGUAGE_CODE = "es-mx"
TIME_ZONE = "America/Mexico_City"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]
# Nombres con huella (`ui.3f2a….js`): el service worker guarda `/static/` primero
# en caché, así que sin huella un navegador puede quedarse con el JS anterior tras un
# deploy. Un `{% static %}` a un archivo que no existe es un 500: lo vigila
# `tests/test_estaticos_produccion.py`.
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
LOGIN_RATELIMIT = {"limite": 5, "ventana_seg": 60 * 15}

# URL pública de El Taller. La usa `lib.almacen` para armar los enlaces
# absolutos de las imágenes que Google baja al convertir un PDF (no hay
# `request` en el generador del documento). Mismo patrón que en La Gerencia.
from lib.urls_canonicas import normalizar_url_heredada  # noqa: E402

# Un `.env` con el dominio retirado (*.ninomeando.com) se corrige solo.
TALLER_URL = normalizar_url_heredada(os.environ.get("TALLER_URL", "https://taller.learningcenter.mx/"))

# El Almacén (S-Medios-V1): carpeta donde viven los medios en disco. El
# contenedor la monta desde `./data/media` del host; mudarla a otro disco es
# cambiar esta variable y mover la carpeta. Ver `lib/almacen.py`.
MEDIOS_DIR = os.environ.get("MEDIOS_DIR", "/app/medios")

SECURE_BROWSER_XSS_FILTER = True
SECURE_CONTENT_TYPE_NOSNIFF = True
# Django manda `same-origin` por defecto y con ésa el navegador no envía Referer a
# otros orígenes: los mosaicos de OpenStreetMap contestan 403 «Access blocked».
# Cross-origin sale sólo el origen (nunca la ruta). Ver `static/js/mapa_tiles.js`.
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"
# SAMEORIGIN y no DENY desde S-Pendientes-Sep28: las pestañas de El Taller son
# marcos de la misma página, y con DENY el navegador no pinta ninguno. Otro sitio
# sigue sin poder incrustar El Taller (el clickjacking queda igual de cerrado).
# La Gerencia se queda en DENY: no lleva pestañas.
X_FRAME_OPTIONS = "SAMEORIGIN"
if not DEBUG:
    SECURE_HSTS_SECONDS = 31536000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "INFO"},
}

import os
from pathlib import Path
import sys

from django.core.exceptions import ImproperlyConfigured

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent

# Optimización técnica para pruebas automatizadas:
# Al ejecutar 'manage.py test', se emplea MD5PasswordHasher para acelerar la suite
# de pruebas (evitando los cálculos costosos de PBKDF2 que retrasan la ejecución).
if 'test' in sys.argv:
    PASSWORD_HASHERS = [
        'django.contrib.auth.hashers.MD5PasswordHasher',
    ]

# Límite de intentos en el login y en los pedidos públicos (principal/servicios/limites.py).
# En las pruebas se apaga para que la suite no se bloquee sola; sus propias pruebas lo encienden.
LIMITES_INTENTOS_ACTIVOS = 'test' not in sys.argv

# Alertas de vencimiento de los lotes de bodega (principal/servicios/inventario.py):
# rojo si vence en 1 día o menos (o ya venció), amarillo si vence en 3 días o menos.
INVENTARIO_DIAS_ALERTA_ROJA = 1
INVENTARIO_DIAS_ALERTA_AMARILLA = 3

# Caja del panel (principal/static/js/panel/caja.js):
# - CAJA_BALANZA_MODO: qué traen los dígitos 8 a 12 de las etiquetas de la balanza (EAN-13 que
#   empieza por 2): 'peso' = gramos (lo más común) o 'precio' = valor total en pesos.
# - CAJA_ANCHO_TICKET: ancho del papel de la impresora térmica en mm (58 u 80), si la caja no elige otro.
CAJA_BALANZA_MODO = os.environ.get('CAJA_BALANZA_MODO', 'peso').strip().lower()
if CAJA_BALANZA_MODO not in ('peso', 'precio'):
    CAJA_BALANZA_MODO = 'peso'
CAJA_ANCHO_TICKET = 58 if os.environ.get('CAJA_ANCHO_TICKET', '80').strip() == '58' else 80

# Contacto de la tienda (TIENDA_WHATSAPP solo dígitos con código de país, p. ej. 57300...; TIENDA_TELEFONO
# como se muestra, p. ej. "300 000 0000"). Vacíos: la tienda no muestra el botón de WhatsApp ni el número.
TIENDA_WHATSAPP = ''.join(c for c in os.environ.get('TIENDA_WHATSAPP', '') if c.isdigit())
TIENDA_TELEFONO = os.environ.get('TIENDA_TELEFONO', '').strip()

# Descuento máximo (en % de la venta) que puede dar un cajero o bodeguero; el administrador no
# tiene tope (principal/permisos.py, descuento_maximo).
try:
    DESCUENTO_MAXIMO_PERSONAL_PCT = max(0, min(100, int(os.environ.get('DESCUENTO_MAXIMO_PERSONAL_PCT', '10'))))
except ValueError:
    DESCUENTO_MAXIMO_PERSONAL_PCT = 10

# --- 1. VARIABLES DE ENTORNO (.env) ---
# Compatible con django-environ o con os.environ para que cualquier persona pueda ejecutar el proyecto.
try:
    import environ
    env = environ.Env()
    env_file = os.path.join(BASE_DIR, '.env')
    if os.path.exists(env_file):
        environ.Env.read_env(env_file)
except ImportError:
    class EnvFallback:
        def __call__(self, key, default=None):
            return os.environ.get(key, default)
    env = EnvFallback()


def _env_bool(nombre, defecto):
    """Lee una variable de entorno como booleano ('1', 'true', 'yes', 'on')."""
    return str(os.environ.get(nombre, str(defecto))).strip().lower() in ('1', 'true', 'yes', 'on')


def _env_lista(nombre, defecto=''):
    """Lee una variable de entorno separada por comas como lista."""
    return [v.strip() for v in str(os.environ.get(nombre, defecto)).split(',') if v.strip()]


# NOTA TÉCNICA PARA EL EQUIPO:
# Se usa 'DJANGO_DEBUG' en lugar de 'DEBUG' porque en Windows/VS Code la variable del sistema
# DEBUG suele valer 'release'. Por defecto es False: si alguien publica sin .env, el sitio no
# muestra el detalle de los errores. Para desarrollar, ponga DJANGO_DEBUG=True en el .env.
# Las pruebas ('manage.py test') sí arrancan en modo desarrollo para no exigir SECRET_KEY ni HTTPS.
DEBUG = _env_bool('DJANGO_DEBUG', 'test' in sys.argv)

# La clave secreta de producción viene del entorno (.env o variable del servidor).
# La clave de respaldo solo sirve en desarrollo: con DEBUG=False el servidor no arranca sin una propia.
SECRET_KEY = env('SECRET_KEY', default='')
if not SECRET_KEY:
    if not DEBUG:
        if not os.path.exists(os.path.join(BASE_DIR, '.env')) and 'DJANGO_DEBUG' not in os.environ:
            raise ImproperlyConfigured(
                'No se encontró el archivo .env, así que el proyecto arrancó en modo producción y pide '
                'una SECRET_KEY propia.\n'
                '  - En su computador (desarrollo): copie la plantilla y deje DJANGO_DEBUG=True:\n'
                '        copy .env.example .env      (Windows)\n'
                '        cp .env.example .env        (Linux, macOS o Git Bash)\n'
                '  - En el servidor (producción): cree el .env con DJANGO_DEBUG=False y una SECRET_KEY nueva.\n'
                'Más detalles en README.md, sección «Variables de entorno».'
            )
        raise ImproperlyConfigured(
            'Falta SECRET_KEY: defínala en el archivo .env o como variable de entorno del servidor '
            '(genere una con: python -c "from django.core.management.utils import '
            'get_random_secret_key as g; print(g())"). Para desarrollar en su computador ponga '
            'DJANGO_DEBUG=True en el .env.'
        )
    SECRET_KEY = 'django-insecure-_up6x&lapw^956f!#*n^f9t+8y@#gnb9%dj8y03-658diwbd$4'

# Hosts permitidos desde DJANGO_ALLOWED_HOSTS (separados por coma). Sin comodín '*':
# un Host arbitrario permitiría envenenar los enlaces del correo de recuperación de contraseña.
ALLOWED_HOSTS = _env_lista('DJANGO_ALLOWED_HOSTS', '127.0.0.1,localhost,testserver')

# Application definition
INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'principal',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

if not DEBUG:
    # En producción WhiteNoise sirve el CSS, JS e imágenes (runserver no se usa); debe ir
    # justo después de SecurityMiddleware. En desarrollo los sirve runserver.
    MIDDLEWARE.insert(1, 'whitenoise.middleware.WhiteNoiseMiddleware')

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [
            BASE_DIR / 'principal' / 'templates',
        ],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'principal.contexto.tienda',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'

# Base de datos SQLite. El archivo se elige con DJANGO_DB_NAME (ruta absoluta o relativa a la
# carpeta del proyecto); por defecto 'fruteria.sqlite3'.
#   - journal_mode=WAL: quien lee (el panel cada 10 s) no bloquea a quien escribe (la caja).
#   - transaction_mode=IMMEDIATE: cada transacción reserva la escritura al empezar, así dos ventas
#     al mismo tiempo esperan su turno (timeout) en vez de fallar con «database is locked».
_nombre_bd = Path(str(env('DJANGO_DB_NAME', default='') or '').strip() or 'fruteria.sqlite3')
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': _nombre_bd if _nombre_bd.is_absolute() else BASE_DIR / _nombre_bd,
        'OPTIONS': {
            'transaction_mode': 'IMMEDIATE',
            'timeout': 20,
            'init_command': 'PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL',
        },
    }
}

# Password validation
AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
        'OPTIONS': {
            'min_length': 8,
        },
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]

# Backends de autenticación (soporta inicio de sesión por nombre de usuario o correo electrónico)
# Un solo backend: ya acepta usuario o correo, y revisa que el perfil esté activo. Con el
# ModelBackend de respaldo, una cuenta con perfil «inactivo» volvía a entrar por ahí.
AUTHENTICATION_BACKENDS = [
    'principal.backends.EmailOrUsernameModelBackend',
]

# Seguridad de sesiones para empleados y administradores
SESSION_COOKIE_AGE = 86400  # 24 horas de vigencia máxima de sesión
SESSION_EXPIRE_AT_BROWSER_CLOSE = True  # Cierre automático de sesión al cerrar el navegador
SESSION_COOKIE_HTTPONLY = True  # Protección contra robo de cookies vía JavaScript (XSS)

# --- 2. HTTPS EN PRODUCCIÓN (lista de despliegue de Django y 'manage.py check --deploy') ---
if not DEBUG:
    # Las cookies de sesión y CSRF solo viajan por HTTPS.
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    # Redirige http:// a https://. Póngalo en False solo si el proxy o el hosting ya redirige.
    SECURE_SSL_REDIRECT = _env_bool('DJANGO_SECURE_SSL_REDIRECT', True)
    # HSTS: el navegador recordará usar solo HTTPS durante estos segundos. Se empieza con
    # 1 hora; súbalo (p. ej. 31536000 = 1 año) cuando confirme que todo el sitio funciona por HTTPS.
    SECURE_HSTS_SECONDS = int(os.environ.get('DJANGO_SECURE_HSTS_SECONDS', '3600'))
    # Actívelos solo cuando TODOS los subdominios usen HTTPS (difícil de revertir); mientras
    # estén en False, 'check --deploy' mostrará los avisos security.W005 y security.W021.
    SECURE_HSTS_INCLUDE_SUBDOMAINS = _env_bool('DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS', False)
    SECURE_HSTS_PRELOAD = _env_bool('DJANGO_SECURE_HSTS_PRELOAD', False)
    # Solo si un proxy (IIS, Nginx, hosting) atiende el HTTPS y reenvía la cabecera X-Forwarded-Proto.
    if _env_bool('DJANGO_DETRAS_DE_PROXY', False):
        SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
    # Cuántos proxies propios (IIS, Nginx, el del hosting) hay delante de Django: la IP del
    # visitante es la que agregó el último de ellos en X-Forwarded-For (servicios/limites.py).
    try:
        PROXIES_CONFIABLES = max(1, int(os.environ.get('DJANGO_PROXIES_CONFIABLES', '1') or 1))
    except ValueError:
        PROXIES_CONFIABLES = 1
    # Orígenes extra autorizados para formularios POST (p. ej. https://www.midominio.com).
    CSRF_TRUSTED_ORIGINS = _env_lista('DJANGO_CSRF_TRUSTED_ORIGINS')

# Internationalization
LANGUAGE_CODE = 'es-co'
TIME_ZONE = 'America/Bogota'
USE_I18N = True
USE_TZ = True

# --- 3. ARCHIVOS ESTÁTICOS (CSS, JavaScript, imágenes) ---
STATIC_URL = '/static/'
# 'python manage.py collectstatic' copia aquí todos los estáticos para publicarlos (no se sube a git).
STATIC_ROOT = BASE_DIR / 'staticfiles'
STORAGES = {
    'default': {
        'BACKEND': 'django.core.files.storage.FileSystemStorage',
    },
    'staticfiles': {
        # En producción WhiteNoise los sirve comprimidos (gzip/brotli); en desarrollo, como siempre.
        'BACKEND': (
            'django.contrib.staticfiles.storage.StaticFilesStorage' if DEBUG
            else 'whitenoise.storage.CompressedStaticFilesStorage'
        ),
    },
}

# Redirecciones de autenticación
LOGIN_URL = '/accounts/login/'
LOGIN_REDIRECT_URL = '/dashboard/'
LOGOUT_REDIRECT_URL = '/'

# --- 4. CORREO (MAILERS, Django 6.1) ---
# Los ajustes EMAIL_HOST, EMAIL_PORT, EMAIL_BACKEND... quedaron obsoletos en Django 6.1.
# Las variables del .env conservan sus nombres (EMAIL_HOST_USER, EMAIL_HOST_PASSWORD).
_correo_usuario = env('EMAIL_HOST_USER', default='alpasofruteria029@gmail.com')
_correo_clave = env('EMAIL_HOST_PASSWORD', default='')

if _correo_clave:
    MAILERS = {
        'default': {
            'BACKEND': 'django.core.mail.backends.smtp.EmailBackend',
            'OPTIONS': {
                'host': 'smtp.gmail.com',
                'port': 587,
                'use_tls': True,
                'username': _correo_usuario,
                'password': _correo_clave,
                'timeout': 15,
            },
        },
    }
else:
    # Sin contraseña SMTP, Gmail rechaza el envío y "¿Olvidaste tu contraseña?" daba error 500.
    # En ese caso el correo se imprime en la terminal del servidor. 'check --deploy' avisa
    # (mail.E001) si se intenta publicar así.
    MAILERS = {
        'default': {
            'BACKEND': 'django.core.mail.backends.console.EmailBackend',
        },
    }

DEFAULT_FROM_EMAIL = env('DEFAULT_FROM_EMAIL', default='Al Paso Frutería <alpasofruteria029@gmail.com>')
SERVER_EMAIL = _correo_usuario

# Los enlaces de recuperación de contraseña (por correo o generados por el administrador)
# vencen en 1 hora y dejan de servir apenas se cambia la contraseña.
PASSWORD_RESET_TIMEOUT = 3600

# --- 5. COPIAS DE SEGURIDAD CIFRADAS ---
# Carpeta local de copias (no se sube a git) y, opcional, una carpeta sincronizada con la
# nube (OneDrive / Google Drive), p. ej. C:\Users\usuario\OneDrive\Respaldos Al Paso.
RESPALDO_CARPETA = os.environ.get('RESPALDO_CARPETA', '').strip() or str(BASE_DIR / 'respaldos')
RESPALDO_CARPETA_NUBE = os.environ.get('RESPALDO_CARPETA_NUBE', '').strip()
# Clave de las copias automáticas (comando copia_seguridad). Mínimo 12 caracteres.
# Si se pierde, esas copias no se pueden abrir: guárdela también fuera de este equipo.
RESPALDO_CLAVE = env('RESPALDO_CLAVE', default='')
try:
    # Mínimo 1: con 0 se borraba también la copia recién hecha; un valor mal escrito no tumba el sitio.
    RESPALDO_CONSERVAR = max(1, int(os.environ.get('RESPALDO_CONSERVAR', '14')))
except ValueError:
    RESPALDO_CONSERVAR = 14

# --- 6. REGISTRO DE ERRORES (LOGGING) ---
# Correos que reciben el detalle de cada error 500 en producción (DJANGO_ADMINS, separados por coma).
ADMINS = _env_lista('DJANGO_ADMINS')

# Con DEBUG=False, la configuración por defecto de Django NO imprime los errores en la consola:
# solo los envía a ADMINS. Aquí se imprimen siempre (y opcionalmente en un archivo) y además se
# envían por correo a ADMINS cuando DEBUG=False.
_handlers_django = ['consola', 'correo_admins']
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'simple': {'format': '{asctime} {levelname} {name}: {message}', 'style': '{'},
        'django.server': {
            '()': 'django.utils.log.ServerFormatter',
            'format': '[{server_time}] {message}',
            'style': '{',
        },
    },
    'filters': {
        'require_debug_false': {'()': 'django.utils.log.RequireDebugFalse'},
    },
    'handlers': {
        'consola': {'class': 'logging.StreamHandler', 'formatter': 'simple'},
        'correo_admins': {
            'level': 'ERROR',
            'filters': ['require_debug_false'],
            'class': 'django.utils.log.AdminEmailHandler',
        },
        'django.server': {'class': 'logging.StreamHandler', 'formatter': 'django.server'},
    },
    'root': {'handlers': ['consola'], 'level': 'WARNING'},
    'loggers': {
        'django': {
            'handlers': _handlers_django,
            'level': os.environ.get('DJANGO_LOG_LEVEL', 'INFO'),
            'propagate': False,
        },
        'django.server': {'handlers': ['django.server'], 'level': 'INFO', 'propagate': False},
        # Eventos de la app (p. ej. quién descargó o restauró una copia de seguridad).
        'principal': {'handlers': _handlers_django, 'level': 'INFO', 'propagate': False},
    },
}

# Archivo de registro opcional (p. ej. DJANGO_LOG_FILE=logs/django.log): rota cada 5 MB, guarda 5 copias.
_archivo_log = os.environ.get('DJANGO_LOG_FILE', '').strip()
if _archivo_log:
    _ruta_log = Path(_archivo_log) if os.path.isabs(_archivo_log) else BASE_DIR / _archivo_log
    _ruta_log.parent.mkdir(parents=True, exist_ok=True)
    LOGGING['handlers']['archivo'] = {
        'class': 'logging.handlers.RotatingFileHandler',
        'filename': str(_ruta_log),
        'maxBytes': 5 * 1024 * 1024,
        'backupCount': 5,
        'encoding': 'utf-8',
        'formatter': 'simple',
    }
    _handlers_django.append('archivo')
    LOGGING['root']['handlers'].append('archivo')

"""Variables de entorno (lee .env si existe, sin dependencias extra)."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_env() -> None:
    f = ROOT / ".env"
    if not f.exists():
        return
    for line in f.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())


_load_env()

ENTORNOS = ("local", "demo", "produccion")
ENTORNO = os.environ.get("ENTORNO", "local")
# DATABASE_URL es la del rol de aplicación (sin privilegios, sujeto a RLS); DATABASE_URL_ADMIN, la del dueño del esquema.
DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://estudia_app:estudia_app@127.0.0.1:5433/estudia")
DATABASE_URL_ADMIN = os.environ.get("DATABASE_URL_ADMIN", "postgresql://estudia:estudia@127.0.0.1:5433/estudia")
TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "postgresql://estudia_app:estudia_app@127.0.0.1:5433/estudia_test")
# Pool de conexiones del rol de aplicación (estudia/db.py). Pequeño: el intermediario de Supabase en modo sesión (plan gratuito)
# admite pocas conexiones en total, y la web y el trabajador comparten ese tope.
DB_POOL_MIN = int(os.environ.get("DB_POOL_MIN", "1"))
DB_POOL_MAX = int(os.environ.get("DB_POOL_MAX", "4"))
DB_POOL_ESPERA_S = float(os.environ.get("DB_POOL_ESPERA_S", "15"))
# Peticiones que pueden esperar un cupo a la vez; la siguiente falla al instante (503). Cada una ocupa un hilo del servidor (AnyIO
# tiene 40) y las que ya tienen conexión necesitan otro para correr su endpoint: la cola debe dejar hilos libres (ADR 0011). 0 = sin tope.
DB_POOL_COLA = int(os.environ.get("DB_POOL_COLA", "24"))
BASE_URL = os.environ.get("BASE_URL", "http://localhost:8000")
# Número de WhatsApp del sitio público (la landing no toca la base); None = sin enlace.
WHATSAPP_PUBLICO = os.environ.get("WHATSAPP_PUBLICO") or None
SECRET_KEY_POR_DEFECTO = "cambia-esto-en-cualquier-despliegue"
SECRET_KEY = os.environ.get("SECRET_KEY", SECRET_KEY_POR_DEFECTO)
SECRET_KEY_ANTERIOR = os.environ.get("SECRET_KEY_ANTERIOR", "")
NEGOCIO_POR_DEFECTO = os.environ.get("NEGOCIO_POR_DEFECTO", "blissens")
# Proxies cuyas cabeceras X-Forwarded-* se aceptan (lo usa scripts/entrada.sh en uvicorn). Nunca «*».
TRUSTED_PROXIES = os.environ.get("TRUSTED_PROXIES", "127.0.0.1")
TICK_SECRETO = os.environ.get("TICK_SECRETO", "")
# Contraseña del rol de aplicación: solo se fija sola en local; en otros entornos la pone el operador.
CLAVE_ROL_APP = os.environ.get("CLAVE_ROL_APP", "estudia_app" if ENTORNO == "local" else "")
DATOS_REALES_DIR = ROOT / os.environ.get("DATOS_REALES_DIR", "datos_reales")
# Asistente (docs/prd-asistente.md): sin clave, sus rutas no se registran. El modelo de los pacientes puede ser otro (PRD §12, Q2).
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
ASISTENTE_MODELO = os.environ.get("ASISTENTE_MODELO", "claude-opus-5-5")
ASISTENTE_MODELO_PACIENTE = os.environ.get("ASISTENTE_MODELO_PACIENTE", "") or ASISTENTE_MODELO
ASISTENTE_MODELO_VISITANTE = os.environ.get("ASISTENTE_MODELO_VISITANTE", "") or "claude-haiku-5-5"  # el sitio público: el más barato
# Dónde corre el modelo: `anthropic` (la API de Claude, con ANTHROPIC_API_KEY) o `bedrock` (Amazon Bedrock, con la región en
# AWS_REGION y las credenciales de AWS: AWS_BEARER_TOKEN_BEDROCK, o el perfil o las variables de siempre).
ASISTENTE_PROVEEDOR = os.environ.get("ASISTENTE_PROVEEDOR", "anthropic").strip().lower()
# `falso`: un modelo de mentira para medir la latencia en local, sin red ni clave (estudia/asistente/falso.py). Nunca en producción.
def _entero_o(nombre: str, defecto: int) -> int:
    """Un entero del entorno; vacío o inválido da el valor por defecto (un `.env` mal escrito no debe tumbar la importación)."""
    try:
        return int(os.environ.get(nombre, "").strip())
    except ValueError:
        return defecto


ASISTENTE_FALSO_DEMORA_MS = _entero_o("ASISTENTE_FALSO_DEMORA_MS", 4000)
AWS_REGION = os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION", "")


def en_bedrock() -> bool:
    return ASISTENTE_PROVEEDOR == "bedrock"


def asistente_configurado() -> bool:
    """¿Hay con qué llamar al modelo? Sin esto las rutas del asistente no existen. El proveedor `falso` no necesita clave,
    pero solo cuenta como configurado en local (ni en demo ni en producción)."""
    if ASISTENTE_PROVEEDOR == "falso":
        return ENTORNO == "local"
    return bool(AWS_REGION) if en_bedrock() else bool(ANTHROPIC_API_KEY)

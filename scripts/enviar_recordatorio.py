import os
import json
import smtplib
import urllib.request
import urllib.parse
from datetime import datetime, timedelta
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

# --- CONFIGURACIÓN DESDE GITHUB SECRETS ---
SUPABASE_URL = os.environ.get("SUPABASE_URL", "").strip().rstrip("/")
SUPABASE_KEY = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "").strip()

SMTP_HOST = os.environ.get("SMTP_HOST", "smtp-relay.brevo.com").strip()
SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
SMTP_USER = os.environ.get("SMTP_USER", "").strip()
SMTP_PASS = os.environ.get("SMTP_PASS", "").strip()

# IMPORTANTE: Aquí va tu correo REAL VERIFICADO en Brevo (no @smtp-brevo.com)
SMTP_FROM = os.environ.get("SMTP_FROM", "pquispeh16227@gmail.com").strip()

HEADERS = {
    "apikey": SUPABASE_KEY,
    "Authorization": f"Bearer {SUPABASE_KEY}",
    "Content-Type": "application/json",
}

def supabase_get(endpoint):
    url = f"{SUPABASE_URL}/rest/v1/{endpoint}"
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req) as resp:
        return json.loads(resp.read().decode("utf-8"))

def main():
    # Fecha actual en hora de Perú (UTC-5)
    ahora_pe = datetime.utcnow() - timedelta(hours=5)
    hoy_str = ahora_pe.strftime("%Y-%m-%d")
    fecha_formato = ahora_pe.strftime("%d/%m/%Y")

    # 1. Leer configuración global de Supabase
    try:
        cfg_rows = supabase_get("configuracion_oi?clave=eq.global&select=valor")
        cfg = cfg_rows[0]["valor"] if cfg_rows else {}
    except Exception as e:
        print(f"Aviso al leer configuracion_oi: {e}")
        cfg = {}

    # Verificar si hoy es feriado
    feriados = cfg.get("feriados", [])
    if hoy_str in feriados:
        print(f"Hoy ({hoy_str}) es feriado. No se envía recordatorio.")
        return

    # 2. Leer catálogo de personal desde Supabase
    personal = supabase_get("personal?select=*")

    destinatarios_to = []
    destinatarios_cc = []

    for p in personal:
        # Omitir personal inactivo si la columna existe
        if p.get("activo") is False:
            continue

        correo = (p.get("correo_outlook") or p.get("correo") or p.get("email") or "").strip()
        rol = (p.get("rol") or "").strip().lower()
        if not correo or "@" not in correo:
            continue

        # Ignorar correos de ejemplo si quedara alguno
        if "@tuempresa.com" in correo:
            continue

        if rol in ("titular", "suplente", "almacen", "almacén", "técnico", "tecnico"):
            destinatarios_to.append(correo)
        elif rol in ("administrador", "admin", "supervisor"):
            destinatarios_cc.append(correo)

    # Eliminar duplicados manteniendo orden
    destinatarios_to = list(dict.fromkeys(destinatarios_to))
    destinatarios_cc = list(dict.fromkeys(destinatarios_cc))

    if not destinatarios_to and not destinatarios_cc:
        print("No se encontraron correos válidos en la tabla personal.")
        return

    # Si no hay 'To', mover los 'CC' a 'To'
    if not destinatarios_to:
        destinatarios_to = destinatarios_cc
        destinatarios_cc = []

    # 3. Construir el correo HTML
    asunto = f"Recordatorio 8:00 AM: Verificación Ambiental y Cloro ({fecha_formato})"

    html = f"""
    <html>
      <body style="font-family: Arial, sans-serif; color: #1f2937; line-height: 1.5;">
        <h2 style="color: #0369a1; margin-bottom: 8px;">Recordatorio Diario OI — {fecha_formato}</h2>
        <p>Buenos días,</p>
        <p>Se recuerda realizar las actividades programadas para hoy en el marco de la <strong>Verificación Ambiental y Cloro</strong>:</p>
        <ul>
          <li>Registro de condiciones ambientales en los puntos asignados.</li>
          <li>Control y registro de cloro residual libre.</li>
          <li>Verificación de vigencia metrológica de equipos antes de salir a campo.</li>
        </ul>
        <p style="margin-top: 16px;">
          Puedes ingresar al portal aquí:
          <a href="https://calidad-de-agua-sage.vercel.app" style="color: #0284c7; font-weight: bold;">
            Portal de Calidad de Agua
          </a>
        </p>
        <hr style="border: none; border-top: 1px solid #e5e7eb; margin: 20px 0;">
        <p style="font-size: 12px; color: #6b7280;">
          Este es un mensaje automático enviado por el sistema de seguimiento OI a las 8:00 AM.
        </p>
      </body>
    </html>
    """

    msg = MIMEMultipart("alternative")
    msg["Subject"] = asunto
    msg["From"] = SMTP_FROM
    msg["To"] = ", ".join(destinatarios_to)
    if destinatarios_cc:
        msg["Cc"] = ", ".join(destinatarios_cc)

    msg.attach(MIMEText(html, "html", "utf-8"))

    todos_destinatarios = list(dict.fromkeys(destinatarios_to + destinatarios_cc))

    # 4. Enviar mediante SMTP (Brevo)
    with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as server:
        server.starttls()
        server.login(SMTP_USER, SMTP_PASS)
        server.sendmail(SMTP_FROM, todos_destinatarios, msg.as_string())

    print(f"Correo enviado exitosamente desde {SMTP_FROM} a: {destinatarios_to} (CC: {destinatarios_cc})")

if __name__ == "__main__":
    main()

import os
import json
import smtplib
import urllib.request
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from datetime import datetime, timedelta, timezone

# Variables de entorno configuradas en GitHub Secrets / .yml
SUPABASE_URL = os.environ["SUPABASE_URL"].rstrip("/")
SUPABASE_KEY = os.environ["SUPABASE_SERVICE_ROLE_KEY"]
SMTP_HOST = os.environ["SMTP_HOST"]
SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
SMTP_USER = os.environ["SMTP_USER"]
SMTP_PASS = os.environ["SMTP_PASS"]

# Remitente verificado en Brevo (NO usar ca2e82001@smtp-brevo.com)
SMTP_FROM = os.environ.get("SMTP_FROM", "pquispeh16227@13250178.brevo.com")

# Zona horaria oficial de Perú (UTC-5)
PERU_TZ = timezone(timedelta(hours=-5))


def supabase_get(endpoint: str):
    """Realiza una consulta GET a la API REST de Supabase."""
    url = f"{SUPABASE_URL}/rest/v1/{endpoint}"
    req = urllib.request.Request(
        url,
        headers={
            "apikey": SUPABASE_KEY,
            "Authorization": f"Bearer {SUPABASE_KEY}",
            "Content-Type": "application/json",
        },
        method="GET",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def get_sunday_anchor(dt: datetime) -> str:
    """Devuelve la fecha YYYY-MM-DD del domingo que inicia la semana."""
    # En Python weekday(): Lunes=0 ... Sábado=5, Domingo=6
    days_since_sunday = (dt.weekday() + 1) % 7
    sunday = dt - timedelta(days=days_since_sunday)
    return sunday.strftime("%Y-%m-%d")


def is_valid_email(email: str) -> bool:
    """Valida que exista un correo real y descarta placeholders."""
    if not email:
        return False
    clean = email.strip().lower()
    if "@" not in clean:
        return False
    if "tuempresa.com" in clean:
        return False
    return True


def enviar_correo(destinatarios: list[str], copias: list[str], asunto: str, html_body: str):
    """Envía el correo HTML usando SMTP (Brevo) con el remitente verificado."""
    msg = MIMEMultipart("alternative")
    msg["Subject"] = asunto
    msg["From"] = SMTP_FROM
    msg["To"] = ", ".join(destinatarios)
    if copias:
        msg["Cc"] = ", ".join(copias)

    msg.attach(MIMEText(html_body, "html", "utf-8"))

    todos = list(dict.fromkeys(destinatarios + copias))
    with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=30) as server:
        server.starttls()
        # Se inicia sesión con SMTP_USER, pero se envía desde SMTP_FROM
        server.login(SMTP_USER, SMTP_PASS)
        server.sendmail(SMTP_FROM, todos, msg.as_string())


def main():
    ahora = datetime.now(PERU_TZ)
    hoy_str = ahora.strftime("%Y-%m-%d")
    hoy_display = ahora.strftime("%d/%m/%Y")

    # 1. Evitar fines de semana (Sábado=5, Domingo=6)
    if ahora.weekday() >= 5:
        print(f"Hoy ({hoy_str}) es fin de semana. No se envía recordatorio.")
        return

    # 2. Leer configuración global y validar feriados ('feriados' o 'holidays')
    try:
        cfg_rows = supabase_get("configuracion_oi?clave=eq.global&select=valor")
        cfg = cfg_rows[0]["valor"] if cfg_rows else {}
    except Exception as e:
        print(f"Aviso al leer configuracion_oi: {e}")
        cfg = {}

    lista_feriados = cfg.get("feriados") or cfg.get("holidays") or []
    if hoy_str in lista_feriados:
        print(f"Hoy ({hoy_str}) es feriado. No se envía recordatorio.")
        return

    # 3. Buscar la programación semanal correspondiente a hoy
    sunday_anchor = get_sunday_anchor(ahora)
    try:
        prog_rows = supabase_get(
            f"programacion_semanal?semana_anchor=eq.{sunday_anchor}&select=*"
        )
    except Exception as e:
        print(f"Error al leer programacion_semanal: {e}")
        return

    if not prog_rows:
        print(
            f"No se encontró programación para la semana {sunday_anchor} (hoy {hoy_str})."
        )
        return

    turno = prog_rows[0]
    titular = (turno.get("titular") or "").strip()
    suplente = (turno.get("suplente") or "").strip()
    print(f"Programación encontrada para hoy ({hoy_str}): {turno}")

    # 4. Obtener correos reales desde la tabla personal
    try:
        personal_rows = supabase_get(
            "personal?activo=eq.true&select=nombre,rol,correo_outlook"
        )
    except Exception as e:
        print(f"Error al leer tabla personal: {e}")
        return

    mapa_correos = {
        (p.get("nombre") or "").strip().lower(): (p.get("correo_outlook") or "").strip()
        for p in personal_rows
    }

    destinatarios = []
    for nombre in [titular, suplente]:
        correo = mapa_correos.get(nombre.lower(), "")
        if is_valid_email(correo) and correo not in destinatarios:
            destinatarios.append(correo)

    # Copia opcional a administradores si tienen correo real configurado
    copias = []
    for p in personal_rows:
        rol = (p.get("rol") or "").strip().lower()
        correo = (p.get("correo_outlook") or "").strip()
        if "admin" in rol and is_valid_email(correo):
            if correo not in destinatarios and correo not in copias:
                copias.append(correo)

    if not destinatarios:
        print(
            f"No hay correos válidos configurados para Titular='{titular}' ni Suplente='{suplente}'."
        )
        return

    # 5. Construir y enviar el correo HTML
    asunto = f"Recordatorio 8:00 AM: Verificación Ambiental y Cloro ({hoy_display})"
    html_body = f"""
    <div style="font-family: Arial, sans-serif; color: #24364b; line-height: 1.6; max-width: 600px;">
      <h2 style="color: #1d578f; margin-bottom: 10px;">
        Recordatorio Diario OI — {hoy_display}
      </h2>
      <p>Buenos días,</p>
      <p>
        Se recuerda realizar las actividades programadas para hoy en el marco de la
        <strong>Verificación Ambiental y Cloro</strong> (Formato GCFO120):
      </p>
      <div style="background: #eaf3ff; border-left: 4px solid #2878d0; padding: 12px 16px; margin: 16px 0;">
        <strong>Titular de turno:</strong> {titular}<br>
        <strong>Suplente de turno:</strong> {suplente}
      </div>
      <ul>
        <li>Registro de condiciones ambientales en los puntos asignados.</li>
        <li>Control y registro de cloro residual libre.</li>
        <li>Verificación de vigencia metrológica de equipos antes de salir a campo.</li>
      </ul>
      <p style="font-size: 12px; color: #7b8999; margin-top: 24px;">
        Este es un mensaje automático enviado por el sistema de seguimiento OI a las 8:00 AM.
      </p>
    </div>
    """

    enviar_correo(destinatarios, copias, asunto, html_body)
    print(
        f"Correo enviado exitosamente desde {SMTP_FROM} a Titular/Suplente: {destinatarios} (CC: {copias})"
    )


if __name__ == "__main__":
    main()

import os
import json
import smtplib
import urllib.request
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

# Correo REAL VERIFICADO en Brevo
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

def normalizar(texto):
    return (str(texto) if texto is not None else "").strip().lower()

def buscar_correo_persona(valor, personal_por_id, personal_por_nombre):
    """Busca el correo de una persona por ID o por nombre."""
    if valor is None or str(valor).strip() == "":
        return None
    clave_str = str(valor).strip()
    if clave_str in personal_por_id:
        return personal_por_id[clave_str]
    clave_norm = normalizar(clave_str)
    if clave_norm in personal_por_nombre:
        return personal_por_nombre[clave_norm]
    # Búsqueda parcial por nombre/apellido si no coincide exacto
    for nombre_norm, info in personal_por_nombre.items():
        if clave_norm in nombre_norm or nombre_norm in clave_norm:
            return info
    return None

def fila_corresponde_a_hoy(fila, hoy_date, hoy_str):
    """Evalúa si una fila de programacion_semanal aplica para la fecha de hoy."""
    # Caso 1: Columna de fecha exacta
    for col in ("fecha", "dia"):
        val = fila.get(col)
        if val and str(val).startswith(hoy_str):
            return True

    # Caso 2: Rango fecha_inicio / fecha_fin
    f_ini = fila.get("fecha_inicio") or fila.get("inicio_semana") or fila.get("semana_inicio")
    f_fin = fila.get("fecha_fin") or fila.get("fin_semana") or fila.get("semana_fin")
    if f_ini and f_fin:
        try:
            d_ini = datetime.strptime(str(f_ini)[:10], "%Y-%m-%d").date()
            d_fin = datetime.strptime(str(f_fin)[:10], "%Y-%m-%d").date()
            return d_ini <= hoy_date <= d_fin
        except ValueError:
            pass

    # Caso 3: Número de semana ISO del año (ej. columna 'semana' o 'nro_semana')
    sem = fila.get("semana") or fila.get("nro_semana") or fila.get("numero_semana")
    if sem is not None:
        try:
            if int(sem) == hoy_date.isocalendar()[1]:
                return True
        except ValueError:
            pass

    return False

def main():
    # Fecha actual en hora de Perú (UTC-5)
    ahora_pe = datetime.utcnow() - timedelta(hours=5)
    hoy_date = ahora_pe.date()
    hoy_str = ahora_pe.strftime("%Y-%m-%d")
    fecha_formato = ahora_pe.strftime("%d/%m/%Y")

    # 1. Leer configuración global y validar feriados
    try:
        cfg_rows = supabase_get("configuracion_oi?clave=eq.global&select=valor")
        cfg = cfg_rows[0]["valor"] if cfg_rows else {}
    except Exception as e:
        print(f"Aviso al leer configuracion_oi: {e}")
        cfg = {}

    if hoy_str in cfg.get("feriados", []):
        print(f"Hoy ({hoy_str}) es feriado. No se envía recordatorio.")
        return

    # 2. Leer catálogo de personal e indexar por ID y nombre
    personal = supabase_get("personal?select=*")
    personal_por_id = {}
    personal_por_nombre = {}
    destinatarios_cc = []

    for p in personal:
        if p.get("activo") is False:
            continue
        correo = (p.get("correo_outlook") or p.get("correo") or p.get("email") or "").strip()
        nombre = (p.get("nombre") or "").strip()
        rol = normalizar(p.get("rol"))
        pid = str(p.get("id", "")).strip()

        if not correo or "@" not in correo or "@tuempresa.com" in correo:
            continue

        info = {"nombre": nombre, "correo": correo, "rol": rol}
        if pid:
            personal_por_id[pid] = info
        if nombre:
            personal_por_nombre[normalizar(nombre)] = info

        if rol in ("administrador", "admin", "supervisor"):
            destinatarios_cc.append(correo)

    # 3. Leer programacion_semanal y encontrar turno de hoy
    programacion = supabase_get("programacion_semanal?select=*")
    fila_hoy = None
    for fila in programacion:
        if fila_corresponde_a_hoy(fila, hoy_date, hoy_str):
            fila_hoy = fila
            break

    destinatarios_to = []
    nombre_titular = "No asignado"
    nombre_suplente = "No asignado"

    if fila_hoy:
        print(f"Programación encontrada para hoy ({hoy_str}): {fila_hoy}")
        # Buscar campos de Titular y Suplente
        val_titular = (
            fila_hoy.get("titular_id")
            or fila_hoy.get("personal_titular_id")
            or fila_hoy.get("titular")
            or fila_hoy.get("inspector_titular")
        )
        val_suplente = (
            fila_hoy.get("suplente_id")
            or fila_hoy.get("personal_suplente_id")
            or fila_hoy.get("suplente")
            or fila_hoy.get("inspector_suplente")
        )

        info_t = buscar_correo_persona(val_titular, personal_por_id, personal_por_nombre)
        info_s = buscar_correo_persona(val_suplente, personal_por_id, personal_por_nombre)

        if info_t:
            destinatarios_to.append(info_t["correo"])
            nombre_titular = info_t["nombre"]
        if info_s:
            destinatarios_to.append(info_s["correo"])
            nombre_suplente = info_s["nombre"]
    else:
        print(f"No se encontró programación para hoy ({hoy_str}) en programacion_semanal.")
        if programacion:
            print(f"Columnas disponibles en programacion_semanal: {list(programacion[0].keys())}")
        return

    destinatarios_to = list(dict.fromkeys(destinatarios_to))
    destinatarios_cc = list(dict.fromkeys(c for c in destinatarios_cc if c not in destinatarios_to))

    if not destinatarios_to:
        print("Se encontró la programación de hoy, pero el Titular/Suplente no tienen correo válido (o tienen @tuempresa.com).")
        return

    # 4. Construir el correo HTML
    asunto = f"Recordatorio 8:00 AM: Verificación Ambiental y Cloro ({fecha_formato})"

    html = f"""
    <html>
      <body style="font-family: Arial, sans-serif; color: #1f2937; line-height: 1.5;">
        <h2 style="color: #0369a1; margin-bottom: 8px;">Recordatorio Diario OI — {fecha_formato}</h2>
        <p>Buenos días,</p>
        <p>Se recuerda realizar las actividades programadas para hoy en el marco de la <strong>Verificación Ambiental y Cloro</strong>:</p>
        <p style="background: #f0f9ff; padding: 10px 14px; border-left: 4px solid #0284c7; margin: 12px 0;">
          <strong>Titular de turno:</strong> {nombre_titular}<br>
          <strong>Suplente de turno:</strong> {nombre_suplente}
        </p>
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

    # 5. Enviar mediante SMTP (Brevo)
    with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as server:
        server.starttls()
        server.login(SMTP_USER, SMTP_PASS)
        server.sendmail(SMTP_FROM, todos_destinatarios, msg.as_string())

    print(f"Correo enviado exitosamente desde {SMTP_FROM} a Titular/Suplente: {destinatarios_to} (CC: {destinatarios_cc})")

if __name__ == "__main__":
    main()

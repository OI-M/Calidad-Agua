import os
import json
import smtplib
import urllib.request
from datetime import datetime, timedelta, timezone
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart

# Configuración desde GitHub Secrets
SUPABASE_URL = os.environ["SUPABASE_URL"].rstrip("/")
SUPABASE_KEY = os.environ["SUPABASE_SERVICE_ROLE_KEY"]
SMTP_HOST = os.environ.get("SMTP_HOST", "smtp.office365.com")
SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
SMTP_USER = os.environ["SMTP_USER"]
SMTP_PASS = os.environ["SMTP_PASS"]
APP_URL = "https://calidad-de-agua-sage.vercel.app"

# Zona horaria de Perú (UTC-5)
TZ_PERU = timezone(timedelta(hours=-5))
now_pe = datetime.now(TZ_PERU)
today_iso = now_pe.strftime("%Y-%m-%d")
today_display = now_pe.strftime("%d/%m/%Y")

def supabase_get(endpoint):
    url = f"{SUPABASE_URL}/rest/v1/{endpoint}"
    req = urllib.request.Request(
        url,
        headers={
            "apikey": SUPABASE_KEY,
            "Authorization": f"Bearer {SUPABASE_KEY}",
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(req) as resp:
        return json.loads(resp.read().decode("utf-8"))

def get_sunday_anchor(dt):
    # Domingo = 0 en JS; en Python weekday() Lunes=0 .. Domingo=6
    days_since_sunday = (dt.weekday() + 1) % 7
    sunday = dt - timedelta(days=days_since_sunday)
    return sunday.strftime("%Y-%m-%d")

def main():
    # 1. Leer configuración global
    cfg_rows = supabase_get("configuracion_oi?clave=eq.global&select=valor")
    cfg = cfg_rows[0]["valor"] if cfg_rows else {}

    # 2. Verificar si hoy es feriado
    holidays = cfg.get("holidays", [])
    if today_iso in holidays:
        print(f"Hoy {today_iso} es feriado. No se envían correos.")
        return

    # 3. Leer personal activo
    staff_rows = supabase_get("personal?activo=eq.true&select=nombre,rol,correo_outlook")
    email_map = {}
    admin_emails = []
    for s in staff_rows:
        nombre = (s.get("nombre") or "").strip().lower()
        correo = (s.get("correo_outlook") or "").strip()
        rol = (s.get("rol") or "").strip().lower()
        if correo and "@" in correo:
            email_map[nombre] = correo
            if "admin" in rol:
                admin_emails.append(correo)

    # 4. Obtener responsables de la semana
    anchor = get_sunday_anchor(now_pe)
    sched_rows = supabase_get(f"programacion_semanal?semana_anchor=eq.{anchor}&select=*")
    titular_name = sched_rows[0]["titular"] if sched_rows else "Por asignar"
    suplente_name = sched_rows[0]["suplente"] if sched_rows else "Por asignar"
    hora_prog = sched_rows[0].get("hora_programada", "08:15") if sched_rows else "08:15"

    storage_cfg = cfg.get("storageSchedule", {})
    almacen_name = storage_cfg.get("titular", "Sandro Calero")

    # 5. Revisar certificados próximos a vencer (<= 5 días) o vencidos
    alerts_html = []
    envs = cfg.get("environments", {})
    for env_name, env_cfg in envs.items():
        if env_cfg.get("hasEnv") is False:
            continue
        next_cal = env_cfg.get("nextCalDate")
        if next_cal:
            days_left = (datetime.strptime(next_cal, "%Y-%m-%d").date() - now_pe.date()).days
            if days_left < 0:
                alerts_html.append(f"<li><b style='color:#c94e54;'>VENCIDO:</b> {env_name} ({env_cfg.get('envInstrument','')}) venció hace {abs(days_left)} día(s).</li>")
            elif days_left <= 5:
                alerts_html.append(f"<li><b style='color:#d58a2b;'>PRÓXIMO A VENCER:</b> {env_name} ({env_cfg.get('envInstrument','')}) vence en {days_left} día(s).</li>")

    col_cfg = cfg.get("colorimeter", {})
    col_next = col_cfg.get("nextCalDate")
    if col_next:
        days_left = (datetime.strptime(col_next, "%Y-%m-%d").date() - now_pe.date()).days
        if days_left < 0:
            alerts_html.append(f"<li><b style='color:#c94e54;'>VENCIDO:</b> Colorímetro digital ({col_cfg.get('code','C228')}) venció hace {abs(days_left)} día(s).</li>")
        elif days_left <= 5:
            alerts_html.append(f"<li><b style='color:#d58a2b;'>PRÓXIMO A VENCER:</b> Colorímetro digital ({col_cfg.get('code','C228')}) vence en {days_left} día(s).</li>")

    # 6. Armar destinatarios
    to_emails = []
    for name in (titular_name, almacen_name):
        mail = email_map.get(name.strip().lower())
        if mail and mail not in to_emails:
            to_emails.append(mail)

    cc_emails = []
    sup_mail = email_map.get(suplente_name.strip().lower())
    if sup_mail and sup_mail not in to_emails:
        cc_emails.append(sup_mail)
    for am in admin_emails:
        if am not in to_emails and am not in cc_emails:
            cc_emails.append(am)

    if not to_emails and cc_emails:
        to_emails = [cc_emails.pop(0)]

    if not to_emails:
        print("No se encontraron correos válidos en la tabla personal.")
        return

    alerts_section = ""
    if alerts_html:
        alerts_section = f"""
        <div style="background:#fef2f2;border-left:4px solid #dc2626;padding:12px 15px;border-radius:6px;margin-top:16px;">
          <strong style="color:#991b1b;">Alertas Metrológicas de Calibración:</strong>
          <ul style="margin:6px 0 0;padding-left:18px;color:#7f1d1d;">
            {''.join(alerts_html)}
          </ul>
        </div>
        """

    html_body = f"""
    <div style="font-family:Arial,sans-serif;max-width:600px;margin:auto;border:1px solid #e8edf3;border-radius:10px;overflow:hidden;">
      <div style="background:#142b4a;color:#ffffff;padding:18px 22px;">
        <h2 style="margin:0;font-size:18px;">Recordatorio Diario · Control Ambiental OI</h2>
        <p style="margin:4px 0 0;font-size:12px;color:#93c5fd;">Formato GCFO120 · {today_display}</p>
      </div>
      <div style="padding:20px 22px;color:#24364b;font-size:14px;line-height:1.5;">
        <p>Buenos días,</p>
        <p>Este es el recordatorio automático de las <b>8:00 AM</b> para realizar la verificación de condiciones ambientales y calidad del agua correspondiente al día de hoy:</p>
        <ul>
          <li><b>Titular (Micro, Macro y Tanque Elevado):</b> {titular_name} (Hora ref: {hora_prog})</li>
          <li><b>Suplente:</b> {suplente_name}</li>
          <li><b>Responsable de Almacén:</b> {almacen_name}</li>
        </ul>
        {alerts_section}
        <p style="margin-top:20px;">
          <a href="{APP_URL}" style="background:#2878d0;color:#ffffff;text-decoration:none;padding:11px 18px;border-radius:8px;font-weight:bold;display:inline-block;">
            Ingresar al Sistema OI →
          </a>
        </p>
      </div>
    </div>
    """

    msg = MIMEMultipart("alternative")
    msg["Subject"] = f"Recordatorio 8:00 AM: Verificación Ambiental y Cloro ({today_display})"
    msg["From"] = SMTP_USER
    msg["To"] = ", ".join(to_emails)
    if cc_emails:
        msg["Cc"] = ", ".join(cc_emails)
    msg.attach(MIMEText(html_body, "html", "utf-8"))

    all_recipients = to_emails + cc_emails
    with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as server:
        server.starttls()
        server.login(SMTP_USER, SMTP_PASS)
        server.sendmail(SMTP_USER, all_recipients, msg.as_string())

    print(f"Correo enviado exitosamente a: {to_emails} (CC: {cc_emails})")

if __name__ == "__main__":
    main()

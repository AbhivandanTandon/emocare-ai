import html
import logging
import ssl
import certifi
import aiosmtplib
import httpx
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from app.core.config import settings

logger = logging.getLogger("emocare.email")


async def _send_email_brevo(to: str, subject: str, html_body: str) -> bool:
    """Send through Brevo's HTTPS API, avoiding blocked SMTP ports."""
    sender_email = settings.MAIL_FROM or settings.MAIL_USERNAME
    if not sender_email:
        logger.warning("Brevo sender not configured — skipping send to %s", to)
        return False

    payload = {
        "sender": {
            "email": sender_email,
            "name": settings.MAIL_FROM_NAME or "EmoCare AI",
        },
        "to": [{"email": to}],
        "subject": subject,
        "htmlContent": html_body,
    }

    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.post(
                "https://api.brevo.com/v3/smtp/email",
                headers={
                    "api-key": settings.BREVO_API_KEY,
                    "accept": "application/json",
                    "content-type": "application/json",
                },
                json=payload,
            )
        if response.status_code in (200, 201):
            logger.info("Email sent via Brevo → %s | %s", to, subject)
            return True
        logger.error(
            "Brevo email failed → %s: HTTP %s %s",
            to,
            response.status_code,
            response.text[:500],
        )
        return False
    except Exception as e:
        logger.error("Brevo email failed → %s: %s", to, e)
        return False


async def send_email(to: str, subject: str, html_body: str) -> bool:
    if settings.BREVO_API_KEY:
        return await _send_email_brevo(to, subject, html_body)

    if not settings.MAIL_USERNAME or not settings.MAIL_PASSWORD:
        logger.warning("Email not configured — skipping send to %s", to)
        return False
    try:
        # macOS-compatible SSL context using certifi certificates
        tls_context = ssl.create_default_context(cafile=certifi.where())

        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"]    = settings.MAIL_FROM
        msg["To"]      = to
        msg.attach(MIMEText(html_body, "html"))

        await aiosmtplib.send(
            msg,
            hostname=settings.MAIL_SERVER,
            port=settings.MAIL_PORT,
            username=settings.MAIL_USERNAME,
            password=settings.MAIL_PASSWORD,
            start_tls=True,
            tls_context=tls_context,
            timeout=15,
        )
        logger.info("Email sent → %s | %s", to, subject)
        return True
    except Exception as e:
        logger.error("Email failed → %s: %s", to, e)
        return False


# ── Template helpers ──────────────────────────────────────────

def _esc(value: str) -> str:
    return html.escape(str(value), quote=True)


def _wrap(title: str, body: str) -> str:
    return f"""
<html><body style="font-family:'Georgia',serif;background:#FFF8F0;margin:0;padding:0;">
<div style="max-width:560px;margin:40px auto;background:#fff;border-radius:12px;
            border:1px solid #DFC4A0;overflow:hidden;box-shadow:0 4px 24px rgba(74,37,8,.1);">
  <div style="background:linear-gradient(135deg,#C8844A,#A06830);padding:28px 32px;">
    <h1 style="color:#fff;margin:0;font-size:22px;font-weight:700;">EmoCare AI</h1>
    <p style="color:rgba(255,255,255,.8);margin:4px 0 0;font-size:13px;">
      Mental Health Research Platform</p>
  </div>
  <div style="padding:32px;">
    <h2 style="color:#2E1505;font-size:18px;margin:0 0 16px;">{_esc(title)}</h2>
    {body}
    <hr style="border:none;border-top:1px solid #EDD9C0;margin:28px 0;"/>
    <p style="color:#A06830;font-size:11px;margin:0;">
      Automated message from EmoCare AI · Emergency: 112 · Tele-MANAS: 14416</p>
  </div>
</div></body></html>"""


def _p(t: str) -> str:
    return f'<p style="color:#4A2508;font-size:15px;line-height:1.65;margin:0 0 14px;">{t}</p>'


def _box(label: str, value: str) -> str:
    return f"""<div style="background:#FFF8F0;border:1px solid #DFC4A0;border-radius:8px;
                           padding:12px 16px;margin:8px 0;">
  <span style="font-size:11px;color:#A06830;font-weight:700;text-transform:uppercase;
               letter-spacing:.8px;">{_esc(label)}</span>
  <div style="color:#2E1505;font-size:15px;font-weight:600;margin-top:4px;">{value}</div>
</div>"""


def _btn(text: str, url: str) -> str:
    safe_url = _esc(url)
    return f"""<a href="{safe_url}" style="display:inline-block;background:#C8844A;color:#fff;
   padding:12px 28px;border-radius:8px;text-decoration:none;font-weight:700;
   font-size:14px;margin:8px 0 20px;">{_esc(text)}</a>"""


# ── Email senders ─────────────────────────────────────────────

async def send_welcome_email(to: str, full_name: str) -> bool:
    body = (
        _p(f"Welcome to EmoCare AI, <strong>{_esc(full_name)}</strong>!")
        + _p("Your account has been created successfully. You can now start conversations "
             "with our AI assistant.")
        + _btn("Open EmoCare AI", settings.FRONTEND_URL)
        + _p("<strong>Important:</strong> EmoCare AI is a research prototype — "
             "not a clinical diagnostic tool.")
    )
    return await send_email(
        to, "Welcome to EmoCare AI",
        _wrap("Account Created", body)
    )


async def send_appointment_request_email(
    to: str,
    user_name: str,
    doctor_name: str,
    scheduled_at: str,
    notes: str = "",
) -> bool:
    body = (
        _p(f"Your appointment request has been received, <strong>{_esc(user_name)}</strong>.")
        + _box("Doctor", _esc(doctor_name))
        + _box("Requested Time", _esc(scheduled_at))
        + (_box("Notes", _esc(notes)) if notes else "")
        + _p("You will receive a confirmation email once the admin approves your request.")
    )
    return await send_email(
        to, "Appointment Request Received — EmoCare AI",
        _wrap("Appointment Requested", body)
    )


async def send_new_appointment_notification(
    to: str,
    role: str,
    user_name: str,
    scheduled_at: str,
    doctor_name: str = "TBD",
    notes: str = "",
) -> bool:
    body = (
        _p(f"Hello, a new appointment has been requested by <strong>{_esc(user_name)}</strong>.")
        + _box("Requested Time", _esc(scheduled_at))
        + _box("Selected Therapist", _esc(doctor_name))
        + (_box("Notes", _esc(notes)) if notes else "")
        + _p("Please log in to the dashboard to review this request.")
    )
    subject_role = "Admin" if role == "admin" else "Therapist"
    return await send_email(
        to, f"New Appointment Request ({subject_role}) — EmoCare AI",
        _wrap("New Appointment Request", body)
    )


async def send_appointment_confirmed_email(
    to: str,
    user_name: str,
    doctor_name: str,
    scheduled_at: str,
    meeting_link: str = "",
) -> bool:
    link_block = ""
    if meeting_link:
        safe_link = _esc(meeting_link)
        link_block = (
            _box("Meeting Link", f'<a href="{safe_link}" style="color:#C8844A;text-decoration:none;">{safe_link}</a>')
            + _btn("Join Meeting", meeting_link)
        )
    else:
        link_block = _p("Your meeting link will be shared by your care team prior to the session.")

    body = (
        _p("Your appointment has been confirmed.")
        + _box("Patient", _esc(user_name))
        + _box("Doctor", _esc(doctor_name))
        + _box("Date & Time", _esc(scheduled_at))
        + link_block
        + _p("Please be available at the scheduled time. Contact your admin if you need "
             "to reschedule.")
    )
    return await send_email(
        to, "Appointment Confirmed — EmoCare AI",
        _wrap("Appointment Confirmed", body)
    )


async def send_appointment_cancelled_email(
    to: str,
    user_name: str,
    scheduled_at: str,
    reason: str = "",
) -> bool:
    body = (
        _p(f"Hello <strong>{_esc(user_name)}</strong>, your appointment scheduled for "
           f"<strong>{_esc(scheduled_at)}</strong> has been cancelled.")
        + (_box("Reason", _esc(reason)) if reason else "")
        + _p("Please contact your admin to reschedule.")
    )
    return await send_email(
        to, "Appointment Cancelled — EmoCare AI",
        _wrap("Appointment Cancelled", body)
    )


async def send_password_reset_email(
    to: str,
    user_name: str,
    reset_url: str,
) -> bool:
    body = (
        _p(f"Hello <strong>{_esc(user_name)}</strong>,")
        + _p("We received a request to reset your EmoCare AI password.")
        + _p("Use the button below to create a new password. This link expires in 30 minutes and can be used only once.")
        + _btn("Reset Password", reset_url)
        + _p("If you did not request this, you can ignore this email. Your current password will remain unchanged.")
    )
    return await send_email(
        to, "Reset your EmoCare AI password",
        _wrap("Password Reset", body)
    )


async def send_thank_you_email(to: str, user_name: str) -> bool:
    body = (
        _p(f"Hello <strong>{_esc(user_name)}</strong>,")
        + _p("We appreciate you using our service and we hope the scheduled session was helpful.")
        + _p("If you have any feedback or further concerns, feel free to reach out to us.")
    )
    return await send_email(
        to, "Thank You — EmoCare AI",
        _wrap("Session Completed", body)
    )
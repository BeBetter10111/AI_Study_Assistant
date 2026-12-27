import logging
import smtplib
import ssl
from email.message import EmailMessage

from app.config import settings

logger = logging.getLogger(__name__)


def _send(message: EmailMessage) -> None:
    context = ssl.create_default_context()
    if settings.smtp_use_ssl:
        with smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, context=context, timeout=15) as smtp:
            if settings.smtp_username:
                smtp.login(settings.smtp_username, settings.smtp_password)
            smtp.send_message(message)
        return
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as smtp:
        if settings.smtp_use_starttls:
            smtp.starttls(context=context)
        if settings.smtp_username:
            smtp.login(settings.smtp_username, settings.smtp_password)
        smtp.send_message(message)


def send_password_reset_email(to_email: str, code: str) -> None:
    minutes = settings.password_reset_expire_minutes

    if not settings.smtp_host:
        logger.warning("SMTP_HOST is empty - password reset code for %s: %s", to_email, code)
        return

    message = EmailMessage()
    message["Subject"] = "Your password reset code"
    message["From"] = settings.smtp_from or settings.smtp_username
    message["To"] = to_email
    message.set_content(
        "We received a request to reset the password of your AI Study Assistant account.\n\n"
        f"Your verification code (UUID):\n\n    {code}\n\n"
        f"It expires in {minutes} minutes and can only be used once.\n"
        "If you did not request this, you can ignore this email - your password stays unchanged."
    )
    try:
        _send(message)
    except Exception:  
        logger.exception("Failed to send password reset email to %s", to_email)


def send_safety_alert_email(to_email: str, child_name: str, category_label: str, when: str) -> None:
    """Tell a parent that the safety screen caught something serious. The child's words are never included.
    Raises when the mail server does not take it: the caller tries again later."""
    if not settings.smtp_host:
        logger.warning("SMTP_HOST is empty - safety alert for a child of %s not e-mailed", to_email)
        return
    message = EmailMessage()
    message["Subject"] = f"[AI Study Assistant] Cần chú ý: {child_name}"
    message["From"] = settings.smtp_from or settings.smtp_username
    message["To"] = to_email
    message.set_content(
        f"Xin chào,\n\nLúc {when}, khi {child_name} học với AI Study Assistant, hệ thống an toàn đã phát hiện:\n\n"
        f"    {category_label}\n\n"
        "Bé đã được khuyên nói chuyện với bố mẹ, thầy cô và được giới thiệu Tổng đài quốc gia bảo vệ trẻ em 111 "
        "(miễn phí, 24/7). Để bảo vệ sự riêng tư của bé, nội dung bé gửi không được lưu lại.\n\n"
        "Bố mẹ hãy dành thời gian hỏi han, lắng nghe bé nhé. Xem chi tiết trong mục Gia đình của ứng dụng."
    )
    try:
        _send(message)
    except Exception:
        logger.exception("Failed to send safety alert email to %s", to_email)

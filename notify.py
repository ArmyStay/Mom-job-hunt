"""Delivery: weekly email digest. (Email only — no Telegram, no WhatsApp API.)

Setup: use any SMTP account as the sender (e.g. your Gmail with an app
password: Google Account -> Security -> App passwords) and mom's address
as the recipient. Set "email_digest" in config.json.
"""
import smtplib
from email.message import EmailMessage


def send_email(subject, text, cfg):
    em = cfg.get("email_digest", {})
    if not em.get("enabled"):
        return False
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = em.get("username", "")
    msg["To"] = em.get("to", "")
    msg.set_content(text)
    with smtplib.SMTP(em.get("smtp_host", "smtp.gmail.com"), int(em.get("smtp_port", 587))) as s:
        s.starttls()
        s.login(em.get("username", ""), em.get("password", ""))
        s.send_message(msg)
    print("[email] sent")
    return True

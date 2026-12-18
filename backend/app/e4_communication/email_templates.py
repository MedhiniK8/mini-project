"""CourtSide-branded responsive email templates."""

from html import escape

from app.e4_communication.email_service import EmailContent


def infrastructure_test_email(recipient_name: str = "CourtSide member") -> EmailContent:
    """Return a harmless test message for validating email infrastructure."""
    name = escape(recipient_name)
    text = (
        f"Hello {recipient_name},\n\n"
        "This is a CourtSide email delivery test. Email notifications are ready to reach you.\n\n"
        "CourtSide | Make room for your next game.\n"
    )
    html = f"""\
<!doctype html>
<html lang="en">
  <head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"></head>
  <body style="margin:0;background:#f3f6fb;font-family:Arial,Helvetica,sans-serif;color:#18243a">
    <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="padding:32px 12px;background:#f3f6fb">
      <tr><td align="center">
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:560px;background:#fff;border-radius:14px;overflow:hidden">
          <tr><td style="padding:22px 28px;background:#153b78;color:#fff;font-size:20px;font-weight:700">CourtSide</td></tr>
          <tr><td style="padding:32px 28px">
            <p style="margin:0 0 12px;color:#e77936;font-size:12px;font-weight:700;letter-spacing:1px">EMAIL DELIVERY TEST</p>
            <h1 style="margin:0 0 18px;font-size:25px;line-height:1.25">Hello {name},</h1>
            <p style="margin:0;font-size:16px;line-height:1.65">This is a CourtSide email delivery test. Email notifications are ready to reach you.</p>
          </td></tr>
          <tr><td style="padding:18px 28px;background:#f7f9fc;color:#68758a;font-size:13px">CourtSide · Make room for your next game.</td></tr>
        </table>
      </td></tr>
    </table>
  </body>
</html>"""
    return EmailContent("CourtSide email delivery test", text, html)


def registration_otp_email(recipient_name: str, otp: str, account_type: str) -> EmailContent:
    """Return the branded verification email used by student and admin registration."""
    name = escape(recipient_name)
    escaped_otp = escape(otp)
    label = "administrator" if account_type == "administrator" else "student"
    subject = "Verify your CourtSide registration"
    text = (
        f"Hello {recipient_name},\n\n"
        f"Use this code to verify your CourtSide {label} registration: {otp}\n"
        "This code expires in 5 minutes. If you did not request this, you can ignore this email.\n\n"
        "CourtSide | Make room for your next game.\n"
    )
    html = f"""\
<!doctype html>
<html lang="en">
  <head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"></head>
  <body style="margin:0;background:#f3f6fb;font-family:Arial,Helvetica,sans-serif;color:#18243a">
    <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="padding:32px 12px;background:#f3f6fb">
      <tr><td align="center">
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:560px;background:#fff;border-radius:14px;overflow:hidden">
          <tr><td style="padding:22px 28px;background:#153b78;color:#fff;font-size:20px;font-weight:700">CourtSide</td></tr>
          <tr><td style="padding:32px 28px">
            <p style="margin:0 0 12px;color:#e77936;font-size:12px;font-weight:700;letter-spacing:1px">ACCOUNT VERIFICATION</p>
            <h1 style="margin:0 0 18px;font-size:25px;line-height:1.25">Hello {name},</h1>
            <p style="font-size:16px;line-height:1.65">Use this code to verify your CourtSide {label} registration:</p>
            <p style="padding:16px;background:#f3f6fb;border-radius:8px;text-align:center;font-size:30px;font-weight:700;letter-spacing:8px">{escaped_otp}</p>
            <p style="font-size:14px;line-height:1.6;color:#68758a">This code expires in 5 minutes. If you did not request this, you can ignore this email.</p>
          </td></tr>
          <tr><td style="padding:18px 28px;background:#f7f9fc;color:#68758a;font-size:13px">CourtSide · Make room for your next game.</td></tr>
        </table>
      </td></tr>
    </table>
  </body>
</html>"""
    return EmailContent(subject, text, html)

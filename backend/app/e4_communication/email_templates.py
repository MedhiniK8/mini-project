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


def announcement_notification_email(
    title: str,
    content: str,
    published_at: str,
    announcement_url: str,
) -> EmailContent:
    """Build the per-recipient public announcement notification."""
    title = "".join(character for character in title if ord(character) >= 32 and ord(character) != 127)
    content = content.replace("\x00", "")
    safe_title = escape(title)
    safe_content = escape(content).replace("\n", "<br>")
    safe_url = escape(announcement_url, quote=True)
    text = (
        f"CourtSide announcement: {title}\n\n{content}\n\n"
        f"Published: {published_at}\n"
        f"Read the announcement: {announcement_url}\n\n"
        "CourtSide | Make room for your next game.\n"
    )
    html = f"""
<!doctype html>
<html lang="en">
  <head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"></head>
  <body style="margin:0;background:#f3f6fb;font-family:Arial,Helvetica,sans-serif;color:#18243a">
    <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="padding:32px 12px;background:#f3f6fb">
      <tr><td align="center">
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:560px;background:#fff;border-radius:14px;overflow:hidden">
          <tr><td style="padding:22px 28px;background:#153b78;color:#fff;font-size:20px;font-weight:700">CourtSide</td></tr>
          <tr><td style="padding:32px 28px">
            <p style="margin:0 0 12px;color:#e77936;font-size:12px;font-weight:700;letter-spacing:1px">CAMPUS UPDATE</p>
            <h1 style="margin:0 0 18px;font-size:25px;line-height:1.25">{safe_title}</h1>
            <p style="font-size:16px;line-height:1.65">{safe_content}</p>
            <p style="font-size:13px;line-height:1.6;color:#68758a">Published {escape(published_at)}</p>
            <p><a href="{safe_url}" style="display:inline-block;padding:12px 18px;border-radius:8px;background:#f26b27;color:#fff;text-decoration:none;font-weight:700">Read announcement</a></p>
          </td></tr>
          <tr><td style="padding:18px 28px;background:#f7f9fc;color:#68758a;font-size:13px">CourtSide · Make room for your next game.</td></tr>
        </table>
      </td></tr>
    </table>
  </body>
</html>"""
    return EmailContent(f"CourtSide announcement: {title[:180]}", text, html)


def booking_confirmation_email(
    *,
    student_name: str,
    booking_reference: str,
    sport_name: str,
    court_label: str,
    booking_date: str,
    start_time: str,
    end_time: str,
    timezone_label: str,
    equipment_details: list[str],
    booking_status: str,
) -> EmailContent:
    name = escape(student_name)
    reference = escape(booking_reference)
    sport = escape(sport_name)
    court = escape(court_label)
    date = escape(booking_date)
    times = escape(f"{start_time} - {end_time} {timezone_label}")
    equipment_text = "\n".join(equipment_details) if equipment_details else "None"
    equipment_html = (
        "<ul>" + "".join(f"<li>{escape(item)}</li>" for item in equipment_details) + "</ul>"
        if equipment_details
        else "<p>None</p>"
    )
    status = escape(booking_status.title())
    text = (
        f"Hello {student_name},\n\n"
        "Your CourtSide booking is confirmed.\n\n"
        f"Booking reference: {booking_reference}\n"
        f"Sport: {sport_name}\n"
        f"Court: {court_label}\n"
        f"Booking date: {booking_date}\n"
        f"Time: {start_time} - {end_time} {timezone_label}\n"
        f"Equipment: {equipment_text}\n"
        f"Status: {booking_status.title()}\n\n"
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
            <p style="margin:0 0 12px;color:#e77936;font-size:12px;font-weight:700;letter-spacing:1px">BOOKING CONFIRMATION</p>
            <h1 style="margin:0 0 18px;font-size:25px;line-height:1.25">Your booking is confirmed, {name}.</h1>
            <p style="font-size:16px;line-height:1.65">Reference <strong>{reference}</strong></p>
            <table role="presentation" cellspacing="0" cellpadding="5" style="font-size:15px;line-height:1.5">
              <tr><td><strong>Sport</strong></td><td>{sport}</td></tr>
              <tr><td><strong>Court</strong></td><td>{court}</td></tr>
              <tr><td><strong>Date</strong></td><td>{date}</td></tr>
              <tr><td><strong>Time</strong></td><td>{times}</td></tr>
              <tr><td><strong>Equipment</strong></td><td>{equipment_html}</td></tr>
              <tr><td><strong>Status</strong></td><td>{status}</td></tr>
            </table>
          </td></tr>
          <tr><td style="padding:18px 28px;background:#f7f9fc;color:#68758a;font-size:13px">CourtSide · Make room for your next game.</td></tr>
        </table>
      </td></tr>
    </table>
  </body>
</html>"""
    return EmailContent("CourtSide booking confirmed", text, html)


def booking_cancellation_email(
    *,
    student_name: str,
    booking_reference: str,
    sport_name: str,
    court_label: str,
    booking_date: str,
    start_time: str,
    end_time: str,
    timezone_label: str,
) -> EmailContent:
    name = escape(student_name)
    reference = escape(booking_reference)
    sport = escape(sport_name)
    court = escape(court_label)
    date = escape(booking_date)
    times = escape(f"{start_time} - {end_time} {timezone_label}")
    text = (
        f"Hello {student_name},\n\n"
        "Your CourtSide booking has been cancelled.\n\n"
        f"Booking reference: {booking_reference}\n"
        f"Sport: {sport_name}\n"
        f"Court: {court_label}\n"
        f"Booking date: {booking_date}\n"
        f"Original booking time: {start_time} - {end_time} {timezone_label}\n\n"
        "Status: Cancelled\n\n"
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
            <p style="margin:0 0 12px;color:#e77936;font-size:12px;font-weight:700;letter-spacing:1px">BOOKING CANCELLATION</p>
            <h1 style="margin:0 0 18px;font-size:25px;line-height:1.25">Your booking has been cancelled, {name}.</h1>
            <p style="font-size:16px;line-height:1.65">Reference <strong>{reference}</strong> is cancelled.</p>
            <table role="presentation" cellspacing="0" cellpadding="5" style="font-size:15px;line-height:1.5">
              <tr><td><strong>Sport</strong></td><td>{sport}</td></tr>
              <tr><td><strong>Court</strong></td><td>{court}</td></tr>
              <tr><td><strong>Date</strong></td><td>{date}</td></tr>
              <tr><td><strong>Original time</strong></td><td>{times}</td></tr>
              <tr><td><strong>Status</strong></td><td>Cancelled</td></tr>
            </table>
          </td></tr>
          <tr><td style="padding:18px 28px;background:#f7f9fc;color:#68758a;font-size:13px">CourtSide · Make room for your next game.</td></tr>
        </table>
      </td></tr>
    </table>
  </body>
</html>"""
    return EmailContent("CourtSide booking cancelled", text, html)

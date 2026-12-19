from app.e4_communication.email_templates import (
    booking_cancellation_email,
    booking_confirmation_email,
)


def test_booking_confirmation_email_contains_public_reference_and_booking_details():
    content = booking_confirmation_email(
        student_name="Asha <Reddy>",
        booking_reference="SB-1234ABCD",
        sport_name="Basketball",
        court_label="Court 1 - Main Court",
        booking_date="Tuesday, 22 December 2026",
        start_time="9:00 AM",
        end_time="10:00 AM",
        timezone_label="IST",
        equipment_details=["Basketball - quantity 1"],
        booking_status="confirmed",
    )

    assert "SB-1234ABCD" in content.text
    assert "Basketball - quantity 1" in content.text
    assert "Your CourtSide booking is confirmed." in content.text
    assert "Asha &lt;Reddy&gt;" in content.html
    assert "9:00 AM - 10:00 AM IST" in content.html


def test_booking_cancellation_email_confirms_cancellation_and_original_time():
    content = booking_cancellation_email(
        student_name="Asha Reddy",
        booking_reference="SB-1234ABCD",
        sport_name="Basketball",
        court_label="Court 1 - Main Court",
        booking_date="Tuesday, 22 December 2026",
        start_time="9:00 AM",
        end_time="10:00 AM",
        timezone_label="IST",
    )

    assert "Your CourtSide booking has been cancelled." in content.text
    assert "Original booking time: 9:00 AM - 10:00 AM IST" in content.text
    assert "SB-1234ABCD" in content.text
    assert "Cancelled" in content.html

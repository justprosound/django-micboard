"""The minimum interval between alerts holds whatever happened to the earlier alert."""

from datetime import timedelta
from unittest.mock import patch

from django.utils import timezone

import pytest

from micboard.models.monitoring.alert import Alert
from micboard.services.monitoring.alert_delivery_service import AlertDeliveryService


def _create(assigned_unit) -> Alert | None:
    return AlertDeliveryService.create_alert(
        unit=assigned_unit.unit,
        user=assigned_unit.user,
        performer_assignment=assigned_unit.assignment,
        alert_type="hardware_offline",
        message="Device offline",
    )


@pytest.mark.django_db
@pytest.mark.parametrize("status", ["pending", "sent", "acknowledged", "failed"])
def test_a_new_alert_waits_for_the_interval_after_an_alert_in_any_open_state(
    assigned_unit,
    status: str,
) -> None:
    """Acknowledging an alert, or a failed email, must not make the next poll alert again."""
    with patch(
        "micboard.services.monitoring.alert_delivery_service.email_service.send_alert_notification",
        return_value=True,
    ) as send_email:
        first = _create(assigned_unit)
        assert first is not None
        Alert.objects.filter(pk=first.pk).update(status=status)
        send_email.reset_mock()

        repeat = _create(assigned_unit)

    assert repeat is not None
    assert repeat.pk == first.pk
    assert Alert.objects.count() == 1
    send_email.assert_not_called()


@pytest.mark.django_db
def test_a_resolved_alert_does_not_hold_back_a_new_one(assigned_unit) -> None:
    """Resolving closes the incident, so a fresh outage inside the interval alerts again."""
    with patch(
        "micboard.services.monitoring.alert_delivery_service.email_service.send_alert_notification",
        return_value=True,
    ):
        first = _create(assigned_unit)
        assert first is not None
        Alert.objects.filter(pk=first.pk).update(status="resolved")

        repeat = _create(assigned_unit)

    assert repeat is not None
    assert repeat.pk != first.pk


@pytest.mark.django_db
def test_an_acknowledged_alert_older_than_the_interval_reminds_again(assigned_unit) -> None:
    """The interval, not the acknowledgement, is what spaces reminders."""
    with patch(
        "micboard.services.monitoring.alert_delivery_service.email_service.send_alert_notification",
        return_value=True,
    ):
        first = _create(assigned_unit)
        assert first is not None
        Alert.objects.filter(pk=first.pk).update(
            status="acknowledged", created_at=timezone.now() - timedelta(minutes=6)
        )

        repeat = _create(assigned_unit)

    assert repeat is not None
    assert repeat.pk != first.pk

"""Low-level API server polling service for device telemetry updates.

Handles direct polling of ManufacturerAPIServer instances and updates
local hardware/RF channel models. This is a low-level service focused on
API server health and device status synchronization.

For high-level manufacturer polling orchestration, use PollingService
from polling_service.py instead.
"""

import logging

from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone

from micboard.exceptions import MicboardError, ServiceError
from micboard.models.hardware.wireless_chassis import WirelessChassis
from micboard.models.integrations import ManufacturerAPIServer
from micboard.models.locations.structure import Location
from micboard.services.common.base.plugin import build_manufacturer_plugin
from micboard.services.integrations.api_server_service import APIServerConnectionService
from micboard.utils.exception_logging import sanitized_exception_info

logger = logging.getLogger(__name__)


class APIServerPollingService:
    """Poll one explicitly managed chassis through its persisted API server.

    This is the managed-device path: an operator registers a `ManufacturerAPIServer` and
    micboard polls a single chassis it owns. Whole-manufacturer inventory synchronisation,
    with its audit row and broadcast, belongs to `ManufacturerSyncService`.
    """

    @staticmethod
    def poll_managed_device(
        *,
        server: ManufacturerAPIServer,
        chassis: WirelessChassis,
    ) -> int:
        """Poll one explicitly managed chassis through its persisted API server.

        The server's manufacturer and physical location form the ownership boundary.
        Validation happens before opening the vendor transport so a queued task cannot
        use one tenant's endpoint to update another tenant's hardware.
        """
        target_device_id = chassis.api_device_id.strip()
        if (
            not APIServerPollingService._server_owns_chassis(server, chassis)
            or not target_device_id
        ):
            raise PermissionDenied("API server does not own the requested managed chassis")

        if server.manufacturer != ManufacturerAPIServer.Manufacturer.SHURE:
            return 0

        try:
            device = APIServerConnectionService.fetch_server_device(server, target_device_id)
            # The response is untrusted: ingest it only if it is the chassis we asked for.
            # Compare the same `id` key the normalizer ingests under.
            if not device or str(device.get("id") or "").strip() != target_device_id:
                # An answer without the chassis says nothing about the server's health, so it
                # must not clear an earlier error or mark the server active.
                logger.warning(
                    "API server %s returned no matching device for a managed chassis", server.pk
                )
                return 0

            from micboard.services.sync.device_update_service import DeviceUpdateService

            plugin = build_manufacturer_plugin(chassis.manufacturer)
            try:
                update = DeviceUpdateService.update_models_from_api_data(
                    api_data=[device],
                    manufacturer=chassis.manufacturer,
                    plugin=plugin,
                )
            finally:
                plugin.close()

            server.status = ManufacturerAPIServer.Status.ACTIVE
            server.status_message = ""
            server.last_health_check = timezone.now()
            server.save(update_fields=["status", "status_message", "last_health_check"])
            return update.persisted
        except Exception as exc:
            server.status = ManufacturerAPIServer.Status.ERROR
            server.status_message = f"Polling failed ({type(exc).__name__})"
            server.save(update_fields=["status", "status_message"])
            if isinstance(exc, MicboardError | ValidationError):
                raise
            logger.exception(
                "Unexpected API server polling failure for server %s",
                server.pk,
                exc_info=sanitized_exception_info(exc),
            )
            raise ServiceError(
                "api_server_polling",
                "poll_managed_device",
                "unexpected polling failure; details redacted",
            ) from None

    @staticmethod
    def _server_owns_chassis(
        server: ManufacturerAPIServer,
        chassis: WirelessChassis,
    ) -> bool:
        """Fail closed unless the server's legacy location name is globally unambiguous."""
        server_location = server.location_name.strip()
        if (
            not server.enabled
            or server.manufacturer != chassis.manufacturer.code
            or not server_location
            or chassis.location_id is None
        ):
            return False

        matching_location_ids = tuple(
            Location.objects.filter(name=server_location, is_active=True)
            .order_by("pk")
            .values_list("pk", flat=True)[:2]
        )
        return matching_location_ids == (chassis.location_id,)

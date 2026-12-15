"""Every service that builds a manufacturer plugin closes it, so its HTTP client does not leak."""

from collections.abc import Callable
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from micboard.services.hardware.chassis_refresh_service import ChassisRefreshService
from micboard.services.manufacturer import config as manufacturer_config
from micboard.services.sync.device_promotion_service import DevicePromotionService
from micboard.services.sync.device_refresh_service import DeviceRefreshService
from micboard.services.sync.discovery_dtos import DiscoveryReconciliationResult
from micboard.services.sync.discovery_execution_service import DiscoveryExecutionService
from micboard.services.sync.discovery_service import DiscoveryService
from micboard.services.sync.discovery_sync_service import DiscoverySyncService
from micboard.services.sync.polling_api import APIServerPollingService
from tests.factories.discovery import ManufacturerFactory

pytestmark = pytest.mark.django_db


def _discovery_cache_refresh(plugin: MagicMock) -> None:
    plugin.get_discovery_ips.return_value = []
    manufacturer = SimpleNamespace(pk=1, code="vendor")
    module = "micboard.services.sync.discovery_execution_service"
    with (
        patch(f"{module}.Manufacturer.objects.order_by", return_value=[manufacturer]),
        patch.object(
            DiscoveryExecutionService,
            "run_manufacturer",
            return_value=DiscoveryReconciliationResult(manufacturer=1, status="success"),
        ),
        patch(f"{module}.activation_failure_reason", return_value=None),
        patch(f"{module}.build_manufacturer_plugin", return_value=plugin),
        patch(f"{module}.cache"),
    ):
        DiscoveryExecutionService.cache_all_candidates(scan_cidrs=False, scan_fqdns=False)


def _discovery_candidate_submission(plugin: MagicMock) -> None:
    plugin.add_discovery_ips.return_value = True
    with patch(
        "micboard.services.sync.discovery_service.build_manufacturer_plugin",
        return_value=plugin,
    ):
        DiscoveryService().add_discovery_candidates(ManufacturerFactory(), ["192.0.2.80"])


def _discovery_reconciliation(plugin: MagicMock) -> None:
    plugin.get_discovery_ips.return_value = []
    plugin.add_discovery_ips.return_value = True
    plugin.remove_discovery_ips.return_value = True
    with (
        patch(
            "micboard.services.sync.discovery_service.build_manufacturer_plugin",
            return_value=plugin,
        ),
        patch(
            "micboard.services.sync.discovery_service.prepare_scanning_data",
            return_value=({}, {}, 0, True),
        ),
    ):
        DiscoveryService().run_manufacturer_discovery(
            ManufacturerFactory(), scan_cidrs=False, scan_fqdns=False, max_hosts=16
        )


def _discovery_sync_workflow(plugin: MagicMock) -> None:
    module = "micboard.services.sync.discovery_sync_service"
    service = DiscoverySyncService()
    with (
        patch(f"{module}.build_manufacturer_plugin", return_value=plugin),
        patch(f"{module}.DiscoveryConfigurationService"),
        patch(f"{module}.DiscoveryCandidateSourceService"),
        patch(f"{module}.DiscoveryQueueService"),
        patch.object(service, "submit_candidates"),
    ):
        service._execute_claimed_workflow(
            ManufacturerFactory(),
            MagicMock(),
            add_cidrs=None,
            add_fqdns=None,
            scan_cidrs=False,
            scan_fqdns=False,
            max_hosts=16,
        )


def _discovered_device_refresh(plugin: MagicMock) -> None:
    plugin.get_device.return_value = None
    plugin.get_devices.return_value = []
    discovered = SimpleNamespace(
        pk=1, manufacturer=SimpleNamespace(code="vendor"), ip="192.0.2.1", api_device_id="device-1"
    )
    with patch(
        "micboard.services.sync.device_refresh_service.build_manufacturer_plugin",
        return_value=plugin,
    ):
        DeviceRefreshService()._refresh_single_discovered_device(discovered)  # type: ignore[arg-type]


def _discovered_device_promotion(plugin: MagicMock) -> None:
    plugin.get_devices.return_value = [{"ip": "192.0.2.1"}]
    discovered = SimpleNamespace(pk=1, manufacturer=object(), ip="192.0.2.1")
    service = DevicePromotionService()
    with (
        patch(
            "micboard.services.common.base.plugin.build_manufacturer_plugin",
            return_value=plugin,
        ),
        patch.object(service, "_find_existing_chassis_for_discovered", return_value=None),
        patch.object(
            service, "_attempt_promotion_with_device_data", return_value=(True, "ok", None)
        ),
    ):
        service.promote_discovered_device(discovered)  # type: ignore[arg-type]


def _selected_chassis_refresh(plugin: MagicMock) -> None:
    plugin.get_device.return_value = None
    chassis = SimpleNamespace(manufacturer=object(), api_device_id="device-1")
    with patch(
        "micboard.services.common.base.plugin.build_manufacturer_plugin",
        return_value=plugin,
    ):
        ChassisRefreshService._refresh_chassis(chassis)  # type: ignore[arg-type]


def _configuration_probe(plugin: MagicMock) -> None:
    manufacturer = ManufacturerFactory(code="vendor")
    with patch.object(manufacturer_config, "build_manufacturer_plugin", return_value=plugin):
        manufacturer_config._probe_manufacturer_plugin(SimpleNamespace(code=manufacturer.code))  # type: ignore[arg-type]


def _managed_chassis_poll(plugin: MagicMock) -> None:
    server = SimpleNamespace(pk=1, manufacturer="shure", save=MagicMock())
    chassis = SimpleNamespace(api_device_id="device-1", manufacturer=SimpleNamespace(code="shure"))
    with (
        patch.object(APIServerPollingService, "_server_owns_chassis", return_value=True),
        patch(
            "micboard.services.sync.polling_api.APIServerConnectionService.fetch_server_device",
            return_value={"id": "device-1"},
        ),
        patch("micboard.services.sync.polling_api.build_manufacturer_plugin", return_value=plugin),
        patch(
            "micboard.services.sync.device_update_service.DeviceUpdateService"
            ".update_models_from_api_data",
            return_value=SimpleNamespace(persisted=1),
        ),
    ):
        APIServerPollingService.poll_managed_device(server=server, chassis=chassis)  # type: ignore[arg-type]


PLUGIN_USERS: dict[str, Callable[[MagicMock], None]] = {
    "discovery candidate cache refresh": _discovery_cache_refresh,
    "discovery candidate submission": _discovery_candidate_submission,
    "discovery list reconciliation": _discovery_reconciliation,
    "discovery synchronization workflow": _discovery_sync_workflow,
    "discovered device refresh": _discovered_device_refresh,
    "discovered device promotion": _discovered_device_promotion,
    "selected chassis refresh": _selected_chassis_refresh,
    "configuration probe": _configuration_probe,
    "managed chassis poll": _managed_chassis_poll,
}


@pytest.mark.parametrize("use_plugin", PLUGIN_USERS.values(), ids=PLUGIN_USERS.keys())
def test_a_service_that_builds_a_plugin_closes_it(use_plugin: Callable[[MagicMock], None]) -> None:
    """An unclosed plugin leaves its HTTP client and connection pool to the garbage collector."""
    plugin = MagicMock()

    use_plugin(plugin)

    plugin.close.assert_called_once_with()


def test_a_plugin_the_caller_supplies_stays_open() -> None:
    """Submitting candidates through the caller's plugin must not close it under the caller."""
    plugin = MagicMock()
    plugin.add_discovery_ips.return_value = True

    DiscoveryService().add_discovery_candidates(
        ManufacturerFactory(), ["192.0.2.80"], plugin=plugin
    )

    plugin.close.assert_not_called()

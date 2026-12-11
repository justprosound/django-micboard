"""Service for importing EFIS (ECO Frequency Information System) data.

Fetches live regulatory application ranges from the official CEPT EFIS API
(`https://efisapi.cept.org/v2/api-docs`) and maps wireless-audio focused
applications (PMSE / radio microphones / ALD) into `FrequencyBand` records.
"""

import logging
import time
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any, NoReturn, cast

from django.db import transaction
from django.utils import timezone

import httpx

from micboard.models.audit.activity_log import ActivityLog
from micboard.models.rf_coordination.compliance import FrequencyBand, RegulatoryDomain
from micboard.services.common.base.bounded_transport import BoundedHTTPTransport
from micboard.services.common.network_limits import HTTPClientLimits
from micboard.services.maintenance.audit import AuditService
from micboard.utils.exception_logging import sanitized_exception_info

logger = logging.getLogger(__name__)


class EFISImportService:
    """Service to handle EFIS data imports."""

    # EFIS API Base URL (docs: https://efisapi.cept.org/v2/api-docs)
    EFIS_URL = "https://efisapi.cept.org"
    REQUEST_TIMEOUT_SECONDS = 20
    _WIRELESS_KEYWORDS: Sequence[str] = ("micro", "pmse", "ald")
    _EXCLUDED_REGION_CODES: set[str] = {"ECA", "ITU"}

    @classmethod
    def get_last_import_date(cls) -> datetime | None:
        """Get the date of the last successful EFIS import."""
        last_log = (
            ActivityLog.objects.filter(
                activity_type=ActivityLog.ACTIVITY_COMPLIANCE,
                operation="import",
                status="success",
                summary__contains="EFIS",
            )
            .order_by("-created_at")
            .first()
        )

        return last_log.created_at if last_log else None

    @classmethod
    def is_outdated(cls, days_threshold: int = 30) -> bool:
        """Check if the EFIS data is outdated (older than threshold)."""
        last_date = cls.get_last_import_date()
        if not last_date:
            return True

        cutoff = timezone.now() - timedelta(days=days_threshold)
        return last_date < cutoff

    @classmethod
    def run_import(cls, user: Any = None) -> dict[str, bool | int | str]:
        """Execute the import process against the official EFIS API.

        The importer pulls region metadata, identifies wireless-audio application terms
        (PMSE/Radio microphones/ALD), and writes `FrequencyBand` rows per application
        range using MHz units. Bands are upserted to avoid duplicates on repeated runs.
        """
        AuditService.log_activity(
            activity_type=ActivityLog.ACTIVITY_COMPLIANCE,
            operation="start",
            actor=user,
            summary="Started EFIS regulatory import (API)",
            status="success",
        )

        # Certificate verification is mandatory. Private CAs are supplied through
        # SSL_CERT_FILE or SSL_CERT_DIR, both honored by httpx.
        session = httpx.Client(follow_redirects=True, headers={"Accept": "application/json"})

        domains_updated = 0
        bands_created = 0
        bands_updated = 0

        try:
            wireless_term_ids = cls._fetch_wireless_term_ids(session)
            regions = cls._fetch_regions(session)

            for region in regions:
                if region.get("regionCode") in cls._EXCLUDED_REGION_CODES:
                    continue

                # One region commits or rolls back as a whole, so a failure leaves earlier
                # regions fully imported and this one untouched.
                with transaction.atomic():
                    domain, _ = RegulatoryDomain.objects.update_or_create(
                        code=region.get("regionCode", "").upper(),
                        defaults={
                            "name": region.get("name", "Unknown Region"),
                            "description": "Imported from CEPT EFIS applications API",
                            "country_code": cls._normalize_country_code(
                                region.get("regionCode", "")
                            ),
                        },
                    )

                    created, updated = cls._sync_region_application_bands(
                        session=session,
                        domain=domain,
                        region_id=region.get("id"),
                        region_name=region.get("name", ""),
                        wireless_term_ids=wireless_term_ids,
                    )

                domains_updated += 1
                bands_created += created
                bands_updated += updated

            AuditService.log_activity(
                activity_type=ActivityLog.ACTIVITY_COMPLIANCE,
                operation="import",
                actor=user,
                summary="Successfully imported EFIS regulatory data (API)",
                details={
                    "source": cls.EFIS_URL,
                    "domains_updated": domains_updated,
                    "bands_created": bands_created,
                    "bands_updated": bands_updated,
                },
                status="success",
            )

            return {
                "success": True,
                "message": "Import completed successfully",
                "domains_updated": domains_updated,
                "bands_created": bands_created,
                "bands_updated": bands_updated,
            }

        except Exception as exc:
            logger.exception(
                "EFIS import failed",
                exc_info=sanitized_exception_info(exc),
            )
            safe_message = f"EFIS import failed ({type(exc).__name__}); details redacted."
            AuditService.log_activity(
                activity_type=ActivityLog.ACTIVITY_COMPLIANCE,
                operation="failure",
                actor=user,
                summary=safe_message,
                status="failed",
                error_message=safe_message,
            )
            return {"success": False, "message": safe_message}
        finally:
            session.close()

    @classmethod
    def _fetch_regions(cls, session: httpx.Client) -> list[dict[str, Any]]:
        payload = cls._request_json(session=session, path="/regions/all")
        return cast(list[dict[str, Any]], payload.get("regions") or [])

    @classmethod
    def _fetch_wireless_term_ids(cls, session: httpx.Client) -> set[int]:
        payload = cls._request_json(session=session, path="/applications/terms")
        term_ids: set[int] = set()
        for term in payload.get("terms", []):
            name = term.get("name", "").lower()
            if any(keyword in name for keyword in cls._WIRELESS_KEYWORDS):
                term_id = term.get("id")
                if isinstance(term_id, int):
                    term_ids.add(term_id)
        if not term_ids:
            raise ValueError("EFIS term discovery returned no wireless-related terms")
        return term_ids

    @classmethod
    def _sync_region_application_bands(
        cls,
        *,
        session: httpx.Client,
        domain: RegulatoryDomain,
        region_id: int | None,
        region_name: str,
        wireless_term_ids: set[int],
    ) -> tuple[int, int]:
        payload = cls._request_json(
            session=session,
            path="/applications/ranges",
            params={"regionId": region_id},
        )

        created = 0
        updated = 0
        written_pks: list[int] = []

        if "applicationRanges" not in payload:
            raise ValueError("EFIS applications answer lacks applicationRanges")

        for app_range in payload["applicationRanges"]:
            applications: Sequence[dict[str, Any]] = app_range.get("applications", [])
            matching = [
                app
                for app in applications
                if cls._matches_wireless_application(app, wireless_term_ids)
            ]
            if not matching:
                continue

            start_mhz = cls._hz_to_mhz(app_range.get("low", 0))
            end_mhz = cls._hz_to_mhz(app_range.get("high", 0))
            band_name = cls._build_band_name(matching)
            description = cls._build_description(region_name=region_name, applications=matching)

            band, was_created = FrequencyBand.objects.update_or_create(
                regulatory_domain=domain,
                start_frequency_mhz=start_mhz,
                end_frequency_mhz=end_mhz,
                # Match only EFIS-owned rows so a manual band with the same range is kept.
                name__endswith="(EFIS)",
                defaults={
                    "name": band_name,
                    "band_type": "allowed",
                    "description": description,
                    "licensing_info": cls._combine_comments(matching),
                },
            )

            written_pks.append(band.pk)
            if was_created:
                created += 1
            else:
                updated += 1

        # EFIS-sourced bands (named "... (EFIS)") that this answer no longer lists are stale,
        # including when it lists ranges but none is wireless. An answer that lists no ranges at
        # all is treated as a bad response, not as "all bands removed".
        if payload["applicationRanges"]:
            FrequencyBand.objects.filter(regulatory_domain=domain, name__endswith="(EFIS)").exclude(
                pk__in=written_pks
            ).delete()

        return created, updated

    @classmethod
    def _request_json(
        cls,
        *,
        session: httpx.Client,
        path: str,
        params: dict[str, int | str | None] | None = None,
    ) -> dict[str, Any]:
        url = f"{cls.EFIS_URL}{path}"
        max_attempts = 3
        backoff_factor = 0.5

        def oversized(method: str) -> NoReturn:
            raise RuntimeError("EFIS response exceeded the size limit; details redacted.")

        transport = BoundedHTTPTransport(
            client=session, limits=HTTPClientLimits.from_settings(), oversized_response=oversized
        )
        for attempt in range(1, max_attempts + 1):
            try:
                response = transport.send(
                    "GET", url, params=params, timeout=cls.REQUEST_TIMEOUT_SECONDS
                )
                response.raise_for_status()
                return response.json()  # type: ignore[no-any-return]
            except (httpx.RequestError, httpx.HTTPStatusError) as exc:
                if isinstance(exc, httpx.HTTPStatusError):
                    status = exc.response.status_code
                    transient = status == 429 or status >= 500
                else:
                    transient = isinstance(exc, httpx.ConnectError | httpx.TimeoutException)
                if not transient or attempt == max_attempts:
                    raise RuntimeError(
                        f"EFIS request failed ({type(exc).__name__}); details redacted."
                    ) from exc
                time.sleep(backoff_factor * (2**attempt))
        raise AssertionError("unreachable")  # pragma: no cover

    @classmethod
    def _matches_wireless_application(
        cls, application: dict[str, Any], wireless_term_ids: set[int]
    ) -> bool:
        term = application.get("applicationTerm", {})
        term_id = term.get("id")
        term_name = (term.get("name") or "").lower()
        if term_id in wireless_term_ids:
            return True
        return any(keyword in term_name for keyword in cls._WIRELESS_KEYWORDS)

    @classmethod
    def _build_band_name(cls, applications: Sequence[dict[str, Any]]) -> str:
        names = sorted(
            {app.get("applicationTerm", {}).get("name", "Wireless audio") for app in applications}
        )
        base = ", ".join(names) if names else "Wireless audio"
        return f"{base} (EFIS)"

    @classmethod
    def _build_description(cls, *, region_name: str, applications: Sequence[dict[str, Any]]) -> str:
        comments = cls._combine_comments(applications)
        if comments:
            return f"EFIS application range for {region_name}. Comments: {comments}"
        return f"EFIS application range for {region_name}."

    @classmethod
    def _combine_comments(cls, applications: Sequence[dict[str, Any]]) -> str:
        comments: list[str] = []
        for app in applications:
            comment = (app.get("comment") or "").strip()
            if comment:
                comments.append(comment)
        return "; ".join(dict.fromkeys(comments))

    @classmethod
    def _hz_to_mhz(cls, hz_value: float | int) -> float:
        return round(float(hz_value) / 1_000_000.0, 6)

    @classmethod
    def _normalize_country_code(cls, region_code: str) -> str:
        if not region_code:
            return ""
        cleaned = region_code.strip().upper()
        if len(cleaned) == 2:
            return cleaned
        return ""

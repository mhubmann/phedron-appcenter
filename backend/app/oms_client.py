import asyncio
import random
import uuid
from contextlib import nullcontext
from datetime import datetime, timezone
from typing import Any, Literal
import httpx
from .config import Settings
from .oms_token_manager import OMSTokenManager
from .schemas import (
    OMSCustomerOrderPlanningConfirmResponse,
    OMSCustomerOrderPlanningResponse,
    OMSReservationAbortResponse,
)
from .telemetry import get_tracer
from .tls import RuntimeTLSManager


class OMSClientError(Exception):
    def __init__(
        self,
        status_code: int,
        message: str,
        disposition: Literal["abort", "abandon"] = "abandon",
    ) -> None:
        self.status_code = status_code
        self.message = message
        self.disposition = disposition
        super().__init__(f"OMS HTTP {status_code} ({disposition}): {message}")


class OMSClient:
    """Async HTTP client for the external OMS REST gateway with strict HTTP response control."""

    MAX_RETRIES = 3

    def __init__(self, settings: Settings, token_manager: OMSTokenManager) -> None:
        self._settings = settings
        self._token_manager = token_manager
        self._tls_manager = RuntimeTLSManager.get_instance(settings)
        self._client_generation = self._tls_manager.outbound_generation
        self._client = httpx.AsyncClient(
            base_url=settings.OMS_API_BASE_URL,
            timeout=settings.OMS_REQUEST_TIMEOUT_SECONDS,
            verify=self._tls_manager.get_outbound_ssl_context(),
        )

    async def _get_client(self) -> httpx.AsyncClient:
        current_gen = self._tls_manager.outbound_generation
        if current_gen != self._client_generation:
            old_client = self._client
            self._client = httpx.AsyncClient(
                base_url=self._settings.OMS_API_BASE_URL,
                timeout=self._settings.OMS_REQUEST_TIMEOUT_SECONDS,
                verify=self._tls_manager.get_outbound_ssl_context(),
            )
            self._client_generation = current_gen
            await old_client.aclose()
        return self._client

    def _build_headers(self, access_token: str, message_type: str) -> dict[str, str]:
        headers: dict[str, str] = {
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "ce-id": str(uuid.uuid4()),
            "ce-time": datetime.now(timezone.utc).isoformat(),
        }
        if self._settings.OMS_CE_SOURCE.strip():
            headers["ce-source"] = self._settings.OMS_CE_SOURCE.strip()
        if message_type.strip():
            headers["ce-type"] = message_type.strip()

        lower_to_key = {key.lower(): key for key in headers}
        for custom_name, custom_value in self._settings.oms_custom_headers.items():
            existing_key = lower_to_key.get(custom_name.lower())
            if existing_key is not None:
                headers.pop(existing_key, None)
            headers[custom_name] = custom_value
            lower_to_key[custom_name.lower()] = custom_name

        return headers

    @staticmethod
    def _retry_delay_seconds(retry_index: int) -> float:
        base = min(8.0, 1.0 * (2 ** retry_index))
        return base + random.uniform(0.1, 0.5)

    async def _post(self, path: str, message_type: str, payload: dict[str, Any]) -> dict[str, Any]:
        failed_token: str | None = None
        tracer = get_tracer("phedron.oms")
        span_cm = (
            tracer.start_as_current_span(f"oms.post {path}") if tracer is not None else nullcontext()
        )

        with span_cm as span:
            if span is not None:
                span.set_attribute("oms.path", path)
                if message_type.strip():
                    span.set_attribute("oms.ce_type", message_type.strip())

            for attempt in range(self.MAX_RETRIES + 1):
                client = await self._get_client()
                if failed_token is not None:
                    token = await self._token_manager.get_access_token(invalidate_if_matches=failed_token)
                    failed_token = None
                else:
                    token = await self._token_manager.get_access_token()

                headers = self._build_headers(token, message_type)
                if span is not None:
                    span.set_attribute("oms.attempt", attempt + 1)
                    span.set_attribute("oms.ce_id", headers["ce-id"])

                try:
                    response = await client.post(path, json=payload, headers=headers)
                except httpx.TimeoutException as exc:
                    if attempt < self.MAX_RETRIES:
                        await asyncio.sleep(self._retry_delay_seconds(attempt))
                        continue
                    if span is not None:
                        span.set_attribute("oms.status_code", 408)
                        span.set_attribute("oms.disposition", "abandon")
                        span.record_exception(exc)
                    raise OMSClientError(408, f"Request timed out after retries: {exc}", disposition="abandon") from exc
                except httpx.TransportError as exc:
                    if attempt < self.MAX_RETRIES:
                        await asyncio.sleep(self._retry_delay_seconds(attempt))
                        continue
                    if span is not None:
                        span.set_attribute("oms.status_code", 503)
                        span.set_attribute("oms.disposition", "abandon")
                        span.record_exception(exc)
                    raise OMSClientError(503, f"Transport error after retries: {exc}", disposition="abandon") from exc

                status_code = response.status_code
                if span is not None:
                    span.set_attribute("oms.status_code", status_code)

                if 200 <= status_code < 300:
                    if span is not None:
                        span.set_attribute("oms.disposition", "ok")
                    return response.json()

                # 400 -> abort intervention immediately (no retry)
                if status_code == 400:
                    if span is not None:
                        span.set_attribute("oms.disposition", "abort")
                    raise OMSClientError(400, response.text, disposition="abort")

                # 401 / 403 -> obtain new token and retry (max retries: 3)
                if status_code in (401, 403):
                    if attempt < self.MAX_RETRIES:
                        failed_token = token
                        continue
                    if span is not None:
                        span.set_attribute("oms.disposition", "abandon")
                    raise OMSClientError(status_code, response.text, disposition="abandon")

                # 408 / 5xx -> delayed retries (new token if necessary via get_access_token, max retries: 3)
                if status_code == 408 or 500 <= status_code < 600:
                    if attempt < self.MAX_RETRIES:
                        await asyncio.sleep(self._retry_delay_seconds(attempt))
                        continue
                    if span is not None:
                        span.set_attribute("oms.disposition", "abandon")
                    raise OMSClientError(status_code, response.text, disposition="abandon")

                # All other 4xx states -> abandon; increase failure counter (no retry)
                if 400 <= status_code < 500:
                    if span is not None:
                        span.set_attribute("oms.disposition", "abandon")
                    raise OMSClientError(status_code, response.text, disposition="abandon")

                if span is not None:
                    span.set_attribute("oms.disposition", "abandon")
                raise OMSClientError(status_code, response.text, disposition="abandon")

            if span is not None:
                span.set_attribute("oms.disposition", "abandon")
            raise OMSClientError(500, "Exceeded maximum retry attempts", disposition="abandon")

    async def customer_order_planning(
        self,
        *,
        customer_no: str,
        recipient_contact: dict[str, Any],
        order_lines: list[dict[str, Any]],
        selected_timeslot: dict[str, Any] | None = None,
        reservation_no: str | None = None,
        priority: int = 1,
    ) -> OMSCustomerOrderPlanningResponse:
        # customerOrderNo is intentionally omitted as it only modifies existing confirmed orders.
        customer_order: dict[str, Any] = {
            "clientNo": self._settings.OMS_CLIENT_NO,
            "customerNo": customer_no,
            "businessCaseNo": self._settings.OMS_BUSINESS_CASE_NO,
            "recipientContact": recipient_contact,
            "priority": priority,
            "orderLine": order_lines,
        }
        if reservation_no:
            customer_order["reservationNo"] = reservation_no

        payload: dict[str, Any] = {
            "customerOrder": customer_order,
            "autoTimeSlotSelect": False,
        }
        if selected_timeslot:
            payload["selectedTimeSlot"] = selected_timeslot

        raw = await self._post(
            self._settings.OMS_PLANNING_PATH,
            self._settings.OMS_CE_TYPE_PLANNING,
            payload,
        )
        return OMSCustomerOrderPlanningResponse.model_validate(raw)

    async def customer_order_planning_confirm(
        self,
        *,
        reservation_no: str,
        customer_no: str,
    ) -> OMSCustomerOrderPlanningConfirmResponse:
        payload = {
            "clientNo": self._settings.OMS_CLIENT_NO,
            "reservationNo": reservation_no,
            "customerNo": customer_no,
        }
        raw = await self._post(
            self._settings.OMS_CONFIRM_PATH,
            self._settings.OMS_CE_TYPE_CONFIRM,
            payload,
        )
        return OMSCustomerOrderPlanningConfirmResponse.model_validate(raw)

    async def reservation_abort(self, *, reservation_no: str) -> OMSReservationAbortResponse:
        payload = {
            "clientNo": self._settings.OMS_CLIENT_NO,
            "reservationNo": reservation_no,
        }
        raw = await self._post(
            self._settings.OMS_ABORT_PATH,
            self._settings.OMS_CE_TYPE_ABORT,
            payload,
        )
        return OMSReservationAbortResponse.model_validate(raw)

    async def close(self) -> None:
        await self._client.aclose()

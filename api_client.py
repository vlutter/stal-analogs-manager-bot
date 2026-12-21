from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from time import perf_counter
from typing import Any

import httpx

logger = logging.getLogger(__name__)


Progress = Callable[[str], Awaitable[None]]


class ApiError(Exception):
    pass


@dataclass
class ApiClient:
    base_url: str
    api_token: str
    timeout_seconds: float = 30.0
    long_timeout_seconds: float = 300.0
    _client: httpx.AsyncClient | None = field(default=None, init=False, repr=False)

    @property
    def _auth_headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.api_token}"}

    def _ensure_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=self.timeout_seconds,
                trust_env=False,
                headers=self._auth_headers,
            )
        return self._client

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
        files: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        timeout_seconds: float | None = None,
        on_progress: Progress | None = None,
    ) -> Any:
        url = f"{self.base_url.rstrip('/')}/{path.lstrip('/')}"
        started = perf_counter()
        logger.info("API запрос -> %s %s | params=%s", method, url, params)
        try:
            timeout = timeout_seconds if timeout_seconds is not None else self.timeout_seconds
            client = self._ensure_client()
            if on_progress:
                async with client.stream(
                    method, url, json=json, data=data, files=files, params=params, timeout=timeout,
                    headers={"Accept": "text/event-stream"},
                ) as response:
                    if response.status_code >= 400:
                        raise self._error(response.status_code)
                    if response.headers.get("content-type", "").startswith("text/event-stream"):
                        return await self._consume_stream(response, on_progress)
                    # A previous contract-2 server may send JSON. Never replay a request.
                    await response.aread()
                    return response.json()
            response = await client.request(
                method,
                url,
                json=json,
                data=data,
                files=files,
                params=params,
                timeout=timeout,
            )
        except (ValueError, KeyError, TypeError) as exc:
            raise ApiError("Некорректный ответ API. Проверьте результат перед повтором.") from exc
        except httpx.HTTPError as exc:
            elapsed_ms = (perf_counter() - started) * 1000
            logger.exception("API ошибка соединения <- %s %s | %.1f ms | %s", method, url, elapsed_ms, exc)
            raise ApiError("Нет ответа API. Проверьте результат перед повтором.") from exc

        elapsed_ms = (perf_counter() - started) * 1000
        logger.info("API ответ <- %s %s | status=%s | %.1f ms", method, url, response.status_code, elapsed_ms)
        if response.status_code >= 400:
            logger.warning("API error: %s %s", path, response.status_code)
            raise self._error(response.status_code)

        if response.headers.get("content-type", "").startswith("application/json"):
            return response.json()
        return response.text

    @staticmethod
    def _error(status: int, stage: str = "") -> ApiError:
        prefix = f"На этапе «{stage}» произошла ошибка. " if stage else ""
        if status == 409:
            return ApiError(prefix + "Данные изменились или предпросмотр недоступен. Запросите новый.")
        return ApiError(prefix + f"Ошибка API {status}. Проверьте результат перед повтором.")

    async def _consume_stream(self, response: httpx.Response, on_progress: Progress) -> dict:
        event = last = ""
        try:
            async for line in response.aiter_lines():
                if line.startswith("event:"):
                    event = line[6:].strip()
                elif line.startswith("data:"):
                    data = json.loads(line[5:])
                    if event == "progress" and data["message"] != last:
                        last = data["message"]
                        await on_progress(last)
                    elif event == "result":
                        return data
                    elif event == "error":
                        raise self._error(data["status"], data.get("stage", last))
        except httpx.HTTPError as exc:
            raise ApiError(f"Связь потеряна. Последний этап «{last}». Проверьте результат перед повтором.") from exc
        raise ApiError(f"Ответ прерван. Последний этап «{last}». Проверьте результат перед повтором.")

    async def health(self) -> dict[str, Any]:
        return await self._request("GET", "/health")

    async def command(
        self,
        message: str,
        user_id: str,
        filename: str | None = None,
        file_bytes: bytes | None = None,
        on_progress: Progress | None = None,
    ) -> dict[str, Any]:
        # A previous server could execute a free-text command immediately.
        health = await self.health()
        if not isinstance(health, dict) or health.get("command_contract") != 2:
            raise ApiError("Нужна совместимая версия API с подтверждением изменений.")
        files = {"file": (filename or "uploaded.file", file_bytes)} if file_bytes is not None else None
        return await self._request(
            "POST",
            "/agent/command",
            data={"message": message, "user_id": user_id},
            files=files,
            timeout_seconds=self.long_timeout_seconds, on_progress=on_progress,
        )

    async def reset_session(self, user_id: str) -> dict[str, Any]:
        return await self._request(
            "POST",
            "/agent/session/reset",
            data={"user_id": user_id},
        )

    async def decide(
        self, user_id: str, preview_id: str, apply: bool, on_progress: Progress | None = None,
    ) -> dict[str, Any]:
        return await self._request(
            "POST", "/agent/decision",
            json={"user_id": user_id, "preview_id": preview_id, "apply": apply},
            timeout_seconds=self.long_timeout_seconds, on_progress=on_progress,
        )

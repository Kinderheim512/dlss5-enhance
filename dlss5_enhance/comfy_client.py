"""Thin HTTP client for the ComfyUI API (system_stats, prompt, history, interrupt)."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .errors import ComfyError
from .i18n import tr

HISTORY_SUCCESS = "success"
HISTORY_ERROR = "error"
HISTORY_RUNNING = "running"

RETRY_STATUSES = (429, 502, 503, 504)


def _session() -> requests.Session:
    """Retry the idempotent calls: a hiccup must not fail a whole job.

    POSTs are never retried: `/prompt` is not idempotent and a retry would
    submit the same job twice.
    """
    session = requests.Session()
    retry = Retry(
        total=2,
        connect=2,
        read=1,
        backoff_factor=0.5,
        status_forcelist=RETRY_STATUSES,
        allowed_methods=frozenset({"GET"}),
        raise_on_status=False,
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    return session


class ComfyClient:
    def __init__(self, base_url: str, timeout: float = 15.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.session = _session()

    def system_stats(self) -> dict[str, Any]:
        """GET /system_stats; raises ComfyError when the server does not answer."""
        try:
            response = self.session.get(f"{self.base_url}/system_stats", timeout=self.timeout)
        except requests.RequestException as exc:
            raise ComfyError(tr("c.unreachable", url=self.base_url, error=exc)) from exc
        if response.status_code != 200:
            raise ComfyError(tr("c.stats_http", status=response.status_code))
        try:
            return response.json()
        except ValueError as exc:
            raise ComfyError(tr("c.stats_not_json")) from exc

    def is_alive(self) -> bool:
        try:
            self.system_stats()
        except ComfyError:
            return False
        return True

    def object_info(self, class_type: str) -> dict[str, Any] | None:
        try:
            response = self.session.get(
                f"{self.base_url}/object_info/{class_type}", timeout=self.timeout
            )
        except requests.RequestException as exc:
            raise ComfyError(tr("c.unreachable", url=self.base_url, error=exc)) from exc
        if response.status_code != 200:
            return None
        try:
            payload = response.json()
        except ValueError:
            return None
        if not isinstance(payload, Mapping):
            return None
        entry = payload.get(class_type)
        return dict(entry) if isinstance(entry, Mapping) else None

    def submit(self, prompt: Mapping[str, Any], client_id: str) -> str:
        """POST /prompt and return the prompt_id."""
        payload = {"prompt": prompt, "client_id": client_id}
        try:
            response = self.session.post(
                f"{self.base_url}/prompt", json=payload, timeout=self.timeout
            )
        except requests.RequestException as exc:
            raise ComfyError(tr("c.submit_failed", url=self.base_url, error=exc)) from exc

        try:
            data = response.json()
        except ValueError:
            data = {}
        if response.status_code != 200:
            raise ComfyError(
                _describe_error(data) or tr("c.prompt_http", status=response.status_code)
            )

        node_errors = data.get("node_errors") or {}
        if node_errors:
            raise ComfyError(_describe_node_errors(node_errors))
        error = data.get("error")
        if error:
            raise ComfyError(_describe_error(data))
        prompt_id = data.get("prompt_id")
        if not prompt_id:
            raise ComfyError(tr("c.prompt_no_id"))
        return str(prompt_id)

    def history(self, prompt_id: str) -> dict[str, Any] | None:
        """GET /history/{prompt_id}; None while the entry does not exist yet."""
        try:
            response = self.session.get(
                f"{self.base_url}/history/{prompt_id}", timeout=self.timeout
            )
        except requests.RequestException as exc:
            raise ComfyError(tr("c.unreachable", url=self.base_url, error=exc)) from exc
        if response.status_code != 200:
            return None
        try:
            payload = response.json()
        except ValueError:
            return None
        if not isinstance(payload, Mapping):
            return None
        entry = payload.get(prompt_id)
        return dict(entry) if isinstance(entry, Mapping) else None

    def upload_image(
        self, path: Path, subfolder: str = "", type_: str = "input"
    ) -> str:
        """POST /upload/image: put a file in ComfyUI's input folder.

        Returns the value `LoadImage` expects: "subfolder/name" when a
        subfolder was asked for, the bare name otherwise.
        """
        source = Path(path)
        try:
            with source.open("rb") as handle:
                response = self.session.post(
                    f"{self.base_url}/upload/image",
                    files={"image": (source.name, handle, "application/octet-stream")},
                    data={"type": type_, "subfolder": subfolder, "overwrite": "true"},
                    timeout=max(self.timeout, 120.0),
                )
        except (requests.RequestException, OSError) as exc:
            raise ComfyError(tr("c.upload_failed", name=source.name, error=exc)) from exc
        if response.status_code != 200:
            raise ComfyError(tr("c.upload_http", name=source.name, status=response.status_code))
        try:
            payload = response.json()
        except ValueError as exc:
            raise ComfyError(tr("c.upload_json", name=source.name)) from exc
        name = str(payload.get("name") or "")
        if not name:
            raise ComfyError(tr("c.upload_json", name=source.name))
        folder = str(payload.get("subfolder") or "")
        return f"{folder}/{name}" if folder else name

    def output_files(self, subfolder: str = "") -> list[str]:
        """GET /internal/files/output: the file names in the output folder."""
        _ = subfolder  # the route lists the output root only
        try:
            response = self.session.get(
                f"{self.base_url}/internal/files/output", timeout=self.timeout
            )
        except requests.RequestException as exc:
            raise ComfyError(tr("c.unreachable", url=self.base_url, error=exc)) from exc
        if response.status_code != 200:
            return []
        try:
            payload = response.json()
        except ValueError:
            return []
        if not isinstance(payload, list):
            return []
        marker = " [output]"
        names: list[str] = []
        for entry in payload:
            text = str(entry)
            if text.endswith(marker):
                text = text[: -len(marker)]
            if text:
                names.append(text)
        return names

    def view(
        self, filename: str, subfolder: str = "", type_: str = "output"
    ) -> bytes:
        """GET /view: the bytes of a generated file."""
        params: dict[str, Any] = {"filename": filename, "type": type_}
        if subfolder:
            params["subfolder"] = subfolder
        try:
            response = self.session.get(
                f"{self.base_url}/view", params=params, timeout=max(self.timeout, 120.0)
            )
        except requests.RequestException as exc:
            raise ComfyError(tr("c.unreachable", url=self.base_url, error=exc)) from exc
        if response.status_code != 200:
            return b""
        return response.content

    def folder_paths(self) -> dict[str, Any]:
        """GET /internal/folder_paths: where ComfyUI reads and writes files."""
        try:
            response = self.session.get(
                f"{self.base_url}/internal/folder_paths", timeout=self.timeout
            )
        except requests.RequestException as exc:
            raise ComfyError(tr("c.unreachable", url=self.base_url, error=exc)) from exc
        if response.status_code != 200:
            return {}
        try:
            payload = response.json()
        except ValueError:
            return {}
        return dict(payload) if isinstance(payload, Mapping) else {}

    def folder(self, kind: str) -> Path | None:
        """The first input/output folder the server declares."""
        for entry in self.folder_paths().get(kind) or []:
            candidate = Path(str(entry))
            if candidate.is_dir():
                return candidate
        return None

    def queue_state(self) -> dict[str, Any]:
        try:
            response = self.session.get(f"{self.base_url}/queue", timeout=self.timeout)
        except requests.RequestException as exc:
            raise ComfyError(tr("c.unreachable", url=self.base_url, error=exc)) from exc
        if response.status_code != 200:
            return {}
        try:
            payload = response.json()
        except ValueError:
            return {}
        return dict(payload) if isinstance(payload, Mapping) else {}

    def interrupt(self) -> bool:
        """POST /interrupt: ask ComfyUI to stop the running prompt."""
        try:
            response = self.session.post(f"{self.base_url}/interrupt", timeout=self.timeout)
        except requests.RequestException:
            return False
        return response.status_code == 200


def _describe_error(data: Mapping[str, Any]) -> str:
    error = data.get("error")
    if isinstance(error, Mapping):
        message = error.get("message") or error.get("details")
        if message:
            return str(message)
    if isinstance(error, str):
        return error
    return ""


def _describe_node_errors(node_errors: Mapping[str, Any]) -> str:
    parts: list[str] = []
    for node_id, payload in node_errors.items():
        errors = (payload or {}).get("errors") or []
        for item in errors:
            message = item.get("message") or item.get("details") or tr("c.invalid_input")
            parts.append(tr("c.node_error", node=node_id, message=message))
    if not parts:
        return tr("c.rejected_plain")
    return tr("c.rejected", details="; ".join(parts))


def history_outcome(entry: Mapping[str, Any]) -> tuple[str, str]:
    """Classify a /history entry as success, error (with reason) or running."""
    status = entry.get("status") or {}
    status_str = str(status.get("status_str") or "").lower()
    if status_str == HISTORY_ERROR:
        return HISTORY_ERROR, _first_execution_error(status)
    if status_str == HISTORY_SUCCESS:
        return HISTORY_SUCCESS, ""
    if status.get("completed") is True:
        return HISTORY_SUCCESS, ""
    if status.get("completed") is False and status_str == "":
        return HISTORY_RUNNING, ""
    return HISTORY_RUNNING, ""


def _first_execution_error(status: Mapping[str, Any]) -> str:
    for kind, payload in status.get("messages") or []:
        if kind != "execution_error" or not isinstance(payload, Mapping):
            continue
        exception_type = payload.get("exception_type") or "Exception"
        message = payload.get("exception_message") or ""
        node_type = payload.get("node_type") or ""
        where = f" ({node_type})" if node_type else ""
        return f"{exception_type}{where}: {message}".strip()
    return tr("c.execution_error")

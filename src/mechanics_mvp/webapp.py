"""Small HTTP app for the drawing UI."""

from __future__ import annotations

import argparse
import functools
import importlib.util
import ipaddress
import json
import logging
import mimetypes
import os
import platform
import socket
import struct
import subprocess
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from .auth import AuthError, AuthService, AuthValidationError, IssuedSession
from .auth_http import (
    JSON_BODY_LIMIT,
    MULTIPART_BODY_LIMIT,
    clear_session_cookie,
    create_auth_service,
    error_payload,
    issued_session_payload,
    make_session_cookie,
    parse_avatar_multipart,
    public_user_payload,
    read_session_cookie,
    require_same_origin,
    session_view_payload,
)
from .engine import solve_with_backend
from .project_io import project_from_dict
from .report import build_report_pdf, build_text_report_pdf
from .version import __version__


def _resolve_roots() -> tuple[Path, Path]:
    source_root = Path(__file__).resolve().parents[2]
    local_web = source_root / "web"
    if (local_web / "index.html").is_file():
        return source_root, local_web
    spec = importlib.util.find_spec("mechanics_mvp_web")
    if spec is not None:
        for location in spec.submodule_search_locations or ():
            candidate = Path(location)
            if (candidate / "index.html").is_file():
                return Path.home() / ".mechanics-mvp", candidate
    return source_root, local_web


PROJECT_ROOT, WEB_ROOT = _resolve_roots()
APPLICATION_ID = "computational-mechanics-solver"
APPLICATION_VERSION = os.environ.get("MECHANICS_VERSION", __version__)
STATIC_PROJECT_SCHEMA = "cms-static-project@1"
DYNAMICS_PROJECT_SCHEMA = "cms-dynamics-project@2"
STARTED_AT = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
# Largest accepted body for /api/solve, /api/report and /api/dynamics-report.
# Report requests carry two JPEG canvas snapshots as data URLs, which stay far
# below this; anything larger is rejected before the body is read.
SOLVER_BODY_LIMIT = 16 * 1024 * 1024
MAX_DYNAMICS_REPORT_LINES = 4000
MANUAL_FILENAME = "computational-mechanics-solver-v1.5.1-manual.pdf"
MANUAL_DOWNLOAD_PATH = f"/downloads/{MANUAL_FILENAME}"
MANUAL_FILE = WEB_ROOT / "downloads" / MANUAL_FILENAME
logger = logging.getLogger(__name__)


class RequestBodyError(ValueError):
    """A request body could not be read; `status` is the HTTP status to reply with."""

    def __init__(self, message: str, status: int) -> None:
        super().__init__(message)
        self.status = status


@functools.lru_cache(maxsize=8)
def _cached_git_short_commit(configured_commit: str) -> str:
    if configured_commit:
        if 7 <= len(configured_commit) <= 40 and all(character in "0123456789abcdefABCDEF" for character in configured_commit):
            return configured_commit.lower()
        return "unknown"
    try:
        completed = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=PROJECT_ROOT,
            check=False,
            capture_output=True,
            text=True,
            timeout=2,
        )
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    commit = completed.stdout.strip()
    return commit if completed.returncode == 0 and commit else "unknown"


def _git_short_commit() -> str:
    return _cached_git_short_commit(os.environ.get("MECHANICS_GIT_COMMIT", "").strip())


_git_short_commit.cache_clear = _cached_git_short_commit.cache_clear  # type: ignore[attr-defined]


@functools.lru_cache(maxsize=8)
def _cached_git_is_dirty(configured_dirty: str | None) -> bool | None:
    if configured_dirty is not None:
        normalized = configured_dirty.strip().lower()
        if normalized in {"0", "false", "no", "off"}:
            return False
        if normalized in {"1", "true", "yes", "on"}:
            return True
        return None
    try:
        completed = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=normal"],
            cwd=PROJECT_ROOT,
            check=False,
            capture_output=True,
            text=True,
            timeout=2,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return bool(completed.stdout.strip()) if completed.returncode == 0 else None


def _git_is_dirty() -> bool | None:
    return _cached_git_is_dirty(os.environ.get("MECHANICS_GIT_DIRTY"))


_git_is_dirty.cache_clear = _cached_git_is_dirty.cache_clear  # type: ignore[attr-defined]


def runtime_version_payload() -> dict[str, str | bool | None]:
    return {
        "application": APPLICATION_ID,
        "version": APPLICATION_VERSION,
        "git_commit": _git_short_commit(),
        "git_dirty": _git_is_dirty(),
        "started_at": STARTED_AT,
        "python_version": platform.python_version(),
        "schema_static": STATIC_PROJECT_SCHEMA,
        "schema_dynamics": DYNAMICS_PROJECT_SCHEMA,
    }


def solve_project_payload(raw: dict[str, Any]) -> dict[str, Any]:
    project = project_from_dict(raw)
    result = solve_with_backend(project, project.metadata.get("solver", "frame2d"))
    return {
        "displacements": result.displacements,
        "reactions": result.reactions,
        "element_end_forces": result.element_end_forces,
        "element_diagrams": result.element_diagrams,
        "summary": result.summary,
    }


def report_project_payload(raw: dict[str, Any]) -> bytes:
    project = project_from_dict(raw)
    result = solve_with_backend(project, project.metadata.get("solver", "frame2d"))
    images = raw.get("report_images", {})
    options = raw.get("report_options", [])
    if isinstance(options, str):
        options = [item for item in options.split(",") if item]
    if not isinstance(options, list):
        options = []
    return build_report_pdf(project, result, images=images, options=options, expansion=raw.get("report_expansion"))


def dynamics_report_payload(raw: dict[str, Any]) -> bytes:
    text = raw.get("report_text")
    if not isinstance(text, str):
        raise ValueError("Dynamics report text must be a string.")
    text = text.strip()
    if not text:
        raise ValueError("Dynamics report text is empty.")
    if len(text) > 200_000:
        raise ValueError("Dynamics report text is too large.")
    if len(text.splitlines()) > MAX_DYNAMICS_REPORT_LINES:
        raise ValueError("Dynamics report text has too many lines.")
    return build_text_report_pdf(text, images=raw.get("report_images", {}), title="动力学计算书")


def _text_field(payload: dict, key: str) -> str:
    value = payload.get(key, "")
    if not isinstance(value, str):
        raise AuthValidationError(f"{key} 必须为字符串。")
    return value


class MechanicsHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 64
    max_concurrent_requests = 32

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._request_slots = threading.BoundedSemaphore(self.max_concurrent_requests)

    def process_request(self, request: Any, client_address: Any) -> None:
        if not self._request_slots.acquire(blocking=False):
            self.close_request(request)
            return
        thread = threading.Thread(
            target=self._process_request_guarded,
            args=(request, client_address),
            daemon=self.daemon_threads,
        )
        try:
            thread.start()
        except Exception:
            self._request_slots.release()
            self.close_request(request)
            raise

    def _process_request_guarded(self, request: Any, client_address: Any) -> None:
        try:
            self.process_request_thread(request, client_address)
        finally:
            self._request_slots.release()


class MechanicsWebHandler(BaseHTTPRequestHandler):
    server_version = f"MechanicsMVP/{APPLICATION_VERSION}"
    timeout = 30
    solve_slots = threading.BoundedSemaphore(2)

    def do_HEAD(self) -> None:
        self._head_only = True
        try:
            self.do_GET()
        finally:
            self._head_only = False

    def do_GET(self) -> None:
        request_path = urlsplit(self.path).path
        if request_path == "/api/version":
            self._send_json(runtime_version_payload())
            return

        if request_path == "/api/auth/session":
            self._handle_auth_session()
            return

        if request_path.startswith("/api/avatars/"):
            self._serve_avatar(request_path.removeprefix("/api/avatars/"))
            return

        if request_path == MANUAL_DOWNLOAD_PATH:
            self._serve_manual()
            return

        if request_path.startswith("/downloads/"):
            self._send_not_found()
            return

        if request_path in ("", "/"):
            self._serve_static("index.html")
            return

        if request_path.startswith("/static/"):
            self._serve_static(request_path.removeprefix("/static/"))
            return

        self._send_not_found()

    def do_POST(self) -> None:
        request_path = urlsplit(self.path).path
        if request_path in {
            "/api/auth/register",
            "/api/auth/login",
            "/api/auth/logout",
            "/api/auth/password",
            "/api/auth/avatar",
        }:
            self._handle_auth_mutation("POST", request_path)
            return

        if request_path not in {"/api/solve", "/api/report", "/api/dynamics-report"}:
            self._send_not_found()
            return

        self._handle_solver_post(request_path)

    def _handle_solver_post(self, request_path: str) -> None:
        try:
            raw_body = self._read_raw_body(SOLVER_BODY_LIMIT)
        except RequestBodyError as error:
            self._send_json({"error": str(error)}, status=error.status)
            return
        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._send_json({"error": "请求内容不是有效的 JSON。"}, status=422)
            return
        if not isinstance(payload, dict):
            self._send_json({"error": "请求内容必须为 JSON 对象。"}, status=422)
            return

        if not self.solve_slots.acquire(blocking=False):
            self._send_json({"error": "求解服务繁忙，请稍后重试。"}, status=503, headers={"Retry-After": "1"})
            return
        pdf_bytes: bytes | None = None
        pdf_filename = ""
        response: dict[str, Any] | None = None
        try:
            if request_path == "/api/dynamics-report":
                pdf_bytes = dynamics_report_payload(payload)
                pdf_filename = "dynamics-report.pdf"
            elif request_path == "/api/report":
                pdf_bytes = report_project_payload(payload)
                pdf_filename = "mechanics-report.pdf"
            else:
                response = solve_project_payload(payload)
        except Exception as exc:  # noqa: BLE001 - user-facing API boundary.
            error_message = str(exc)
            self._send_json({"error": error_message}, status=422)
            return
        finally:
            self.solve_slots.release()

        if pdf_bytes is not None:
            self._send_bytes(
                pdf_bytes,
                content_type="application/pdf",
                headers={"Content-Disposition": f'attachment; filename="{pdf_filename}"'},
            )
            return
        if response is not None:
            self._send_json(response)

    def do_PATCH(self) -> None:
        request_path = urlsplit(self.path).path
        if request_path != "/api/auth/profile":
            self._send_not_found()
            return
        self._handle_auth_mutation("PATCH", request_path)

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _handle_auth_session(self) -> None:
        try:
            view = self._auth_service().session(read_session_cookie(self.headers))
            self._send_json(session_view_payload(view))
        except AuthError as error:
            self._send_auth_error(error)
        except Exception:  # noqa: BLE001 - do not expose backend details.
            logger.exception("Unhandled error in GET /api/auth/session")
            self._send_auth_internal_error()

    def _handle_auth_mutation(self, method: str, request_path: str) -> None:
        try:
            peer = str(self.client_address[0]) if self.client_address else ""
            trusted = getattr(self.server, "trusted_proxies", ())
            scheme = _forwarded_scheme(self.headers, peer, trusted)
            require_same_origin(self.headers, public_origin=getattr(self.server, "public_origin", None), scheme=scheme)
            service = self._auth_service()
            session_token = read_session_cookie(self.headers)
            csrf_token = str(self.headers.get("X-CSRF-Token", ""))
            remote_address = forwarded_client_address(self.headers, peer, trusted)

            if method == "POST" and request_path == "/api/auth/register":
                payload = self._read_json_body()
                if payload.get("acceptedTerms") is not True or payload.get("acceptedPrivacy") is not True:
                    raise AuthValidationError("请先阅读并同意用户协议与隐私说明。")
                password = _text_field(payload, "password")
                if password != _text_field(payload, "passwordConfirm"):
                    raise AuthValidationError("两次输入的密码不一致。")
                issued = service.register(
                    username=_text_field(payload, "username"),
                    password=password,
                    display_name=_text_field(payload, "displayName"),
                    remote_address=remote_address,
                )
                self._send_issued_session(issued, status=201)
                return

            if method == "POST" and request_path == "/api/auth/login":
                payload = self._read_json_body()
                issued = service.login(
                    username=_text_field(payload, "username"),
                    password=_text_field(payload, "password"),
                    remote_address=remote_address,
                )
                self._send_issued_session(issued)
                return

            if method == "POST" and request_path == "/api/auth/logout":
                self._read_json_body(allow_empty=True)
                service.logout(session_token, csrf_token)
                self._send_json(
                    {"ok": True},
                    headers={"Set-Cookie": clear_session_cookie(secure=self._auth_cookie_secure())},
                )
                return

            if method == "POST" and request_path == "/api/auth/password":
                payload = self._read_json_body()
                new_password = _text_field(payload, "newPassword")
                if new_password != _text_field(payload, "newPasswordConfirm"):
                    raise AuthValidationError("两次输入的新密码不一致。")
                issued = service.change_password(
                    session_token,
                    csrf_token,
                    current_password=_text_field(payload, "currentPassword"),
                    new_password=new_password,
                )
                self._send_issued_session(issued)
                return

            if method == "POST" and request_path == "/api/auth/avatar":
                body = self._read_body(MULTIPART_BODY_LIMIT)
                avatar = parse_avatar_multipart(str(self.headers.get("Content-Type", "")), body)
                user = service.update_avatar(session_token, csrf_token, avatar)
                self._send_json({"user": public_user_payload(user)})
                return

            if method == "PATCH" and request_path == "/api/auth/profile":
                payload = self._read_json_body()
                user = service.update_profile(
                    session_token,
                    csrf_token,
                    display_name=_text_field(payload, "displayName"),
                )
                self._send_json({"user": public_user_payload(user)})
                return

            self._send_not_found()
        except AuthError as error:
            self._send_auth_error(error)
        except Exception:  # noqa: BLE001 - do not expose backend details or secrets.
            logger.exception("Unhandled error in %s %s", method, request_path)
            self._send_auth_internal_error()

    def _serve_avatar(self, encoded_name: str) -> None:
        try:
            name = unquote(encoded_name, errors="strict")
            target = self._auth_service().avatar_file(name)
        except (AuthError, UnicodeError, ValueError):
            self._send_not_found()
            return
        if not target.is_file():
            self._send_not_found()
            return
        content_type = {
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".webp": "image/webp",
        }.get(target.suffix.lower())
        if content_type is None:
            self._send_not_found()
            return
        self._send_bytes(
            target.read_bytes(),
            content_type=content_type,
            headers={
                "Cache-Control": "public, max-age=3600",
                "X-Content-Type-Options": "nosniff",
            },
        )

    def _auth_service(self) -> AuthService:
        service = getattr(self.server, "auth_service", None)
        if not isinstance(service, AuthService):
            raise RuntimeError("Authentication service is unavailable.")
        return service

    def _auth_cookie_secure(self) -> bool:
        return bool(getattr(self.server, "auth_cookie_secure", False))

    def _read_json_body(self, *, allow_empty: bool = False) -> dict[str, Any]:
        body = self._read_body(JSON_BODY_LIMIT)
        if not body and allow_empty:
            return {}
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise AuthValidationError("请求内容不是有效的 JSON。") from None
        if not isinstance(payload, dict):
            raise AuthValidationError("请求内容必须为 JSON 对象。")
        return payload

    def _read_body(self, limit: int) -> bytes:
        """Read a bounded body for the account endpoints (errors map to 422)."""

        try:
            return self._read_raw_body(limit)
        except RequestBodyError as error:
            raise AuthValidationError(str(error)) from None

    def _read_raw_body(self, limit: int) -> bytes:
        """Read at most `limit` bytes of request body.

        Raises RequestBodyError with status 400 for a chunked or malformed
        request and 413 when Content-Length exceeds the limit; the body is not
        read in either case.
        """

        transfer_encoding = str(self.headers.get("Transfer-Encoding", "")).strip().lower()
        if transfer_encoding and transfer_encoding != "identity":
            raise RequestBodyError("不支持分块上传。", 400)
        raw_length = str(self.headers.get("Content-Length", "0")).strip()
        try:
            length = int(raw_length)
        except ValueError:
            raise RequestBodyError("请求长度无效。", 400) from None
        if length < 0:
            raise RequestBodyError("请求长度无效。", 400)
        if length > limit:
            raise RequestBodyError(f"请求内容过大：超过 {limit} 字节上限。", 413)
        try:
            body = self.rfile.read(length)
        except (TimeoutError, socket.timeout):
            raise RequestBodyError("读取请求内容超时。", 408) from None
        except ConnectionError:
            raise RequestBodyError("请求连接已中断。", 400) from None
        if len(body) != length:
            raise RequestBodyError("请求内容不完整。", 400)
        return body

    def _send_issued_session(self, issued: IssuedSession, *, status: int = 200) -> None:
        self._send_json(
            issued_session_payload(issued),
            status=status,
            headers={
                "Set-Cookie": make_session_cookie(
                    issued,
                    secure=self._auth_cookie_secure(),
                )
            },
        )

    def _send_auth_error(self, error: AuthError) -> None:
        headers: dict[str, str] = {}
        if error.retry_after is not None:
            headers["Retry-After"] = str(error.retry_after)
        self._send_json(error_payload(error), status=error.status, headers=headers)

    def _send_auth_internal_error(self) -> None:
        self._send_json(
            {
                "error": {
                    "code": "AUTH_INTERNAL_ERROR",
                    "message": "账户服务暂时不可用，请稍后再试。",
                }
            },
            status=500,
        )

    def _serve_static(self, relative_path: str) -> None:
        web_root = WEB_ROOT.resolve()
        target = (WEB_ROOT / relative_path).resolve()
        if not target.is_relative_to(web_root) or not target.is_file():
            self._send_not_found()
            return

        content_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if content_type.startswith("text/") or content_type in {"application/javascript", "application/json"}:
            content_type = f"{content_type}; charset=utf-8"
        self._send_bytes(target.read_bytes(), content_type=content_type)

    def _serve_manual(self) -> None:
        if not MANUAL_FILE.is_file():
            self._send_not_found(f"Manual {MANUAL_FILENAME} is unavailable")
            return
        self._send_bytes(
            MANUAL_FILE.read_bytes(),
            content_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{MANUAL_FILENAME}"'},
        )

    def _send_not_found(self, message: str = "Not found") -> None:
        request_path = urlsplit(self.path).path
        if request_path == "/api" or request_path.startswith("/api/"):
            self._send_json({"error": message}, status=404)
            return
        self._send_bytes(
            f"{message}\n".encode("utf-8"),
            content_type="text/plain; charset=utf-8",
            status=404,
        )

    def _send_json(
        self,
        payload: dict[str, Any],
        *,
        status: int = 200,
        headers: dict[str, str] | None = None,
    ) -> None:
        data = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
        response_headers = {
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            **(headers or {}),
        }
        self._send_bytes(
            data,
            content_type="application/json; charset=utf-8",
            status=status,
            headers=response_headers,
        )

    def _send_bytes(
        self,
        data: bytes,
        *,
        content_type: str,
        status: int = 200,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        security_headers = {
            "Content-Security-Policy": (
                "default-src 'self'; img-src 'self' data: blob:; "
                "style-src 'self'; script-src 'self'; connect-src 'self'; "
                "font-src 'self'; object-src 'none'; base-uri 'self'; "
                "frame-ancestors 'none'; form-action 'self'"
            ),
            "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
        }
        security_headers.update(headers or {})
        for key, value in security_headers.items():
            self.send_header(key, value)
        try:
            self.end_headers()
            if not getattr(self, "_head_only", False):
                self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            return


def _proxy_networks(config: str) -> tuple:
    networks = []
    for item in filter(None, (value.strip() for value in config.split(","))):
        if item == "docker-gateway":
            # On the bundled Linux bridge the host nginx is the default gateway.
            route_table = Path("/proc/net/route")
            if not route_table.is_file():
                raise RuntimeError("CMS_TRUSTED_PROXIES=docker-gateway requires Linux /proc/net/route.")
            routes = route_table.read_text(encoding="ascii").splitlines()[1:]
            for row in routes:
                parts = row.split()
                if len(parts) < 4:
                    continue
                if parts[1] == "00000000" and int(parts[3], 16) & 2:
                    gateway_ip = ipaddress.IPv4Address(struct.pack("=I", int(parts[2], 16)))
                    networks.append(ipaddress.ip_network(gateway_ip))
        else:
            networks.append(ipaddress.ip_network(item, strict=False))
    return tuple(networks)


def _trusted_peer(peer: str, networks: tuple) -> bool:
    address = _header_ip(peer)
    if not address:
        return False
    parsed = ipaddress.ip_address(address)
    if isinstance(parsed, ipaddress.IPv6Address) and parsed.ipv4_mapped is not None:
        parsed = parsed.ipv4_mapped
    return any(parsed in net for net in networks)


def _forwarded_scheme(headers: Any, peer: str, networks: tuple) -> str:
    if not _trusted_peer(peer, networks) or headers is None:
        return "http"
    raw = str(headers.get("X-Forwarded-Proto") or "")
    candidate = raw.split(",")[-1].strip().lower()
    return candidate if candidate in {"http", "https"} else "http"


def forwarded_client_address(headers: Any, peer: str, networks: tuple = ()) -> str:
    """Client address for the login and registration buckets.

    nginx replaces X-Real-IP with the address it accepted and appends that
    same address to X-Forwarded-For. The left-most forwarded hop is whatever
    the browser sent, so it is not the bucket key. Without either header,
    the TCP peer is used.
    """

    if not _trusted_peer(peer, networks):
        return peer or "unknown"
    real_ip = _header_ip(headers.get("X-Real-IP") if headers is not None else None)
    if real_ip:
        return real_ip
    forwarded = headers.get("X-Forwarded-For") if headers is not None else None
    if forwarded:
        hops = [ip for ip in (_header_ip(part) for part in str(forwarded).split(",")) if ip]
        if hops:
            return hops[-1]
    return peer or "unknown"


def _header_ip(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip().strip('"')
    if not text or text.lower() == "unknown":
        return None
    if text.startswith("["):
        end = text.find("]")
        text = text[1:end] if end > 1 else ""
    elif text.count(":") == 1 and "." in text:
        text = text.split(":", 1)[0]
    try:
        return ipaddress.ip_address(text).compressed
    except ValueError:
        return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the mechanics MVP drawing app.")
    parser.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8765")))
    args = parser.parse_args(argv)

    auth_service, auth_cookie_secure = create_auth_service(PROJECT_ROOT)
    server = MechanicsHTTPServer((args.host, args.port), MechanicsWebHandler)
    server.trusted_proxies = _proxy_networks(os.environ.get("CMS_TRUSTED_PROXIES", ""))
    server.public_origin = os.environ.get("CMS_PUBLIC_ORIGIN", "").strip() or None
    server.auth_service = auth_service
    server.auth_cookie_secure = auth_cookie_secure
    print(f"Mechanics MVP web app: http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Zero-dependency external ecosystem integrations (BrickLink XML, Rebrickable, Brickset, RSS)."""

from __future__ import annotations

import datetime
import email.utils
import errno
import http.client
from html.parser import HTMLParser
import ipaddress
import json
import math
import os
import re
import socket
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape as xml_escape
from typing import Any

import db
import i18n
from excel_importer import _check_xml_safe

USER_AGENT = "InventoryApp/1.0 (+https://localhost)"
BRICKOGNIZE_PREDICT_URL = "https://api.brickognize.com/predict/parts/"
FRANKFURTER_API_URL = "https://api.frankfurter.app/latest"
TCMB_API_URL = "https://www.tcmb.gov.tr/kurlar/today.xml"
TCMB_HISTORICAL_URL_TEMPLATE = "https://www.tcmb.gov.tr/kurlar/{ym}/{dmy}.xml"
_MAX_TCMB_XML_BYTES = 512 * 1024
_MAX_FX_JSON_BYTES = 512 * 1024
_MAX_HTTP_RESPONSE_BYTES = 5 * 1024 * 1024
_MAX_POST_RESPONSE_BYTES = 1 * 1024 * 1024
_MAX_WEBHOOK_RESPONSE_BYTES = 64 * 1024
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_CGNAT_NETWORK = ipaddress.ip_network("100.64.0.0/10")
_STDLIB_URLOPEN = urllib.request.urlopen
_SENSITIVE_QUERY_PARAM_RE = re.compile(
    r"(?i)\b(apiKey|userHash|key|api_key|token|secret)=([^&\s'\"#]+)"
)

RSS_FEEDS: dict[str, tuple[str, str]] = {
    "newelementary": ("New Elementary", "https://follow.it/newelementary/rss"),
    "brothersbrick": ("The Brothers Brick", "https://www.brothers-brick.com/feed/"),
    "jaysbrickblog": ("Jay's Brick Blog", "https://jaysbrickblog.com/feed/"),
    "thebrickfan": ("The Brick Fan", "https://www.thebrickfan.com/feed/"),
}

_RSS_CACHE_TTL_SECONDS = 900.0  # 15 minutes
_RSS_CACHE: dict[tuple[tuple[str, str], ...], tuple[float, dict[str, Any]]] = {}

_TAG_RE = re.compile(r"<[^>]+>")
_BLOCKED_HOST_SUFFIXES = (".localhost", ".local", ".internal", ".lan", ".home.arpa")


def clear_rss_cache() -> None:
    _RSS_CACHE.clear()


def _resolve_host_ips(hostname: str) -> list[str]:
    ips: list[str] = []
    try:
        infos = socket.getaddrinfo(hostname, None, proto=socket.IPPROTO_TCP)
    except OSError:
        infos = []
    if not infos:
        try:
            infos = socket.getaddrinfo(hostname, None)
        except OSError:
            return []
    for info in infos:
        sockaddr = info[4]
        if sockaddr and sockaddr[0]:
            ip = str(sockaddr[0]).split("%", 1)[0]
            if ip not in ips:
                ips.append(ip)
    return ips


def scrub_sensitive_error(err: Exception | str, secrets: tuple[str, ...] = ()) -> str:
    """Redact API keys, tokens, and sensitive query parameters from error details."""
    msg = str(err or "Request failed")
    for sec in secrets:
        clean = str(sec or "").strip()
        if not clean:
            continue
        for variant in (
            clean,
            urllib.parse.quote(clean, safe=""),
            urllib.parse.quote_plus(clean),
        ):
            if variant:
                msg = msg.replace(variant, "***")
    msg = _SENSITIVE_QUERY_PARAM_RE.sub(r"\1=***", msg)
    return msg


def _is_blocked_ip(ip_str: str) -> bool:
    try:
        ip_obj = ipaddress.ip_address(str(ip_str).split("%", 1)[0])
    except ValueError:
        return True
    if isinstance(ip_obj, ipaddress.IPv6Address):
        if ip_obj.ipv4_mapped is not None:
            return _is_blocked_ip(str(ip_obj.ipv4_mapped))
        if ip_obj.sixtofour is not None and _is_blocked_ip(str(ip_obj.sixtofour)):
            return True
    if isinstance(ip_obj, ipaddress.IPv4Address) and ip_obj in _CGNAT_NETWORK:
        return True
    return bool(
        not ip_obj.is_global
        or ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )


def _validate_outbound_url(
    url: str,
    lang: str = "en",
    check_dns: bool = False,
    allow_private: bool | None = None,
) -> str:
    cleaned = str(url or "").strip()[:500]
    if not cleaned:
        raise ValueError(i18n.t("errors.invalid_rss_url", lang))
    parsed = urllib.parse.urlparse(cleaned)
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError(i18n.t("errors.invalid_rss_url", lang))

    eff_allow_private = (
        os.environ.get("ALLOW_PRIVATE_RSS") == "1" if allow_private is None else allow_private
    )
    if eff_allow_private:
        return cleaned

    host = parsed.hostname.strip().lower().rstrip(".")
    if host == "localhost" or any(host.endswith(suf) for suf in _BLOCKED_HOST_SUFFIXES):
        raise ValueError(i18n.t("errors.ssrf_blocked_url", lang))

    try:
        ipaddress.ip_address(host)
        is_literal_ip = True
    except ValueError:
        is_literal_ip = False

    if is_literal_ip:
        if _is_blocked_ip(host):
            raise ValueError(i18n.t("errors.ssrf_blocked_url", lang))
    elif check_dns:
        resolved = _resolve_host_ips(host)
        if not resolved or any(_is_blocked_ip(ip) for ip in resolved):
            raise ValueError(i18n.t("errors.ssrf_blocked_url", lang))

    return cleaned


def validate_rss_url(url: str, lang: str = "en", check_dns: bool = False) -> str:
    return _validate_outbound_url(url, lang=lang, check_dns=check_dns, allow_private=None)


def _connect_pinned_socket(
    host: str,
    port: int,
    timeout: float | None,
    source_address: Any,
    allow_private: bool,
) -> socket.socket:
    clean_host = str(host or "").strip().rstrip(".")
    if not allow_private:
        low = clean_host.lower()
        if not low or low == "localhost" or any(low.endswith(s) for s in _BLOCKED_HOST_SUFFIXES):
            raise ValueError(i18n.t("errors.ssrf_blocked_url", "en"))

    try:
        ipaddress.ip_address(clean_host)
        is_literal = True
    except ValueError:
        is_literal = False

    if is_literal:
        if not allow_private and _is_blocked_ip(clean_host):
            raise ValueError(i18n.t("errors.ssrf_blocked_url", "en"))
        candidates = [clean_host]
    else:
        candidates = _resolve_host_ips(clean_host)
        if not candidates:
            raise OSError(f"Failed to resolve host: {clean_host}")
        if not allow_private and any(_is_blocked_ip(ip) for ip in candidates):
            raise ValueError(i18n.t("errors.ssrf_blocked_url", "en"))

    last_err: OSError | None = None
    for ip in candidates:
        try:
            return socket.create_connection((ip, port), timeout, source_address)
        except OSError as exc:
            last_err = exc
    assert last_err is not None
    raise last_err


def _set_tcp_nodelay(sock: socket.socket) -> None:
    try:
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    except OSError as exc:
        if exc.errno != errno.ENOPROTOOPT:
            raise


class _PinnedHTTPConnection(http.client.HTTPConnection):
    _allow_private: bool = False

    def connect(self) -> None:
        sys.audit("http.client.connect", self, self.host, self.port)
        self.sock = _connect_pinned_socket(
            self.host, self.port, self.timeout, self.source_address, self._allow_private
        )
        _set_tcp_nodelay(self.sock)
        if self._tunnel_host:
            self._tunnel()


class _PinnedPrivateHTTPConnection(_PinnedHTTPConnection):
    _allow_private: bool = True


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    _allow_private: bool = False

    def connect(self) -> None:
        sys.audit("http.client.connect", self, self.host, self.port)
        self.sock = _connect_pinned_socket(
            self.host, self.port, self.timeout, self.source_address, self._allow_private
        )
        _set_tcp_nodelay(self.sock)
        if self._tunnel_host:
            self._tunnel()
        server_hostname = self._tunnel_host if self._tunnel_host else self.host
        self.sock = self._context.wrap_socket(self.sock, server_hostname=server_hostname)


class _PinnedPrivateHTTPSConnection(_PinnedHTTPSConnection):
    _allow_private: bool = True


class _PinnedHTTPHandler(urllib.request.HTTPHandler):
    def __init__(self, allow_private: bool = False) -> None:
        super().__init__()
        self._allow_private = allow_private

    def http_open(self, req: Any) -> Any:
        conn_cls = _PinnedPrivateHTTPConnection if self._allow_private else _PinnedHTTPConnection
        return self.do_open(conn_cls, req)


class _PinnedHTTPSHandler(urllib.request.HTTPSHandler):
    def __init__(self, allow_private: bool = False) -> None:
        super().__init__(context=ssl.create_default_context())
        self._allow_private = allow_private

    def https_open(self, req: Any) -> Any:
        conn_cls = _PinnedPrivateHTTPSConnection if self._allow_private else _PinnedHTTPSConnection
        return self.do_open(conn_cls, req, context=self._context)


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    def __init__(self, allow_private: bool | None = None) -> None:
        super().__init__()
        self._allow_private = allow_private

    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> Any:
        _validate_outbound_url(newurl, check_dns=True, allow_private=self._allow_private)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _read_bounded(resp: Any, max_bytes: int) -> bytes:
    data = resp.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError(f"Response payload exceeds maximum allowed size ({max_bytes} bytes)")
    return data


def _safe_urlopen(
    req: urllib.request.Request,
    *,
    timeout: float,
    max_bytes: int,
    allow_private: bool | None = None,
) -> tuple[int, bytes]:
    is_mocked = urllib.request.urlopen is not _STDLIB_URLOPEN
    _validate_outbound_url(
        req.full_url,
        check_dns=not is_mocked,
        allow_private=allow_private,
    )
    if is_mocked:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = int(
                getattr(resp, "status", None)
                or (resp.getcode() if hasattr(resp, "getcode") else 200)
                or 200
            )
            return status, _read_bounded(resp, max_bytes)

    eff_allow_private = (
        os.environ.get("ALLOW_PRIVATE_RSS") == "1" if allow_private is None else allow_private
    )
    opener = urllib.request.build_opener(
        _PinnedHTTPHandler(allow_private=eff_allow_private),
        _PinnedHTTPSHandler(allow_private=eff_allow_private),
        _SafeRedirectHandler(allow_private=allow_private),
    )
    with opener.open(req, timeout=timeout) as resp:
        status = int(
            getattr(resp, "status", None)
            or (resp.getcode() if hasattr(resp, "getcode") else 200)
            or 200
        )
        return status, _read_bounded(resp, max_bytes)


def _http_get(
    url: str,
    headers: dict[str, str] | None = None,
    timeout: float = 8.0,
    max_bytes: int = _MAX_HTTP_RESPONSE_BYTES,
) -> bytes:
    """Perform an HTTP GET request using stdlib urllib with SSRF validation and IP pinning."""
    safe_url = validate_rss_url(url, check_dns=True)
    req_headers = {"User-Agent": USER_AGENT}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(safe_url, headers=req_headers, method="GET")
    _, data = _safe_urlopen(req, timeout=timeout, max_bytes=max_bytes, allow_private=None)
    return data


def _http_post_multipart(
    url: str,
    field_name: str,
    filename: str,
    content_type: str,
    data_bytes: bytes,
    headers: dict[str, str] | None = None,
    timeout: float = 15.0,
    max_bytes: int = _MAX_POST_RESPONSE_BYTES,
) -> bytes:
    """Perform an HTTP POST multipart/form-data upload via stdlib urllib with SSRF validation and IP pinning."""
    safe_url = validate_rss_url(url, check_dns=True)
    boundary = f"----BrickInventory{uuid.uuid4().hex}"
    safe_filename = re.sub(r'[\r\n"\\]+', "_", filename or "image.jpg")
    part_header = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="{field_name}"; filename="{safe_filename}"\r\n'
        f"Content-Type: {content_type}\r\n\r\n"
    ).encode("utf-8")
    part_footer = f"\r\n--{boundary}--\r\n".encode("utf-8")
    payload = part_header + data_bytes + part_footer

    req_headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/json",
        "Content-Type": f"multipart/form-data; boundary={boundary}",
        "Content-Length": str(len(payload)),
    }
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(safe_url, data=payload, headers=req_headers, method="POST")
    _, data = _safe_urlopen(req, timeout=timeout, max_bytes=max_bytes, allow_private=None)
    return data


def recognize_part_with_brickognize(
    image_bytes: bytes,
    mime_type: str = "image/jpeg",
    lang: str = "en",
    max_results: int = 5,
) -> dict[str, Any]:
    """Recognize a brick/part photo via Brickognize API and return normalized candidate parts."""
    if not image_bytes:
        raise ValueError(i18n.t("errors.photo_data_empty", lang))
    ext = "webp" if mime_type == "image/webp" else ("png" if mime_type == "image/png" else "jpg")
    try:
        raw = _http_post_multipart(
            BRICKOGNIZE_PREDICT_URL,
            "query_image",
            f"part.{ext}",
            mime_type or "image/jpeg",
            image_bytes,
            timeout=15.0,
        )
        payload = json.loads(raw.decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise RuntimeError(
            i18n.t("errors.external_request_failed", lang, detail=f"HTTP {exc.code}")
        ) from exc
    except Exception as exc:
        raise RuntimeError(
            i18n.t("errors.external_request_failed", lang, detail=scrub_sensitive_error(exc))
        ) from exc

    raw_items = payload.get("items") if isinstance(payload, dict) else None
    normalized: list[dict[str, Any]] = []
    if isinstance(raw_items, list):
        for entry in raw_items[:max_results]:
            if not isinstance(entry, dict):
                continue
            code = str(entry.get("id") or "").strip()
            name = str(entry.get("name") or "").strip()
            if not code and not name:
                continue
            img_url = str(entry.get("img_url") or "").strip()
            try:
                score = round(float(entry.get("score") or 0.0), 4)
            except (TypeError, ValueError):
                score = 0.0
            normalized.append(
                {
                    "id": code,
                    "name": name,
                    "category": str(entry.get("category") or "").strip(),
                    "type": str(entry.get("type") or "part").strip(),
                    "score": score,
                    "img_url": img_url if _is_safe_http_url(img_url) else "",
                }
            )
    return {"provider": "brickognize", "items": normalized}


def _strip_html(text: str | None, max_len: int = 220) -> str:
    clean = _TAG_RE.sub(" ", text or "")
    clean = " ".join(clean.split())
    if len(clean) > max_len:
        return clean[: max_len - 1].rstrip() + "…"
    return clean


def build_bricklink_wanted_xml(missing_items: list[dict[str, Any]]) -> bytes:
    """Generate a valid BrickLink Wanted List XML document for open missing parts."""
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', "<INVENTORY>"]
    for item in missing_items:
        status = (item.get("procurement_status") or item.get("temin_durumu") or "").strip()
        if status not in db.OPEN_MISSING_STATUSES:
            continue
        item_id = (
            (item.get("part_code") or item.get("parca_kodu") or "").strip()
            or (item.get("missing_id") or item.get("eksik_id") or "").strip()
        )
        min_qty = max(1, int(item.get("missing_quantity") or item.get("eksik_adet") or 1))
        related_set = (item.get("related_set_code") or item.get("ilgili_set_kodu") or "").strip()
        remarks_parts = [
            p
            for p in (
                (item.get("part_name") or item.get("parca_adi") or "").strip(),
                (item.get("color") or item.get("renk") or "").strip(),
                f"Set: {related_set}" if related_set else "",
                (item.get("notes") or item.get("notlar") or "").strip(),
            )
            if p
        ]
        remarks = " | ".join(remarks_parts)[:255]
        lines.append("  <ITEM>")
        lines.append("    <ITEMTYPE>P</ITEMTYPE>")
        lines.append(f"    <ITEMID>{xml_escape(item_id)}</ITEMID>")
        lines.append(f"    <MINQTY>{min_qty}</MINQTY>")
        if remarks:
            lines.append(f"    <REMARKS>{xml_escape(remarks)}</REMARKS>")
        lines.append("  </ITEM>")
    lines.append("</INVENTORY>")
    return ("\n".join(lines) + "\n").encode("utf-8")


def lookup_external_catalog(
    provider: str,
    item_type: str,
    code: str,
    api_key: str,
    lang: str = "en",
) -> dict[str, Any]:
    """Lookup set or part metadata from Rebrickable v3 or Brickset v3 API."""
    clean_code = (code or "").strip()
    if not clean_code:
        raise ValueError(i18n.t("errors.code_required", lang))
    if item_type not in ("set", "part"):
        raise ValueError(i18n.t("errors.invalid_lookup_type", lang))
    if provider not in ("rebrickable", "brickset"):
        raise ValueError(i18n.t("errors.invalid_provider", lang))

    if provider == "rebrickable":
        headers = {"Authorization": f"key {api_key}", "Accept": "application/json"}
        if item_type == "set":
            candidates = [clean_code]
            if "-" not in clean_code:
                candidates.append(f"{clean_code}-1")
            data: dict[str, Any] | None = None
            last_err: Exception | None = None
            for cand in candidates:
                url = f"https://rebrickable.com/api/v3/lego/sets/{urllib.parse.quote(cand, safe='')}/"
                try:
                    raw = _http_get(url, headers=headers, timeout=8.0)
                    data = json.loads(raw.decode("utf-8"))
                    break
                except urllib.error.HTTPError as exc:
                    if exc.code == 404:
                        last_err = exc
                        continue
                    raise RuntimeError(
                        i18n.t("errors.external_request_failed", lang, detail=f"HTTP {exc.code}")
                    ) from exc
                except Exception as exc:
                    raise RuntimeError(
                        i18n.t(
                            "errors.external_request_failed",
                            lang,
                            detail=scrub_sensitive_error(exc, (api_key,)),
                        )
                    ) from exc
            if data is None:
                raise LookupError(i18n.t("errors.external_not_found", lang)) from last_err
            return {
                "provider": "rebrickable",
                "item_type": "set",
                "code": str(data.get("set_num") or clean_code),
                "name": str(data.get("name") or ""),
                "year": data.get("year"),
                "num_parts": data.get("num_parts"),
                "theme": str(data.get("theme") or data.get("theme_id") or ""),
                "image_url": str(data.get("set_img_url") or ""),
                "external_url": str(data.get("set_url") or ""),
            }
        else:
            url = f"https://rebrickable.com/api/v3/lego/parts/{urllib.parse.quote(clean_code, safe='')}/"
            try:
                raw = _http_get(url, headers=headers, timeout=8.0)
                data = json.loads(raw.decode("utf-8"))
            except urllib.error.HTTPError as exc:
                if exc.code == 404:
                    raise LookupError(i18n.t("errors.external_not_found", lang)) from exc
                raise RuntimeError(
                    i18n.t("errors.external_request_failed", lang, detail=f"HTTP {exc.code}")
                ) from exc
            except Exception as exc:
                raise RuntimeError(
                    i18n.t(
                        "errors.external_request_failed",
                        lang,
                        detail=scrub_sensitive_error(exc, (api_key,)),
                    )
                ) from exc
            return {
                "provider": "rebrickable",
                "item_type": "part",
                "code": str(data.get("part_num") or clean_code),
                "name": str(data.get("name") or ""),
                "year": None,
                "num_parts": None,
                "theme": "",
                "image_url": str(data.get("part_img_url") or ""),
                "external_url": str(data.get("part_url") or ""),
            }

    # Brickset v3
    if item_type != "set":
        raise LookupError(i18n.t("errors.external_not_found", lang))
    set_num = clean_code if "-" in clean_code else f"{clean_code}-1"
    params_json = json.dumps({"setNumber": set_num})
    qs = urllib.parse.urlencode({"apiKey": api_key, "userHash": "", "params": params_json})
    url = f"https://brickset.com/api/v3.asmx/getSets?{qs}"
    try:
        raw = _http_get(url, headers={"Accept": "application/json"}, timeout=8.0)
        payload = json.loads(raw.decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise RuntimeError(
            i18n.t("errors.external_request_failed", lang, detail=f"HTTP {exc.code}")
        ) from exc
    except Exception as exc:
        raise RuntimeError(
            i18n.t(
                "errors.external_request_failed",
                lang,
                detail=scrub_sensitive_error(exc, (api_key,)),
            )
        ) from exc

    sets_list = payload.get("sets") if isinstance(payload, dict) else None
    if not sets_list:
        raise LookupError(i18n.t("errors.external_not_found", lang))
    first = sets_list[0]
    img_obj = first.get("image") or {}
    return {
        "provider": "brickset",
        "item_type": "set",
        "code": str(first.get("number") or clean_code),
        "name": str(first.get("name") or ""),
        "year": first.get("year"),
        "num_parts": first.get("pieces"),
        "theme": str(first.get("theme") or ""),
        "image_url": str(img_obj.get("imageURL") or img_obj.get("thumbnailURL") or ""),
        "external_url": str(first.get("bricksetURL") or ""),
    }


class _FeedDiscoveryParser(HTMLParser):
    """Extract alternate RSS/Atom feed URLs from HTML <head> links."""

    FEED_TYPES = ("application/rss+xml", "application/atom+xml", "application/xml")

    def __init__(self) -> None:
        super().__init__()
        self.candidates: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "link":
            return
        attr_map = {k.lower(): (v or "").strip() for k, v in attrs}
        rel = attr_map.get("rel", "").lower()
        ftype = attr_map.get("type", "").lower()
        href = attr_map.get("href", "")
        if "alternate" in rel.split() and href and any(ft in ftype for ft in self.FEED_TYPES):
            self.candidates.append(href)


def _discover_feed_url_from_html(base_url: str, raw: bytes) -> str | None:
    snippet = raw[:200_000].decode("utf-8", errors="ignore")
    if "<link" not in snippet.lower():
        return None
    parser = _FeedDiscoveryParser()
    try:
        parser.feed(snippet)
    except Exception:
        return None
    for href in parser.candidates:
        resolved = urllib.parse.urljoin(base_url, href)
        try:
            return validate_rss_url(resolved, check_dns=False)
        except ValueError:
            continue
    return None


def _is_safe_http_url(url: str) -> bool:
    try:
        parsed = urllib.parse.urlparse(str(url or "").strip())
        return parsed.scheme.lower() in ("http", "https") and bool(parsed.netloc)
    except ValueError:
        return False


def _parse_pub_date(raw_date: str) -> tuple[float, str]:
    raw = str(raw_date or "").strip()
    if not raw:
        return 0.0, ""
    dt: datetime.datetime | None = None
    try:
        dt = email.utils.parsedate_to_datetime(raw)
    except (TypeError, ValueError):
        dt = None
    if dt is None:
        iso_cand = raw[:-1] + "+00:00" if raw.endswith("Z") else raw
        try:
            dt = datetime.datetime.fromisoformat(iso_cand)
        except ValueError:
            return 0.0, ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    else:
        dt = dt.astimezone(datetime.timezone.utc)
    return dt.timestamp(), dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_feed_xml(source_id: str, source_name: str, raw: bytes) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    _check_xml_safe(raw)
    root = ET.fromstring(raw)

    # RSS 2.0 <item>
    for el in root.findall(".//item"):
        title = (el.findtext("title") or "").strip()
        link = (el.findtext("link") or "").strip()
        pub = (
            el.findtext("pubDate")
            or el.findtext("{http://purl.org/dc/elements/1.1/}date")
            or el.findtext("date")
            or ""
        ).strip()
        desc = _strip_html(el.findtext("description"))
        if title and link and _is_safe_http_url(link):
            pub_ts, pub_iso = _parse_pub_date(pub)
            items.append(
                {
                    "source_id": source_id,
                    "source_name": source_name,
                    "title": title,
                    "link": link,
                    "published": pub,
                    "published_iso": pub_iso,
                    "published_ts": pub_ts,
                    "summary": desc,
                }
            )
    if items:
        return items

    # Atom <entry> (with or without namespace)
    for el in root.iter():
        tag = el.tag.split("}")[-1] if "}" in el.tag else el.tag
        if tag != "entry":
            continue
        title = ""
        link = ""
        pub = ""
        summary = ""
        for child in el:
            ctag = child.tag.split("}")[-1] if "}" in child.tag else child.tag
            if ctag == "title" and not title:
                title = (child.text or "").strip()
            elif ctag == "link":
                href = (child.attrib.get("href") or "").strip()
                rel = (child.attrib.get("rel") or "alternate").strip()
                if href and (not link or rel == "alternate"):
                    link = href
            elif ctag in ("published", "updated") and not pub:
                pub = (child.text or "").strip()
            elif ctag in ("summary", "content") and not summary:
                summary = _strip_html(child.text)
        if title and link and _is_safe_http_url(link):
            pub_ts, pub_iso = _parse_pub_date(pub)
            items.append(
                {
                    "source_id": source_id,
                    "source_name": source_name,
                    "title": title,
                    "link": link,
                    "published": pub,
                    "published_iso": pub_iso,
                    "published_ts": pub_ts,
                    "summary": summary,
                }
            )
    return items


def fetch_rss_news(
    feeds_or_ids: list[dict[str, Any]] | list[str],
    max_items: int = 36,
    force_refresh: bool = False,
) -> dict[str, Any]:
    """Fetch, parse, and date-sort news from enabled RSS/Atom feeds with 15-min cache and per-source status."""
    normalized: list[dict[str, str]] = []
    for entry in feeds_or_ids:
        if isinstance(entry, str):
            fid = entry.strip()
            if fid in RSS_FEEDS:
                fname, furl = RSS_FEEDS[fid]
                normalized.append({"id": fid, "name": fname, "url": furl})
        elif isinstance(entry, dict):
            if not entry.get("enabled", True):
                continue
            fid = str(entry.get("id") or "").strip()
            fname = str(entry.get("name") or fid).strip()
            furl = str(entry.get("url") or "").strip()
            if fid and furl:
                normalized.append({"id": fid, "name": fname, "url": furl})

    if not normalized:
        return {"items": [], "sources": [], "fetched_at": ""}

    cache_key = tuple(sorted((f["id"], f["url"]) for f in normalized))
    now = time.monotonic()
    if not force_refresh and cache_key in _RSS_CACHE:
        cached_at, cached_payload = _RSS_CACHE[cache_key]
        if now - cached_at < _RSS_CACHE_TTL_SECONDS:
            return {
                "items": list(cached_payload["items"])[:max_items],
                "sources": list(cached_payload["sources"]),
                "fetched_at": cached_payload["fetched_at"],
            }

    collected: list[dict[str, Any]] = []
    source_statuses: list[dict[str, Any]] = []
    for feed in normalized:
        fid = feed["id"]
        fname = feed["name"]
        furl = feed["url"]
        try:
            validate_rss_url(furl, check_dns=False)
            raw = _http_get(furl, timeout=8.0)
            try:
                parsed = _parse_feed_xml(fid, fname, raw)
            except (ET.ParseError, ValueError) as parse_exc:
                is_html_doc = isinstance(parse_exc, ET.ParseError) or (
                    b"<!doctype html" in raw[:512].lower()
                    and b"<!entity" not in raw.lower()
                )
                if not is_html_doc:
                    raise
                discovered = _discover_feed_url_from_html(furl, raw)
                if not discovered or discovered == furl:
                    raise
                validate_rss_url(discovered, check_dns=False)
                raw2 = _http_get(discovered, timeout=8.0)
                parsed = _parse_feed_xml(fid, fname, raw2)
            collected.extend(parsed)
            source_statuses.append(
                {"id": fid, "name": fname, "ok": True, "count": len(parsed), "error": ""}
            )
        except Exception as exc:
            # Isolate per-source failures so one unreachable feed never breaks others
            source_statuses.append(
                {"id": fid, "name": fname, "ok": False, "count": 0, "error": str(exc)[:140]}
            )

    collected.sort(key=lambda item: float(item.get("published_ts") or 0.0), reverse=True)
    fetched_at = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    payload = {
        "items": collected[:max_items],
        "sources": source_statuses,
        "fetched_at": fetched_at,
    }
    _RSS_CACHE[cache_key] = (now, payload)
    return {
        "items": list(payload["items"]),
        "sources": list(payload["sources"]),
        "fetched_at": fetched_at,
    }


def _parse_tcmb_date(raw_date: str) -> str:
    cleaned = str(raw_date or "").strip()
    if not cleaned:
        return ""
    for fmt in ("%m/%d/%Y", "%d.%m.%Y"):
        try:
            return datetime.datetime.strptime(cleaned, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return cleaned


def _parse_positive_rate(raw_text: str | None) -> float | None:
    cleaned = str(raw_text or "").strip().replace(",", ".")
    if not cleaned:
        return None
    try:
        val = float(cleaned)
    except ValueError:
        return None
    return val if math.isfinite(val) and val > 0 else None


def parse_tcmb_xml_rates(xml_bytes: bytes, base_currency: str = "USD") -> dict[str, Any]:
    """Parse TCMB today.xml rates and convert to Frankfurter convention (units of X per 1 base)."""
    if not isinstance(xml_bytes, (bytes, bytearray)):
        raise ValueError("Invalid TCMB XML payload")
    if len(xml_bytes) > _MAX_TCMB_XML_BYTES:
        raise ValueError("TCMB XML payload exceeds maximum allowed size (512 KB)")
    base = str(base_currency or "").strip().upper()
    if base not in db.VALID_ISO_CURRENCIES:
        raise ValueError(f"Unsupported currency: {base or '<empty>'}")
    try:
        _check_xml_safe(bytes(xml_bytes))
        root = ET.fromstring(bytes(xml_bytes))
    except ET.ParseError as exc:
        raise ValueError(f"Invalid TCMB XML response: {exc}") from exc

    iso_date = _parse_tcmb_date(root.attrib.get("Date") or root.attrib.get("Tarih") or "")
    try_per_unit: dict[str, float] = {"TRY": 1.0}
    for el in root.findall(".//Currency"):
        code = str(el.attrib.get("CurrencyCode") or el.attrib.get("Kod") or "").strip().upper()
        if not code:
            continue
        unit = _parse_positive_rate(el.findtext("Unit")) or 1.0
        selling = (
            _parse_positive_rate(el.findtext("ForexSelling"))
            or _parse_positive_rate(el.findtext("ForexBuying"))
            or _parse_positive_rate(el.findtext("BanknoteSelling"))
        )
        if selling is None:
            continue
        tpu = selling / unit
        if math.isfinite(tpu) and tpu > 0:
            try_per_unit[code] = tpu

    try_per_unit["TRY"] = 1.0
    if base not in try_per_unit:
        raise RuntimeError(f"Base currency {base} not found in TCMB exchange rates")

    base_tpu = try_per_unit[base]
    rates = {
        code: (1.0 if code == base else round(base_tpu / tpu, 8))
        for code, tpu in try_per_unit.items()
    }
    return {
        "base": base,
        "date": iso_date,
        "rates": rates,
        "source": "tcmb",
    }


def fetch_tcmb_exchange_rates(
    base_currency: str = "USD", timeout: float = 8.0
) -> dict[str, Any]:
    """Fetch latest exchange rates for base_currency from TCMB XML feed."""
    base = str(base_currency or "").strip().upper()
    if base not in db.VALID_ISO_CURRENCIES:
        raise ValueError(f"Unsupported currency: {base or '<empty>'}")
    req = urllib.request.Request(
        TCMB_API_URL,
        headers={"User-Agent": USER_AGENT, "Accept": "application/xml, text/xml"},
        method="GET",
    )
    try:
        _, raw = _safe_urlopen(
            req, timeout=timeout, max_bytes=_MAX_TCMB_XML_BYTES, allow_private=False
        )
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"Exchange rate HTTP error: {exc.code}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Exchange rate network error: {exc.reason}") from exc
    except OSError as exc:
        raise RuntimeError(f"Exchange rate request error: {exc}") from exc

    return parse_tcmb_xml_rates(raw, base_currency=base)


def fetch_exchange_rates(
    base_currency: str = "USD", timeout: float = 8.0, provider: str = "frankfurter"
) -> dict[str, Any]:
    """Fetch latest exchange rates for base_currency from configured provider."""
    prov = str(provider or "frankfurter").strip().lower()
    if prov == "tcmb":
        return fetch_tcmb_exchange_rates(base_currency=base_currency, timeout=timeout)
    if prov != "frankfurter":
        raise ValueError(f"Unsupported exchange rate provider: {prov or '<empty>'}")
    base = str(base_currency or "").strip().upper()
    if base not in db.VALID_ISO_CURRENCIES:
        raise ValueError(f"Unsupported currency: {base or '<empty>'}")
    qs = urllib.parse.urlencode({"from": base})
    url = f"{FRANKFURTER_API_URL}?{qs}"
    req = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        method="GET",
    )
    try:
        _, raw = _safe_urlopen(
            req, timeout=timeout, max_bytes=_MAX_FX_JSON_BYTES, allow_private=False
        )
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"Exchange rate HTTP error: {exc.code}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Exchange rate network error: {exc.reason}") from exc
    except OSError as exc:
        raise RuntimeError(f"Exchange rate request error: {exc}") from exc

    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"Invalid exchange rate JSON response: {exc}") from exc

    if not isinstance(data, dict) or not isinstance(data.get("rates"), dict):
        raise ValueError("Invalid exchange rate payload: missing 'rates' object")

    rates: dict[str, float] = {}
    for k, v in data["rates"].items():
        cur = str(k or "").strip().upper()
        if not cur:
            continue
        try:
            rate_val = float(v)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Invalid exchange rate value for {cur}: {v!r}") from exc
        if math.isfinite(rate_val) and rate_val > 0:
            rates[cur] = rate_val
    rates[base] = 1.0
    return {
        "base": base,
        "rates": rates,
        "date": str(data.get("date") or ""),
        "source": "frankfurter",
    }


def _validate_iso_date(date_str: str) -> datetime.date:
    clean = str(date_str or "").strip()
    if not _ISO_DATE_RE.match(clean):
        raise ValueError(f"Invalid ISO date: {date_str!r}")
    try:
        return datetime.date.fromisoformat(clean)
    except ValueError as exc:
        raise ValueError(f"Invalid ISO date: {date_str!r}") from exc


def fetch_frankfurter_historical_rates(
    date_str: str, base_currency: str = "USD", timeout: float = 8.0
) -> dict[str, Any]:
    """Fetch historical exchange rates for date_str (YYYY-MM-DD) from Frankfurter API."""
    parsed_date = _validate_iso_date(date_str)
    clean_date = parsed_date.isoformat()
    base = str(base_currency or "").strip().upper()
    if base not in db.VALID_ISO_CURRENCIES:
        raise ValueError(f"Unsupported currency: {base or '<empty>'}")
    qs = urllib.parse.urlencode({"from": base})
    url = f"https://api.frankfurter.app/{clean_date}?{qs}"
    req = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        method="GET",
    )
    try:
        _, raw = _safe_urlopen(
            req, timeout=timeout, max_bytes=_MAX_FX_JSON_BYTES, allow_private=False
        )
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"Exchange rate HTTP error: {exc.code}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Exchange rate network error: {exc.reason}") from exc
    except OSError as exc:
        raise RuntimeError(f"Exchange rate request error: {exc}") from exc

    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"Invalid exchange rate JSON response: {exc}") from exc

    if not isinstance(data, dict) or not isinstance(data.get("rates"), dict):
        raise ValueError("Invalid exchange rate payload: missing 'rates' object")

    rates: dict[str, float] = {}
    for k, v in data["rates"].items():
        cur = str(k or "").strip().upper()
        if not cur:
            continue
        try:
            rate_val = float(v)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Invalid exchange rate value for {cur}: {v!r}") from exc
        if math.isfinite(rate_val) and rate_val > 0:
            rates[cur] = rate_val
    rates[base] = 1.0
    return {
        "base": base,
        "date": str(data.get("date") or clean_date),
        "rates": rates,
        "source": "frankfurter",
    }


def fetch_tcmb_historical_rates(
    date_str: str, base_currency: str = "USD", timeout: float = 8.0
) -> dict[str, Any]:
    """Fetch historical exchange rates for date_str from TCMB archive, stepping back up to 5 days on 404."""
    parsed_date = _validate_iso_date(date_str)
    clean_date = parsed_date.isoformat()
    base = str(base_currency or "").strip().upper()
    if base not in db.VALID_ISO_CURRENCIES:
        raise ValueError(f"Unsupported currency: {base or '<empty>'}")

    last_404: urllib.error.HTTPError | None = None
    for offset in range(6):
        candidate = parsed_date - datetime.timedelta(days=offset)
        url = TCMB_HISTORICAL_URL_TEMPLATE.format(
            ym=candidate.strftime("%Y%m"),
            dmy=candidate.strftime("%d%m%Y"),
        )
        req = urllib.request.Request(
            url,
            headers={"User-Agent": USER_AGENT, "Accept": "application/xml, text/xml"},
            method="GET",
        )
        try:
            _, raw = _safe_urlopen(
                req, timeout=timeout, max_bytes=_MAX_TCMB_XML_BYTES, allow_private=False
            )
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                last_404 = exc
                continue
            raise RuntimeError(f"Exchange rate HTTP error: {exc.code}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"Exchange rate network error: {exc.reason}") from exc
        except OSError as exc:
            raise RuntimeError(f"Exchange rate request error: {exc}") from exc

        parsed = parse_tcmb_xml_rates(raw, base_currency=base)
        if not parsed.get("date"):
            parsed["date"] = candidate.isoformat()
        parsed["source"] = "tcmb"
        return parsed

    raise RuntimeError(
        f"Exchange rate HTTP error: 404 (no TCMB rates found near {clean_date})"
    ) from last_404


def fetch_historical_exchange_rates(
    date_str: str,
    base_currency: str = "USD",
    timeout: float = 8.0,
    provider: str = "frankfurter",
) -> dict[str, Any]:
    """Dispatch historical exchange rate lookup to Frankfurter or TCMB."""
    prov = str(provider or "frankfurter").strip().lower()
    if prov == "tcmb":
        return fetch_tcmb_historical_rates(
            date_str, base_currency=base_currency, timeout=timeout
        )
    if prov == "frankfurter":
        return fetch_frankfurter_historical_rates(
            date_str, base_currency=base_currency, timeout=timeout
        )
    raise ValueError(f"Unsupported exchange rate provider: {prov or '<empty>'}")


ALLOWED_DISCORD_WEBHOOK_HOSTS: frozenset[str] = frozenset(
    {"discord.com", "discordapp.com", "ptb.discord.com", "canary.discord.com"}
)
_TELEGRAM_CHAT_ID_RE = re.compile(r"^[@A-Za-z0-9_-]{1,64}$")
_DISCORD_WEBHOOK_PREFIX = "/api/webhooks/"


def _sanitize_webhook_error(err: Exception | str, secrets: tuple[str, ...]) -> str:
    msg = str(err or "Request failed")
    for sec in secrets:
        if sec:
            msg = msg.replace(sec, "***")
    return msg[:200]


def validate_discord_webhook_url(url: str) -> str:
    """Validate that a URL is an HTTPS Discord webhook URL with no userinfo or unexpected port."""
    cleaned = str(url or "").strip()
    if not cleaned or len(cleaned) > 300:
        raise ValueError("Invalid Discord webhook URL")
    try:
        parsed = urllib.parse.urlparse(cleaned)
    except ValueError as exc:
        raise ValueError("Invalid Discord webhook URL") from exc
    if parsed.scheme != "https":
        raise ValueError("Discord webhook URL must use HTTPS")
    if parsed.username or parsed.password or "@" in (parsed.netloc or ""):
        raise ValueError("Discord webhook URL must not contain credentials")
    hostname = (parsed.hostname or "").lower()
    if hostname not in ALLOWED_DISCORD_WEBHOOK_HOSTS:
        raise ValueError("Disallowed Discord webhook host")
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("Invalid Discord webhook port") from exc
    if port not in (None, 443):
        raise ValueError("Disallowed Discord webhook port")
    path = parsed.path or ""
    if not path.startswith(_DISCORD_WEBHOOK_PREFIX):
        raise ValueError("Invalid Discord webhook path")
    rest = path[len(_DISCORD_WEBHOOK_PREFIX) :]
    segments = [seg.strip() for seg in rest.split("/")]
    if len(segments) < 2 or not segments[0] or not segments[1]:
        raise ValueError("Invalid Discord webhook path segments")
    return cleaned


def send_discord_webhook(
    webhook_url: str, title: str, message: str, timeout: float = 6.0
) -> dict[str, Any]:
    """Send an embed notification to a validated Discord webhook URL."""
    safe_url = validate_discord_webhook_url(webhook_url)
    payload = {
        "content": str(title)[:2000],
        "embeds": [
            {
                "title": str(title)[:256],
                "description": str(message)[:2000],
                "color": 14230307,
            }
        ],
    }
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        safe_url,
        data=data,
        headers={
            "Content-Type": "application/json",
            "User-Agent": USER_AGENT,
        },
        method="POST",
    )
    try:
        status, _ = _safe_urlopen(
            req, timeout=timeout, max_bytes=_MAX_WEBHOOK_RESPONSE_BYTES, allow_private=False
        )
        return {"ok": True, "channel": "discord", "status": status}
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"Discord HTTP {exc.code}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(
            scrub_sensitive_error(f"Discord network error: {exc.reason}", (safe_url,))
        ) from exc


def send_telegram_message(
    bot_token: str, chat_id: str, text: str, timeout: float = 6.0
) -> dict[str, Any]:
    """Send a text message via the Telegram Bot API."""
    clean_token = str(bot_token or "").strip()
    if (
        not clean_token
        or len(clean_token) > 128
        or any(ord(ch) <= 32 or ord(ch) == 127 for ch in clean_token)
        or any(ch in clean_token for ch in ("/", "\\", "?", "#", "%", "@"))
        or ".." in clean_token
    ):
        raise ValueError("Invalid Telegram bot token")
    clean_chat_id = str(chat_id or "").strip()
    if not _TELEGRAM_CHAT_ID_RE.match(clean_chat_id):
        raise ValueError("Invalid Telegram chat ID")
    url = f"https://api.telegram.org/bot{clean_token}/sendMessage"
    payload = {"chat_id": clean_chat_id, "text": str(text)[:4000]}
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "Content-Type": "application/json",
            "User-Agent": USER_AGENT,
        },
        method="POST",
    )
    try:
        status, _ = _safe_urlopen(
            req, timeout=timeout, max_bytes=_MAX_WEBHOOK_RESPONSE_BYTES, allow_private=False
        )
        return {"ok": True, "channel": "telegram", "status": status}
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"Telegram HTTP {exc.code}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(
            scrub_sensitive_error(f"Telegram network error: {exc.reason}", (clean_token,))
        ) from exc


def dispatch_warehouse_notification(
    raw_settings: dict[str, Any],
    title: str,
    message: str,
    event_type: str = "test",
    discord_sender: Any = None,
    telegram_sender: Any = None,
) -> dict[str, Any]:
    """Dispatch a notification to all configured warehouse webhook channels with error isolation."""
    _ = event_type
    discord_url = str(raw_settings.get("discord_webhook_url") or "").strip()
    telegram_token = str(raw_settings.get("telegram_bot_token") or "").strip()
    telegram_chat_id = str(raw_settings.get("telegram_chat_id") or "").strip()
    secrets = (discord_url, telegram_token)

    channels: list[dict[str, Any]] = []
    if discord_url:
        sender = discord_sender or send_discord_webhook
        try:
            res = sender(discord_url, title, message)
            if isinstance(res, dict) and res.get("ok") is False:
                err_msg = _sanitize_webhook_error(res.get("error") or "Failed", secrets)
                channels.append({"channel": "discord", "ok": False, "error": err_msg})
            else:
                channels.append({"channel": "discord", "ok": True, "error": ""})
        except Exception as exc:
            channels.append(
                {
                    "channel": "discord",
                    "ok": False,
                    "error": _sanitize_webhook_error(exc, secrets),
                }
            )

    if telegram_token and telegram_chat_id:
        sender = telegram_sender or send_telegram_message
        tg_text = f"{title}\n{message}" if title and message else str(title or message)
        try:
            res = sender(telegram_token, telegram_chat_id, tg_text)
            if isinstance(res, dict) and res.get("ok") is False:
                err_msg = _sanitize_webhook_error(res.get("error") or "Failed", secrets)
                channels.append({"channel": "telegram", "ok": False, "error": err_msg})
            else:
                channels.append({"channel": "telegram", "ok": True, "error": ""})
        except Exception as exc:
            channels.append(
                {
                    "channel": "telegram",
                    "ok": False,
                    "error": _sanitize_webhook_error(exc, secrets),
                }
            )

    return {"sent": any(c["ok"] for c in channels), "channels": channels}

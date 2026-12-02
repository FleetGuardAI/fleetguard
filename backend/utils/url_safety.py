"""
FleetGuard — URL & Outbound Network SSRF Guardrails
Validates user-supplied external URLs against scheme allowlists and private/link-local/loopback IP ranges.
"""

import ipaddress
import socket
from urllib.parse import urlparse


def _is_forbidden_ip(ip_obj: ipaddress._BaseAddress) -> bool:
    return (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )


def validate_external_url(url: str, *, allow_http: bool = True) -> str:
    """
    Validate that an external URL uses an approved scheme and does not resolve to
    localhost, RFC1918 private networks, or cloud metadata (169.254.0.0/16) ranges.
    Raises ValueError on unsafe or unparseable URLs.
    """
    if not url or not isinstance(url, str):
        raise ValueError("URL must be a non-empty string.")

    cleaned = url.strip()
    parsed = urlparse(cleaned)
    allowed_schemes = {"https", "http"} if allow_http else {"https"}
    if parsed.scheme.lower() not in allowed_schemes:
        raise ValueError(f"Unsupported URL scheme '{parsed.scheme}'.")

    if parsed.username or parsed.password:
        raise ValueError("Embedded credentials in URL are not permitted.")

    hostname = (parsed.hostname or "").strip().lower()
    if not hostname:
        raise ValueError("URL must contain a valid hostname.")

    if hostname in {"localhost", "localhost.localdomain"} or hostname.endswith((".local", ".internal", ".localhost")):
        raise ValueError("Local and internal hostnames are not permitted.")

    # Direct IP literal check
    try:
        ip_literal = ipaddress.ip_address(hostname)
        if _is_forbidden_ip(ip_literal):
            raise ValueError("Target IP address is in a restricted network range.")
        return cleaned.rstrip("/")
    except ValueError as literal_err:
        if "restricted network range" in str(literal_err):
            raise

    # DNS resolution check (all A / AAAA records)
    try:
        port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
        addr_infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except OSError as dns_err:
        raise ValueError(f"Could not resolve hostname '{hostname}': {dns_err}")

    if not addr_infos:
        raise ValueError(f"Hostname '{hostname}' resolved to no addresses.")

    for info in addr_infos:
        ip_str = info[4][0].split("%")[0]
        try:
            ip_obj = ipaddress.ip_address(ip_str)
        except ValueError:
            raise ValueError("Resolved target returned an invalid IP address.")
        if _is_forbidden_ip(ip_obj):
            raise ValueError("Resolved target IP address is in a restricted network range.")

    return cleaned.rstrip("/")

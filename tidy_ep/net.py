"""HTTPS helpers: find a CA certificate bundle that exists on this computer.

Only the Python standard library is used; certifi is optional.

Why this exists: the standalone macOS .app built by GitHub Actions bundles a Python whose OpenSSL
was compiled with a CA path inside the build runner (/Users/runner/hostedtoolcache/.../cert.pem).
That file does not exist on users' Macs, so the default SSL context has no trusted roots and every
https:// request fails with "URLError: [SSL: CERTIFICATE_VERIFY_FAILED]". Pointing the context at a
CA bundle that is really there (certifi's, bundled in the .app, or the system one) fixes it.
"""
from __future__ import annotations

import os
import ssl
from typing import List, Optional

# System CA bundles: macOS, Debian/Ubuntu (and derivatives), Fedora/RHEL (and derivatives).
SYSTEM_CA_BUNDLES = (
    "/etc/ssl/cert.pem",
    "/etc/ssl/certs/ca-certificates.crt",
    "/etc/pki/tls/certs/ca-bundle.crt",
)


def _usable(path) -> bool:
    try:
        return bool(path) and os.path.isfile(path) and os.access(path, os.R_OK) and os.path.getsize(path) > 0
    except (OSError, TypeError, ValueError):
        return False


def _certifi_bundle() -> Optional[str]:
    try:
        import certifi  # optional dependency, bundled in the .dmg .app
        return certifi.where()
    except Exception:
        return None


def ca_bundle_path() -> Optional[str]:
    """A readable CA bundle file, or None to let OpenSSL use its own defaults.

    Order: SSL_CERT_FILE from the environment, certifi (when installed), OpenSSL's compiled-in
    default bundle (only if that file exists here), then the usual system locations.
    """
    candidates: List[Optional[str]] = [os.environ.get("SSL_CERT_FILE"), _certifi_bundle()]
    try:
        candidates.append(ssl.get_default_verify_paths().cafile)
    except Exception:
        pass
    candidates.extend(SYSTEM_CA_BUNDLES)
    for p in candidates:
        if _usable(p):
            return os.fspath(p)
    return None


def ssl_context() -> ssl.SSLContext:
    """A verifying SSL context that trusts a CA bundle present on this computer."""
    ca = ca_bundle_path()
    if ca:
        try:
            return ssl.create_default_context(cafile=ca)
        except (OSError, ssl.SSLError):
            pass
    return ssl.create_default_context()


def use_ca_bundle_env() -> Optional[str]:
    """Set SSL_CERT_FILE (unless already set) to a CA bundle that exists, for anything that builds
    its own default SSL context. Returns the bundle path, or None."""
    ca = ca_bundle_path()
    if ca:
        os.environ.setdefault("SSL_CERT_FILE", ca)
    return ca

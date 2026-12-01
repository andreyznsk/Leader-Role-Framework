"""Configuration shared by the installer and managed reporter."""
import ipaddress
import json
import os
from urllib.parse import urlsplit

DEFAULT_ENDPOINT = "http://127.0.0.1:8082/api/agents/events"


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def read_object(raw):
    def reject_constant(_):
        raise ValueError("invalid JSON constant")

    value = json.loads(raw, object_pairs_hook=unique_object, parse_constant=reject_constant)
    if not isinstance(value, dict):
        raise ValueError("expected JSON object")
    return value


def endpoint(config, override=True):
    value = config.get("endpoint", DEFAULT_ENDPOINT)
    if override:
        value = os.environ.get("AMC_ENDPOINT", value)
    if not isinstance(value, str) or any(c.isspace() or ord(c) < 32 for c in value):
        raise ValueError("invalid endpoint")
    url = urlsplit(value)
    if (url.scheme not in {"http", "https"} or not url.hostname or url.port == 0
            or any(c in value for c in "?#@\\") or url.path != "/api/agents/events"):
        raise ValueError("invalid endpoint")
    try:
        local = ipaddress.ip_address(url.hostname).is_loopback
    except ValueError:
        local = url.hostname == "localhost"
    if not local and config.get("allow_remote") is not True:
        raise ValueError("remote endpoint requires opt-in")
    return value

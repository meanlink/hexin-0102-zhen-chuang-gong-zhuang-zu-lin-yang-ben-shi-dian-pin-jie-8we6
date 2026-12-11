"""Small validated bank of source fields for historical rental reconstruction."""
from datetime import datetime, timezone
import re

from runtime.errors import BusinessError


def fail(message, code="invalid_input", status=400):
    raise BusinessError(message,status,code=code)


def text(body,key,low=1,high=160):
    value = body.get(key)
    if not isinstance(value,str) or not low<=len(value.strip())<=high or any(ord(ch)<32 for ch in value):
        fail(f"{key} must contain {low}–{high} printable characters")
    return value.strip()


def code(body,key):
    value = text(body,key,high=40)
    if not re.fullmatch(r"[A-Z][A-Z0-9-]+",value):
        fail(f"{key} must be an uppercase source identifier")
    return value


def integer(body,key,low,high):
    value = body.get(key)
    if type(value) is not int or not low<=value<=high:
        fail(f"{key} must be an integer between {low} and {high}")
    return value


def enum(body,key,options):
    value = text(body,key)
    if value not in options:
        fail(f"{key} must be one of {', '.join(options)}")
    return value


def timestamp(body,key):
    value = text(body,key,low=20,high=20)
    try:
        instant = datetime.strptime(value,"%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        fail(f"{key} must use UTC YYYY-MM-DDTHH:MM:SSZ")
    if stamp(int(instant.timestamp()))!=value or not 2000<=instant.year<=2099:
        fail(f"{key} must use UTC YYYY-MM-DDTHH:MM:SSZ between 2000 and 2099")
    return int(instant.timestamp())


def stamp(value):
    return datetime.fromtimestamp(value,timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

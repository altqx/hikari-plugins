"""Marketplace text from a package's i18n/ catalogs, read as HikariSub reads them (#1239)."""

import json
import re

KEY = re.compile(r"%([A-Za-z0-9._-]+)%")
CATALOG = re.compile(r"i18n/([^/]+)\.json")
LANGUAGE = re.compile(r"[a-z]{2,3}(_[A-Za-z0-9]{2,8})?")
ENGLISH = "en"
PERMISSION_TEXTS = ("documents.all", "vcs.read", "background", "programs", "presence")


class TextError(Exception):
    pass


def catalogs(files: dict[str, bytes]) -> dict[str, dict[str, str]]:
    """Each i18n/<language>.json, by language. Raises TextError for one that isn't a JSON object of strings."""
    out = {}
    for path, data in sorted(files.items()):
        if not (m := CATALOG.fullmatch(path)):
            continue
        try:
            catalog = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            catalog = None
        if not isinstance(catalog, dict) or not all(isinstance(v, str) for v in catalog.values()):
            raise TextError(f"{path} isn't a JSON object of strings")
        out[m.group(1)] = catalog
    return out


def _texts(entry: dict):
    """Every (JSON pointer, holder, key) of a published entry's marketplace text."""
    for key in ("name", "summary", "description"):
        if isinstance(entry.get(key), str):
            yield f"/{key}", entry, key
    for n, shot in enumerate(entry.get("screenshots", [])):
        yield f"/screenshots/{n}/caption", shot, "caption"
    permissions = entry.get("permissions", {})
    for key in PERMISSION_TEXTS:
        if isinstance(permissions.get(key), str):
            yield f"/permissions/{key}", permissions, key
    if isinstance(network := permissions.get("network"), dict):
        yield "/permissions/network/reason", network, "reason"
    for n, request in enumerate(permissions.get("files", [])):
        for key in ("title", "reason"):
            if isinstance(request.get(key), str):
                yield f"/permissions/files/{n}/{key}", request, key


def localize(entry: dict, found: dict[str, dict[str, str]]) -> dict[str, dict[str, str]]:
    """Puts English in place of every %key% in `entry` and returns the other languages' texts by JSON pointer.
    Raises TextError for a key that i18n/en.json lacks."""
    english = found.get(ENGLISH, {})
    texts: dict[str, dict[str, str]] = {}
    for pointer, holder, key in list(_texts(entry)):
        if not (m := KEY.fullmatch(holder[key])):
            continue
        name = m.group(1)
        if name not in english:
            raise TextError(f"{pointer} names the text %{name}%, and i18n/en.json doesn’t hold it")
        holder[key] = english[name]
        for language, catalog in found.items():
            if language != ENGLISH and LANGUAGE.fullmatch(language) and name in catalog:
                texts.setdefault(language, {})[pointer] = catalog[name]
    return texts

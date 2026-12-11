
"""Cloud speech adapters for the existing Forge TTS engine registry."""
from __future__ import annotations

import base64
import ctypes
import hashlib
import json
import math
import os
import re
import subprocess
import tempfile
import threading
import time
import uuid
import wave
from email.message import Message
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from ..atomicio import atomic_write_json, read_json
from ..errors import ProjectError
from ..paths import ffmpeg_bin, projects_root
from .common import run

OPENROUTER = "https://openrouter.ai/api/v1"
FORMATS = ("wav", "mp3", "pcm")
DEFAULT_VOICE = "Provider default"
MAX_AUDIO = 24 * 1024 * 1024
CONFIG_LOCK = threading.RLock()

# Exact published routes whose speech-detail records are absent. Their formats
# and reference inputs were verified on the actual zero-priced endpoints.
VERIFIED_ROUTES = {
    "fish-audio/s3-pro:free": ("fish-audio", ["mp3", "pcm"], [DEFAULT_VOICE], None),
    "heygen/heygen-voice-1-turbo:free": ("heygen", ["pcm"], [], "heygen/heygen-voice-1-turbo"),
}


def _error(code, text, status=400):
    return ProjectError(code, text, http_status=status)


def _root():
    return projects_root().parent / "cloud-tts"


def _config():
    return read_json(_root() / "providers.json", default={}) or {}


def _protect(value: bytes, decrypt=False) -> bytes:
    """Windows DPAPI current-user encryption. The app never writes plaintext keys."""
    if os.name != "nt":
        raise _error("CLOUD_SECURE_STORAGE", "Saving cloud credentials requires Windows secure storage.")

    class Blob(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint32), ("data", ctypes.c_void_p)]

    source = ctypes.create_string_buffer(value)
    incoming = Blob(len(value), ctypes.cast(source, ctypes.c_void_p))
    result = Blob()
    api = ctypes.windll.crypt32
    action = api.CryptUnprotectData if decrypt else api.CryptProtectData
    local_free = ctypes.windll.kernel32.LocalFree
    local_free.argtypes = [ctypes.c_void_p]
    local_free.restype = ctypes.c_void_p
    if not action(ctypes.byref(incoming), None, None, None, None, 1, ctypes.byref(result)):
        raise _error("CLOUD_SECURE_STORAGE", "Windows could not access this cloud credential. Enter it again.")
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        if decrypt:
            ctypes.memset(result.data, 0, result.size)
        ctypes.memset(source, 0, len(value))
        local_free(result.data)


def _key(provider):
    if protected := provider.get("credential"):
        return _protect(base64.b64decode(protected), decrypt=True).decode("utf-8")
    if provider.get("use_environment") and provider["kind"] == "openrouter" and provider["base_url"] == OPENROUTER:
        return os.environ.get("OPENROUTER_API_KEY")
    return None


def _has_key(provider):
    return bool(provider.get("credential") or (provider.get("use_environment") and os.environ.get("OPENROUTER_API_KEY")))


def _public(provider):
    return {**{key: value for key, value in provider.items() if key not in ("credential", "manual", "models")},
            "has_credential": _has_key(provider)}


def providers():
    profiles = list(_config().values())
    if not any(p["kind"] == "openrouter" and p["base_url"] == OPENROUTER for p in profiles):
        profiles.insert(0, {"id": "openrouter", "name": "OpenRouter", "kind": "openrouter",
                            "base_url": OPENROUTER, "free_only": True, "models": [], "manual": [],
                            "preset": True})
    return [{**_public(p), "choices": [{"id": eid, "display": model["display"]}
             for eid, model in engines([p]) if model["available"] and model["builtin_voices"]],
             "model_count": len(p["models"]), "configured": not p.get("preset", False)}
            for p in profiles]


def _provider(pid):
    p = _config().get(pid)
    if not p:
        raise _error("CLOUD_PROVIDER_UNKNOWN", "Add this cloud provider in Models.", 404)
    return p


def _strings(values, limit=500):
    if not isinstance(values, list):
        return []
    return list(dict.fromkeys(v.strip() for v in values[:limit] if isinstance(v, str) and 0 < len(v.strip()) <= 300))


def _base(value, kind):
    url = str(value or (OPENROUTER if kind == "openrouter" else "")).strip().rstrip("/")
    try:
        u = urlsplit(url)
        if (u.scheme == "https" or (u.scheme == "http" and u.hostname in ("127.0.0.1", "::1", "localhost"))) \
                and u.hostname and not u.username and not u.password and not u.query and not u.fragment \
                and not any(ord(ch) < 33 for ch in url):
            return url
    except ValueError:
        pass
    raise _error("CLOUD_URL_INVALID", "Enter an HTTPS API base URL, or a local HTTP development endpoint.")


def save_provider(body):
    kind = body.get("kind")
    name = str(body.get("name") or "").strip()
    if kind not in ("openrouter", "compatible") or not 0 < len(name) <= 80:
        raise _error("CLOUD_PROVIDER_INVALID", "Enter a provider name and choose its API type.")
    url = _base(body.get("base_url"), kind)
    secret = body.get("api_key")
    if secret is not None and (not isinstance(secret, str) or not 1 <= len(secret) <= 4096 or not secret.isascii()
                               or any(ord(ch) <= 32 or ord(ch) >= 127 for ch in secret)):
        raise _error("CLOUD_KEY_INVALID", "Enter a valid API key without spaces.")
    use_environment = kind == "openrouter" and url == OPENROUTER and body.get("use_environment") is True
    with CONFIG_LOCK:
        cfg = _config()
        pid = body.get("id") or uuid.uuid4().hex
        preset = pid == "openrouter" and kind == "openrouter" and url == OPENROUTER
        if not preset and (not isinstance(pid, str) or not re.fullmatch(r"[0-9a-f]{32}", pid)):
            raise _error("CLOUD_PROVIDER_INVALID", "Select an existing provider.")
        prior = cfg.get(pid, {})
        if body.get("id") and not prior and not preset:
            raise _error("CLOUD_PROVIDER_UNKNOWN", "Refresh the cloud provider list.", 404)
        same_server = prior.get("base_url") == url and prior.get("kind") == kind
        provider = {"id": pid, "name": name, "kind": kind, "base_url": url, "use_environment": use_environment,
                    "free_only": body.get("free_only", True) is True, "models": prior.get("models", []) if same_server else [],
                    "manual": prior.get("manual", []) if same_server else []}
        if secret:
            provider["credential"] = base64.b64encode(_protect(secret.encode("utf-8"))).decode("ascii")
        elif same_server and prior.get("credential") and not body.get("remove_key"):
            provider["credential"] = prior["credential"]
        cfg[pid] = provider
        atomic_write_json(_root() / "providers.json", cfg)
    return _public(provider)


def remove_provider(pid):
    with CONFIG_LOCK:
        cfg = _config()
        cfg.pop(pid, None)
        atomic_write_json(_root() / "providers.json", cfg)
    return {"ok": True}


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # A provider or proxy redirect must never receive the credential or a voice sample.
        return None


def _send(provider, path, payload=None, *, limit=MAX_AUDIO, cancel=lambda: False):
    key = _key(provider)
    if provider["kind"] == "openrouter" and not key:
        raise _error("CLOUD_AUTH", "Set the OpenRouter API key in Models.", 401)
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    if data is not None:
        headers["Content-Type"] = "application/json"
    opener = build_opener(ProxyHandler({}), _NoRedirect())
    request = Request(provider["base_url"] + path, data=data, headers=headers)
    for attempt in range(2):
        if cancel():
            raise _error("CANCELLED", "Cloud synthesis cancelled.")
        try:
            with opener.open(request, timeout=12) as reply:
                started = time.monotonic()
                chunks = bytearray()
                while chunk := reply.read1(65536):
                    if cancel():
                        raise _error("CANCELLED", "Cloud synthesis cancelled.")
                    if len(chunks) + len(chunk) > limit or time.monotonic() - started > 45:
                        raise _error("CLOUD_RESPONSE_LIMIT", "The cloud response exceeded its size or time limit.", 502)
                    chunks.extend(chunk)
                return bytes(chunks), reply.headers.get("Content-Type", "")
        except HTTPError as exc:
            with exc:
                status = exc.code
                delay = exc.headers.get("Retry-After", "1")
            if status == 429 and attempt == 0 and delay.isascii() and delay.isdecimal() and len(delay) <= 2 and int(delay) <= 3:
                until = time.monotonic() + int(delay)
                while time.monotonic() < until and not cancel():
                    time.sleep(0.1)
                continue
            reason = {
                400: "The provider refused this model, voice, format or input.",
                401: "Cloud authentication failed. Check the API key in Models.",
                402: "The provider requires credits or refused this free route.",
                403: "The API key or provider policy denied this request.",
                404: "The provider does not expose this endpoint or model.",
                429: "The cloud provider is rate limited. Try again later.",
            }.get(status, "The cloud provider did not complete the request.")
            raise _error("CLOUD_HTTP", f"{reason} (HTTP {status})", status if 400 <= status <= 599 else 502) from None
        except (URLError, OSError):
            raise _error("CLOUD_NETWORK", "The cloud provider timed out or could not be reached.", 502) from None
    raise _error("CLOUD_RATE_LIMIT", "The cloud provider is rate limited.", 429)


def _json(provider, path):
    raw, _ = _send(provider, path, limit=5 * 1024 * 1024)
    try:
        body = json.loads(raw)
        if isinstance(body, dict):
            return body.get("data", body)
    except (UnicodeError, ValueError):
        pass
    raise _error("CLOUD_CATALOG", "The provider returned an invalid model catalog.", 502)


def _list(data):
    return data if isinstance(data, list) else []


def _id_path(model):
    return quote(model, safe="/:")


def _zero(pricing):
    try:
        charges = [float(value) for name, value in pricing.items() if name != "discount"]
        return bool(charges) and all(charge == 0 for charge in charges)
    except (TypeError, ValueError, AttributeError):
        return False


def _priced_endpoints(provider, model):
    detail = _json(provider, "/models/" + _id_path(model) + "/endpoints")
    by_provider = {}
    for endpoint in _list(detail.get("endpoints") if isinstance(detail, dict) else None):
        if not isinstance(endpoint, dict) or not isinstance(slug := endpoint.get("tag"), str):
            continue
        costs = endpoint.get("pricing", {})
        if slug not in by_provider:
            by_provider[slug] = costs
        elif not _zero(costs):
            by_provider[slug] = costs
    return by_provider


def _speech(model):
    return next((item for item in _list(model.get("output_modalities"))
                 if isinstance(item, dict) and item.get("type") == "speech"), {})


def _endpoint_sets(endpoint):
    speech = _speech(endpoint)
    params = speech.get("supported_parameters") or {}
    voices = _strings((params.get("voice") or {}).get("values"))
    formats = [fmt for fmt in FORMATS if fmt in _strings((params.get("response_format") or {}).get("values"))]
    clone = any(i.get("type") == "audio" and (i.get("supported_inputs") or {}).get("references")
                for i in _list(endpoint.get("input_modalities")) if isinstance(i, dict))
    speed = params.get("speed") or {}
    low, high = speed.get("min"), speed.get("max")
    span = (low, high) if all(isinstance(v, (int, float)) and math.isfinite(v) for v in (low, high)) and 0 < low <= high else None
    return voices, formats, bool(clone), _strings(speech.get("languages"), 100), span


def _model(model, *, name=None, endpoint=None, voices=None, formats=None, clone=False,
           languages=None, speed=None, pricing=None, free=False):
    return {"model": model, "name": name or model, "endpoint": endpoint, "voices": voices or [],
            "formats": formats or [], "cloning": clone, "languages": languages or [], "speed": speed,
            "pricing": pricing or {}, "free": free}


def _discover(provider):
    if provider["kind"] == "compatible":
        catalog = _list(_json(provider, "/models"))
        return [_model(m["id"]) for m in catalog[:500]
                if isinstance(m, dict) and _valid_model(m.get("id"))]

    speech = _list(_json(provider, "/audio/speech/models"))
    general = _list(_json(provider, "/models?output_modalities=speech"))
    pricing = {m.get("id"): m.get("pricing") for m in general if isinstance(m, dict)}
    names = {m.get("id"): m.get("name") for m in general if isinstance(m, dict)}
    catalog = []
    # The text-to-speech list is public and can omit exact IDs in the general catalog.
    # Try those detail routes before falling back to verified capabilities or an unknown entry.
    listed = {m.get("id") for m in speech if isinstance(m, dict)}
    for model, cost in pricing.items():
        if model in listed or not _valid_model(model) or not _zero(cost):
            continue
        try:
            exact = _json(provider, "/audio/speech/models/" + _id_path(model))
        except ProjectError as exc:
            if exc.http_status != 404:
                raise
        else:
            if isinstance(exact, dict) and exact.get("id") == model:
                speech.append(exact)
    for m in speech[:250]:
        if not isinstance(m, dict) or not _valid_model(model := m.get("id")):
            continue
        variants = []
        for endpoint in _list(m.get("endpoints")):
            if not isinstance(endpoint, dict) or not (slug := endpoint.get("provider_slug")):
                continue
            voices, formats, clone, languages, speed = _endpoint_sets(endpoint)
            variants.append((bool(formats and (voices or clone)), clone, bool(voices), slug,
                             voices, formats, languages, speed))
        if not variants:
            continue
        _, clone, _, slug, voices, formats, languages, speed = max(variants, key=lambda x: x[:3])
        costs = pricing.get(model) or {}
        catalog.append(_model(model, name=m.get("name"), endpoint=slug, voices=voices, formats=formats,
                              clone=clone, languages=languages, speed=speed, pricing=costs))
    if provider["base_url"] != OPENROUTER:
        return catalog
    for model, costs in pricing.items():
        if not _valid_model(model) or not _zero(costs):
            continue
        existing = next((item for item in catalog if item["model"] == model), None)
        rule = VERIFIED_ROUTES.get(model)
        if not (existing or rule):
            catalog.append(_model(model, name=names.get(model), pricing=costs))
            continue
        try:
            endpoints = _priced_endpoints(provider, model)
        except ProjectError:
            continue
        slug = rule[0] if rule else existing["endpoint"]
        if not _zero(endpoints.get(slug)):
            continue
        if existing:
            existing["free"] = True
        else:
            _, formats, voices, sibling = rule
            if sibling:
                source = next((item for item in catalog if item["model"] == sibling and item["endpoint"] == slug), {})
                voices = source.get("voices", [])
            catalog.append(_model(model, name=names.get(model), endpoint=slug, voices=voices, formats=formats,
                                  clone=True, pricing=endpoints[slug], free=True))
    return catalog


def _valid_model(value):
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,199}", value) and ".." not in value


def test_connection(pid):
    provider = _provider(pid)
    try:
        _json(provider, "/key" if provider["kind"] == "openrouter" else "/models")
    except ProjectError as exc:
        if provider["kind"] == "compatible" and exc.http_status in (404, 405, 501):
            return {"message": "Server reached. Discovery is unavailable. Configure a model and use Test Voice to verify speech."}
        raise
    return {"message": "Cloud API connection verified."}


def refresh(pid):
    provider = _provider(pid)
    if provider["kind"] == "openrouter":
        test_connection(pid)
    try:
        models = _discover(provider)
    except ProjectError as exc:
        if provider["kind"] != "compatible" or exc.http_status not in (404, 405, 501):
            raise
        models = []
    with CONFIG_LOCK:
        cfg = _config()
        if cfg.get(pid) != provider:
            raise _error("CLOUD_CONFIG_CHANGED", "The provider changed during discovery. Refresh it again.", 409)
        provider["models"] = models
        cfg[pid] = provider
        atomic_write_json(_root() / "providers.json", cfg)
    return {"message": f"Found {len(models)} models.", "provider": _public(provider)}


def manual_model(pid, body):
    model = str(body.get("model") or "").strip()
    voices = _strings([part for part in str(body.get("voices") or "").split(",")])
    languages = _strings([part for part in str(body.get("languages") or "").split(",")], 100)
    fmt = body.get("format") or "wav"
    if not _valid_model(model) or fmt not in FORMATS:
        raise _error("CLOUD_MODEL_INVALID", "Enter a speech model ID and its audio format.")
    provider = _provider(pid)
    discovered = next((item for item in provider["models"] if item["model"] == model), None)
    if provider["kind"] == "openrouter" and not (discovered and discovered.get("endpoint")):
        # An exact request can work when aggregate discovery is unavailable.
        try:
            details = _json(provider, "/audio/speech/models/" + _id_path(model))
        except ProjectError as exc:
            if exc.http_status != 404:
                raise
            details = {}
        costs = _priced_endpoints(provider, model)
        for endpoint in _list(details.get("endpoints") if isinstance(details, dict) else None):
            slug = endpoint.get("provider_slug")
            if slug not in costs or provider["free_only"] and not _zero(costs[slug]):
                continue
            roster, formats, clone, langs, speed = _endpoint_sets(endpoint)
            discovered = _model(model, name=details.get("name"), endpoint=slug, voices=roster, formats=formats,
                                clone=clone, languages=langs, speed=speed, pricing=costs[slug],
                                free=provider["base_url"] == OPENROUTER and _zero(costs[slug]))
            break
        if not discovered and provider["base_url"] == OPENROUTER and model in VERIFIED_ROUTES:
            slug, formats, roster, sibling = VERIFIED_ROUTES[model]
            if slug in costs and _zero(costs[slug]):
                if sibling:
                    speech = _json(provider, "/audio/speech/models/" + _id_path(sibling))
                    exact = next((ep for ep in speech.get("endpoints", []) if ep.get("provider_slug") == slug), {})
                    roster = _endpoint_sets(exact)[0]
                discovered = _model(model, endpoint=slug, voices=roster, formats=formats,
                                    clone=True, pricing=costs[slug], free=True)
    with CONFIG_LOCK:
        cfg = _config()
        if cfg.get(pid) != provider:
            raise _error("CLOUD_CONFIG_CHANGED", "The provider changed. Try again.", 409)
        if provider["kind"] == "openrouter":
            if not discovered or not discovered.get("endpoint") or fmt not in discovered["formats"]:
                raise _error("CLOUD_MODEL_UNVERIFIED", "Refresh OpenRouter models. Choose a format verified for its exact speech endpoint.")
            if discovered["voices"] and set(voices) - set(discovered["voices"]):
                raise _error("CLOUD_VOICE_UNVERIFIED", "Use a voice published for this endpoint.")
            if not voices:
                voices = discovered["voices"]
        if not voices and not (discovered and discovered["cloning"]):
            raise _error("CLOUD_VOICE_UNVERIFIED", "Enter an explicit voice ID from this provider.")
        item = {**(discovered or _model(model)), "voices": voices, "formats": [fmt],
                "languages": discovered["languages"] or languages if discovered else languages}
        provider["manual"] = [m for m in provider["manual"] if m["model"] != model] + [item]
        cfg[pid] = provider
        atomic_write_json(_root() / "providers.json", cfg)
    return _public(provider)


def _engine_id(pid, model):
    return "cloud-" + pid + "-" + hashlib.sha256(model.encode("utf-8")).hexdigest()[:16]


def engines(profile=None):
    for p in (profile if profile is not None else _config().values()):
        models = {m["model"]: m for m in p["models"]}
        for manual in p["manual"]:
            current = models.get(manual["model"])
            if p["kind"] == "compatible":
                models[manual["model"]] = manual
            elif current and current["endpoint"] == manual["endpoint"]:
                models[manual["model"]] = {**current, "voices": manual["voices"],
                                            "formats": [f for f in manual["formats"] if f in current["formats"]]}
            elif manual.get("endpoint") and (not current or not current.get("endpoint")):
                # Manual records obtained exact capabilities above. The request still rechecks free pricing.
                models[manual["model"]] = manual
        for m in models.values():
            fmt = m["formats"]
            schema = {}
            if len(fmt) > 1:
                schema["response_format"] = {"type": "select", "label": "Audio format", "options": fmt, "default": fmt[0]}
            if m["speed"]:
                lo, hi = m["speed"]
                schema["speed"] = {"type": "number", "label": "Speed", "min": lo, "max": hi, "step": 0.05,
                                   "default": min(max(1, lo), hi)}
            has_key = _has_key(p)
            reason = ("Set the API key in Models." if p["kind"] == "openrouter" and not has_key
                      else "Free Models Only is enabled for this provider." if p["free_only"] and not m["free"]
                      else "Configure a speech voice and format in Models." if not fmt or not (m["voices"] or m["cloning"])
                      else None)
            languages = sorted({tag.lower().split("-")[0] for tag in m["languages"]})
            yield (_engine_id(p["id"], m["model"]), {
                "display": m["name"], "model_id": m["model"], "cloud": True, "provider_id": p["id"], "provider_name": p["name"],
                "endpoint": m["endpoint"], "server": p["base_url"], "free": m["free"], "formats": fmt, "pricing": m["pricing"], "sample_rate": 48000,
                "languages": languages or ["auto"], "documented_languages": m["languages"], "builtin_voices": m["voices"],
                "cloning": m["cloning"], "settings_schema": schema, "available": reason is None, "reason": reason,
            })


def spec(engine):
    return next((m for eid, m in engines() if eid == engine), None)


def synthesize(model, text, voice, params, target, cancel=lambda: False):
    p = _provider(model["provider_id"])
    if p["base_url"] != model["server"]:
        raise _error("CLOUD_CONFIG_CHANGED", "The provider changed. Refresh Models before generating.")
    if not model["available"] or (p["free_only"] and not model["free"]):
        raise _error("CLOUD_MODEL_UNAVAILABLE", model.get("reason") or "Select a verified free speech model.")
    if not 0 < len(text.strip()) <= 10000:
        raise _error("CLOUD_INPUT_SIZE", "Provide 1–10,000 speech characters.")
    fmt = params.get("response_format", model["formats"][0])
    if fmt not in model["formats"]:
        raise _error("CLOUD_FORMAT", "The selected response format is unavailable.")
    payload = {"model": model["model_id"], "input": text, "response_format": fmt}
    if p["kind"] == "openrouter":
        if not model["endpoint"]:
            raise _error("CLOUD_ROUTE", "Refresh the exact speech endpoint in Models.")
        payload["provider"] = {"only": [model["endpoint"]], "allow_fallbacks": False}
        if p["free_only"] and p["base_url"] != OPENROUTER:
            raise _error("CLOUD_ROUTE", "Free pricing is verified only at the official OpenRouter URL.")
        if model["free"]:
            # Recheck the pinned route before transmitting any text or reference.
            if not _zero(_priced_endpoints(p, model["model_id"]).get(model["endpoint"])):
                raise _error("CLOUD_PRICE_CHANGED", "The selected route is no longer verified free. Refresh models.")
    if voice["mode"] == "clone":
        if p["kind"] != "openrouter" or not model["cloning"]:
            raise _error("CLOUD_REFERENCE_UNSUPPORTED", "This endpoint has no verified inline reference support.")
        ref = Path(voice.get("ref_wav") or "")
        try:
            with ref.open("rb") as file:
                sample = file.read(8 * 1024 * 1024 + 1)
        except OSError:
            raise _error("CLOUD_REFERENCE", "The selected reference audio is unavailable.") from None
        if not 0 < len(sample) <= 8 * 1024 * 1024:
            raise _error("CLOUD_REFERENCE", "Use a smaller reference WAV (up to 8 MiB).")
        if voice.get("ref_sha256") and hashlib.sha256(sample).hexdigest() != voice["ref_sha256"]:
            raise _error("CLOUD_REFERENCE", "The reference changed. Select it again before uploading.")
        payload["input_references"] = [{"type": "input_audio", "input_audio": {"data": "data:audio/wav;base64," + base64.b64encode(sample).decode("ascii")}}]
        if transcript := voice.get("ref_text"):
            payload["input_references"].append({"type": "text", "text": transcript})
    elif (name := voice.get("builtin")) not in model["builtin_voices"]:
        raise _error("CLOUD_VOICE", "Select a voice supported by this endpoint.")
    elif name != DEFAULT_VOICE:
        payload["voice"] = name
    if "speed" in params and "speed" in model["settings_schema"]:
        payload["speed"] = params["speed"]
    raw, content_type = _send(p, "/audio/speech", payload, cancel=cancel)
    if not raw or content_type.split(";")[0].strip() in ("application/json", "text/html"):
        raise _error("CLOUD_AUDIO_INVALID", "The provider returned no usable audio.", 502)
    if cancel():
        raise _error("CANCELLED", "Cloud synthesis cancelled.")
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as folder:
        source = Path(folder) / ("speech." + fmt)
        source.write_bytes(raw)
        args = []
        if fmt == "pcm" and not raw.startswith(b"RIFF"):
            header = Message()
            header["Content-Type"] = content_type
            try:
                rate = int(header.get_param("rate") or 24000)
                channels = int(header.get_param("channels") or 1)
                if not 8000 <= rate <= 96000 or channels not in (1, 2) or len(raw) % (channels * 2):
                    raise ValueError
            except (TypeError, ValueError):
                raise _error("CLOUD_AUDIO_INVALID", "The provider returned invalid PCM metadata.", 502) from None
            args = ["-f", "s16le", "-ar", str(rate), "-ac", str(channels)]
        wav = Path(folder) / "converted.wav"
        try:
            result = run([ffmpeg_bin(), "-nostdin", "-y", "-v", "error", *args, "-i", str(source),
                          "-vn", "-map", "0:a:0", "-ac", "1", "-ar", "48000", "-c:a", "pcm_s16le", str(wav)], timeout=25)
            if result.returncode:
                raise OSError
            with wave.open(str(wav), "rb") as audio:
                duration = audio.getnframes() / audio.getframerate()
            if not 0 < duration <= 600:
                raise ValueError
            if cancel():
                raise _error("CANCELLED", "Cloud synthesis cancelled.")
            from .audio_qc import inspect
            if set(inspect(wav, expected_sample_rate=48000)["flags"]) & {"EMPTY", "UNREADABLE", "SILENT", "TOO_SHORT"}:
                raise ValueError
            os.replace(wav, target)
        except (OSError, ValueError, wave.Error, subprocess.TimeoutExpired):
            raise _error("CLOUD_AUDIO_INVALID", "The cloud audio could not be validated and converted to WAV.", 502) from None
    return duration


def batch(engine, todo, project, on_event, cancel):
    from .tts_config import resolve_voice
    model = spec(engine)
    if not model:
        raise _error("CLOUD_MODEL_UNAVAILABLE", "This cloud model was removed from the registry.")
    events = {}
    for i, line in enumerate(todo):
        if cancel():
            raise _error("CANCELLED", "Cloud synthesis cancelled.")
        lid = line["line_id"]
        started = time.monotonic()
        params = line["params"]
        if params["voice_mode"] == "clone":
            voice = line.get("voice_binding") or resolve_voice(engine, project)
            voice = {**voice, "mode": "clone"}
        else:
            voice = {"mode": "builtin", "builtin": params.get("builtin_voice")}
        try:
            duration = synthesize(model, line["text"], voice, params, line["out_path"], cancel)
            event = {"ok": True, "duration_s": duration, "sample_rate": 48000,
                     "voice": voice.get("builtin"), "reference_sha256": voice.get("ref_sha256"),
                     "applied_parameters": {k: params[k] for k in model["settings_schema"] if k in params}}
        except ProjectError as exc:
            if exc.code == "CANCELLED":
                raise
            event = {"ok": False, "code": exc.code, "reason": exc.reason}
        event.update(event="line_done", line_id=lid, done=i+1, total=len(todo), gen_seconds=time.monotonic()-started)
        events[lid] = event
        on_event(event)
    return {"events": events, "rc": 0, "engine_voice": model["model_id"]}


def preview(engine, text, voice, params):
    model = spec(engine)
    if not model:
        raise _error("CLOUD_MODEL_UNAVAILABLE", "Select a registered cloud model.")
    target = _root() / "preview.wav"
    seconds = synthesize(model, text, voice, params, target)
    return {"audio": "/api/tts/cloud/preview", "duration_s": seconds}


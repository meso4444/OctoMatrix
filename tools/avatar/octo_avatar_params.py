"""Shared validation and conversion for avatar parameters (AvatarParams v1).

Depends only on the standard library and avatar_catalog.json next to it (exported from the generator by
export_avatar_catalog.py); it never imports the generator, so the router, provisioning and the generator can all use it safely.
The generator itself does not validate ids (an unknown headgear is silently drawn as none), so every parameter set that
comes from outside must pass through here first.

Fields: v, cv, color[3], shape, headgear, eyewear, item_r, item_l, blush, gold. No name (an octopus's name is its identity on the VM and never changes with its look).
"""
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
CATALOG_PATH = os.path.join(HERE, 'avatar_catalog.json')
FIELDS = ('v', 'cv', 'color', 'shape', 'headgear', 'eyewear', 'item_r', 'item_l', 'blush', 'gold')
MAX_BYTES = 1024
_CV_RE = re.compile(r'^[0-9A-Za-z._-]{1,40}$')
_catalog_cache = {}


def load_catalog(path=None):
    path = path or CATALOG_PATH
    if path not in _catalog_cache:
        with open(path, 'r', encoding='utf-8') as f:
            _catalog_cache[path] = json.load(f)
    return _catalog_cache[path]


def catalog_version(catalog=None):
    return (catalog or load_catalog()).get('catalog_version', '')


def _is_int(x):
    return isinstance(x, int) and not isinstance(x, bool)


def validate(obj, catalog=None):
    """Return (normalised params dict or None, list of errors). Only FIELDS are accepted; any unknown field, unknown id or wrong type is listed, never silently dropped."""
    cat = catalog or load_catalog()
    errors = []
    if not isinstance(obj, dict):
        return None, ['params must be a JSON object']
    for k in obj:
        if k not in FIELDS:
            errors.append(f"{k}: is not an allowed field")
    out = {}
    if obj.get('v') != 1 or not _is_int(obj.get('v')):
        errors.append('v: must be 1')
    else:
        out['v'] = 1
    cv = obj.get('cv')
    if cv is not None:
        if isinstance(cv, str) and _CV_RE.match(cv):
            out['cv'] = cv
        else:
            errors.append('cv: invalid format')
    color = obj.get('color')
    if isinstance(color, (list, tuple)) and len(color) == 3 and all(_is_int(c) and 0 <= c <= 255 for c in color):
        out['color'] = [int(c) for c in color]
    else:
        errors.append('color: must be three integers from 0 to 255')
    shape = obj.get('shape')
    if shape in cat.get('shape', []):
        out['shape'] = shape
    else:
        errors.append(f"shape: unknown value {shape!r}")
    headgear = obj.get('headgear')
    if shape == 'cat':
        allowed = set(cat.get('cat_style', [])) | {'none'}
    elif shape == 'devil':
        allowed = set(cat.get('devil_style', [])) | {'none'}
    else:
        allowed = set(cat.get('headgear', []))
    if isinstance(headgear, str) and headgear in allowed:
        out['headgear'] = headgear
    else:
        errors.append(f"headgear: unknown id {headgear!r}" + (f" (must be a style id when shape={shape})" if shape in ('cat', 'devil') else ''))
    for key, lst in (('eyewear', 'eyewear'), ('item_r', 'item'), ('item_l', 'item'), ('blush', 'blush')):
        val = obj.get(key)
        if isinstance(val, str) and val in cat.get(lst, []):
            out[key] = val
        else:
            errors.append(f"{key}: unknown id {val!r}")
    gold = obj.get('gold')
    if isinstance(gold, bool):
        out['gold'] = gold
    else:
        errors.append('gold: must be a boolean')
    if not errors:
        if len(dumps(out).encode('utf-8')) > MAX_BYTES:
            errors.append('whole object exceeds 1 KB')
    if errors:
        return None, errors
    return {k: out[k] for k in FIELDS if k in out}, []


def parse_and_validate(text, catalog=None):
    if isinstance(text, bytes):
        try:
            text = text.decode('utf-8')
        except UnicodeDecodeError:
            return None, ['content is not UTF-8']
    if not isinstance(text, str) or len(text.encode('utf-8')) > 4096:
        return None, ['content too long or not text']
    try:
        obj = json.loads(text)
    except ValueError:
        return None, ['not valid JSON']
    return validate(obj, catalog)


def dumps(params):
    """Single-line compact JSON, fields in FIELDS order."""
    ordered = {k: params[k] for k in FIELDS if k in params}
    return json.dumps(ordered, ensure_ascii=False, separators=(',', ':'))


def from_generator_args(color, shape, headgear, eyewear, item_r, item_l, blush, gold, catalog=None):
    """What the generator saves: the parameters it actually used (not validated here; the reader validates after saving)."""
    try:
        cv = catalog_version(catalog)
    except Exception:
        cv = ''
    out = {'v': 1}
    if cv and _CV_RE.match(cv):
        out['cv'] = cv
    out.update({'color': [int(c) for c in color], 'shape': shape, 'headgear': headgear, 'eyewear': eyewear,
                'item_r': item_r, 'item_l': item_l, 'blush': blush, 'gold': bool(gold)})
    return out


def generator_command(params, generator='toolbox/octo_generator.py'):
    """Build the matching generator command from validated params (without --token). Every value is a whitelisted id or an integer, with no spaces or special characters."""
    r, g, b = params['color']
    parts = ['python3', generator, '--color', str(r), str(g), str(b), '--shape', params['shape'], '--headgear', params['headgear'],
             '--eyewear', params['eyewear'], '--item_r', params['item_r'], '--item_l', params['item_l'], '--blush_style', params['blush']]
    if params.get('gold'):
        parts.append('--gold')
    return ' '.join(parts)

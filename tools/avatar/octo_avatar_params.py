"""形象參數(AvatarParams v1)的共用驗證與轉換。

只依賴標準庫與同目錄的 avatar_catalog.json(由 export_avatar_catalog.py 從生成器匯出),不匯入生成器,
所以 router、佈建、生成器都能安全使用。生成器本身不驗證 id(亂寫的頭飾會悄悄畫成 none),
因此任何來自外部的參數都必須先經過這裡。

欄位:v, cv, color[3], shape, headgear, eyewear, item_r, item_l, blush, gold。不含名字(奧可托名字是 VM 上的身分,不隨形象改變)。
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
    """回傳 (標準化參數 dict 或 None, 錯誤清單)。欄位只收 FIELDS;任何未知欄位、未知 id、型別不符都會列出,不靜默丟棄。"""
    cat = catalog or load_catalog()
    errors = []
    if not isinstance(obj, dict):
        return None, ['參數必須是 JSON 物件']
    for k in obj:
        if k not in FIELDS:
            errors.append(f"{k}: 不是允許的欄位")
    out = {}
    if obj.get('v') != 1 or not _is_int(obj.get('v')):
        errors.append('v: 必須是 1')
    else:
        out['v'] = 1
    cv = obj.get('cv')
    if cv is not None:
        if isinstance(cv, str) and _CV_RE.match(cv):
            out['cv'] = cv
        else:
            errors.append('cv: 格式不符')
    color = obj.get('color')
    if isinstance(color, (list, tuple)) and len(color) == 3 and all(_is_int(c) and 0 <= c <= 255 for c in color):
        out['color'] = [int(c) for c in color]
    else:
        errors.append('color: 必須是三個 0 到 255 的整數')
    shape = obj.get('shape')
    if shape in cat.get('shape', []):
        out['shape'] = shape
    else:
        errors.append(f"shape: 未知值 {shape!r}")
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
        errors.append(f"headgear: 未知 id {headgear!r}" + (f"(shape={shape} 時必須是造型 id)" if shape in ('cat', 'devil') else ''))
    for key, lst in (('eyewear', 'eyewear'), ('item_r', 'item'), ('item_l', 'item'), ('blush', 'blush')):
        val = obj.get(key)
        if isinstance(val, str) and val in cat.get(lst, []):
            out[key] = val
        else:
            errors.append(f"{key}: 未知 id {val!r}")
    gold = obj.get('gold')
    if isinstance(gold, bool):
        out['gold'] = gold
    else:
        errors.append('gold: 必須是布林值')
    if not errors:
        if len(dumps(out).encode('utf-8')) > MAX_BYTES:
            errors.append('整包超過 1 KB')
    if errors:
        return None, errors
    return {k: out[k] for k in FIELDS if k in out}, []


def parse_and_validate(text, catalog=None):
    if isinstance(text, bytes):
        try:
            text = text.decode('utf-8')
        except UnicodeDecodeError:
            return None, ['內容不是 UTF-8']
    if not isinstance(text, str) or len(text.encode('utf-8')) > 4096:
        return None, ['內容過長或不是文字']
    try:
        obj = json.loads(text)
    except ValueError:
        return None, ['不是合法的 JSON']
    return validate(obj, catalog)


def dumps(params):
    """單行精簡 JSON,欄位依 FIELDS 順序。"""
    ordered = {k: params[k] for k in FIELDS if k in params}
    return json.dumps(ordered, ensure_ascii=False, separators=(',', ':'))


def from_generator_args(color, shape, headgear, eyewear, item_r, item_l, blush, gold, catalog=None):
    """生成器依實際使用的參數組成要存檔的內容(尚未驗證;存檔後由讀取端驗證)。"""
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
    """依驗證後的參數組出對應的生成器指令(不含 --token)。每個值都是白名單 id 或整數,不含空白與特殊字元。"""
    r, g, b = params['color']
    parts = ['python3', generator, '--color', str(r), str(g), str(b), '--shape', params['shape'], '--headgear', params['headgear'],
             '--eyewear', params['eyewear'], '--item_r', params['item_r'], '--item_l', params['item_l'], '--blush_style', params['blush']]
    if params.get('gold'):
        parts.append('--gold')
    return ' '.join(parts)

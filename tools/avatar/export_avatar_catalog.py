#!/usr/bin/env python3
"""由線上生成器匯出形象參數的合法 id 目錄(avatar_catalog.json)。生成器新增或調整配件後執行一次:
    python3 tools/avatar/export_avatar_catalog.py
目錄版本 = 日期 + 內容雜湊;id 只增不減不改名。官網與遊戲驗證用同一份。"""
import hashlib
import json
import os
import sys
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import octo_generator as g  # noqa: E402


def build():
    fam = ['round', 'classic', 'mecha', 'crystal', 'fairy']
    cols = [k for k in g.CAT_BODY_COLOR_MAP if not k.startswith('starry_')]
    cat = [f'cat_{f}_{c}' for f in fam for c in cols] + list(g.CAT_STARRY_STYLES)
    body = {'headgear': sorted(g.HEADGEAR_OPTS), 'item': sorted(g.ITEM_OPTS), 'eyewear': list(g.EYEWEAR_OPTS),
            'blush': list(g.BLUSH_STYLES), 'shape': list(g.SHAPE_OPTS), 'cat_style': sorted(cat), 'devil_style': sorted(g.DEVIL_BODY_COLOR_MAP)}
    digest = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:8]
    out = {'catalog_version': f'{date.today().isoformat()}-{digest}', 'generated': date.today().isoformat(),
           'source': 'tools/avatar/octo_generator.py',
           'notes': ['shape=default 時 headgear 取自 headgear[];shape=cat/devil 時 headgear 是造型 id(cat_style[]/devil_style[]),身體色由造型強制覆寫',
                     '生成器不拒絕未知 id(未知頭飾畫得與 none 相同),使用前必須用這份清單驗證',
                     'id 只增不減不改名'], **body}
    return out


if __name__ == '__main__':
    cat = build()
    path = os.path.join(HERE, 'avatar_catalog.json')
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(cat, f, ensure_ascii=False, indent=1)
        f.write('\n')
    print('wrote', path, cat['catalog_version'], {k: len(v) for k, v in cat.items() if isinstance(v, list) and k != 'notes'})

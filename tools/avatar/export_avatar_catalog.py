#!/usr/bin/env python3
"""Export the legal-id catalog for avatar parameters (avatar_catalog.json) from the live generator. Run once after the generator gains or changes accessories:
    python3 tools/avatar/export_avatar_catalog.py
Catalog version = date + content hash; ids are append-only and never renamed. The website and the game validate against the same file."""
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
           'notes': ['with shape=default, headgear comes from headgear[]; with shape=cat/devil, headgear is a style id (cat_style[]/devil_style[]) and the body colour is forced by the style',
                     'the generator does not reject unknown ids (an unknown headgear draws the same as none): validate against this list before using it',
                     'ids are append-only and never renamed'], **body}
    return out


if __name__ == '__main__':
    cat = build()
    path = os.path.join(HERE, 'avatar_catalog.json')
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(cat, f, ensure_ascii=False, indent=1)
        f.write('\n')
    print('wrote', path, cat['catalog_version'], {k: len(v) for k, v in cat.items() if isinstance(v, list) and k != 'notes'})

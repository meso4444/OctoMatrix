"""
octo_items — standard modules of the feed/play items

One module per item, with a uniform interface:
  ID        item ID (corresponds to ITEMS in feed.py / play.py)
  KIND      'food' or 'toy'
  SINK      True: the standalone item gets the sinking-into-the-electronic-sea animation (food); False: the standalone item is output directly (toy)
  alone(fi)    returns frame fi (0-29) of the standalone 64x64 RGBA item
  overlay(fi)  returns the 64x64 RGBA item layer of the eat/play animation (without the octopus),
               or (back, front): when the item goes behind the avatar, back goes behind and front covers the front
Item modules only hold the drawing and parameters; encoding, upscaling, sinking, bite crumbs, sparkles and overlaying onto the avatar are all in octo_item_engine.

This file is also the single source of "which items exist" and the "file-name rules" (pure data, no PIL import):
  IDS      ordered list of item IDs for feeding (feed) and play (play) respectively
  LAYOUT   the asset directory and action name of each kind
  MOODS    overlay expressions
  item_rel / overlay_rel  relative paths (relative to avatar/) of the standalone item and the overlay expression files
The generators, the engine and backfill read from here; feed.py / play.py on the router side also use the file-name rules here,
and check at load time that their own ITEMS match IDS. The item numbers and display names live only in feed.py / play.py.
"""
import importlib

MOODS = ('happy', 'excited', 'love')

IDS = {
    'feed': ('pudding', 'dango', 'drink', 'shrimp', 'watermelon', 'fries', 'strawberry', 'apple'),
    'play': ('bubbles', 'sailboat', 'pinwheel', 'paperplane', 'train', 'blocks', 'bounceball', 'xylophone'),
}

LAYOUT = {
    'feed': {'dir': 'food', 'action': 'eat'},
    'play': {'dir': 'toy', 'action': 'play'},
}


def item_rel(kind, item_id):
    """Relative path (relative to avatar/) of the standalone item file, e.g. food/pudding.webm."""
    return f"{LAYOUT[kind]['dir']}/{item_id}.webm"


def overlay_rel(kind, item_id, mood):
    """Relative path (relative to avatar/) of the overlay expression file, e.g. food/pudding_eat_happy.webm."""
    return f"{LAYOUT[kind]['dir']}/{item_id}_{LAYOUT[kind]['action']}_{mood}.webm"


def get(item_id):
    """Get the standard module by item ID; an ID not in IDS raises KeyError."""
    if not any(item_id in ids for ids in IDS.values()):
        raise KeyError(item_id)
    return importlib.import_module(f'octo_items.{item_id}')

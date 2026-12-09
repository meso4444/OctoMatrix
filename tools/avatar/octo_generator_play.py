"""
octo_generator_play.py — generation of the play assets (independent of the feed generator)

Called by octo_generator.generate_all_avatars(); produces the webm files under avatar/toy/,
which are unpacked and written together with the /avatar_renew ZIP by the router under a one-time token with elevated rights (no separate write path).

Each item produces 4 files (file-name and path rules are defined solely by octo_items):
  {id}.webm                  the item alone (sent to the user directly by the router at the moment of play)
  {id}_play_{mood}.webm  based on the happy / excited / love expressions of that Agent's "actual avatar",
                              with the playing content overlaid (the SOP picks one at random for the Agent to send)

The item list, file-name rules and drawing are all in octo_items/ (one standard module per item); shared flows such as encoding and overlaying onto the avatar are in octo_item_engine.
"""
from octo_item_engine import build_item_files


def build_play_files(base_frame_fn, base_frames_per_mood=12, verbose=True, wanted=None):
    """
    base_frame_fn(fi, mood) -> 512x512 RGBA:frame fi of that Agent's actual avatar (mood is happy/excited/love).
    Returns {path relative to avatar/: webm bytes}, e.g. 'toy/bubbles.webm', 'toy/bubbles_play_happy.webm'.
    wanted: only generate these relative paths (used by the backfill script); None means all.
    """
    return build_item_files('play', base_frame_fn, base_frames_per_mood, verbose, wanted)

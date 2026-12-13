"""Built-in shows: ready-made cue lists that appear alongside the user's own shows.

They live here (not in the config) so they can't be deleted or overwritten by saving
the shows list. A user show with the same name wins, so "copy, then edit" is the way to
change one. Every cue names a preset in presets/; tests check that they all exist.

Cue keys (the same as user shows): preset, seconds (hold), transition (one of
Engine.TRANSITIONS), fade (seconds the transition takes). A show's "end" is "resume"
(go back to what was playing) or "loop".

One extra cue kind, used by the New Year's show: {"countdown_to": "HH:MM", "seconds": 60}
counts down on the house (eaves fill up, big digits on the zigzag for the last 10 s)
to the next time it is HH:MM. When the show is played within 20 minutes of that time,
the countdown is pinned to the clock: the cues before it repeat until exactly
`seconds` before HH:MM, then the countdown runs and the following cues start at HH:MM.
Played at any other time (to try it out) it is an ordinary 'seconds'-long countdown.

New Year's Eve: schedule it with a showtime that fires once at 23:55 on 31 December:
    "showtimes": [{"show": "New Year's Eve countdown", "from": "23:55", "to": "23:55",
                   "every": 60, "date": "12-31", "only_when_on": false, "enabled": true}]
("only_when_on": false switches the lights on for it even if the schedule turned them
off earlier; they go back off when the show ends.) While the show is running it owns
midnight: the built-in "New Year" countdown event stands aside instead of cutting in.
"""
from __future__ import annotations

import copy

# Presets retired from the built-in rotations (Dec 2026, the owner: "I don't think we have
# enough pixels on the peak for the pictures ... instead of images, focus on making the
# lights cool in other ways"). These draw an object (a wreath, a tree, a pumpkin, a flag,
# hearts, eggs, ghosts, a turkey, a present, a sun disc, candles, an advent calendar) on the
# zigzag. They are NOT deleted: each still
# loads, plays and edits, and a playlist, schedule or showtime of the owner's that names one
# keeps working. They are only left out of the built-in shows, the holiday calendar and
# the app's main lists (the app shows them in a collapsed 'Old pictures' section). Each
# preset file carries "retired": true as well; tests keep the two in step. Words and
# numbers (text-*, JOY, the ball drop, countdowns, the scoreboard) are not pictures and stay.
# The existing looks that took the pictures' places in the shows below are stand-ins until
# the coordinated whole-house effects land (docs/OWNER_NOTES.md, "Old pictures").
RETIRED_PICTURES = frozenset({
    "advent-calendar", "christmas-tree", "easter-pastels", "gift-wrap", "golden-tree",
    "gratitude-candlelight", "halloween-haunted", "halloween-pumpkin", "harvest-sunset", "icy-tree",
    "july-4th-flag", "peak-gingerbread", "peak-ornament", "peak-present", "peak-rudolph",
    "peak-snowman", "peak-star", "peak-wreath", "sparkler-tree", "spooky-tree",
    "tree-lighting-ceremony", "turkey-fan", "valentines-glow", "valentines-hearts",
})


def retired(pid) -> bool:
    """A built-in picture preset that the built-in rotations no longer use."""
    return pid in RETIRED_PICTURES


BUILTIN_SHOWS: dict[str, dict] = {
    "Christmas Eve spectacular": {
        "builtin": True,
        "description": "About 9 minutes: the gable fills with red, green and warm white from the "
                       "bottom up, snow piles up on the roof, Santa's sleigh tours the roofline with a "
                       "sweep of gold across the gable, a candy-cane chase, fireworks from the porch "
                       "build to a grand finale, then MERRY CHRISTMAS and red, green and gold "
                       "glitter across the whole house to close.",
        "end": "resume",
        "cues": [
            {"preset": "fill-the-peak", "seconds": 45, "transition": "black", "fade": 3},
            {"preset": "snow-piling-up", "seconds": 75, "transition": "crossfade", "fade": 4},
            {"preset": "sleigh-grand-tour", "seconds": 60, "transition": "rise", "fade": 3},
            {"preset": "candy-cane-chase", "seconds": 50, "transition": "wipe", "fade": 2},
            {"preset": "porch-fireworks", "seconds": 60, "transition": "black", "fade": 2},
            {"preset": "grand-finale", "seconds": 60, "transition": "flash", "fade": 1},
            {"preset": "text-merry-christmas", "seconds": 75, "transition": "iris", "fade": 2.5},
            {"preset": "festive-glitter", "seconds": 90, "transition": "crossfade", "fade": 4},
        ],
    },
    "New Year's Eve countdown": {
        "builtin": True,
        "description": "The last five minutes of the year: champagne and gold building up, a "
                       "one-minute countdown that hits zero at midnight, then the grand finale "
                       "and HAPPY NEW YEAR. Schedule it at 23:55 on 31 December.",
        "end": "resume",
        "cues": [
            {"preset": "champagne-fizz", "seconds": 60, "transition": "crossfade", "fade": 3},
            {"preset": "golden-shimmer", "seconds": 50, "transition": "crossfade", "fade": 3},
            {"preset": "winter-sparkle", "seconds": 40, "transition": "wipe", "fade": 2},
            {"preset": "paparazzi", "seconds": 30, "transition": "crossfade", "fade": 1.5},
            {"preset": "porch-fireworks", "seconds": 60, "transition": "black", "fade": 2},
            {"countdown_to": "00:00", "seconds": 60, "transition": "crossfade", "fade": 1},
            {"preset": "grand-finale", "seconds": 90, "transition": "flash", "fade": 1},
            {"preset": "text-happy-new-year", "seconds": 90, "transition": "iris", "fade": 2},
            {"preset": "grand-finale", "seconds": 45, "transition": "flash", "fade": 1},
        ],
    },
    "Winter wonderland loop": {
        "builtin": True,
        "description": "A gentle evening rotation that loops: snowy evening, dripping icicles, "
                       "falling waves, the sky from dusk to night, snow piling up and winter "
                       "sparkle, each for a few minutes with slow crossfades.",
        "end": "loop",
        "cues": [
            {"preset": "snowy-evening", "seconds": 240, "transition": "crossfade", "fade": 6},
            {"preset": "icicles", "seconds": 180, "transition": "crossfade", "fade": 6},
            {"preset": "falling-waves", "seconds": 180, "transition": "crossfade", "fade": 6},
            {"preset": "dusk-demo", "seconds": 162, "transition": "crossfade", "fade": 8},   # one full demo cycle
            {"preset": "snow-piling-up", "seconds": 240, "transition": "crossfade", "fade": 6},
            {"preset": "winter-sparkle", "seconds": 150, "transition": "crossfade", "fade": 6},
        ],
    },
    "Santa's coming": {
        "builtin": True,
        "description": "A six-minute Christmas Eve loop: a starry night with shooting stars, a "
                       "candy-cane chase, dripping icicles, red and green glitter, the sleigh's grand "
                       "tour of the whole roofline with a sweep of gold across the gable, then the "
                       "glitter ball. Loops all evening.",
        "end": "loop",
        "cues": [
            {"preset": "starry-night", "seconds": 60, "transition": "black", "fade": 3},
            {"preset": "candy-cane-chase", "seconds": 45, "transition": "wipe", "fade": 2},
            {"preset": "icicles", "seconds": 45, "transition": "crossfade", "fade": 3},
            {"preset": "festive-glitter", "seconds": 60, "transition": "wipe", "fade": 2},
            {"preset": "sleigh-grand-tour", "seconds": 75, "transition": "rise", "fade": 3},
            {"preset": "glitter-ball", "seconds": 60, "transition": "flash", "fade": 1},
        ],
    },
    "Thanksgiving tonight": {
        "builtin": True,
        "description": "About 4 minutes of harvest warmth: embers pour off the peak, the "
                       "harvest glow, GIVE THANKS, a shimmer of gold over the whole house, and the "
                       "harvest glow once more.",
        "end": "resume",
        "cues": [
            {"preset": "ember-falls", "seconds": 60, "transition": "black", "fade": 3},
            {"preset": "thanksgiving-harvest", "seconds": 40, "transition": "crossfade", "fade": 3},
            {"preset": "text-give-thanks", "seconds": 40, "transition": "iris", "fade": 2.5},
            {"preset": "golden-shimmer", "seconds": 50, "transition": "crossfade", "fade": 4},
            {"preset": "thanksgiving-harvest", "seconds": 40, "transition": "crossfade", "fade": 4},
        ],
    },
    "Christmas on the roofline": {
        "builtin": True,
        "description": "About 5 minutes: Santa's sleigh tours the whole roofline, the gable "
                       "fills with red, green and warm white from the bottom up, a candy-cane chase with "
                       "a peppermint swirl, snow piles up on the eaves, falling stars land on the "
                       "porch, the grand finale, then red, green and gold glitter across the whole "
                       "house. Made for the top of every hour.",
        "end": "resume",
        "cues": [
            {"preset": "sleigh-grand-tour", "seconds": 45, "transition": "black", "fade": 2},
            {"preset": "fill-the-peak", "seconds": 45, "transition": "crossfade", "fade": 3},
            {"preset": "candy-cane-chase", "seconds": 35, "transition": "wipe", "fade": 2},
            {"preset": "snow-piling-up", "seconds": 50, "transition": "crossfade", "fade": 4},
            {"preset": "falling-star", "seconds": 30, "transition": "crossfade", "fade": 3},
            {"preset": "grand-finale", "seconds": 40, "transition": "flash", "fade": 1},
            {"preset": "festive-glitter", "seconds": 60, "transition": "rise", "fade": 3},
        ],
    },
    # Retired with the pictures (see RETIRED_PICTURES): kept so a showtime of the owner's
    # that names it still plays, but the calendar never schedules it and the app lists it
    # under 'Old pictures'.
    "Peak pictures": {
        "builtin": True,
        "retired": True,
        "description": "Old pictures. About 4 minutes of little pictures on the zigzag, each with its own trim on "
                       "the eaves and porch: a wreath with a bow, a snowman, a gingerbread house, a "
                       "present that opens, a winter star, a swinging ornament, Rudolph and JOY.",
        "end": "resume",
        "cues": [
            {"preset": "peak-wreath", "seconds": 30, "transition": "black", "fade": 2},
            {"preset": "peak-snowman", "seconds": 30, "transition": "crossfade", "fade": 2},
            {"preset": "peak-gingerbread", "seconds": 30, "transition": "crossfade", "fade": 2},
            {"preset": "peak-present", "seconds": 36, "transition": "crossfade", "fade": 2},
            {"preset": "peak-star", "seconds": 30, "transition": "crossfade", "fade": 2},
            {"preset": "peak-ornament", "seconds": 30, "transition": "crossfade", "fade": 2},
            {"preset": "peak-rudolph", "seconds": 30, "transition": "crossfade", "fade": 2},
            {"preset": "peak-joy", "seconds": 30, "transition": "iris", "fade": 2},
        ],
    },
    "Broncos touchdown": {
        "builtin": True,
        "description": "For Broncos fans, three minutes of game-day hype in orange and blue: the game-day look, "
                       "an orange-and-blue sunburst on the gable, a Hail Mary that lands on the "
                       "porch, TOUCHDOWN! and GO BRONCOS!. Play it before kick-off or after a win.",
        "end": "resume",
        "cues": [
            {"preset": "broncos-game-day", "seconds": 30, "transition": "flash", "fade": 1},
            {"preset": "orange-crush", "seconds": 35, "transition": "wipe", "fade": 1.5},
            {"preset": "hail-mary", "seconds": 25, "transition": "black", "fade": 1.5},
            {"preset": "text-touchdown", "seconds": 35, "transition": "flash", "fade": 1},
            {"preset": "text-go-broncos", "seconds": 35, "transition": "crossfade", "fade": 2},
            {"preset": "orange-crush", "seconds": 20, "transition": "flash", "fade": 1},
        ],
    },
}


def builtin_shows() -> dict[str, dict]:
    """A copy callers may change freely."""
    return copy.deepcopy(BUILTIN_SHOWS)


def active_shows() -> dict[str, dict]:
    """The built-in shows still in rotation (a copy): the retired 'Peak pictures' left out."""
    return {n: copy.deepcopy(sh) for n, sh in BUILTIN_SHOWS.items() if not sh.get("retired")}


def cue_ok(cue: dict) -> bool:
    return bool(isinstance(cue, dict) and (cue.get("preset") or cue.get("countdown_to")))


def without_builtin_copies(user: dict) -> dict:
    """User shows minus untouched copies of built-ins (so a UI that lists both and saves the
    lot doesn't freeze today's built-ins into the config)."""
    out = {}
    for name, sh in (user or {}).items():
        b = BUILTIN_SHOWS.get(name)
        if b is not None and _same(sh, b):
            continue
        out[name] = sh
    return out


def _same(a, b) -> bool:
    strip = lambda d: {k: v for k, v in (d or {}).items() if k not in ("builtin", "description")}  # noqa: E731
    return isinstance(a, dict) and strip(a) == strip(b)

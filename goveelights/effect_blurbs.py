"""One line per effect for the app's effect picker, plus the "Start here" row.

The long descriptions next to each effect stay as they are (they explain how the effect
works); these are what the owner reads on a tile while scrolling on his phone: what it
looks like, in a line he can take in at a glance. tests/test_effect_blurbs.py fails when
an effect has no blurb here, or a blurb runs past TILE_LEN.

about() turns a long description into the text shown when a tile is tapped: the same
words without the notes for whoever builds presets ("Target the whole house.").
"""
from __future__ import annotations

import re

MAX_LEN = 90       # never longer than this (the test's limit)
TILE_LEN = 50      # what fits the tile's two lines on a 390 px phone; the ones here all do

# The picker's first row: the plain looks most people start from, in this order.
START_HERE = ["solid", "candlelight", "gradient", "twinkle", "glitter", "chase", "fire", "starry_night"]

BLURBS: dict[str, str] = {
    # along the lights
    "solid": "One steady colour: warm white, gold, anything.",
    "chase": "Evenly spaced dots marching along the lights.",
    "comet": "Bright heads racing along with fading tails.",
    "path": "A light runs through the parts you pick, in order.",
    "wipe": "Colours paint themselves along, one over another.",
    "wave": "Soft bands of light and dark rolling along.",
    "candy_cane": "Red and white stripes sliding slowly along.",
    "rainbow": "The full rainbow laid along the lights, scrolling.",
    "gradient": "A smooth blend of your colours, drifting slowly.",
    "alternate": "Alternating colours that swap every few seconds.",
    "scanner": "One glowing eye sliding back and forth.",
    "resonance": "Each run sways like a plucked string.",
    # sparkle
    "twinkle": "Random bulbs light up and fade, like stars.",
    "sparkle": "Quick sharp flashes. Best on top of another look.",
    "glitter": "A dim shimmer with hot white flashes.",
    "strobe_pro": "A club strobe you tune. Safe speed unless you say.",
    "shimmer": "Bright bands sweep across, the bulbs glinting.",
    "sequins": "A sweep flips bulbs between two colours.",
    "fizz": "Tiny bubbles rising up the zigzag like champagne.",
    "fireflies": "Soft warm points that glow, drift and fade.",
    # texture and time
    "fire": "Flickering orange flames.",
    "breathe": "The whole look fades slowly up and down.",
    "heartbeat": "The whole look thumps lub-dub like a heart.",
    # ambient
    "candlelight": "Warm white that wavers gently, like candles.",
    # across the house
    "ripple": "Rings spreading out from the apex, like a pond.",
    "sweep": "A beam turning like a lighthouse.",
    "plasma": "Big soft blobs of colour, like a lava lamp.",
    "aurora": "Northern-lights curtains drifting along.",
    "bursts": "Firework rings: a white flash, then colour.",
    "meet_at_apex": "Pulses race in from both ends, meet at the apex.",
    "salvo": "A pyro show of timed salvos and a finale.",
    "power_cut": "Halloween colours, then the power fails.",
    "tide": "The house fills like a tank of water.",
    "fuse": "A fuse burns up to the apex; the colour falls.",
    "peal": "Bands of the house ring like church bells.",
    "pour": "Colour poured into the apex flows down.",
    "searchlights": "Searchlight beams sweep and cross the gable.",
    "stadium_wave": "A crowd wave round the house, then team colours.",
    "tug_of_war": "Two team colours shove; the winner floods.",
    "colour_ripple": "A ring of colour spreads from the apex.",
    # weather
    "snowfall": "Snowflakes gliding down the zigzag.",
    "rain": "Fast blue raindrops streaking down the zigzag.",
    "lightning": "A sudden white lightning strike now and then.",
    "snowdrift": "Snow falls and slowly piles up on the roofs.",
    "flurry": "A flurry of snow tumbling down, glinting.",
    "icicles": "Ice-blue icicles with drops dripping off.",
    # physics
    "fireworks": "Rockets from the porch burst into sparks.",
    "pendulum_wave": "Each zigzag row swings like a pendulum.",
    "strings": "The rooflines vibrate like plucked strings.",
    "in_step": "Firefly flashes until the house falls in step.",
    "signal_fire": "Fronts of light run along the house and meet.",
    "galton": "Balls of light bounce down the zigzag, pile up.",
    "coaster": "Balls of light ride the roofline like a coaster.",
    "embers": "Sparks pour off the peak and cool to embers.",
    # music
    "music_rows": "The zigzag as a bass meter, jumping on kicks.",
    "beat_chase": "Dots jump ahead on every beat of the music.",
    "music_map": "The house as a band: each part, an instrument.",
    "spectrum": "Equaliser bars mirrored out from the middle.",
    "kick_bloom": "A floor flash blooms out on every kick drum.",
    "vocal_glow": "A soft ribbon that breathes with the singing.",
    "string_swell": "Rows fill slowly with the strings and pads.",
    "hat_sparkle": "Sparkles on every hi-hat.",
    "snare_snap": "A white snap of a whole run on every snare.",
    "drop_hit": "The build climbs, black, then the drop hits white.",
    "chroma_wash": "The house takes the colour of the chord.",
    "house_hit": "The whole house blacks out, then flashes.",
    "build_drop": "A dance-track build, a pause, then the drop.",
    "call_response": "The roof calls with light, the porch answers.",
    # text, pictures, numbers
    "picture": "A small picture on the zigzag: tree, star, heart.",
    "countdown": "Big digits counting down on the zigzag.",
    "digits": "A number on the zigzag (for days to go).",
    "paint": "What you painted with your finger.",
    "text": "Words gliding across the zigzag, marquee-style.",
    "peak_text": "Your words on the Peak, a letter at a time.",
    # scenes
    "dusk": "The house glows like tonight's sky at sunset.",
    "starry_night": "A calm blue night with soft twinkling stars.",
    "gift_wrap": "The front wrapped like a present, with a bow.",
    "advent": "An advent calendar: one more door each day.",
    "fan": "A turkey's tail, a harvest sun or a sunburst.",
    "falling_star": "A falling star lands in gold glitter.",
    "sleigh_tour": "Santa's sleigh tours the whole house.",
    "sleigh": "Santa's sleigh flies along the roofline.",
    "lamplighter": "Bulbs lit one by one to candlelight.",
    "floaters": "Hearts, ghosts or eggs floating up the zigzag.",
    "flag": "A waving flag on the zigzag, stars and stripes.",
    "gallery": "Calm architectural light with a gold glint.",
    "chimes": "The house rings the hours at the apex.",
    "peak_picture": "December pictures on the Peak: wreath, snowman.",
    "tree": "A Christmas tree on the Peak, lit bough by bough.",
    "presents": "A row of wrapped presents with gold ribbons.",
    "ball_drop": "The New Year's ball drops to a gold burst.",
    # utility (hidden from the picker)
    "off": "Dark: blanks the part of the house it covers.",
    "mapcode": "Each bulb blinks its own code for camera mapping.",
    "veil": "A grey veil that dims the layers below.",
}

# Showpieces drawn for the whole house: on one part of it they still run, but you only
# see the slice of the show that falls on that part. The picker says so on these tiles
# when the layer plays on a part of the house.
WHOLE_HOUSE = {
    "starry_night", "falling_star", "sleigh_tour", "fireworks", "snowdrift", "pendulum_wave", "strings",
    "in_step", "signal_fire", "galton", "coaster", "embers", "fuse", "peal", "pour", "meet_at_apex",
    "salvo", "power_cut", "tide", "searchlights", "stadium_wave", "tug_of_war", "lamplighter", "gallery",
    "chimes", "build_drop", "call_response", "music_rows", "peak_picture", "music_map", "drop_hit",
}

# Words people search for that an effect's name and one-liner don't say: occasions, teams,
# moods. The picker searches these right after the one-liner.
KEYWORDS = {
    "strobe_pro": "strobe flash flashing party club dance music beat kick",
    "music_map": "music concert dance party sound bass vocals singing strings drums",
    "path": "fuse route journey order",
    "spectrum": "music equaliser equalizer eq frequency sound bars",
    "kick_bloom": "music bass kick drum dance party",
    "vocal_glow": "music singing singer voice vocals",
    "string_swell": "music strings orchestra pad piano chords",
    "hat_sparkle": "music drums cymbals hi hat",
    "snare_snap": "music drums snare clap",
    "drop_hit": "music dance party edm drop bass",
    "chroma_wash": "music chords key colour color",
    "advent": "christmas december",
    "ball_drop": "new year nye midnight party",
    "bursts": "fireworks new year july 4th party",
    "candlelight": "cozy cosy christmas",
    "candy_cane": "christmas",
    "chimes": "clock bells hours new year",
    "countdown": "new year birthday days to go",
    "digits": "countdown days to go",
    "dusk": "sunset evening",
    "embers": "fire campfire halloween",
    "falling_star": "christmas wish",
    "fan": "thanksgiving fall autumn harvest",
    "fire": "halloween campfire",
    "fireworks": "new year july 4th fourth celebration party",
    "flag": "july 4th fourth independence memorial day america usa patriotic",
    "floaters": "valentine valentines halloween easter love heart ghost",
    "gallery": "elegant classy architectural",
    "gift_wrap": "christmas birthday present",
    "heartbeat": "valentine valentines love heart",
    "icicles": "christmas winter",
    "lamplighter": "elegant classy evening",
    "lightning": "storm halloween spooky",
    "peak_picture": "christmas december wreath snowman",
    "peak_text": "words message merry christmas happy birthday",
    "peal": "bells church wedding christmas",
    "picture": "valentine heart halloween pumpkin christmas tree",
    "power_cut": "halloween spooky scary",
    "presents": "christmas birthday gifts",
    "rain": "storm",
    "rainbow": "pride",
    "salvo": "fireworks new year july 4th fourth party",
    "sleigh": "christmas santa reindeer",
    "sleigh_tour": "christmas santa reindeer",
    "solid": "plain steady single",
    "stadium_wave": "broncos team game day sports football",
    "starry_night": "christmas winter calm",
    "text": "words message merry christmas happy birthday",
    "tree": "christmas december",
    "tug_of_war": "broncos team game day sports football",
    "twinkle": "christmas stars",
}

# Sentences in a long description that are notes for whoever builds presets, not for
# the person choosing a look.
_NOTE = re.compile(r"^(Target\b|Leave the target\b|Made for a Peak with\b|Visitor snow uses it\b|Use two layers\b"
                   r"|Add the Depth cascade\b|Without (the|a) zigzag in the target\b|Any other roofline run in the target\b)")
_SENT = re.compile(r"(?<=[.!?])\s+(?=[A-Z(])")


def start_rank(name: str) -> int | None:
    """Where an effect sits in the picker's "Start here" row (None: not in it)."""
    return START_HERE.index(name) if name in START_HERE else None


def about(description: str) -> str:
    """The long description without the builder's notes, for the picker's detail line."""
    parts = [s for s in _SENT.split((description or "").strip()) if s and not _NOTE.match(s)]
    text = " ".join(parts)
    text = text.replace(" (used by camera mapping)", "").replace("With axis 'y' on the peak, the flames",
                                                                   "On the Peak the flames")
    return text.strip()


def keywords(name: str) -> str:
    """Extra search words for an effect ("" for none)."""
    return KEYWORDS.get(name, "")


def blurb(name: str, description: str = "") -> str:
    """The one line for a tile; an effect without one here gets its description's first sentence."""
    if name in BLURBS:
        return BLURBS[name]
    first = _SENT.split((description or "").strip())[0] if description else ""
    return first if len(first) <= MAX_LEN else first[:MAX_LEN - 1].rstrip() + "…"

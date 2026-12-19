# GoveeLightsController

Custom animated effects, shows and a sunset schedule for **Govee permanent outdoor lights**,
run from your own computer over your home network. A phone-friendly web app lets you play
and design effects (per bulb, using the shape of your house), build playlists and shows,
schedule the year, sync to music, and share a visitor page with the neighbours.

No cloud, no account, no API key, and no dependencies beyond Python 3.10+.

> **Unofficial project.** Not affiliated with, endorsed by or supported by Govee. "Govee"
> and product names are trademarks of their owner and are used only to say which lights
> this works with. Per-bulb effects use **undocumented LAN commands** found by the
> community; a firmware update could change or block them. Use at your own risk (see the
> [licence](LICENSE): no warranty). Keep your lights' Govee app: this tool hands the lights
> back to it whenever it stops.

## Does it work with my lights?

| Model | Per-bulb effects | Notes |
|---|---|---|
| **H805A** (permanent outdoor lights 2) | yes, tested | realtime per-bulb frames at 10-25 fps; RGB only (no white diode in realtime) |
| **H705E** | no (one unit tested) | Wi-Fi firmware 1.01.17 did not answer LAN commands at all; newer firmware may. More → *Fourth run* checks it and can add it through the Govee cloud (slow): [docs/FOURTH_RUN.md](docs/FOURTH_RUN.md) |
| Other Govee lights with **LAN Control** | likely | anything that shows a *LAN Control* switch in the Govee app may work. Please [report your model](.github/ISSUE_TEMPLATE/model-report.md), working or not |

WLED controllers (ESP32 with DIY pixels) can be added alongside Govee boxes.

## Requirements

* Govee lights with **LAN Control** turned on in the Govee app (device → settings → LAN
  Control), for every box.
* A computer that stays on in the evening (Windows, macOS, Linux, a Raspberry Pi), on the
  **same network and subnet** as the lights. Phones and tablets on the same Wi-Fi use the app.
* **Python 3.10 or newer.** Nothing else to install (no pip packages).
* The firewall must let in UDP port 4002 (the lights' replies) and the web port (8080).

## Quick start

Download the project (green *Code* button → *Download ZIP*, or `git clone`), then:

**Windows**
1. Install Python from python.org (tick *Add python.exe to PATH*).
2. Double-click `start.bat` (or run `python -m goveelights` in the folder).
3. When Windows Firewall asks, allow Python on **Private networks**.

**macOS**
1. Python 3: `python3 --version` (if missing or older than 3.10, install it from python.org
   or with Homebrew).
2. In Terminal, in the project folder: `python3 -m goveelights`
3. Allow incoming connections for Python when macOS asks.

**Linux / Raspberry Pi**
1. `python3 --version` (3.10+; Raspberry Pi OS Bookworm has 3.11).
2. In the project folder: `./start.sh` (or `python3 -m goveelights`)
3. With a firewall on: `sudo ufw allow 4002/udp && sudo ufw allow 8080/tcp`.
4. To start it at every boot: `python3 -m goveelights install-service`.

A small always-on box at home (a Raspberry Pi or an old mini PC) is the best home for
the app: the lights keep their schedule and you can reach them from anywhere, even when
your laptop is away. Step by step: [docs/RASPBERRY_PI.md](docs/RASPBERRY_PI.md).

Then open the address it prints (for example `http://192.168.1.50:8080/`) on your phone.
To keep it running after a reboot, see [docs/SERVICE.md](docs/SERVICE.md) (Windows task,
systemd unit, launchd agent). Optional: `pip install -e .` in the folder adds a
`goveelights` command (same as `python -m goveelights`; the folder stays where presets
and settings live).

## First-run setup

The first time you open the app it walks you through:

1. **Find your light boxes:** *Search* finds boxes that have LAN Control on (or add one by
   IP address). Name each one (e.g. *Roof*, *Gable*, *Porch*), enter its number of bulbs
   (shown in the Govee app) and put them in the order they run along the house. *Blink*
   makes a box flash so you can tell them apart. Each box becomes a straight line in the
   app; map the real shape later (below).
2. **Where is the house:** *Use this phone's location* (needs an `https://` or `localhost`
   page; the position is rounded to about 1 km), pick a nearby city, or type latitude and
   longitude. Used only for sunset times and the sky colours, on your computer. Tick the box
   to switch on at sunset and off at 11 pm.
3. **Follow a team (optional):** for game-day celebrations and the holiday calendar's
   game-day look.

Run it again any time from **More → App**. Everything lives in one file,
`govee_config.json`, next to `start.bat` (not in git).

## Mapping your house

Effects know where every bulb is, so ripples, sweeps, pictures, fire and snow follow the
roofline. After setup each box is a straight line. To get the real shape:

* **Camera mapping** (More → *Map the bulbs with your camera*): the lights blink a code,
  you film them for about 30 seconds from the street, and the phone works out where every
  bulb is. Nothing is uploaded. Undo restores the previous shape.
* **Map from the street** (More → *Map from the street (no camera)*): for a house with a
  tree in the way. Light one bulb, step it along, tap which corner it's on; a few tape
  measurements or taps on a daytime photo settle the gables. It shows how sure it is of
  each part before you use it, and keeps whatever the camera already mapped. See
  [docs/MAPPING.md](docs/MAPPING.md).
* **Zones** are named parts of the house (for example *Porch* = bulbs 0-40 of *Roof*).
  Layers can target a run or a zone. A layout file can set zones, hidden bulbs and shapes
  in one go: see [`layouts/examples/gable-house.json`](layouts/examples/gable-house.json)
  for the format, and import your own file with `python -m goveelights layout import <file>`.
  The example is a reference for one particular gable house, not something to import onto
  a different one. A layout made for other boxes is mapped onto yours by run name, then by
  order; it never adds boxes that weren't found on your network, a box whose bulb count
  differs from the file keeps its own shape and hidden bulbs, and zones for runs you don't
  have (or named like one of your runs) are skipped.
* Preview any preset on a layout file without lights:
  `python3 tools/preview.py sleigh-grand-tour --layout layouts/examples/gable-house.json`.

## Match the runs (colour and brightness balance)

Runs of different ages or batches can show the same "warm white" or "red" a little
differently, and a long run can be dimmer at its far end. More → **Match the runs**:

1. Tap a colour (warm white, cool white, red, green, blue, gold). Every run shows it at
   once, over whatever is playing. If the lights were off, they switch on for the test.
2. Look from the street. On any run that looks off, tap **A bit warmer / cooler /
   brighter / dimmer**. Each tap shows on the lights straight away. "A bit brighter" on a
   run that is already at full makes the other runs a little dimmer instead (a run can't
   go brighter than its bulbs). The app tells you when that happens, and it never takes the
   other runs below 60% this way.
3. **Fine-tune** has sliders for brightness, red, green, blue, mid-tones, and **Far end**:
   if the far end of a run looks dimmer than the start, slide it up a little. The start
   of the run then dims gently to match the far end.
4. **Stop the test**. What was playing comes back (and lights that were off go off
   again). The test also ends by itself after 3 minutes without the app open, when you
   leave the More tab, or when a show or celebration starts. It won't start while a show
   is playing.

**Make it look its best** (the big button at the top of the card) walks the same test
from the street in five steps, each with a test colour on every run and the two buttons
that step needs on each run:

1. *Colours right?* (gold): a run that looks pink or pale goes through **Colours look
   wrong?** below.
2. *Same brightness* (warm white): runs whose bulbs face the street usually look
   brighter than ones that point down or away; bring the brightest run down rather than
   the others up.
3. *Same white* (cool white): **A bit warmer / cooler** until the whites match.
4. *Soft colours* (a half-bright white): **Looks washed out / Looks too dark** sets that
   run's mid-tones (its own gamma on top of the global one).
5. *Dim end* (a slow fade to off and back): **Flickers when dim** raises that run's *dim
   floor*: below it a bulb is either off or at the floor, steady, never the alternating
   levels of "Smooth dim fades" that some boxes show as flicker at the very bottom.
   Each tap also trims the faintest glow (below half the floor goes off), so stop as soon
   as the fade is steady; the floor goes up to 16 of 255.

The settings are kept per run in the config (`"calibration": {"brightness", "gain":
[r, g, b], "gamma", "fade", "floor"}` under the box; `floor` only when set) and apply to every look, show and picture at
the very last step before the frame is sent, after the global brightness and late-night
dimming. A run you never touched sends exactly what it did before. **Reset all runs**
puts everything back. An older `"trim"` setting is read as the gain.

### Colours look wrong? (colour order)

If reds look **pink**, orange looks pink and blue looks green or cyan (a Broncos game in
pink and cyan instead of orange and blue), the box is most likely reading red, green and
blue in a different order than the app sends them. That is wiring, not taste, so it is
fixed per run: More → *Match the runs* → **Colours look wrong?** (also linked from the
Bulb check card).

1. Every run shows one plain test colour. Answer from the house, not the phone: look at
   each run outside and tap **Red**, **Green**, **Blue** or **Other / off**.
2. **Next: the second colour**, same question. From the two answers the app knows the
   order (the third colour follows); **Check with a third colour first** is an optional
   check, and an answer that doesn't add up leaves that run alone and says so.
3. **Fix it and show me** saves it and shows orange and blue stripes on every run. Switch
   **Before / After** to see the difference from the street. **Undo** puts the old orders
   back; **Done** gives the house back to what was playing.

It takes over the lights the way the Bulb check does: the show carries on underneath and
comes back when you tap Done (either one), leave the app, switch the lights off, stop,
pick something, or after 4 minutes without a tap, and it won't start while a show is
playing. Lights that were off (or on only for a celebration) switch on for the test and
off again after it. One test at a time: it won't start during a Bulb check, and the Bulb
check and Match the runs' colours wait until it is done (starting it ends a Match test).

If a run whose order changed had colour nudges from Match the runs ("A bit warmer" and so
on), the result says so: those nudges were set while its colours were mixed up and now act
on the other colour, so check that run in Match the runs again (or reset it there).

Know your wiring already? Open **Colour order of each run** in the same card and pick it
(R-G-B is normal; R-B-G is green and blue swapped, G-R-B red and green, B-G-R red and
blue). It is stored per box as `"color_order"` (RGB, RBG, GRB, GBR, BRG or BGR) and applied
at the very last step of everything sent to that box: the show's frames, the Govee cloud's
colours, WLED, and the test colours in the Fourth run card and diagnostics. A box without
it sends exactly what it always did. **Reset all runs** does not change it (wiring, not
taste); *Take it out* on an added run puts it back as it was before the run was added, and
*Change* keeps it.

Palettes are editable too (More → **Palettes**, and the colours of a preset in Create),
but pink reds *everywhere* are almost never the palette: it is the colour order, or bulbs
whose blue is strong (then "A bit warmer" for that run helps). Run the test first.

## Presets on your house

The built-in presets were designed on a house with runs and zones called *Peak* (a zigzag
up the front gable), *Eaves*, *Accent*, *Porch*, *Lower roofline*, *Whole front gable* and
so on. On your house, a layer aimed at a name you don't have plays on a stand-in:

1. your own alias for it, from `"target_aliases"` in `govee_config.json`;
2. otherwise a run or zone of the same role: *peak* (names with peak, gable, apex, tree,
   zigzag), *roofline* (roof, eave, gutter, front), *porch* (porch, garage, door, entry),
   *accent* (accent, window, trim);
3. otherwise the whole house (or `"*"` in your aliases).

```json
"target_aliases": {"Peak": "Gable", "porch": "Front door", "Accent": ["Garage", "Shed"], "*": "all"}
```

### Change the colours of a look

Every card on Play has a 🎨 button (and Now playing has **🎨 Colours**). It opens one sheet
with every colour in that look, layer by layer and where each plays ("Glitter on the whole
house: Sparkle colour, Colour 1-3"), plus any palette a layer uses: swap the palette, or
**Change these one by one** to turn its colours into the layer's own. Tap a colour for the
chooser: a big pad (across for the colour, up for brighter), a whiteness slider, house
favourites (warm white, cool white, gold, Broncos orange and blue, red, green, ice blue,
purple, pink) and your phone's own picker. "On the bulbs" shows how the colour really comes
out (the bulbs' gamma 2.8 makes weak parts of a colour drop out), with a warning for colours
that come out too dark or muddy. While the house shows that look, each change is on the
house as you drag; that includes the look a playlist or holiday rotation is on right now
(the change stays until the playlist moves on: save to keep it) and an evolving look (the
next variations grow from your colours). At the bottom: **Save as my version** (a built-in
keeps its name and place; your copy goes in `user_presets/`, the built-in file is never
changed), **Save as new look** (if you already have a look with that name it asks before
replacing it), **Put the original back** (only once you have your own version; two taps)
and **Cancel** (the house goes back to how it was; closing the page mid-change does too).
Your version replaces the built-in completely: if the built-in is improved in a later
update, you won't see that until you put the original back.

The Tonight checklist (Shows) lists presets that aim at parts your layout doesn't have
and where they play instead; `GET /api/targets` has the same list. Naming your runs or
zones after the presets' names (or adding aliases) makes them look as designed.

## Shows, playlists and the schedule

* **Playlists** rotate presets with crossfades. **Shows** are cue lists with transitions
  (wipe, rise, iris, flash...); **showtimes** start them automatically.
* **Schedule** (Shows → Schedule): on at sunset (or a time), off at a time, with rules by
  date, holiday (`thanksgiving+1`, `easter`...) or weekday, late-night dimming and a morning
  window. Without a location the lights come on at the fixed on time.
* **Late-night dimming:** from a time, the lights fade down to **How dim** (5-100% of their
  brightness) over **Fade over** (0-120 minutes, in single steps; 0 drops straight there; a
  value saved some other way, like 180 minutes, is shown and kept as it is until you move
  the slider) and stay there
  until they go off. **Try it now for 10 seconds** shows that level on the house, then puts
  it back exactly as it was (by itself, even if you close the page; tap it again to stop
  early).
* **Holiday calendar:** one tap adds a ready-made year (Valentine's, St Patrick's,
  Easter, July 4th, Halloween, Thanksgiving, Christmas, New Year, January winter scenes,
  and NFL Sundays in the fall for the team you follow), after your own rules.
* **Tonight** (top of Shows): tonight's plan and a checklist with one-tap fixes.

## Remote access

On home Wi-Fi the app needs no login. To use it away from home, set a password
(More → Security) and put it behind Cloudflare Tunnel + Access or Tailscale, ideally on
a small always-on box at home (a laptop you take with you can't run the show): see
[REMOTE.md](REMOTE.md) and [SECURITY.md](SECURITY.md). Never forward a router port to it.
The page installs like an app (Safari → Share → Add to Home Screen, or Chrome → Install
app); the icons come from `tools/make_icons.py`.

## Troubleshooting

**No boxes found.** Check *LAN Control* is on for each box in the Govee app (it can take a
minute after switching it on), and that the computer is on the same network (not a guest
network, and not a different subnet behind a mesh or second router). Allow UDP 4002 in the
firewall. With several network adapters (VPN, Hyper-V, Docker), start with
`--bind-ip <this computer's LAN address>`. You can also add a box by IP address.

**A box is found but nothing lights up.** Open diagnostics (More → *Open diagnostics*),
tap *Check* on the box: "ignores commands" means it answers discovery but not control
(seen on an H705E with older firmware). Power-cycle the box and try *Enable realtime*
twice. Please report the model and firmware. More → *Fourth run* has a phone checklist
(LAN Control switch, firmware, Wi-Fi, power-cycle), a one-tap *Is it answering now?* and,
as a last resort, a slow Govee-cloud output: [docs/FOURTH_RUN.md](docs/FOURTH_RUN.md).

**A few bulbs are dark, stuck or the wrong colour.** More → *Bulb check* walks a run with a
bright marker and a colour test, and keeps the bulbs you mark dark so chases and words run
past them; re-hung bulbs can be re-mapped on their own: [docs/BULB_CHECK.md](docs/BULB_CHECK.md).

**The phone page never loads.** The computer is dropping the connection: on Windows the
network is probably marked *Public*. See *Windows firewall* below. Some routers isolate
Wi-Fi clients (AP/client isolation); turn that off for your home network.

**Sunset times are hours off.** The computer's time zone must be the house's time zone;
the Tonight checklist warns when they don't match.

**The effect list or the Mix tab in Create made the lights stutter (before Dec 2026).** The
little moving previews are now drawn in a separate helper process (`python -m
goveelights.thumbs`, started the first time a preview is needed, at a lower priority, and
stopped when the app stops or after 10 minutes unused), on another processor core, so the
house keeps its 20 frames a second while you browse. Only the previews you can see are
drawn; closing the list stops the rest. If the helper can't start or stops, the app draws
them itself in the gaps between the house's frames (slower previews, the house still first).

**Effects stutter.** Lower the frame rate (More → Output; 20 fps is a good default) and
keep the computer on a wired or strong Wi-Fi connection. More → **Output health** says
which part is struggling: the frame timing of the whole house (a frame every 50 ms at
20 fps, how even, how far apart the boxes get it) and one line per box ("Peak: smooth",
"Accent: missed 3 of the last 12 status checks. Wi-Fi signal weak at that corner?").
Govee boxes don't report their Wi-Fi signal or lost frames, so the app watches how quickly
each box answers the self-heal loop's status checks (every 20 s while live).
**Copy diagnostics report** there gives a plain-text summary for a message or a bug
report (`GET /api/report`), with IPs and MACs cut to their last part and no location,
password, remote address or keys.

**The Govee app shows the lights as busy.** The app holds the lights while it is live.
Stop, or quit the app (Ctrl+C), and the lights go back to the Govee app.

**The microphone (Listen) is greyed out.** Browsers only allow it on `https://` or
`http://localhost` pages, so use the tunnel address from REMOTE.md.

### Windows firewall

If the phone page spins or "connection aborted", in an **admin** PowerShell:

```powershell
Get-NetConnectionProfile            # check NetworkCategory for the lights network
New-NetFirewallRule -DisplayName "Govee tool (web)" -Direction Inbound -Protocol TCP -LocalPort 8080 -Action Allow -Profile Any
New-NetFirewallRule -DisplayName "Govee tool (discovery)" -Direction Inbound -Protocol UDP -LocalPort 4002 -Action Allow -Profile Any
```

Or mark the network Private: `Set-NetConnectionProfile -InterfaceAlias "Wi-Fi" -NetworkCategory Private`
(use the alias shown by `Get-NetConnectionProfile`).

### Options

`--port 8080`, `--bind-ip <LAN IP>`, `--config path.json`, `--log file`, `-v`.
Ctrl+C (or closing the window) hands every box back to the Govee app; the app also has a
*Release to Govee app* button.

### Updating

`git pull` (or download again and keep your `govee_config.json`, `govee_auth.json` and
`user_presets/` folder). Your own presets and favourites live in `user_presets/` (not in
git), so updates never touch them.

If a pull stops with "Your local changes ... would be overwritten" in `presets/`: copy the
`presets` folder somewhere safe, run `git checkout -- presets` and `git clean -f presets`,
`git pull` again, then copy your own preset files from the copy into `user_presets/`.

---

# Feature tour


`start.bat` (or `python -m goveelights`) starts the app. Open the printed address on your
phone; the app is designed phone-first.

* **Play:** animated preset cards rendered by the real engine, favourites (★) and tag
  filters. Quick knobs for brightness, **speed of this look**, **hue** and **tap tempo**, plus
  one-tap **palette restyle** of whatever is playing. Long-press a card to edit it.
  * Speed belongs to each look: the knob changes the look on the lights, and a saved look
    remembers it (playlists, shows, the schedule and evolve play each look at its own
    speed; Reset puts it back to 1×). An unsaved look starts at 1× and keeps its speed
    when you save it. In a crossfade each look keeps its own speed until it has faded.
* **Create:** a rack per layer: **Source** (20 generators, including 2D ones that use the
  filters, and a **Mine** filter for the looks you saved (newest first). Quick knobs for
  brightness, **master speed**, **hue** and **tap tempo**, plus one-tap **palette restyle**
  of whatever is playing. **✎** on a card (or a long press) opens it in Create;
  **+ Playlist** next to *Now playing* adds the look to a playlist, or to a new one you
  name right there.
* **Create** with nothing playing opens on **Make your own look**: *Surprise me*, *Blank*,
  or start from any look (search box, chips for *Mine*, ★ and each occasion). **Open…**
  shows the same cards. **Change ›** on a layer opens **Choose an effect**: a search box
  (it reads the names, then a one-line description and occasion words, so "warm" finds
  Candlelight and "Christmas" or "Broncos" find the effects for them),
  **Start here** (Solid colour, Candlelight, Gradient drift, Twinkle, Glitter, Chase,
  Fire, Starry night), **Recently used** on this phone, then every group, calm looks first
  and the big house scenes last. Tapping an effect tries it on the layer (on the house only
  when it is live); **Use this** or **Done** keeps it (one Undo step), **Keep …** or tapping
  outside the sheet puts the old one back. The effect the layer has now is marked *now*.
* **Create:** a rack per layer: **Source** (about 90 effects, including 2D ones that use the
  house shape: ripple, sweep, plasma, aurora, bursts; they treat the eaves, the gable, the
  Tip and the porch as one picture in the house's true proportions, so rings are round,
  and a run added "at the porch", or one whose name says porch, garage or accent, sits a
  little further back, since its bulbs point down; a run added at the roof never does), then an **FX** chain (trails, blur,
  glow, mirror, kaleidoscope, echo, strobe, hue shift, adjust, colorize, pixelate, invert,
  gate), then **Mix** (blend mode, opacity, and where: runs or zones such as "North wall"
  or "Whole front gable", outlined on the preview).
  * **∿ on any slider** adds an LFO: sine/triangle/saw/square/random/step, free-running or
    synced to the tempo in beats, with depth and phase.
  * **Palettes** restyle a layer in one tap. Edit or create palettes under More.
  * **Colours:** almost every colour an effect draws can be changed, not only its main colours.
    The ones it used to draw built in (a burst's white flash, the gold of a willow, the warm
    whites of the gallery, a sparkle's highlight, the rainbow itself) sit together under
    **Colours** at the end of the effect's settings. Left alone they draw exactly what they
    always did; a palette changes the main colours and leaves these as you set them. A colour
    you changed gets a **Back to original colour** button that puts the effect's own back.
  * **Undo/redo, 🎲 randomize, ✨ mutate,** duplicate layers, and save with tags.
  * **The house follows your finger:** while you drag a slider the change goes to the
    lights about every 70 ms (one request at a time, so a slow link never piles up), and
    where you let go always lands.
  * **Nothing is lost by surprise.** The name shows **• unsaved** when you have changes.
    **Start over**, **Open…** and **Edit** ask *Keep editing / Discard / Save first*, and
    **Undo** brings back the scene you left (with its name, so Save still saves it).
    If the house moved on while you were away (Play, a playlist, the schedule, or with the
    phone locked on Create), Create shows what's playing; with unsaved changes it asks *Edit that / Put my scene back on* instead.
    Opening **∿** and closing it changes nothing until you move something in it.
  * **Saving:** *Save as new* never overwrites; with a name you already use it asks
    *Replace it / Keep both*. A built-in offers **Save as my version** (yours shows in its
    place) and, once you have one, **Restore the original**; built-ins have no Delete.
    Delete and Restore take a second tap.
  * Speed changes and LFOs never make motion jump: the engine integrates speed over time.
* **Create:** build your own look, in plain words, from the phone.
  * **The bar at the top stays put while you scroll:** the scene's name (tap to save),
    **Undo**, **Redo**, **Showing on: This phone (house off) / The house** (the same switch
    as Go live: *This phone* turns the house off, and if a show, celebration or playlist is
    playing it asks first) and **Save**, plus a **Load: light / OK / heavy** chip that says
    how hard the look works the computer (tap it for the numbers). The house preview stays at least 110 px tall in
    Create; **tap it** for the big house view (below).
  * **Layers** are chips, top layer first (the top one covers the ones under it): tap one
    to edit it, the switch turns it on or off, **⋯** moves it up or down, copies or deletes it.
  * **+ Layer** asks what it is for: **Sparkle on top** (glints over everything), **A
    different look on part of the house** (then tap the part), **A moving accent** (a
    comet), **Paint bulbs myself**, or **Something else…** (every look). Each starts mixed
    the right way, so you never need the mixing settings for these.
  * **Quick changes** to the whole look: **Calmer, Livelier, Brighter, Dimmer, More
    sparkle, New colours**, the **scene brightness**, and **Surprise me…** (keep the
    Colours, Effect, Where or Speed you like and roll the rest; your last five surprises
    are there to go back to; **A small change** nudges instead). Every one of them undoes.
  * Each layer has three parts on one page:
    * **What it is** (Change › picks another look) and its **Colours**: a grid with search,
      the chosen one first, and **Teams** (your Game day teams first, other leagues shown
      as e.g. "DEN (NBA)", then every NFL team;
      a team sets the layer's own colours, brightened so navy reads as blue on a bulb).
    * **Where on the house**: tap the drawing to pick the smallest part there (tap the same
      part again for more of the house), or **Choose from the list**. "Peak (+ Tip)" says the
      Tip plays with the Peak. A different look on a part of the house is set to **Cover**
      by itself when it was adding light, so it replaces what is under it there (a Darken or
      Stencil you chose stays).
    * **How it looks**: the main settings first, the rest under **More settings**;
      **🔀 New variation** gives a different random pattern; **Extras on this layer**
      (trails, glow, mirror, glitter, shimmer…); **Advanced**: how it mixes with the layers
      under it (**Cover, Add light, Brighter wins, Soft add, Darken, Stencil**, each with a
      preview), **How strong**, and **Moves by itself** (a setting, or an extra's setting
      such as *Glow: Amount*, drifts on its own:
      gentle wave, rise and fall, ramp, pulse, flicker or steps, once every so many seconds
      or with the tempo, by "how much"; or it follows the music's loudness, bass or beat).
  * **When it plays** (each layer, Dec 2026): a layer can **start** later (5 s, 10 s,
    30 s…, or **when another layer arrives**: a Path when its light gets to the end of its
    route, any other layer once it has come in), **come in over** a few seconds, **stay** for a
    while or for good, and **go out over** a few seconds. **Exact times** has sliders;
    **▶ Watch from the start** plays the look's timeline from 0 on the house (other edits
    keep it running where it is; opening a saved look starts it from 0 too); **Always on**
    clears it. **The whole look repeats** every 30 s, 1, 2 or 5 minutes: every layer's times
    start again, like a loop (a layer that would start after the repeat says it never shows).
    The **Timeline** strip above the layers shows when each one plays (a faded edge is a
    fade; each row names the layer's effect, number and part); drag a bar, or use the arrow
    keys, to move its start; swiping up or down on it still scrolls the page; the yellow line
    is where the house is now.
    Times are real seconds, not sped up or slowed by the look's speed.
  * **How strong** can move by itself too (∿ next to it): with the beat, the bass, a slow
    wave… so a layer pulses in and out.
  * **Path** (in *Along the lights*): tap the parts of the house in the order the light
    should go (the same part again for more of the house there; **Take off the last**,
    **Start again**, or **Add from the list**). It travels the route in **Time to get there**,
    then flashes the last part or fills the route, and can go again after a pause (never
    shorter than the flash or fill, so it always shows).
  * **Music** card (under Quick changes): **🎤 Listen** (the phone's microphone, as on Play),
    **♪ Pretend music** (a made-up 120 bpm song, for trying beat and bass settings with no
    music; it stops after 10 minutes or when the phone starts listening, and your own tempo
    comes back when it stops), and a three-bar
    meter (loudness, bass, beat) of what the lights hear.
  * **The big house view** (tap the preview, or ⤢ See it big): the house full screen
    (turn the phone sideways for more room), pinch with two fingers to zoom and drag with two
    fingers to move around (in every mode), or **Zoom on the Peak**, and a tap does what you
    pick: **Settings** (the layer's settings underneath), **Pick a place** or **Paint**. Hold
    a layer's chip to see that layer alone.
  * There are about 80 looks, including 2D ones that use the house shape (ripple, sweep,
    plasma, aurora, bursts treat the eaves, the gable, the Tip and the porch as one picture
    in the house's true proportions, so rings are round).
  * Speed changes and things moving by themselves never make motion jump: the engine
    integrates speed over time.
* **Shows:** playlists (timed rotation with crossfades) and the schedule (sunset or a
  fixed time, off time, and date-range rules).
* **More:** palettes, fps, gamma, devices/diagnostics, quit.
* **⏻ menu:** Go live / preview, blackout, stop, release to the Govee app.

**Sparkle family:** generators *Glitter, Shimmer, Sequins, Champagne fizz, Fireflies*,
plus *Glitter* and *Shimmer* FX that make **any** layer sparkle. **Strobe:** a lighting desk's
strobe: flashes per second or to the beat, kicks, snares or drops; flash length (share of the
gap or ms, never under a frame); colours (one, cycled, random, rainbow); background level;
intensity; attack and afterglow; whole house, parts in turn, odd/even, random bulbs, chase or
sections; bursts; timing randomness. Held to half the frame rate (10 a second at 20 fps), and
by default to **3 flashes a second** (Safe strobe, the photosensitive-epilepsy guideline),
enforced on the server (moving brightness settings, extras and How strong are held too); a
layer can allow more after a warning about speed and intensity (`"unsafe_ok": true`), never
from the visitor page or a celebration. Glints have a fast attack
and exponential decay, run white-hot and cool into the bulb's own colour, and bloom into
neighbouring bulbs; the base shimmers underneath. **62 palettes** in categories (Classic,
Warm, Cool, Nature, Neon, Elegant, Soft, Holidays), tuned for LEDs.

**House scenes** (picker group *Scenes*, *Physics*, *Weather*, *Text*). These effects know the
shape of the house (`goveelights/geometry.py`: zigzag rows, peaks, the gable apex, slopes,
what is below what). They are plug-ins in `goveelights/effects_ext/`:
* **Christmas tree:** the zigzag is the tree and the gable apex is its star. A garland winds
  along the wiring order, ornaments glint, the star pulses and bursts. A *lighting* intro
  lights the tree from the trunk up, then the star, and can repeat every few minutes.
  Presets: Christmas tree, Golden tree, Icy tree, Tree lighting ceremony, Spooky tree, Presents.
* **Roller coaster:** balls of light ride the roofline under real gravity. They speed up
  downhill, crest the gables, and a chain lift keeps them going.
  **Sparks & embers:** sparks pour off the apex, slide down the slopes, fall through the air
  and land glowing on the porch line.
* **Porch fireworks:** shells rise from the porch, burst in the gable and fall with drag and
  crackle. Includes a finale mode; with *Quiet before the finale* the sky clears, the house
  goes black while the finale's first rockets climb, and every run flashes white on the
  opening burst and the closing salvo (*Grand finale*, *Fireworks*, *Porch fireworks* and
  *Fourth of July fireworks* do this).
* **Whole-house hit (blackout and flash):** every run goes dark for a moment, then flashes
  together. Two layers: *Blackout* above what should go dark, *Flash* on top (on the
  Normal blend they multiply and add by themselves); cue them to a timer (the touchdown hit every 30 s in the game-day
  presets), the fireworks' finales or the music's drops.
  **Snow that piles up:** flakes land on whatever is below them, so the porch and flat eaves
  slowly fill with snow (and melt if you want).
* **Words on the Peak** (Play → *Words on the Peak*): type a phrase, choose **Single letter**
  (one big letter at a time, filling the gable: the easiest to read from the street) or
  **Marquee**, pick colours and a speed, see it on the phone, then *Play now* or *Save as preset*.
  The letters and numbers are drawn for the Peak's honeycomb of bulbs (every row half a bulb
  across from the one below); the eaves flash or chase with each letter and the porch washes
  the wall in its colour. The built-in text presets and the game-day score use it; the source
  can also be the clock, the live score or "N days to Christmas".
* **Scrolling text** (the older effect, kept for your own presets) on the zigzag (5-row pixel
  font, anti-aliased scrolling).
* **Sky at dusk:** colours the house like the sky at this moment (the real sun position at
  your location), then settles into night colours. **Depth cascade** FX makes any layer fall from the roof to the porch or
  ripple from the apex. **Mirror at the apex** FX mirrors any layer around the gable peak.
* **Evolve** (Play → ✨ Evolve next to what's playing, or as a schedule program): plays a preset and every few minutes crossfades into a fresh
  variation of it (small, related changes), so the house never looks quite the same twice.
* **Smoothness:** motion is anti-aliased between bulbs, dark fades are dithered so they don't
  step, and each run can be balanced against the others (More → *Match the runs*, below)
  so all your boxes show the same white.

* **Santa's sleigh:** a sleigh led by reindeer (red nose in front) flies over both gables
  with a glittering trail. **Dripping icicles:** drops slide down the slopes, fall off the
  eaves and splash on the porch line. **New Year's ball drop:** the ball leaves the apex
  star and drops down the zigzag with the last seconds as big digits, then bursts. Use
  *Ball drop at midnight* (clock mode, lands at local midnight: the computer's clock and time
  zone must be right) or *Ball drop (preview loop)* to try it.

* **Starry night:** a deep-blue sky with twinkling stars and shooting stars streaking along
  the gables. **Gift wrap:** the front is wrapped like a present: ribbon through the apex,
  a bow on top, and it ties itself (and can unwrap into sparkles and rewrap).
  **Advent calendar:** one more door lights each night in December; today's door sparkles.

**The nightly experience:**
* **Dusk intro** (Shows → Schedule → *Dusk intro*, minutes): when the lights come on at
  sunset, the house plays *Sky at dusk* for that long, then crossfades into the usual
  program. Anything you play by hand ends it.
* **Scoreboard during games** (Live → Game day → *Scoreboard every*): while your team is
  playing, the score scrolls on the zigzag in team colours every N minutes for a few
  seconds. Touchdown celebrations still take priority.
* **Built-in shows:** *Christmas Eve spectacular* (about 9 min), *New Year's Eve countdown*
  (ends exactly at midnight when played within 20 minutes of it), *Winter wonderland
  loop* and *Santa's coming* (a looping Christmas Eve rotation with the sleigh). Play them as they are or copy one and edit the copy. To run the New Year's show
  automatically, add a showtime at 23:55 with date `12-31` and "only when on" unticked
  (it switches the lights on for the show if needed). See `goveelights/shows_builtin.py`.
* **Featured tonight** (top of Play): the big scenes in one swipeable row.
* **Old pictures** (bottom of Play, folded): the presets that draw an object on the
  zigzag: the Christmas trees, the *Peak picture* set (wreath, snowman, gingerbread house,
  present, star, ornament, Rudolph), the pumpkin, the haunted house, the flag, the hearts,
  the eggs, the turkey, the gift wrap, the harvest sunset, the candles of thanks and the
  advent calendar. The zigzag has too few bulbs to draw them well,
  so the built-in shows and the holiday calendar no longer use them, and the main lists
  leave them out (the show *Peak pictures* sits under *Old pictures* in Shows). Nothing is
  deleted: tap one to play it, long-press to edit it, and your own playlists, shows and
  schedule that name one keep playing it. Words and numbers (MERRY CHRISTMAS, JOY, the
  ball drop, the scoreboard) stay where they were.
* **Tonight card** (top of Shows): the evening's plan at a glance, with on and off times
  and why, the program (and which rule picked it), showtimes, countdowns, games, weather
  and the visitor page. Below that is a checklist (boxes answering, schedule on, bulb
  counts, showtimes that would fire before lights-on...). Each warning has a one-line fix
  and a button that opens the right screen. The same data is at `GET /api/tonight`.
* **Holiday calendar** (Shows → Schedule → *Use the holiday calendar*): one tap adds a
  ready-made year, placed after your own rules so yours still win:
  - Valentine's week, St Patrick's, Easter week, July 4th, the Halloween fortnight,
    Thanksgiving, and game-day Sundays in the fall for the NFL team you follow.
  - The Christmas season, then Advent.
  - Christmas Eve (with the *Santa's coming* show), Christmas Day, and New Year's Eve
    (on until 12:30 am, with the countdown show at 23:55), then New Year's Day.
  - January winter scenes.

  The calendar and the built-in shows play whole-house looks only: motion along the
  lines, colour and sparkle. The pictures drawn on the zigzag are retired from them (see
  *Old pictures* above).

  The preview lists any of your own rules that would hide calendar nights, so you can
  switch them off. Tap again later to refresh it, or remove it.

**Year-round looks** (those marked *old picture* are under *Old pictures* in Play):
* *Valentine's hearts* (hearts rise up the gable and pop at the apex) and *Valentine's glow*
  (old pictures).
* *St Patrick's Day* (rainbow rows).
* *Easter pastels* (striped eggs float up; old picture).
* *Fourth of July flag* (stripes with a starry blue canton, rippling; old picture) and
  *Fourth of July fireworks*.
* *Haunted house* (ghosts with dark eyes drift across) and *Halloween pumpkin* (a
  jack-o'-lantern face with candle flicker): old pictures.
* *Thanksgiving harvest*, and *Game day* in white and gold for any team (*Broncos game day*
  is one team's version: copy it and set your team's colours).
* *Winter elegance*, *Spring garden* (its green Peak reads as a tree, so the calendar no
  longer uses it) and *Summer evening*.

Preview any effect or preset on the house without lights:
`python tools/preview.py sleigh-grand-tour --seconds 8 --out preview` writes `preview.html`/`.png`
(`--layout <file>` picks the layout).

**Camera mapping** (More → Map the bulbs with your camera): the lights blink a binary ID
code (10 bits + parity, each bit shown with its inverse, so ambient light and auto-exposure
don't matter; one cycle is 13.5 s). Pick **Dim** blink brightness so neighbouring bulbs
don't glow together on camera. You record ~30 s with the phone's normal camera, and the page
decodes the video on the phone. Nothing is uploaded. Measured positions are fitted into the layout
(scale from the real bulb spacing, rotation and offset fitted), short gaps are
interpolated, and only the area you pick is updated. Undo restores the previous shape.

**Paint mode** (Create → + Layer → Paint bulbs myself, or Paint in the big house view):
tap or drag over the bulbs of the big drawing (1 bulb, small or big brush), plus pictures
on the zigzag (tree, star, snowflake, heart, pumpkin, present, smile). The "Paint" layer
is made at the first stroke, so opening Paint and leaving adds nothing.

**Live** (Shows → Live):
* **Countdowns/events:** big digits on the zigzag with the eaves filling up, then a
  celebration preset, plus optional "days to go" reminders. New Year and Christmas are
  built in; add birthdays etc.
* **Game day:** ESPN's public scoreboard (NFL, college, NBA, NHL, MLB, MLS; any team).
  Touchdown, field goal/score and win celebrations in the team's own colours (brightened
  for LEDs), with a delay setting to match the TV.
* **Weather:** Open-Meteo for your location. Snowfall, rain, lightning and wind-shimmer
  overlays layered on whatever is playing.

Every feature has test buttons so you don't have to wait for snow or a touchdown.

**Shows** (Shows → Shows): cue lists of presets with transitions: cut, crossfade, wipe
across the house (either way), rise up the gable, iris from the apex, flash, and fade through
black. A show takes over and then hands back to whatever was playing (or loops). A cue can
**play on** one part of the house only (the rest keeps what was on, at its own speed, and parts
add up: a Peak cue then a Porch cue leaves both; a second cue on the same part fades from the
first; after a celebration pauses the show, it comes back the same way), and **▶ From here**
plays a show from that cue (built-in shows too).
**Showtimes** run a show automatically, e.g. every hour 5–10 pm on chosen days, while the
lights are on.

**Performance pad** (Play): flash, strobe (hold), blackout (hold), sparkle, fireworks,
comets, hue sweep and colour wash, layered over whatever is playing.

**Visitor page** (Shows → Live): a public page at `/visit/<secret>` with a printable QR
sign. Neighbours see a live view of the house, pick from presets you approve (queued, one
pick per cooldown, and they see their place in line), hit "Make it sparkle", **shake their
phone for a snow flurry**, or **send one of eight colours** rippling out from the apex.
Each of these can be switched off; all are rate limited. See REMOTE.md for making it public.

**Schedule extras:** rules by date (MM-DD or holidays such as `thanksgiving+1` and
`easter`), by weekday, or both, with their own on/off times (e.g. stay on until 12:30 on
Fri/Sat). Also late-night dimming and an optional morning window (on at 6:00, off at
sunrise).

**Self-healing:** while Live, each box's status is checked every 20 s. If a box drops off
the network and comes back, or its state is changed behind the app's back (Govee app,
colour command), realtime is re-enabled and the frame resent, at most once every 2
minutes per box. It pauses itself if a box keeps changing on its own. Optional periodic
re-enable is in More → Output.

**WLED (DIY pixels):** Settings → Devices → *Add a WLED controller* with its IP address.
The pixel count is read from WLED, frames are streamed over DDP (UDP 4048) at the engine's
frame rate, and the new run joins the virtual strip next to the Govee runs. Place it with
camera mapping. `tools/fake_wled.py` simulates one for testing.

**Remote access and login:** see [REMOTE.md](REMOTE.md) (Cloudflare Tunnel + Access on
your own subdomain; the app adds its own password, lockout and CSRF protection). Set the
password under More → Security, or with `python -m goveelights set-password`.

**Listen to the music (beat sync):** Play → **Music** → **🎤 Listen** (the phone's
microphone), **🖥 Listen to this PC** (desktop Chrome/Edge: the sound the computer itself is
playing), or **🎵 Play a song** (below); then **2 · Pick a look** (*Concert: whole band* and
friends) and, if needed, **3 · Fine-tune** (🎛 Music map, ⏱ Lights early / late). The house
keeps time with the music and each part can follow a different part of it (bass, singing,
chords, hi-hats):
* The browser does the listening (Web Audio, nothing is recorded or uploaded), in
  `goveelights/web/music.js` (no dependencies; runs in the page, as an AudioWorklet tap
  and in node for the tests; the page loads it only when Listen or Play a song is first used,
  so opening the app stays light). Raw samples come from an AudioWorklet (`/static/music.js`
  registers `lights-tap`; the analyser's last 2048 samples where there is none), 2048-point
  FFT every 1024 samples (~45 a second). It measures 8 auto-ranged log bands (sub 20-60 Hz,
  bass, low-mid, mid, high-mid, presence, brilliance, air 10-16 kHz); kick / snare / hat
  hits (per-band spectral flux with adaptive thresholds and refractory gaps; a kick needs
  real low end, a snare body plus rattle, a hat the top octave without a snare); harmonic
  (sustained, tonal) and percussive (broadband rises) energy from a causal
  harmonic/percussive separation (the harmonic estimate lags ~100 ms); a lead voice (a
  pitched source with formants and a moving pitch, found in what moves over held chords);
  chroma (12 pitch classes from spectral peaks), the key (Krumhansl-Schmuckler on the
  long-term chroma), brightness (spectral centroid), energy (loudness over ~8 s), section
  changes (novelty of bands + chroma, at least 8 s apart) and drops (the bass back with a
  kick after 2 s or more far under its best). The old beat tracker still runs on the
  40-180 Hz flux: it works out the tempo (60-180 BPM; missed and extra hits don't throw it,
  syncopated kicks settle on the beat, a slow song counts double time and a very fast one
  half time) and locks onto the beat (an off-beat bass line doesn't pull it).
  20 small updates a second go to the PC (`POST /api/beat`: `source` `mic`/`pc`, `level`,
  `bass`, the beat grid, `bands`, `kick`/`snare`/`hat` with their `_ago`, `vocal`,
  `harmonic`, `percussive`, `chroma`, `key`, `bright`, `energy`, `section`, `drop`), with
  the measured network delay; the PC phase-locks its own beat grid to them, so jitter
  doesn't reach the lights. Older servers ignore the new fields.
* **Listen to this PC** shares the screen with **Share system audio** ticked (Chrome/Edge on
  Windows; a tab with **Share tab audio** works too): only the sound is used, the picture
  is dropped at once. Without the tick the page says what to tick. Phones can't share their
  own sound (iPhone Safari has no system-audio capture), so the button only shows on a
  desktop browser.
* **Play a song** (the pro way, like xLights timing tracks): the browser decodes the file
  (`decodeAudioData` at 32 kHz mono) and studies it once, offline and non-causally:
  centred harmonic/percussive separation (median filters across time and frequency, soft
  masks), drum hits picked as peaks over a moving median, beats by dynamic programming
  (Ellis 2007: onset-strength envelope, tempo from its autocorrelation with a log-Gaussian
  prior around 120 BPM, the best-scoring beat sequence), downbeats (the bar phase with the
  most kick and bass), sections (Foote checkerboard novelty on the self-similarity of
  chroma, bands and loudness; at least 8 s long), drops (loudness and bass jump at a
  section start after a quieter build) and the key. It works in chunks and shows a
  progress bar (a 4-minute song is ~3 s on a PC, ~10-15 s on a phone) and POSTs the
  "song map" (`POST /api/song`: 50 frames a second of bands, vocal, harmonic, percussive,
  bright, energy, chroma, plus beats, downbeats, hits, sections, drops, key; ~7 kB per
  second of song, ~1.6 MB for 4 minutes); the sound follows separately (below). A file picked again (same
  name and size) reuses its study. Then the song plays in the page (`<audio>`, PC speakers
  or the phone) and the page posts where it is (`POST /api/song/play {id, pos, playing,
  rate, rtt}`) 4 times a second and on play/pause/seek, and once more when the audio clock
  really starts moving; the lights look the music up in the map
  ahead of time, so there is no microphone lag. A locked phone stops the page, so the
  lights stop following: play long shows from the PC. **Songs already studied** lists
  them; **Forget** (after a confirmation) removes a study (`DELETE /api/song?id=`).
* **The song's sound, for the radio station.** Once the map is kept, the page decodes the
  file again (stereo; 48 kHz when the file is 48 kHz by its header — WAV `fmt `, FLAC
  STREAMINFO, MP3 frame header, Ogg Vorbis/Opus — else 44.1 kHz) and streams a 16-bit PCM WAV
  to `PUT /api/song/audio?id=<id>&part=<n>&parts=<N>` (`Content-Type: audio/wav`, parts of
  4 MiB numbered from 0, each part's bytes the next slice of the one WAV file, header in part
  0; each part retried once; at most 120 MB a song, ~11 minutes at 44.1 kHz). It's encoded
  slice by slice, so the page never holds the whole WAV. `GET /api/songs` rows say
  `"audio": true` once the box has it; a song without it shows **Add the audio** in the
  station sheet, which re-picks the file (a file more than 2 s longer or shorter than the
  study asks first) and sends only the sound.
* **Radio station** (Play → 📻 Radio station; owner guide `docs/FM_STATION.md`, also served
  at `/guide/fm`). The PC plays the playlist itself into an FM transmitter and the lights
  follow each song's map from the player's own position. The page reads `GET /api/station`
  (settings + `on_air`, `now {id, name, pos, duration, playing}`, `next`, `player {kind, ok,
  error}`, and `outputs` — the output names, shown as a picker when there are 2 or more),
  changes it with `POST /api/station` (a partial object: `frequency` "88.1", `playlist`,
  `shuffle`, `loop`, `gap_s`, `schedule {mode off|sunset|times, start, end, days}` with days
  0 = Monday as in the schedule's rules, `volume`, `offset_ms`, `output`, `look`) and drives it
  with `POST /api/station/cmd {cmd: play|pause|stop|next|prev|play_id, id}`. `/api/status`'s
  `station {on_air, now, next}` (every 2 s) moves the card along; the whole state is fetched
  when that changes and every second while the sheet is open; between fetches the position
  runs on the phone's clock. The station's page code is `web/station.js` (`/static/station.js`,
  ~8 kB gzipped), loaded once `/api/status` has a `station` part — at once when the station
  is `set_up` or `on_air`, otherwise when its card scrolls near (an IntersectionObserver), so a
  first open stays inside its budget (tests/test_creator_perf_ui.py); a lights computer without a `station` part shows
  "doesn't have the radio station yet", asks nothing of `/api/station` and sends no sound — or
  when a song's sound is sent or the yard sign printed. The status line: on air / paused is
  worked out on the page (the position runs on between fetches; "On air (no sound)" when the
  player has no output; a pause's `message`); off air it is the server's own `status` (its
  clock, the house's sunset, a Stop, "no days are ticked"), falling back to the page's own
  reckoning (sunset by the same formula as `schedule.sun_times`). A skipped song's `warning`
  shows under the player.
* **Yard sign.** `printSign()` (opens the window during the tap; `stnPrintSign(w)` in
  station.js fills it) adds "Tune to <frequency> FM" and the on-air hours once the
  station has a playlist and a frequency (and prints without the QR code when the visitor
  page is off). The visitor page polls `GET /api/visit/<token>/station` every 5 s and, while
  `on_air`, shows the frequency; **Listen on your phone** plays
  `/api/visit/<token>/audio?id=<now.id>` (Range requests) seeked to `pos` + the time since the
  fetch (half the round trip counted), then every 250 ms evens out the difference with
  `playbackRate` 0.94–1.06 (gain 0.8/s) and seeks when it's over 0.3 s; "Sounds early / late"
  moves it 50 ms (kept on the phone). Tested within 150 ms over 20 s against a stub
  (`tests/test_station_ui.py`), and against the real player in `tests/test_station_e2e.py`.
  The visitor routes answer `{station: {...} | null}`; the page takes either that or the bare
  object.
* **End to end** (`tests/test_station_e2e.py` + `tests/ui_station_e2e.js`, nothing stubbed):
  the real server, fake boxes for the owner's house, and a `NullPlayer` keeping real time in
  place of the sound card. Two songs are added through the station sheet (studied in the page,
  map and WAV uploaded), sunset on air from 10 pm, 88.1 FM; the station's local clock is moved
  to sunset: it goes on air by itself with *Concert: whole band*, the Accent's flashes land
  within one frame (0-50 ms after, the station's 70 ms lead included) of the map's kicks
  against the player's own position, song 2 starts after the 2 s gap, the yard sign says
  "Tune to 88.1 FM" with the QR code, Listen on your phone stays within 150 ms of the player,
  and moving the clock past 10 pm lets song 2 finish, then hands the house back to the normal
  schedule (warm white). `FM_SHOTS=<dir>` saves the owner's screenshots.
* **Listen with** (an input picker): `enumerateDevices()` audio inputs (named once the
  microphone was allowed); shown with 2 or more; kept in `localStorage.micInput {id, label}`
  (matched by id, then by name); `getUserMedia({audio: {deviceId: {exact}}})`, falling back to
  the default input on `OverconstrainedError`/`NotFoundError` with a note.
* **Tap along** lives in **⏱ Lights early / late** (see *Concert sync* below): 8 taps on the
  beat you hear set that kind of music's timing on the PC. Bluetooth speakers lag ~0.2 s;
  this is how a song's timing finds that.
* **Early / late** (⏱ Lights early / late, saved per kind of music): the lights run this far ahead of the music to make
  up for the microphone, a frame of rendering and the Govee controllers (default +70 ms).
  If the house flashes after the kick, move it right; before the kick, left. When a heavy
  preset makes the app drop to 15 or 12 frames a second, it adds the longer half frame by
  itself (8 or 17 ms), so the beat doesn't drift late. Every run gets the same frame at
  the same moment, so a beat lands on the Eaves, the Peak, the Tip and the Accent together.
* The detected tempo becomes the master tempo (the one *Tap tempo* sets; never saved, so
  your own tap tempo comes back after a restart), and every tempo-synced LFO glides onto
  the music's beat, whatever the look's Speed.
* Effects see the music for about 2 seconds after the last update, then it fades out in a
  second, so nothing sticks if the phone locks. In a quiet room or between songs the
  effects go back to the master tempo. The screen is kept on while listening (where the
  browser allows it; otherwise the app asks you to keep it on); listening stops by itself
  when the screen goes off or you switch apps (battery); tap Listen again to restart.
  Several phones can listen at once: the first one leads until it stops.
* **Presets:** *Music pulse* (the gable zigzag is a bass meter: rows light from the bottom
  up on every kick, flash and change colour on the beat, a bright wave runs out along the
  roofline and the porch on each beat, the whole house flashes white every fourth beat) and
  *Party beat* (dots that jump ahead on every beat and turn round every 8 beats, while the
  gaps between them pulse in the beat's colour on every run). Both keep time with the
  master tempo when no music is playing.
* **Drops:** both go dark when the music breaks down (the loudness suddenly falls to under
  half of what it was and stays there for a second and a half) and hit every run with a
  white flash on the kick that brings the song back to full loudness. Soft kicks inside
  the breakdown and a song's slow swells don't count; a breakdown that ends without a kick
  just fades back up. Without music they stage one every 32 beats: the rows climb and the
  dots race for four beats, the house goes black for a beat, then the hit. *Drops* and
  *Drop every (beats)* on the layer turn it on or off or change it (new Music rows and
  Beat chase layers start with drops off). *Plasma party* and *Glitter ball*
  speed up with the loudness and pulse on the beat when music is heard (unchanged
  otherwise).
* **Make anything dance:** in Create → How it looks → Advanced → **Moves by itself**, any
  setting can follow the music's **loudness**, **bass** or **beat** (and, below, the kick,
  snare, hi-hats, singing, strings and more), and the **Beat & loudness (music)** FX makes any layer's
  brightness pulse on the beat or follow the loudness (with an optional white flash).
* **The microphone needs a secure page.** Phones only allow it on `https://` (your
  Cloudflare tunnel address from [REMOTE.md](REMOTE.md)) or on `http://localhost`, not on
  the home address `http://192.168.x.x:8080`. On the home address the app says so and
  links the tunnel address once you have opened the app through it. If you refused the
  microphone, allow it for the site in the browser's settings.
* `python3 tools/preview.py music-pulse --audio 120` previews a preset with a made-up
  120 BPM song.

**Concert sync: each part of the house plays its own instrument** (`goveelights/audio.py`,
`goveelights/effects_ext/music_pro.py`). The way stadium and xLights shows are built: the
low end goes to the floor, the voice to a soft wash out front, sustained strings and pads to
slow fills, hi-hats to small sparkles, snares to short white snaps, and drops are staged.
* **What the PC gets.** A `/api/beat` update may also carry (all optional, older phones keep
  working): `source` (`mic` | `pc` | `song`), `bands` (8 envelopes 0..1, auto-ranged: sub
  20-60 Hz, bass 60-150, low-mid 150-400, mid 400-1000, high-mid 1000-2500, presence
  2500-5000, brilliance 5000-10000, air 10000-16000), `kick` / `snare` / `hat` onset strengths
  with `kick_ago` / `snare_ago` / `hat_ago` (ms before sending), `vocal` (pitched, formant-shaped
  energy at 200-4000 Hz), `harmonic` and `percussive` (the two halves of a harmonic /
  percussive separation), `chroma` (12 pitch-class energies, max 1) and `key` (0..11 or null),
  `bright` (spectral centroid), `energy` (loudness over ~8 s), `section` (a counter) and `drop`.
  Every field is checked (finite, in range, right length; levels are clamped) and a bad update
  is refused whole, with a plain message. `ctx.audio` then always has `bands`, `kick_age` /
  `snare_age` / `hat_age` (rendered ahead by the offset, like `beat_age`), `kick` / `snare` /
  `hat`, `vocal`, `harmonic`, `percussive`, `bright`, `energy`, `chroma`, `key`,
  `section_age`, `drop_age`, `drop_next` (seconds to a known drop: song maps) and `source`;
  levels scale with presence. From an update with only `level` and `bass` they are worked
  out from those (its beats are the kicks). `audio.synthetic()` makes up the same keys (kick
  on the beat, snare on 2 and 4, hats on the eighths, a singer with vibrato in four-bar
  phrases, a swelling pad, C-G-Am-F chords, a drop every 64 beats) without changing its
  older keys, so previews and tiles look right and no recorded frame moved. An update from
  an older phone's page (only `level` and `bass`) leaves `vocal` and `harmonic` at 0 (the
  parts listening to singing or strings stay dark rather than all following the loudness),
  and `GET /api/music/live` says `"basic": true` so the Music map asks for that page to be
  reopened.
* **Telling the drums from the bass and the guitar** (`goveelights/web/music.js`, the same
  rules live and in song maps). A *kick* needs the low end (20-120 Hz) to rise at least 7 dB
  more than the body (150-1000 Hz) does (a guitar chug or a bright bass note lifts the body
  more), and then to die away: the low end's peak level per ~20 ms block (two cascaded
  120 Hz low-passes, `LowEnv`) must fall at least 0.04 dB/ms over the next ~85 ms (a tight
  kick: 0.05-0.09), or fall at all after jumping at least 10 dB out of the low end that was
  there (an 808 or a big room: a 0.13-0.3 s boom; a bass note rises only 3-7 dB out of the
  last one). Live, a kick is therefore reported ~85 ms after it sounds (with its own time;
  the flywheel below keeps the flash on the beat). It must also be within 9 dB of the kicks
  around it (live: a level that jumps to each kick's peak and sinks 2 dB a second; songs:
  the kicks within 2 s), which drops bass notes between the kicks. A *snare* needs its
  rattle (2.5-10 kHz) to rise with real energy against the body's rise (at least -11 dB
  live, -6.5 dB in songs). A held E2 power chord, a palm-muted chug or an eighth-note bass
  line alone gives no kicks and no snares (the first note of a bass line out of silence may
  read as an 808). *Strings & pads* (`harmonic`) is the harmonic half's level on its own
  range, times its share of all the sound (-40 dB of it: nothing, -25 dB: all) and how tonal
  the spectrum is (flat like noise: 0; four or more peaks 12 dB over their neighbourhood:
  1), so a bass line or drums alone read ~0 and a quiet song in a noisy room keeps its
  chords. *Half time:* when the drums fall on every other grid beat with hats between, the
  slower tempo is the beat (a 75 BPM groove is 75, not 150), in songs and while listening.
* **Song maps (the pro way, like xLights timing tracks).** The browser decodes a song file,
  analyses all of it ahead of time at 50 frames a second and uploads the map
  (`POST /api/song`, at most 8 MB: frames of bands / vocal / harmonic / percussive / bright /
  energy / chroma, beats, downbeats, tempo, kick / snare / hat hits, sections, drops, key).
  It is checked (every column has duration x fps entries within 1 %, numbers finite) and kept
  in `user_songs/<name-slug>-<hash>.json` next to the config (atomic writes, ignored by git, at
  most 300 songs). `GET /api/songs` lists them; `DELETE /api/song?id=` forgets one (only on
  your tap). While the browser plays the song it posts `POST /api/song/play {id, pos, playing,
  rate}` every quarter second and on play / pause / seek; the PC runs the song's clock itself
  between updates (errors up to 0.25 s are slewed away at no more than 10 % faster or slower,
  bigger ones are a seek and jump; for 1 s after a start or a seek, errors over 15 ms are taken
  at once, because the browser's audio clock reads a few tens of ms off while its player starts) and every frame reads the map at the position the lights
  show (frame lookups are one index; hits, beats, sections and drops are found from a
  per-frame index), so the lights are on time with no microphone in the way. A playing song
  wins over the listening phones and hands back to them 2 s after its last update; its tempo
  becomes the master tempo.
* **Lights early / late** (Play → ⏱): one offset per kind of music (`mic`, `pc`, `song`;
  -400..400 ms, default 70 ms early; the microphone's is the older *Sync offset*, engine
  `audio_offset_ms`; the others `music.offset_ms` in the config), set with sliders or with
  **Tap along**: 8 taps on the beat you hear are compared with the beat grid (the listening
  phone's, or the song map's beats at the song's position then; the median of the wrapped
  errors, refused if the taps spread more than 60 ms) and the offset becomes 70 ms minus how
  late the beat is heard. Running it again gives the same answer. `GET/POST
  /api/music/settings`, `POST /api/music/calibrate {source, taps (ms before sending), rtt}`.
* **Music map** (Play → 🎛, and from the *Music map* effect in Create): the effect
  `music_map` gives each part of the house (the Eaves, the Peak, the Tip, the Accent; found
  by name, else the zigzag, the run that continues it and a porch / accent run; other runs
  play the Eaves' part) what it **listens to** (Bass & kick, Vocals, Strings & pads, Hi-hats,
  Snare, Brightness, Loudness, Spectrum), how it **moves** (glow, pulse, fill up, sparkle,
  chase, spectrum bars) and its **colours**, or **the colour of the key** (the chroma placed
  round the circle of fifths and averaged, glided). Drops flash the whole house. Default:
  Accent = bass & kick pulse, Eaves = vocals glowing in the key's colour, Peak = strings &
  pads filling the zigzag's rows, Tip = hi-hat sparkles. The sheet tries changes on the house
  at once (`"try": true`), **Save** keeps them in the config (`music.map`), closing without
  saving puts the saved map back, **Reset to default** clears it; live meters per part come
  from `GET /api/music/live`. A *Music map* layer set to *my music map* follows the saved map.
* **More looks** (group Music): *Spectrum bars* (8 bands mirrored from the middle of each run,
  columns on the zigzag, falling peak dots), *Kick bloom* (a floor flash blooming out on each
  kick, sized by its strength, colour stepping every bar), *Vocal glow* (a ribbon that
  breathes with the singing, in the key's colour, shimmering with a bright voice), *String
  swell* (the zigzag's rows fill slowly with strings and pads), *Hi-hat sparkle* (more
  sparkles when the hats come fast), *Snare snap* (a white snap of a whole run on each
  snare, the runs taking turns; it adds its light), *Drop hit* (the build sweeps up the gable
  to the apex, black, a white hit, then colour bursts out from the apex; with a song map it
  knows when the drop is coming) and *Chord colour wash*. Each costs well under a
  millisecond a frame on the house. Presets: *Concert: whole band*, *Concert: bass drop*,
  *Concert: vocals out front*, *Concert: strings and sparkle*, *Spectrum on the eaves*, *Dance
  party pro* (layers aimed at each run, settings following the new music sources).
* **Moves by itself** can also follow the deep bass, kick drum, snare, hi-hats, singing,
  strings & pads, drums, brightness, how big the song is, the middle and the treble
  (`modulation.SOURCES`: `sub kick snare hat vocal harmonic percussive bright energy mid
  high`; hits flash and fall like the beat). An unknown source is refused when a scene loads.
* **Keeping the beat tight.** A microphone hears a kick ~0.1-0.2 s late, so the lights don't
  wait for it: the PC predicts the next hit from the drum's bar pattern and flashes on the
  beat itself (a *flywheel*, `audio._flywheel`): a hit is due on a beat when the drum was
  heard on each of the last four beats, or on this beat a bar and two bars ago while nothing
  heard in the bar before went missing in the last bar (a kick on 1 and 3 is predicted on 1
  and 3, never on 2 and 4; a missed hit is predicted at most once, so a breakdown goes
  quiet). Listening counts as music while the sound is tonal (held chords, singing) even
  with no drums, so a breakdown hushes the house instead of falling back to the made-up
  song. A paused song holds the house still (all music levels at zero) while the page keeps
  saying "paused" once a second, for at most a minute (`SONG_PAUSE_HOLD`): then the look
  plays again, the page stops saying so and tells you, and the Music map's *Hearing* line
  says when a paused song is holding the house. The end of the song hands back to the
  microphone at once. Song maps also mark a drop where the bass comes back with a kick after
  2 s or more far under its best, and start a section there. A drop is never a song
  starting: live, the low stretch before it must have had music in it (the whole sound
  within 20 dB of its recent best for 60 % of the time), and the PC ignores a drop within
  2 s of the phone hearing no music (`DROP_QUIET_S`); a silent bar in a song map isn't a
  breakdown either.
* **When nothing follows the music.** `GET /api/status` says `look_music`: whether the look
  playing has a Music effect, the *Beat & loudness* extra or a setting that moves with the
  music. When a song plays or Listen starts and it doesn't, the Music card offers *▶ Concert:
  whole band* in one tap. While a song is loaded the microphone's note is hidden.
* **Song length.** The page refuses a song longer than 17 minutes before studying it, and
  checks the map against the same 8 MB the PC keeps before sending (whole numbers stay
  integers in the kept map, so it is about the size sent).
* **Tested end to end** (`tests/test_music_e2e.py`, skipped without Playwright): a made-up
  35 s, 120 BPM track (`tests/music_song.py`: kicks, snares on 2 and 4, eighth-note hats,
  a C-G-Am-F pad, sung phrases, a plucked bass on the eighths at 16-20 s, a breakdown at
  20 s, a drop at 24 s, then 3 s of silence and the next song at 33 s) is played into
  Chromium's fake microphone and then picked as a song file, and the frames sent to the
  house are checked: the Accent pulses on the kicks, timed from when the microphone opened
  (within 0.1 s) and dark between them where the bass plays, the Tip sparkles with the
  hats, the Eaves rise with the voice, the Peak follows the pad, the breakdown hushes, the
  drop flashes white and the next song after the silence doesn't; with the song file the
  kicks land within one frame (50 ms) and none on a bass note, pause holds still and seek
  jumps. `tests/test_music_analysis.py` checks the hits on their own: kicks with a tight
  or a long boom, under a pad and a voice, over a bass line, a plucked bass or guitar
  chugs, and none from those alone.
* **What can't be done:** an iPhone can't share the sound it is playing with a web page, so
  on an iPhone use 🎤 Listen (the microphone) or play the song from the app; the PC's own
  sound needs the PC's browser.

**Radio station** (`goveelights/station.py`): the classic light-show set-up. The PC plays a
playlist of analysed songs out of its headphone / line-out socket into a small FM
transmitter (FCC Part 15; cars in the street tune to e.g. 88.1) and the lights follow each
song's map at the sound card's own position, so they are exactly on the music.

* **The songs' sound.** The page that analysed a song also sends it as a 16-bit PCM WAV
  (44.1 or 48 kHz, mono or stereo): `PUT /api/song/audio?id=<song id>` with the raw WAV as
  the body (`Content-Length` required, `X-Requested-With: lights`), in one request or in
  parts sent in order: `&part=n&parts=N`, `n` counting from 0 (a first part numbered 1 is
  taken as counting from 1). Each part is streamed to `user_songs/.upload-<id>.part`; after
  the last one the whole file is checked (RIFF/WAVE, PCM or extensible-PCM, 16-bit, the
  rate, the data size; a streaming writer's unknown length is the rest of the file) and
  moved into place as `user_songs/<id>.wav` (atomic, ignored by git, as is `*.wav`). At most
  120 MiB a song (`UPLOAD_CAP`: 11 minutes of 44.1 kHz stereo); a part out of order, a bad
  header (checked on the first part too) or a body cut short drops the upload with a plain
  message; one left half-way is forgotten after an hour (`AudioUploads.sweep()`, from each
  upload and the controller's schedule tick); every `.upload-*.part` left from before a start
  is deleted when the app starts, and deleting a song deletes its half-sent part too. The song's map must be saved first
  (an id is the map's; anything else, `..` included, is refused). `GET /api/songs` rows say
  `"audio": true` when the WAV is there; `GET /api/song/audio?id=` serves it with Range
  requests (206 / 416, one range). Deleting a song deletes its WAV and takes it out of the
  playlist.
* **Players** (one per computer, `make_player()`; every call returns at once and errors are
  plain words):
  * *Windows*: winmm's waveOut through ctypes (no install). `waveOutOpen` (the chosen output
    by name, else `WAVE_MAPPER`; `devices()` keeps each output's real device ID, numbers
    names `szPname` cut to 31 letters alike as "… (2)", names an unnamed one "Sound output
    n", and is asked again right before each open since IDs move when outputs come and go), 5 buffers of 100 ms kept queued by a feeder thread that
    polls each header's `WHDR_DONE` (`CALLBACK_NULL`: no callbacks into Python),
    `waveOutPrepareHeader` / `waveOutWrite` / `waveOutUnprepareHeader`, `waveOutGetPosition`
    (`TIME_SAMPLES`; bytes or ms converted) for the sample the card has played, which drives
    the lights, `waveOutPause` / `waveOutRestart`, `waveOutSetVolume` (the samples are scaled
    instead if the driver can't). Stop is `waveOutReset`, then every header unprepared (at
    most 1 s of retries on `WAVERR_STILLPLAYING`) and `waveOutClose`; a buffer a driver never
    gives back is kept referenced for the app's life rather than freed under it. Every
    MMRESULT is checked and turned into a sentence (busy, unplugged, no driver, the format).
    The structures are declared with fixed-size types (`WAVEFORMATEX` 18 bytes, `WAVEHDR`
    48 on 64-bit, `MMTIME` 12, `WAVEOUTCAPSW` 84, `_pack_ = 1` as in mmsystem.h) and checked
    with `ctypes.sizeof` / field offsets on any computer by the tests; a fake winmm in the
    tests plays the buffers in real time to check every sample arrives in order, the
    position, pause, a failed write and the clean-up.
  * *Linux* (a Raspberry Pi): the PCM is piped to `aplay` (`--buffer-time=200000`; or
    `paplay`), written 0.4 s ahead of the clock; the position is the time since the sound
    started less a 50 ms start-up estimate, never past what was written (good to a few tens
    of ms: the station's *Lights early / late* takes up the rest). Pause stops the program;
    carrying on starts it again where it paused.
  * *macOS*: `afplay` per song, the position from the wall clock (less exact); starting
    part-way plays a copy of the rest; a volume change reaches the next song.
  * *None* (`NullPlayer`): a clock at the song's pace, no sound, `player.ok` false with "No
    sound output found on this computer" (the lights still follow the playlist). The waveOut
    player's "no output" is looked at again (`Player.check()`, from `info()` and the status
    line, at most every 5 s) and cleared when `waveOutGetNumDevs()` finds one or an open works. The tests
    use it with a fake clock; `GOVEE_STATION_PLAYER=null` forces it.
* **The station** (`Station`, its own thread ticking every 20 ms): the playlist in order or
  shuffled (each song once a round, never the same song twice running across rounds), loop
  or stop at the end, `gap_s` of the look's own idle motion between songs; Next / Back (Back
  after 3 s restarts the song) / Pause / Play / Stop / play a chosen song. Each tick feeds
  the player's position to `AudioState.station_feed`; between feeds the lights run it on
  (at most 0.5 s), so every frame reads the song map at the sound card's position plus
  `offsets["station"]` = the usual 70 ms lead + the station's `offset_ms` (source
  `"station"`). The station wins over a browser's song and the listening phones; 2 s
  without a feed and it lets go. A paused station holds the house still for up to a minute,
  like a paused song. Tap along works for it too (`POST /api/music/calibrate {source:
  "station"}`, saved as the station's `offset_ms`).
* **On air**: off, from sunset (the house's location in the schedule; 5 pm without one)
  until an end time (after midnight if it is before noon; none that day if it is before
  sunset), or between two times; on the ticked weekdays (Monday 0). At the start the house
  plays the station's look (`look`, default *Concert: whole band*) with the lights on and
  the playlist starts; meanwhile the normal schedule leaves the house alone. At the end the
  song playing finishes (or, when the end was more than a song ago or the song would run on
  more than 7 minutes, it fades out over 10 s) and the house goes back to what the normal
  schedule says now (or, with no schedule, what it showed before). Whatever the player says,
  it is off air by the song's end (or the fade's) + 5 s (`END_GRACE_S`). Stopping it by hand
  (or the playlist finishing) keeps it off for the rest of that window, across restarts: the
  window's start is saved as `station.done_window` in the config while off air (not part of
  the settings API); Play starts it again. A show on air when the app restarts starts again.
  Started by hand outside a window (`by_schedule` false): it ends like a window's end when the
  normal schedule turns the lights off (`Station.end_soon()` from the controller's schedule
  tick) or `HAND_MAX_S` (3 h) after it started, whichever comes first; `hand_until` (the
  house's clock, ISO) says the latest; a window starting meanwhile takes it over.
* **Trouble**: a song whose map or WAV is missing or damaged is skipped (a log line, and a
  `warning` naming it); if none can play it goes off air saying so. A player error is tried
  once more from the same place, then the station pauses with the reason ("Tap Play to try
  again"). So is a position that hasn't moved for `STALL_S` (3 s) while playing and not at the
  song's end ("the sound output stopped moving": an unplugged USB card, a dead handle after
  sleep), counted only while the station looks at least once a second.
* **Endpoints.** `GET /api/station` → the settings + `on_air`, `now` `{id, name, pos,
  duration, playing}` | null, `next` `{id, name, duration, audio}` | null, `player` `{kind,
  ok, error}`, `phase` (off / playing / paused / gap), `status` (one plain line: "On air:
  Jingle Bell Rock, 1:23 of 2:45", "Off air until sunset (4:52 pm)", "No sound output found on
  this computer"), `message`, `warning`, `window` `{start, end, now}`, `outputs` (the
  computer's sound outputs), `set_up`, `frequency`, `hand_until` (started by hand: the latest
  it plays until, else null). The page warns (without refusing) about a frequency US car
  radios can't tune (an even tenth, or under 87.9), and leaves a song over the WAV cap off
  the playlist when it is added from the station sheet. `POST /api/station` changes any of
  `frequency` ("88.1": 87.5-108.0, one decimal), `playlist` (song ids, no repeats, saved
  songs), `shuffle`, `loop`, `gap_s` (0-10), `schedule` `{mode: off | sunset | times, start,
  end: "HH:MM", days: [0-6]}`, `volume` (0-1), `offset_ms` (-400..400; the page's slider has the same range and shows the saved value), `output` ("default"
  or a listed output), `look` (a saved look); anything else is refused in plain words and
  nothing changes. Saved as `"station"` in the config. `POST /api/station/cmd {cmd: play |
  pause | stop | next | prev | play_id, id?}`. `GET /api/status` has `"station": {on_air,
  now, next, frequency, set_up}`. The visitor page gets `station` in its state and
  `/api/visit/<token>/station`; `/api/visit/<token>/audio?id=` serves only the song on air or
  the next one (Range requests too). `GET /guide/station` shows `docs/FM_STATION.md`.

**Hologram fans** (More → Hologram fans): makes looping clips for spinning LED hologram
fans on the porch rail (Santa's sleigh, jack-o'-lantern, fireworks, snow globe...) in the
house's colours, for one fan or a spliced row / square of fans, as GIF, MP4 (if ffmpeg is
installed) and, if asked, PNG frames. Full-size clips are made in a separate low-priority process, so the
lights keep running smoothly. CLI: `python -m goveelights hologram --list`. Buying,
safety and loading tips: [docs/HOLOGRAM_FANS.md](docs/HOLOGRAM_FANS.md). Fans can't be
driven live; the files are loaded in the fan's own app.


## Diagnostics (More → Open diagnostics, or `python -m goveelights diag`)

| Tab | What to do | What it tells us |
|---|---|---|
| Devices | Scan, then **Identify** each box (it blinks off/on 3x) and rename it (e.g. "Front"). | Which box is which run; IP/MAC/SKU/firmware |
| 1 Razer | Enable realtime, tap a colour. Record *whole run changed / partly / nothing*. Also try the gradient check and query status. | Whether per-pixel realtime works on H705E/H805A |
| 2 Count | Guided bisection: each test sends n copies of a colour; answer *lit* or *went dark*. ~8 answers. | Bulb count, readable from anywhere along the run, plus what oversize frames do |
| 3 Walk & map | One lit bulb; -10/-1/+1/+10/jump. Check it's a single bulb, then walk the house and **Mark** landmarks (corners, peaks, end). | 1-bulb-per-colour confirmation, index 0 location, roofline map |
| 4 FPS | Chase at 5/10/15/20/30 fps; rate each *smooth / stutter / freezes*. The page shows the actual send rate and the worst gap. | Max stable fps |
| 5 Timeout | Send one frame, then silence; tap *It reverted now* when the lights go back. Try keepalive. | Whether a keepalive is needed, and how often |
| 6 White | Compare RGB white, warm RGB, official colorwc 2700 K, and a speculative RGBW frame. | Whether the W diode is reachable in realtime |
| Report | Free-text notes, then **Copy** the JSON report (paste it into a model report or bug report). | Everything above, for a bug report or model report |

The count test relies on behaviour seen on an H706B (frames with more colours than bulbs
are rejected and the run goes dark). If your boxes do something else, tap *Stayed old
colour* or *Something else*. That gets recorded, and you then find the count with the
walker instead (step until the bulb falls off the end: last lit index = count - 1).

If razer does nothing, try the **Finger Sketch (ptReal)** fallback at the bottom of the
Razer tab and note what happens.

## Under the hood: the effects engine

```
python -m goveelights layout import my-house.json           # geometry, hidden bulbs, zones
python -m goveelights layout                              # show the virtual strip
python -m goveelights effects -v                          # list effects and their params
python -m goveelights play candy-cane                     # a preset from presets/
python -m goveelights play rainbow --set speed=5          # a single effect with overrides
python -m goveelights play presets/peak-fire.json --terminal   # with a live preview in the console
python -m goveelights play comets --dry-run --terminal    # preview only, lights untouched
```

Ctrl+C stops playback and hands the lights back to the Govee app.

* **Virtual strip:** all runs end to end (config `order`, `reversed`, `hidden`), so effects
  travel continuously around the roofline. Runs without a confirmed `pixel_count` are left out.
* **Geometry:** each run's `geometry` is `[[index, x, y], ...]` knots in bulb-spacing units,
  showing the house unrolled as seen from outside. camera mapping fills it in; layout
  files (`layouts/examples/`) can set it too.
* **Effects** (`goveelights/effects.py`) are pure functions `(t, pixel, params) -> colour`
  (motion reads the engine-integrated distance `P["_travel"]`). FX (`fx.py`) are frame
  processors with state; LFOs live in `modulation.py`; palettes in `palettes.py`. Zones
  are in the config (`zones`), set by camera mapping or imported from a layout file. Original list:
  solid, chase, comet, wipe, wave, twinkle, sparkle, candy_cane, fire, breathe, rainbow,
  gradient, alternate. Positional effects take `axis`: `strip`, `run`, `x` or `y`. With `y`,
  an effect works bottom to top across the zigzag (fills, rising fire).
* **Scenes/presets** (`presets/*.json`) stack layers with blend modes `normal`, `add`,
  `multiply`, `screen`, `lighten` and `mask`, plus `opacity` and `target` (a run or zone name; see *Presets on your house*).
  Optional, and left out when unused (older files read and save byte for byte as before):
  a layer's `life` `{start_s, fade_in_s, hold_s, fade_out_s, after}` (seconds on the scene's
  timeline, which starts at its first frame; `after: k` counts `start_s` from layer k's
  arrival: a `path` layer's `travel_s`, any other layer's `fade_in_s`), the scene's
  `length_s` (the timeline loops), and `mod._opacity` (an LFO or music source on `opacity`).
  A scene is checked once when it is read or saved: wrong types, unknown modulation
  shapes/sources, out-of-range values or `after` loops are refused with a plain message
  (HTTP 400 from the app), opacity and brightness are clamped to 0..1, so nothing fails
  frame by frame later. Show cues take `"only": "<part>"`; `POST /api/show/play` takes
  `"from": <cue index>`.
* **Output** is behind `Output.send_frame(run_id, pixels)` (`goveelights/output.py`), so a
  WLED output can replace the Govee razer one without touching effects. Unchanged frames
  are resent once a second, so the lights recover if a UDP packet is lost.
* **Frame pacing.** The render loop draws each frame a few ms before its moment (the
  recent slowest frame plus 3 ms), for that moment, then waits and sends it on time, so
  frames leave every 50.0 ms (±0.1 ms measured) whatever each one cost to draw; all the
  boxes' packets are built first and go out back to back (within ~0.1 ms), so coordinated
  effects land together. A slow frame is sent late, never followed by a catch-up burst.
* Engine settings live in the config's `engine` block: `fps` (default 20) and `gamma`
  (default 1.0, i.e. off).

## Protocol notes (verified against sources and checked in unit tests)

* `razer` packet: `BB <len_hi> <len_lo> <cmd> <payload> <xor>`. `len` = payload bytes
  after the command byte; xor covers every byte before it, including `BB`. This
  reproduces the published enable `BB 00 01 B1 01 0A` / disable `BB 00 01 B1 00 0B`
  exactly. Frame: cmd `B0`, payload `<gradient> <n> (R G B)*n`, so `len = 3n + 2`.
  Source: govee-local-api issue #404 (H706B: n=79 gives 1 colour per bulb; n=80 is rejected).
* A single enable right after power-on is sometimes ignored (per the issue), so the tool
  sends it 3 times, 0.5 s apart. Expect a blink each time.
* `ptReal` Finger Sketch: 0xA3 multi-packet framing, ported from
  homebridge-govee-pixel-zones (MIT). The test suite reproduces that repo's reference
  capture byte for byte. The activation packet `33 05 0A 20 03` is a best guess from the
  razer issue; that repo captures the real one from the Govee app.

## Testing without hardware

```
python3 tools/fake_govee.py --counts 96,108                     # simulated boxes on 127.0.0.2/.3
python3 -m goveelights                                          # then "Add by IP" 127.0.0.2
python3 -m unittest discover -s tests
```

On macOS only `127.0.0.1` exists on the loopback interface, so add one alias per fake box
first: `sudo ifconfig lo0 alias 127.0.0.2 up` and `sudo ifconfig lo0 alias 127.0.0.3 up`
(they go away at the next restart). On Windows use `py` or `python` in place of `python3`.

## Layout

```
goveelights/protocol.py     packet builders (pure, unit-tested)
goveelights/lan.py          UDP discovery / send / devStatus
goveelights/streamer.py     per-device realtime streamer (frames, fps, keepalive, stats)
goveelights/config.py       single JSON config file
goveelights/diag_server.py  diagnostics web server + API
goveelights/layout.py       virtual strip + geometry
goveelights/effects.py      effect library (pure functions + param schemas)
goveelights/scene.py        layers (source → FX chain → blend), modulation, palettes, master
goveelights/fx.py           frame FX rack units
goveelights/modulation.py   LFOs
goveelights/palettes.py     palette library
goveelights/engine.py       render loop, crossfades
goveelights/output.py       output interface + Govee razer output
goveelights/outhealth.py    Output health: per-box counters, frame pacing, verdicts, report
goveelights/cloud.py        opt-in Govee cloud output (slow, rate-limited) + API key file
goveelights/addrun.py       add a run to an existing house; "Is it answering now?"
goveelights/cli.py          command line
goveelights/controller.py   app state: presets, playlists, schedule, live/preview
goveelights/schedule.py     sunset maths + schedule rules
goveelights/app_server.py   creator app server (API, preview stream)
goveelights/web/app.html    creator app page
                            (boot takes /api/effects?part=core; Create's descriptions and help come
                            with ?part=text; plain /api/effects has both)
goveelights/web/holo.js     More → Hologram fans screen, loaded when first opened
goveelights/web/music.js    music analysis: listening (mic / this PC) and song study (also the AudioWorklet tap)
layouts/examples/            example layout files (geometry + zones)
presets/                    built-in presets (yours go in user_presets/, not in git)
goveelights/web/diag.html   phone page
tools/fake_govee.py         device simulator (tools/fake_wled.py: a WLED one)
tools/preview.py            render a preset on a layout to HTML/PNG
tools/timestrip.py          a preset's motion as one PNG (time down, bulbs across), no browser
goveelights/legacy_defaults.py  defaults older versions relied on (kept for existing configs)
goveelights/firstrun.py     first-run setup (straight-line layout, city list)
docs/                       running as a service, examples
```

## Contributing, security, licence

* Model reports, bugs and presets are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md).
* Security issues: see [SECURITY.md](SECURITY.md).
* MIT licence ([LICENSE](LICENSE)); third-party parts are listed in
  [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

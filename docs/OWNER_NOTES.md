# Owner notes (this house only; not part of the public export)

`tools/export_public.py` leaves this file and `layouts/house.json` out of the public copy.

## This house

* Four boxes on the LAN: three H805A (the runs *Eaves*, *Peak*, *Accent*) and one H705E,
  the *Tip* at the point of the front gable, which answers LAN commands since late Nov 2026
  (see below).
* The house faces east, so the sunset is behind the roof as seen from the street: *Sky at
  dusk* puts the afterglow on the side where the sun went down.
* The PC runs on Mountain time (America/Denver); clock-mode presets such as *Ball drop at
  midnight* land at local midnight only if the PC's time zone is right.
* `layouts/house.json` is this house's geometry and zones (approximate until camera
  mapped). Its `landmarks` and `measures` lists name the corners and tape measurements
  that More → *Map from the street* offers ([MAPPING.md](MAPPING.md)). Re-import after editing it:
  `python -m goveelights layout import layouts/house.json`.
  At start-up, zones added to it since the last import are merged into the config (yours
  and your box names are kept).
* The location and the followed team that older versions assumed without storing them
  are kept in `goveelights/legacy_defaults.py`. A config file written by an older version
  gets them filled in once at start-up, so nothing changes here after an update.

## Hardware findings (Phase 1, Nov 2026)

| | H805A "Eaves" | H805A "Peak" | H705E |
|---|---|---|---|
| razer per-bulb realtime | works | works | no response to any command (Wi-Fi fw 1.01.17 vs 1.02.06 on the others) |
| bulbs (one colour per bulb at n = count) | 96 (93-95 hidden) | 108 (6-row zigzag) | - |
| frame with n > bulbs | ignored, previous frame stays | same | - |
| frame rate | 10-25 fps smooth, 30 stutters | same | 30 fps smooth (late Nov 2026, as "Tip") |
| realtime timeout | none seen in 45 s without frames | - | - |
| white diode | not reachable: 4-byte frames are read as RGB triplets, so realtime is RGB only | same | - |

Update (late Nov 2026): the H705E, named **Tip** (Wi-Fi fw 1.01.17), now answers LAN
commands: razer works, frames of up to 108 colours (bigger ones are ignored), smooth at
30 fps; gradient flag 01 blends, 00 gives hard halves. Landmarks: 0 "Left (South) corner
bottom row", 6 "Right (North) corner 2nd row", 7 "Right corner 2nd row", 10 "Left corner
2nd row", 11 "Tip". The Peak (108): 0 first bulb, 26 North bottom corner, 49 2nd row south
corner, 69 3rd row North corner, 85 4th row south corner, 97 5th row North corner, 107 6th
row south corner. So the Tip continues the Peak's zigzag: row 7 = 0-6 (south to north),
row 8 = 7-10 (north to south), 11 = the apex; 12 and up are hidden. "6 = 2nd row" is read
as the north end of row 7 (see FOURTH_RUN.md, *The top of the Peak*, to change it).
Not yet checked on the box: realtime frames go out with the gradient flag 00 and one colour
per bulb; confirm the Tip shows each bulb's own colour that way (the star on bulb 11 in
*Christmas tree*), otherwise give it a per-box gradient flag.

## The fourth run (the H705E)

More → *Fourth run* in the app (details in [FOURTH_RUN.md](FOURTH_RUN.md)): it lists the
H705E, checks it in one tap, and adds it as a run without touching Eaves, Peak, Accent or
their zones. For the Tip pick **Top of the Peak (completes the gable)**: it then completes the
gable's triangle in every Peak preset, picture, word and tree (details in FOURTH_RUN.md).
`layouts/house.json` has no Tip entry on purpose: tonight's frames stay exactly the same
until you add it in the app (the with-Tip frames are checked in tests/test_r13_tip.py). If it never answers on the LAN, paste a Govee API key there and add it with
*Govee cloud (slow)*. Nothing changes for the show until you add it.

## Pink reds, a pink-and-cyan Broncos game: colour order

Nov 2026, watching the real lights: "a lot of your reds are pink; Broncos came out cyan and
pink instead of blue and orange". The Broncos preset is #ff4a00 orange and #2050ff blue;
orange -> pink and blue -> cyan is exactly what a box that swaps green and blue (R-B-G)
makes of them. Diagnostics earlier only showed that Peak and Accent take RGB frames, not
RGBW ("red/green/blue/off pattern: misparsed, RGB only"); not which byte is which. Whether
it is every box or only some (the Tip H705E is new; the H805As may differ) is what the test
finds out:

* More → *Match the runs* → **Colours look wrong?**: two questions per run from the street
  (what colour is it?), then **Fix it and show me** shows orange/blue stripes with
  **Before / After**. Saved per box as `"color_order"`; nothing else changes. Also a small
  picker per run under *Colour order of each run*. Reset in Match the runs leaves it alone.
* Palettes (More → *Palettes*) and a preset's colours (Create) can be edited, but don't
  start there: pink reds everywhere are the colour order or the bulbs' strong blue
  ("A bit warmer" on that run), not the palettes.
* Not yet known: whether the Govee app's own colour command (colorwc, used only in
  diagnostics here) is affected the same way on these boxes; the app applies the same order
  to it. If the Govee app shows correct colours but our test needs R-B-G, that's the
  realtime (razer) path only, which is what the show uses anyway.
* Don't pre-set R-B-G on any box from the report alone. The old RGBW probe answer for Peak
  and Accent ("red/green/blue/off pattern") would, if read literally, mean those two
  H805As are normal R-G-B and the pink/cyan comes from another box (the Tip H705E?); that
  answer was a preset button, so it is weak evidence. The test decides per run.
* Colour nudges made in Match the runs before the fix were set on the mixed-up colours;
  the test flags such runs so they can be checked (or reset) in Match the runs.

## Tip lit only in some looks

"Not all the effects are using the tip box but some are": on the pushed version the Tip was
added as **Somewhere else** copying the Peak. That way it only borrows the Peak's colours in
presets that leave it dark, and whole-house effects light it as a straight line at the
bottom of the house (so it looks unrelated to the gable). The Fourth run card now shows
**Make it the top of the Peak** on such a box: one tap moves it to *Top of the Peak* (same
bulb count, name and colour order; 12 visible bulbs in rows 7, 4, 1; *Change* to adjust).
After that every built-in preset that lights the Peak lights the Tip too
(tests/test_r13_tip_presets.py checks all of them; none leaves it dark), and it is part of
*Zigzag top half*, *Whole front gable* and *Whole front*.

## After a repair: Bulb check

More → *Bulb check* in the app (details in [BULB_CHECK.md](BULB_CHECK.md)): walk each run
ten bulbs at a time from the yard, then one at a time, and tap *This one is dark or wrong*;
a red/green/blue/white colour test shows bulbs with a bad colour. Marked bulbs stay dark and
the chases, words and the sleigh run straight past them. Sections you re-hung can be marked,
gap-checked and re-mapped with the camera on their own. The check gives the house back by
itself after 4 minutes without a tap, and always before a scheduled show (so a check at
5:55 pm on Thanksgiving can't hold up the 6 pm show); it can't be started while a show
plays. Nothing is marked until you mark it. Marking a bulb shifts the later bulbs one step,
so tonight's show would look very slightly different: mark bulbs after Thanksgiving night.

## Speed is each look's own (Dec 2026)

Your words: "Speed should be per effect not a global setting". The Speed knob on Play →
Now playing is now **Speed of this look**: it shows and changes the speed of the look on the
lights, and a saved look remembers it ("Remembered for this look only."). Slow down *Comets*
and switch to *Fireworks*: Fireworks plays at its own speed (1× until you change it), and
*Comets* is slow again the next time it comes on, from a tap, a playlist, a show, the
schedule, the calendar or Tonight. **Reset** (shown only when it isn't 1×) puts it back to 1×.

* Where it lives: `user_presets/_meta.json`, next to the favourites; preset files are not
  touched. Deleting one of your own presets forgets its speed.
* Playlists and shows play each look at that look's speed. *Evolve* plays every variation
  at the speed of the preset it started from.
* An unsaved look in Create starts at 1× and keeps the speed you give it while you edit;
  *Save* / *Save as new* carries that speed to the saved preset. Editing a saved preset in
  Create uses (and sets) that preset's speed.
* Things the app makes up on the spot (countdowns, scoreboards, celebrations, the dusk sky,
  the camera pattern) play at 1×; the knob still works on them but isn't remembered. When
  one ends, the look it interrupted comes back at its own speed.
* In a crossfade the look going out keeps its speed until it has faded; the one coming in
  starts at its own (motion never jumps: only the rate changes).
* **After the update the old app-wide speed is back to 1×.** It is not copied to every
  look: set the speed on the looks you want faster or slower.
* Each layer's own *speed* slider in Create is separate and unchanged; brightness, hue and
  tempo are still for everything.
## Making your own looks: nothing is lost by surprise (Dec 2026)

The effect creator audit found ways to lose work in Create; they are fixed:

* Dragging a slider now moves the house while your finger moves (before, nothing was sent
  until you stopped). A single tap reached the lights in about 25-35 ms when tested on
  this computer with stand-in lights; your Wi-Fi adds a little.
* **• unsaved** next to the name means you have changes. *Start over* (was *New*), *Open…*
  and *Edit* ask first. *Discard* still leaves the old scene one **Undo** away.
* Play something on Play, then come back to Create: it shows what's playing. If you had
  unsaved changes it asks instead (*Edit that* / *Put my scene back on*), so your first
  nudge never puts the old scene back. The same check runs when you unlock the phone with
  Create open, after the schedule or a playlist moved the house on.
* *Edit* on the now-playing card goes straight to Create when the house is already
  playing the scene you're editing (it no longer asks about your own changes).
* *Delete preset* keeps the scene open, marked unsaved, and **Undo** after a delete gives
  it back still unsaved (it no longer pretends it's saved under the deleted name).
* *Start over* shows the blank scene on the phone's drawing straight away; the house only
  shows it when it's live.
* *Save as new* with a name you already used asks before replacing (it used to overwrite
  silently). Your own copy of a built-in is *Save as my version*; *Restore the original*
  removes it. Your presets live in `user_presets/`; the built-ins in `presets/` are never
  written.

## Make the house dance to a song (Dec 2026)

Your words: "different parts of the house react to bass, strings, vocal... However the pros
do it." Concert lighting gives every light its own instrument, and now the house does too:

* **The Accent** (facing down) pulses with the **bass and kick drum**.
* **The Eaves** (facing the street) glow with the **singing**, in the colour of the song's key.
* **The Peak** fills its zigzag rows from the bottom with the **strings, pads and keys**.
* **The Tip** sparkles on the **hi-hats**.
* When the song goes quiet the house hushes, and every **drop** flashes the whole house white.

Everything is on **Play → Music**, in three steps.

**1 · Give it music** (one of three buttons):

* **🎵 Play a song** (best, exactly in time). On the PC or the phone, pick an MP3, M4A or
  WAV. The app studies it once (a bar fills up: a few seconds on the PC, 10-20 seconds on the
  phone): the beats, kicks, snares and hi-hats, where someone sings, the chords, the quiet
  parts and the drops. The study goes to the lights computer, and so does the song's sound
  (for the radio station, below; a bar shows it going up). Press
  **▶ Play**: the song plays from that device and the house knows every beat before it
  comes. Pause holds the house still for up to a minute; after that the look plays again
  (press Play and the lights follow the song again). Seeking jumps the lights with it.
  Picking the same file again later skips the study. Songs up to 17 minutes long fit.
  * Keep the screen on while it plays. If the phone locks, the music may keep going but the
    lights stop following within 2 seconds. **For a long show, play the songs on the PC.**
  * **Songs already studied** lists them; **Forget** removes a study and its sound from the
    lights computer (it asks first; your song file is never touched).
* **🖥 Listen to this PC** (only shows on the computer, in Chrome or Edge). For Spotify,
  YouTube or anything else playing on the PC. Chrome asks what to share: pick **Entire
  screen** and tick **Share system audio** at the bottom (or pick the music's tab and tick
  **Share tab audio**). Only the sound is used; nothing of the screen is kept or sent. If you
  forget the tick, the app says so.
* **🎤 Listen** (the phone's microphone, near the speakers). Works with any music, a band or a
  party. It hears the room, so it's a touch less exact than a song file; once the drums are
  steady the lights flash on the beat itself rather than when the microphone hears it.
  * **🎤 Listen with** appears when the device has more than one input (after the first
    Listen, once the browser has asked for the microphone): on the PC, pick **Line In** to
    follow a radio plugged into the computer, or a USB microphone. The choice is remembered;
    if that input is unplugged, Listen uses the usual microphone and says so.
  * Following a public radio station? Plug a real radio into the PC's line-in. Don't use the
    station's web stream: it runs 5–30 seconds behind the broadcast, so the lights would be
    late.

**2 · Pick a look:** *Concert: whole band* (the set-up above), *Concert: bass drop*, *Concert:
vocals out front*, *Concert: strings and sparkle*, *Spectrum on the eaves* or *Dance party
pro*. The one playing is lit up. If you start a song or Listen while a look that ignores
music is on, the card says so and offers **▶ Concert: whole band** in one tap. More are under the Music filter in Play (*Music pulse*,
*Party beat*...).

**3 · Fine-tune** (only if you want to):

* **🎛 Music map** changes who plays what. Tap a part of the house (on the picture or the
  buttons under it), then choose what it **listens to** (Bass & kick, Vocals, Strings & pads,
  Hi-hats, Snare, Brightness, Loudness, Spectrum), how it **moves** (Glow, Pulse, Fill up,
  Sparkle, Chase, Spectrum bars) and its **colours**, or tick *Colour follows the song's key*.
  The house changes as you tap; the bar under each part shows what it hears right now.
  **Save** keeps it; closing without saving puts back what you had; **Reset to default** (tap
  twice) goes back to the list above.
* **⏱ Lights early / late** if the flashes come before or after the beat you hear. Start the
  music, then **Tap along**: tap the big button exactly with the beat 8 times (listen, don't
  watch the lights) and it sets itself; doing it again gives the same answer. Songs from the
  app, the PC's sound and the phone's microphone each have their own setting (Bluetooth
  speakers make the sound about a fifth of a second late; this fixes that). You can also
  slide them by hand: lights after the beat → slide right.

Good to know:
* **An iPhone can't share the sound it is playing** with a web page (Apple doesn't allow
  it), so there's no "Listen to this phone": on the iPhone use 🎵 Play a song or 🎤 Listen.
* Without music, these looks dance to a made-up song on the tempo, so they still look right
  in the previews and with the phone locked.
* The Accent flashes on the **kick drum**, not on bass notes or guitar: a bass line or a low
  guitar chord on its own doesn't flash it (the very first note out of silence sometimes
  does). Big booming kicks (808s) count.
* Slow songs: a groove at 75 BPM with the snare on 3 stays 75, it isn't doubled to 150.
* Between two songs, the silence and the next song starting don't flash the house as a drop.
* If the Music map says a phone's Lights page is **out of date**, close the Lights page on
  that phone and open it again: until then singing and strings stay dark on the house (that
  old page only sends loudness and bass).
* Your songs' studies are kept in `user_songs` next to the app (never uploaded anywhere); one
  is only deleted when you tap Forget.
* The microphone needs the secure (https) address from REMOTE.md on a phone.

## Your own radio station (Dec 2026)

Your words: "a real self hosted radio station with a preset playlist and a sign in the yard
with the channel". The PC plays the songs out of its headphone socket into a small FM
transmitter; cars in the street tune to your channel and the house moves exactly with
the music (the lights follow the PC's own sound card, sample by sample). The set-up,
what to buy and the curb test are in `docs/FM_STATION.md` (also on the phone from the
Radio station card).

What the PC does on its own:

* **Its songs.** Each song you add in Play → Music is studied as before, and now its sound
  is kept on the PC as well (in `user_songs`, never sent anywhere else): the PC can't
  play a song it doesn't have. A song added before this shows **Add the audio**: pick the
  same file again.
* **On air** from sunset (or between two times you choose), on the days you tick. When it
  starts, the house switches to the station's look (Concert: whole band unless you pick
  another) and the playlist starts. At the end time the song playing finishes, then the
  house goes back to what your normal schedule says (warm white till 11, say). If the PC
  was asleep through the end time, it fades the music out within 10 seconds instead.
* **Stop** keeps the station off for the rest of that evening, even if the PC restarts
  (Windows Update, start.bat again); **Play** starts it again. A playlist that finished (Loop
  off) stays finished that evening too. A show that was playing when the PC restarted starts
  again.
* **Started by hand** (▶ outside the on-air time, or On air: Off): it ends by itself when your
  normal schedule turns the lights off, or after 3 hours at the latest, so a test at 10:30 pm
  never plays all night. The card says until when.
* A song whose sound is missing is skipped (the card says which one). If the sound stops
  (another program grabbed the sound card, a cable pulled), it tries once more from the same
  place, then pauses and says why: tap Play to carry on. The same if the sound card stops
  without a word (a USB sound card unplugged, the PC waking from sleep): after 3 seconds
  without the music moving. At the end time it goes off air whatever the sound card says.
* No sound output on the PC: the card says "No sound output found on this computer" (and
  "On air (no sound)" while it plays); the lights still follow the playlist, silently. Plug
  one in and the message goes within a few seconds.
* Windows: turn off the system sounds (Settings → System → Sound → More sound settings →
  Sounds: *No Sounds*) so a ding never goes out on the radio.

On the phone (the guide opens from **Play → 📻 Radio station → 📖 Setup guide**):

* **Play → 📻 Radio station** card: what's on air ("On air: Jingle Bell Rock, 1:23 of
  2:45", "Off air until sunset (4:52 pm)"), ⏮ ▶/⏸ ⏭ ■, and **Open the radio station**.
* The sheet: Now playing / Next, Volume, **the playlist** (+ Add a studied song, 🎵 Add a new
  song file, ↑ ↓ to reorder, ▶ play now, ✕ take off the list after a confirm; the song
  stays), Shuffle, Loop, Quiet between songs, **On air** (Off / From sunset until 10:00 pm /
  Between two times, and days), **Your station: 88.1 FM** (it warns about a number car radios
  can't tune, like 88.0), Lights early / late for the station (±400 ms, like Music's), Sound
  comes out of (if the PC has several; two that Windows names alike show as "… (2)"), Look
  while on air.
* Songs over 11 minutes can't go on the radio (the PC keeps up to 120 MB of sound a song):
  🎵 Add a new song file says so and leaves them off the playlist.
* **Add the audio**: songs studied before the station existed have no sound on the PC; tap
  it and pick the same file again. The station skips songs without sound.
* **🪧 Print the yard sign**: "Tune to 88.1 FM", the hours, and the visitor QR code. From
  sunset with no location set, the sign says 5:00 pm (when the station really starts).
* The visitor page (QR code) shows the frequency big while on air, and **🎧 Listen on your
  phone instead** for people walking past (it keeps in time with the lights; it uses about
  10 MB of data a minute, so the radio stays the main way).
* Windows: volume ~80 %, **system sounds off** (or dings go on air).
* Licensing: playing copyrighted songs over the air is technically a public performance
  (the guide says more).

## Make your own look in 5 steps

Everything here is on your phone, in **Create**. Tap **Go live** (top right) first if you want
to watch it on the house from the street; until then only the drawing on the phone changes.

1. **Start.** Open **Create**. With nothing playing it opens on **Make your own look**: tap a
   look that's close to what you want (the search box finds "Broncos", "snow", "warm"…), or
   **🎲 Surprise me**, or **Blank**. When something is already playing, Create opens on it;
   **Open…** shows the same cards (your own under **Mine**, newest first).
2. **Pick the effect.** On the layer, tap **Change ›**. **Start here** holds the plain ones
   (Solid colour, Candlelight, Gradient drift, Twinkle, Glitter…), or type in the search box
   (a mood, "snow", "Christmas", "Broncos"…). The one the layer has now is marked *now*.
   A tap *tries* an effect; **Use this** or **Done** keeps it. **Keep …**, or tapping outside
   the sheet, puts back what you had. Trying effects never fills up Undo: only the one you keep
   is a step.
3. **Colours.** Under **Palette** tap a set (Warm white, Gold, …) or **Own colours** and set
   each colour yourself.
4. **Add a second layer** with **+ Layer** for something on top, then **Change ›** to pick it.
   On **Mix**, **Where** puts it on one part of the house (Peak, Eaves, Accent…).
5. **Save.** Tap the name at the top (or **Save**), name it, **Save as new**. It is now on
   Play under **Mine**. **Add to playlist…** in the same sheet (or **+ Playlist** on Play
   while it plays) puts it in a playlist, or a new one you name there.

Three looks to try:

* **Warm white with gold glints:** Blank → **Solid colour** → **Use this** → palette **Warm white**. **+ Layer**
  → **Glitter** → **Use this** → palette **Gold** → on **Mix** set the blend to **Add** so the glints sit on top.
* **Broncos colours with a different Peak:** start from **Broncos game day** (search "broncos"),
  or Blank → **Gradient drift** → **Use this** with orange and navy as Own colours. **+ Layer** → **Twinkle** → **Use this** in
  orange → on **Mix**, **Where: Peak** and blend **Normal** so the Peak shows only that layer.
* **Tweak a built-in:** ✎ on any card on Play (or a long press) opens it here. Change what you
  like and **Save as new**, so the original stays as it was.

The effect list says "shows a slice here" on the big scenes (fireworks, the sleigh tour…) when
the layer plays on one part only: they are made for the whole house, so they still run, but
you see just the slice that falls on that part.

Adding a look to a playlist saves only that: other changes you have made in Shows and not
saved stay unsaved. A look that is already in the playlist isn't added twice.
## Making your own look (Create)

Everything is on the Create tab; the bar at the top (Undo, Showing on, Save) never scrolls
away. Set **Showing on** to **The house** to tune from the street, **This phone** to try
things without the neighbours seeing. *This phone* turns the house off (it says "house
off"), and if a show, touchdown or playlist is on it asks before ending it.

1. **Warm white with gold glints:** Change › Solid colour (or keep Gradient drift) and pick
   *Warm white* under Colours. **+ Layer → Sparkle on top**, then pick *Gold* for its
   colours. More or fewer glints: **More sparkle**, or *How it looks* on the sparkle layer.
2. **Broncos with a different Peak:** Colours → **Teams** → *Broncos* (your Game day team
   comes first). **+ Layer → A different look on part of the house**, tap the Peak on the
   drawing (once for the top half, again for the whole Peak and Tip), then Change › to,
   say, Twinkle. It covers the Broncos colours only there.
3. **Tweak a built-in:** Open… a preset, then **Calmer / Livelier / Brighter / Dimmer /
   New colours** until it is right, and Save (Undo goes back a step at a time).

Stuck? **Surprise me…** with *Colours* kept gives new looks in your colours. The chip by the name
(**Load: light / OK / heavy**) says how hard the look works the computer; heavy looks can
stutter.

## Building your own looks without the house stuttering (Dec 2026)

From the effect creator audit: opening Create's effect list (80 moving previews) or the
Mix tab made the house drop to 14-17 frames a second with pauses up to 185 ms, because the
previews were drawn by the same program that drives the lights. Now:

* **The house keeps its pace.** The previews are drawn by a helper program on another core
  of the computer. Measured with a six-layer look (three FX each) on the house, on a phone
  slowed four times: 20 fps with no pause over about 60 ms while the list and the Mix tab load
  (before: 14-17 fps, pauses up to 185 ms).
* **Only what you can see is drawn**, the top of the list first; scroll and the next ones
  come in. Closing the list stops the rest of its previews (before, about 50 more kept
  coming for a minute); previews on the page behind it still finish.
  A second open is instant (the phone keeps up to 150 previews).
* **The app opens faster.** First open: about 180 kB instead of 860 kB; opening it again:
  about 15 kB (the phone keeps the page and asks "anything new?"). On slow mobile data
  Create is ready in about 1 s instead of 4 s, already knowing what is playing. The QR-code maker for the visitor sign
  loads only when it is needed.
* **The live picture at the top** follows the lights at 20 frames a second (was 12).
* **The automatic frame-rate step-down** (20 → 15 → 12 fps on a slow computer) now counts
  only drawing time, so waiting while the app answers your phone no longer counts against
  the look. If frames keep going out late anyway (the whole computer is busy), it still
  steps down.
* **How heavy is my look?** The editor is told how long one frame of your look takes to
  draw, in milliseconds, next to the 50 ms it has (shown in Create once the editing screen
  uses it; while a change is still being timed it is marked as the last look's number). `tools/bench.py --scene user_presets/<your look>.json` times a saved look,
  `--effects` every effect and FX.

## Make the house build up over time (Dec 2026)

A look can now unfold: the eaves first, then a light running to the Peak, then the Peak
coming in. Everything is in **Create**, on each layer's **When it plays** part.

**The Peak fades in over 10 seconds** (6 taps): **+ Layer** → **A different look on part of
the house** → tap the Peak on the drawing (once for the top half, again for the whole Peak and
Tip) → under **When it plays**, **Comes in over: 10 s** → **▶ Watch from the start**.

**Build it up, one part after another:**

1. Start from a quiet base (say **Gradient drift** on the whole house, or Warm white).
2. **+ Layer → Something else… → Path** (*Along the lights*). Under **The route**, tap the parts
   in the order the light should go: the North wall, then the Eaves, then the Peak. Tap a part
   again for more of the house there; a wrong step comes off with its ✕. **Time to get there**
   sets how long it takes; **When it gets there** flashes the last part or fills the route.
3. **+ Layer → A different look on part of the house**, tap the Peak, pick its look. Under
   **When it plays**, **Starts: When Path arrives**, and **Comes in over: 5 s**. The Peak now
   waits for the light to reach it.
4. More layers can start later still: **Starts: 30 s**, or when another layer is in.
5. **▶ Watch from the start** to see it from the beginning on the house. Changing anything
   else keeps the timeline running where it is, so you can tune the end without waiting.
6. **The whole look repeats: 1 min** (or 30 s, 2 min, 5 min) to play it again and again.
   Without it, it builds once and stays.

The **Timeline** strip above the layers shows when each layer plays (each row: the effect,
then the layer's number and part); drag a bar to start it earlier or later. The yellow line is
where the house is now. Opening a saved look in Create starts its timeline from 0. If a layer
starts after **The whole look repeats** goes back to the start, When it plays says it never
shows.

**Pulse with the music:** next to **How strong** (in *Advanced*), **∿ Make it move by itself
or with the music** → **Beat**. To try it without music, **♪ Pretend music** in the Music card
(under Quick changes) plays a made-up 120 bpm song for the lights to follow; the meter shows
loudness, bass and the beat. It stops after 10 minutes, or as soon as the phone listens
(**🎤 Listen**), and then your own tempo comes back.

**In a show:** each cue can **Play on** one part only (Shows → Shows → the cue → *Plays on*):
the rest of the house keeps what was on. **▶ From here** plays the show from that cue, handy
for checking the end of a show without sitting through it.

Good to know: the times are real seconds, whatever the look's speed. The previews in the
effect list start at 0, so a layer that starts later looks dark there. Older copies of the
program ignore **When it plays** (they play every layer all the time) and don't know Path.

## Strobe: settings and the safety limit (Dec 2026)

**Strobe** is in Create's effect list under *Sparkle & glitter* (search "strobe"). Its settings,
under **How it looks** (the less used ones under *More settings*):

* **Flashes per second** (0.2 to 25) and **Timing**: *free running*, *to the beat* (with
  **Flashes per beat**: 1/4 to 4), *on kicks*, *on snares* or *on drops* (a burst when the music
  drops). Without music, the beat, kick and snare settings keep time with the tempo.
* **Flash length set as** a *share of the gap* (**On time**) or in *milliseconds*. A flash is
  never shorter than one frame (50 ms at 20 fps).
* **Flash colours** (under What it is) and **Flash colour changes**: one colour, cycle the list,
  random from the list, rainbow. **Background colour** and **Background level** between flashes.
* **Intensity** (how bright the peak is), **Attack** (0 snaps on, higher fades in) and
  **Afterglow** (0 snaps off, higher fades out like an old flash bulb).
* **Where it flashes**: whole house, parts in turn, odd and even bulbs, random bulbs (with
  *how many*), chase along the lights (with *bulbs per step*), sections in turn.
* **Burst**: so many flashes, then a **pause**. **Randomness (timing)** makes the gaps uneven.

The house can show at most half its frame rate (10 flashes a second at 20 fps, 6 at 12 fps):
anything faster would only blur into a slow, ragged flicker, so the strobe stops there.

**Safe strobe** is on for every strobe unless you switch it off for that layer: no more than
**3 flashes a second**, the usual guideline for photosensitive epilepsy (it counts every strobe
layer in the look together, and saturated red flashes the same way). Slow changes of
brightness, a soft attack or a long afterglow, are not limited. Synced to fast music it skips
flashes rather than going over; *to the beat* drops to fewer flashes a beat when the tempo
would take it over. It holds the light, not only the flashes: when a setting moves by itself
(Intensity, Background level, On time, How strong…), each flash keeps the brightness it
started with and the background and strength change only slowly, so nothing on the layer
flickers faster than 3 a second either. Extras on a Strobe layer (the older Strobe extra, an
Adjust on a fast wave) are held the same way.

When a change lets the strobe go faster than that (Flashes per second over 3, two or more
flashes a beat, kicks or snares, randomness, or a brightness setting made to move by itself
faster than 3 times a second), a sheet explains the risk: how fast, how hard each flash hits
(Intensity, against the background; red flashes are the worst), seizures, migraines, dazzled
drivers and neighbours, since the house can be seen from the street.
**Keep it safe (3 a second)** brings the setting back (closing the sheet any other way does
the same); **Let it go faster, Intensity down to 40%** (for a strong flash) allows it with
softer flashes; **I understand — let it go faster** allows it for that layer as it is, and a
saved look remembers it. The override lifts both limits: the speed and the held brightness. While a fast strobe is playing, a
yellow bar at the top of every screen says so, with one-tap **Make it safe** (everything on the
house: the look, a show cue on one part, a look fading out; a saved look keeps its own setting
until you change it in Create). The bar follows the real tempo, the Tempo slider's or the
music's.

The limit is enforced on the PC while the frames are drawn, so it holds for a look sent any
way. The visitor page and the celebrations always play a look with Safe strobe on, and the
pad's Strobe keeps its own limits (a 3 s burst on a tap, 2.5 a second when held). The older
**Strobe** extra (FX) on a layer other than a Strobe is not limited by Safe strobe: keep it slow.

Presets: **Slow white strobe**, **Beat party strobe** (to the beat; two flashes a beat on
slow songs, one on faster ones) and **Colour burst strobe** (four rainbow flashes, a pause).

## Project diary

* Phase 1: diagnostics (`python -m goveelights diag`): discovery, bulb counts, walker and
  landmarks, frame rate, realtime timeout, white diode.
* Phase 2: effects engine (virtual strip, geometry, effects, scenes, output).
* Phase 3: the creator app, playlists, scheduler; then shows, the visitor page, beat
  sync, camera mapping, the holiday calendar and the Tonight checklist.
* Showpieces (Nov 2026): the zigzag as a picture (turkey fan, harvest sunset, peppermint /
  orange-and-blue sunbursts), a falling star across all runs, the sleigh's grand tour via
  the Accent, candlelight; shows *Thanksgiving tonight*, *Christmas on the roofline* and
  *Broncos touchdown*. Re-tap "Use the holiday calendar" once to get the first two at the
  top of the hour; they follow Thanksgiving's date by themselves in later years.
  The Tonight card says so ("The holiday calendar has an update") until you do.
  Thanksgiving night 2026 step by step: [TONIGHT.md](TONIGHT.md).
  A fourth run joins the whole-house looks once it has a bulb count.
* Peak pictures (Dec 2026): eight little December pictures on the zigzag, each with its
  own trim on the eaves and porch: wreath, snowman, gingerbread house, a present that
  opens, a winter star, a swinging ornament, Rudolph and JOY. Presets *Peak picture: …*,
  the show *Peak pictures* (about 4 minutes), and a few of them in the Christmas, Advent
  and Christmas Day rotations from 27 November (Thanksgiving is unchanged). After the
  update the Tonight card says "The holiday calendar has an update" once more: tap it
  to add the pictures to the rotations.
* Output quality (Dec 2026): More → **Output health** (frame timing for the house, one
  line per box, **Copy diagnostics report** with IPs/MACs cut short) and, in Match the
  runs, **Make it look its best**: five steps from the street (colours, brightness, white,
  soft colours, dim end). The Eaves point at the street and the Accent points down, so
  expect step 2 to bring the Eaves down a little. Frames now leave on the beat (every
  50.0 ms ±0.1 ms on a desktop) and this computer sends each frame to all four boxes
  within ~0.1 ms (Wi-Fi adds its own delay on top). A box's status-check misses count
  for 10 minutes only, and "refuses our frames" clears as soon as frames go out again,
  so a red dot means something is wrong now. The dim floor tops out at 16 of 255.
* Pictures retired (Dec 2026). Your words: "I don't think we have enough pixels on the
  peak for the pictures or text. Leave the text, but instead of images, focus on making
  the lights cool in other ways." So every preset that draws an object on the zigzag
  (the trees, the Peak picture set, the pumpkin, the haunted house, the Fourth of July
  flag, the hearts, the Easter eggs, the turkey, the gift wrap, the harvest sunset's sun,
  the three candles of thanks and the advent calendar's doors: 24 in all) is out of the
  built-in shows and the holiday calendar, and sits in a folded *Old pictures* section at
  the bottom of Play. Nothing is deleted: they still play and edit, and your own
  playlists, shows and schedule keep playing them. The words (MERRY CHRISTMAS, GIVE
  THANKS, JOY, the ball drop, the scoreboard) stay; JOY's tag is now *Peak words*.
  Two looks were changed rather than retired: *Christmas gradient + twinkle* no longer
  paints the Peak as a green tree with a star (the moving candy stripes now run over the
  gable too), and the *Sleigh grand tour* no longer draws a moon and a sleigh on the gable:
  a curtain of white, red and gold light sweeps across the gable right under the sleigh as
  it flies the roofline, and leaves a glittering wake.
  **The looks in the pictures' old places are stand-ins**, existing presets put there
  until the new coordinated whole-house effects are ready; they are not the new
  direction. The slots to replace next: the closers of *Christmas Eve spectacular* and
  *Christmas on the roofline* (glitter for now), the candy-cane chase in *Santa's coming*
  and in the spectacular, the Thanksgiving show's opener (falling embers) and its golden
  shimmer, Valentine's week (the heartbeat from the apex and the mirrored comets), Easter
  week (the mirrored comets and the apex ripples), *Spring garden* in general (its green
  Peak reads as a decorated tree; it is no longer in the calendar) and the Halloween
  sequins. Slow looks are kept to one rotation each so the frame rate holds: the falling
  embers play at Thanksgiving only, and the northern lights are out of the Winter rotation.
  The show *Peak pictures* is kept (under *Old pictures* in Shows) so a showtime that
  names it still plays. The Tonight card says "The holiday calendar has an update": tap it
  to swap the pictures out of the calendar's rotations.
* Dec 2026: every colour an effect draws is a setting. Effects that drew a colour built in
  (flashes, golds, glints, embers, the gallery's warm whites, the rainbow's six colours)
  now list it under **Colours** at the end of their settings in Create, so a look that is
  nearly right can get a colour tweak. Untouched, every effect and every built-in preset
  draws exactly what it did before (checked frame by frame). A palette leaves these colours
  alone. A colour you changed shows a **Back to original colour** button under it. Not
  changed: the dusk sky's 24 sky colours, the gift-wrap's built-in palettes, the presents'
  ribbon glints, the chimes' white apex flash (it follows the first of the chimes' own
  colours) and the old Peak pictures.
* Dec 2026, "make the night time dimming a slider instead of hard code, and give me the
  ability to edit individual colors in your effects": Shows → Schedule now has two sliders
  for late-night dimming (How dim, Fade over; the fade used to be fixed at 30 minutes) and
  **Try it now for 10 seconds**. Play has a 🎨 on every card and **🎨 Colours** in Now
  playing: one sheet with every colour in the look; change one and the house shows it at
  once (when it is showing that look). **Save as my version** keeps the look's name and
  place (your copy in `user_presets/`), **Put the original back** returns the built-in.
  Your version replaces the built-in completely: if the built-in is improved in a later
  update, you won't see that until you put the original back. Changes reach the house
  inside a playlist or rotation too (until it moves on), and **Save as new look** asks
  before replacing a look you already have with the same name.
  Colours that are still written inside an effect (not a setting) don't show in the sheet
  until the effect gives them a setting.
* Open-source prep: neutral defaults for new installs with the one-time migration above,
  target aliases, first-run setup, example layout, docs and `tools/export_public.py`.

## Publishing a public copy

```sh
python3 tools/export_public.py /tmp/public-export --force
```

It needs `tools/private_denylist.txt` (gitignored, local only; it stops without one unless
you pass `--no-denylist`) and fails if any private detail is left. Built in, with or
without the denylist: the earlier default location (from `legacy_defaults.py`), fragments
of the device ids in `layouts/house.json`, the home subnet and session links. Then create a NEW repository from the export (single commit); never push
this repository's history.

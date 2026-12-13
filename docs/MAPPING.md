# Mapping the house

Effects need to know where every bulb is: a sweep should cross the gable, snow should fall
off the eaves, a picture should sit on the zigzag. There are two ways to tell the app, and
they work together:

* **Map the bulbs with your camera** (More): film the house from the street for 30
  seconds and the phone finds every bulb. Best when you can see the whole house at once.
* **Map from the street (no camera)** (More): for when a tree, a car or the neighbour's
  hedge is in the way. You stand in the street, light one bulb at a time, and tell the app
  which corner it's on. A tape measure and a daytime photo help, but neither is required.

Anything the camera already saw stays as the camera saw it. The street map fills in the rest.

## Find the corners

The card lists the corners the house drawing has, run by run: *Front gable: the top*,
*Porch: left (south) end*, *Zigzag: top row, left end* and so on. On a house without names
in its layout file they're named by shape: *top of a peak near bulb 76*, *corner near bulb
61*, *far end*.

1. Tap **Find corners on Eaves** (or whichever run). One bulb on that run lights bright white (the
   bulbs either side glow dim, so you can see which way the run goes). The rest of the
   house goes dark.
2. Move the bright bulb with **−10**, **−1**, **+1**, **+10**, or tap **Jump to the next
   corner's guess**. Bulb 1 is the one next to the box.
3. When the bright bulb sits on a corner, tap that corner's name. It turns green on the
   lights and in the list, and the app jumps to its guess for the next corner.
4. Tap **Done: give the house back** when you're finished. Your marks are kept, so you can
   do one run tonight and the next one tomorrow.

Marked the wrong bulb? Light the right one and tap the corner again, or tap **Clear this
mark**. Know the number already (from the bulb check, say)? **Type a bulb number**.

You don't need every corner. Two marks on a straight stretch pin it down; the bulbs in
between are spaced evenly along it. The first and last bulbs you can see on a run are
known already, so one mark is enough to fix the stretch from either end to it. Start with
the corners you can see best. Corners you haven't marked follow the marks either side of
them, less and less towards the ends.

If your marks put more bulbs on a run than its drawing has (say the north wall has two
extra), the stretch after your last mark gets squeezed to make room, and the card says so.
The usual reason is bulbs set as hidden at the end of the run that really are on the
house: check them with the bulb check.

If the marker lands on a bulb you marked broken in the bulb check, that bulb stays dark
and its two neighbours glow orange either side of it, so you still know where you are.
Broken bulbs are counted like any other.

Finding corners takes over the lights like the bulb check does: it stops on its own after
4 minutes without a tap, and always before a scheduled show.

## Tape measurements (optional)

Corners tell the app how many bulbs each stretch has. They don't tell it how tall a gable
is: a gable with 24 bulbs could be steep and narrow or low and wide. A few numbers from a
tape measure settle that. Tap **Tape measurements** and fill in what you have:

* the bulb spacing (centre to centre, e.g. *10 in*),
* a gable's width (foot to foot) and height (feet to the top),
* wall and eave lengths, the porch, the garage,
* the zigzag's height and width.

Type lengths the way you'd say them: `12'`, `12 ft 6 in`, `12' 6"`, `150 in`, `3.8 m`.
Blank boxes are skipped. The zigzag's height and width also set how far apart its rows
are, which is how tall words on the zigzag are drawn. Its rows keep the proportions they
have in the drawing; the tape only squashes or stretches them as a whole.

The bulbs hang at one spacing all along a run, so on a run you've taped every stretch has
to be its bulbs times that spacing. When the tape can't add up with the bulbs the drawing
puts there (12 bulbs at 10 inches can't reach the top of a gable 20 feet wide and 6 feet
tall), the card says which stretch, about how many bulbs the tape makes it, and asks you
to mark its corners: usually the corner is a bulb or two away from where the drawing has
it.

## Tap a photo (optional)

A daytime photo of the house from the street can stand in for a tape measure where you
can't reach. Tap **Tap a photo**, **Choose a photo**, then for each tap pick which bulb
you're tapping (*What will you tap?*) and tap it on the photo. Tap five or more, spread
across the photo, with corners at different heights (a gable's feet and top, the porch
ends). The photo stays on your phone: only the tap positions are saved. Up to three
photos.

The photo doesn't have to be square on. A tree in the way usually means standing off to
one side, and a photo from an angle makes the near end of the house look bigger than the
far end. The app works out the photo's angle from your taps, the same way for every part
of the house, so a right drawing stays right from any angle. Only what no camera angle
could explain (a gable taller than drawn, a corner further along) moves the house. Taps
all along one straight line can't tell the angle apart from the shape, so they count for
little: tap a peak or two as well.

Parts of the house at different depths (a porch under its own roof, set back from the
eaves) don't line up perfectly in a photo from an angle. A part only the photo measured
is graded **close** at best.

A tap that doesn't line up with the others (wrong bulb, slipped finger) is left out and
named under the map, so you can tap it again or remove it.

## How good is the map

Under the drawing the card says, run by run, how sure it is:

* **spot on**: within about half a bulb (camera, or corners plus tape),
* **close**: within a bulb or two (corners alone on a gable, a photo on its own),
* **a guess**: still the drawing's guess. Mark a corner or two there.

Stretches of a bulb or two (the bends between the zigzag's rows, the gap between the porch
and the garage) aren't graded.

The drawing shows the house now in grey and the house with this map in colour, green for
spot on, amber for close, grey for a guess. If something you entered disagrees with the
rest (a tape reading or a tap far off), it's named under the summary.

## Use it

Nothing changes on the lights until you tap **Use this map**. Only the runs you marked,
taped, photographed or filmed change shape; a run nothing measured stays exactly as it is
(the Tip goes with the Peak). *Move zone edges with the corners* (ticked) moves the zones
(Porch, Garage...) to where their corners now are, marked or worked out from the marks
either side, so a look aimed at the Front gable starts on its real corner; zones that
touched (the Porch ending where the Garage starts) still touch. Untick it to keep them
where they were. **Undo last** puts the previous shape back, including the zigzag's row
spacing and the zone edges this map moved (an edge you changed yourself since is left
alone). The camera's own Undo does the same.

If a run's bulb count or hidden bulbs change after you marked it, its marks no longer
mean anything: they're cleared and the card says so.

**Start over** clears just the marks, or the marks, tape and photos together. *Find the
corners again from the house as it is drawn now* re-reads the corners after you've changed
the layout file.

## For the layout file

A layout file can name the corners and the measurements for its own house (see the
`landmarks` and `measures` lists in `layouts/house.json`). Each landmark is a run, a bulb
in the drawing and a name; each measure names two landmarks and what to measure between
them (`dist`, `dx`, `dy`, or `pitch` for the bulb spacing). Without them the app names
corners by shape and offers the obvious measurements.

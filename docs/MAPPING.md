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
between are spaced evenly along it. Start with the corners you can see best.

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
Blank boxes are skipped. The zigzag's height and width also set how tall pictures on the
zigzag are drawn.

## Tap a photo (optional)

A daytime photo of the house from the street can stand in for a tape measure where you
can't reach. Tap **Tap a photo**, **Choose a photo**, then for each tap pick which bulb
you're tapping (*What will you tap?*) and tap it on the photo. Three taps or more count;
corners spread across the photo work best. The photo stays on your phone: only the tap
positions are saved. Up to three photos.

A tap that doesn't line up with the others (wrong bulb, slipped finger) is left out and
named under the map, so you can tap it again or remove it.

## How good is the map

Under the drawing the card says, run by run, how sure it is:

* **spot on**: within about half a bulb (camera, or corners plus tape),
* **close**: within a bulb or two (corners alone on a gable, a photo with few taps),
* **a guess**: still the drawing's guess. Mark a corner or two there.

The drawing shows the house now in grey and the house with this map in colour, green for
spot on, amber for close, grey for a guess. If something you entered disagrees with the
rest (a tape reading or a tap far off), it's named under the summary.

## Use it

Nothing changes on the lights until you tap **Use this map**. *Move zone edges with the
corners* (ticked) moves the zones (Porch, Garage...) to the corners you marked, so a look
aimed at the Front gable starts on its real corner; untick it to keep them where they were.
**Undo last** puts the previous shape back, including the zigzag's picture height and any
zone edges it moved. The camera's own Undo does the same.

**Start over** clears just the marks, or the marks, tape and photos together. *Find the
corners again from the house as it is drawn now* re-reads the corners after you've changed
the layout file.

## For the layout file

A layout file can name the corners and the measurements for its own house (see the
`landmarks` and `measures` lists in `layouts/house.json`). Each landmark is a run, a bulb
in the drawing and a name; each measure names two landmarks and what to measure between
them (`dist`, `dx`, `dy`, or `pitch` for the bulb spacing). Without them the app names
corners by shape and offers the obvious measurements.

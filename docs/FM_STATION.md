# Your light show's radio station

This is how the big light shows do it: the computer plays a playlist, a small FM
transmitter sends it to the street, and people sit in their cars with the radio on while
the house dances exactly with each song. The app does the playing and the timing; you
add a transmitter, pick a frequency and put up a sign.

You can read this guide on the phone: **Play → 📻 Radio station → 📖 Setup guide**.

## 1. What to buy

* **A small FM transmitter sold as "FCC Part 15 compliant"** (in the US). Part 15 is the
  rule that lets anyone run a very weak transmitter without a licence. Expect it to reach
  about your street: roughly 50–200 feet, a little more with a good antenna placement.
  That's what you want: the cars parked in front of the house.
* **Be careful with the popular "light show" transmitters rated 0.5 W, 1 W or more.**
  Many of them put out far more than Part 15 allows, and using one at full power needs a
  licence you won't get. If a seller talks about "miles of range", it isn't Part 15. Buy
  one that says Part 15 on the box, or one whose power you can set low and that says how
  to set it to Part 15 levels.
* **An audio cable** from the computer to the transmitter: usually a 3.5 mm to 3.5 mm
  (headphone plug at both ends), or 3.5 mm to two RCA plugs (red and white), depending on
  the transmitter's input. Check the transmitter's input before buying the cable.
* Optional: a USB extension or a longer audio cable so the transmitter can sit near a
  window or outside under the eaves (higher and nearer the street = clearer in the cars).

Outside the US, the rules are different (in the UK and EU, for example, most FM
transmitters need a licence). Check your country's rules before you switch one on.

## 2. Wiring

1. Plug the cable into the computer's **headphone** or **line-out** socket (on most PCs the
   green one) and into the transmitter's **audio in**.
2. Power the transmitter and set it to your frequency (step 3).
3. **Windows volume about 80 %**: click the speaker icon by the clock and set it to ~80.
   Too loud and the sound distorts in the cars; too quiet and people hear hiss. The app's
   own **Volume** slider in the station sheet fine-tunes it.
4. **Turn off Windows' system sounds**, or every "ding" goes out on the radio:
   Settings → System → Sound → More sound settings → *Sounds* tab → Sound Scheme:
   **No Sounds** → OK. Also close or mute anything else that makes noise on that PC
   (browser tabs with videos, chat apps).
5. If the computer has more than one sound output (speakers and the headphone socket, a
   USB sound card), the station sheet shows **Sound comes out of**: pick the one the
   transmitter is plugged into.

## 3. Choosing an empty frequency

You want a number where **nobody else is broadcasting**, not even faintly, and ideally
nothing on the numbers either side.

1. Sit in your car in front of the house with the engine on.
2. Scan the FM band by hand from 87.9 up to 107.9. In the US, FM stations are always on an
   **odd tenth** (88.1, 88.3, 88.5 … 107.9), so step through those.
3. Write down the numbers where you hear **only hiss**: no music, no talk, no faint station
   underneath. Low numbers (88–92) are often free in suburbs; 107.x and 87.9 too.
4. If you like, look your area up in a free online list of FM stations by location (the
   FCC's own FM query tools, or a "radio stations near me" site). Avoid any number listed
   within about 50 miles, and avoid the numbers right next to a strong local station.
5. Set the transmitter to the best free number, and type the same number into
   **Play → 📻 Radio station → Your station: [88.1] FM**. The sign and the visitor page
   use that number.

**HD Radio:** some newer cars have HD Radio. On a frequency with no station, they play
the plain analog signal instantly, which is what you want. If a digital station shares
your frequency (even faintly), an HD radio can lock onto that instead, or switch between
the two with a delay of several seconds. That's another reason to pick a frequency with
**nothing** on it.

## 4. The curb test

1. On the PC, open the app, **Play → 📻 Radio station**. Add a few songs to the playlist
   (see *The playlist* below) and press **▶ Play**. The status line says
   "On air: *song*, 0:12 of 2:45".
2. Walk out to the street with your phone, sit in the car, tune to your number.
3. Listen for: clear sound (not distorted: lower the Windows volume; hissy: raise it or move
   the transmitter nearer the street), no Windows dings, and the lights flashing exactly
   with the beat.
4. Drive to the end of your street: the sound should fade out roughly where your show stops
   being worth watching. If you hear it streets away, the transmitter is too strong.

## 5. Lights early / late

A car radio plays an analog FM signal with practically no delay, so the station's
**Lights early / late** is usually right at **on time** (the default). Sitting in the car,
if the lights flash **after** the beat you hear, slide it right (lights earlier); if they
flash **before** it, slide left. Move it 50 ms at a time. This setting is the station's
own; it doesn't change the timing for songs played on the phone or for Listen.

## 6. Using the station

Everything is on **Play → 📻 Radio station** (the card shows what's on air; **Open the
radio station** opens the sheet).

* **The playlist:** **+ Add** puts a song you have already studied on the list;
  **🎵 Add a new song file** studies a new song and adds it. ↑ / ↓ change the order, ▶ plays
  that song now, ✕ takes it off the list (it asks first; the song stays on the computer, so
  you can add it back). **Shuffle**, **Loop** and **Quiet between songs** (0–10 seconds,
  default 2) are under the list. During the quiet the lights keep dancing gently.
* **Add the audio:** the station plays songs on the PC, so the PC needs each song's sound,
  not just its study. Songs added since the station arrived send their sound by themselves
  (a progress bar shows "Sending the sound to the lights computer"). A song studied before,
  or whose sound didn't arrive, says **No sound on the lights computer** and has an
  **Add the audio** button: tap it and pick the same song file again. The station skips a
  song without its sound.
* **On air:** **Off** (it plays only when you press ▶), **From sunset until [10:00 pm]**, or
  **Between [6:00 pm] and [10:00 pm]**, and which days. At the start the house switches to
  the **Look while on air** (*Concert: whole band* unless you choose another) and the
  playlist starts; at the end the song playing finishes and the lights go back to their
  usual schedule. Sunset needs the house's location (Shows → Schedule → Location).
* **The status line** always says what's going on and why: "On air: Jingle Bell Rock, 1:23
  of 2:45", "Off air until sunset (4:52 pm)", "Off air. Add songs to the playlist to
  start.", or a problem to fix, like "No sound output found on this computer".

## 7. The yard sign

**🪧 Print the yard sign** (in the station sheet, or Shows → Live → Visitor page → Print sign)
prints a sign with a huge **Tune to 88.1 FM**, the on-air hours, and the visitor page's QR
code when the visitor page is on. Put it where drivers see it before they stop. A
laminated sheet in a plastic sign holder or taped inside a window lasts the season.

Neighbours who scan the QR code get the visitor page; when the station is on air it shows
the frequency big and offers **🎧 Listen on your phone instead**, which plays the same
song in time with the lights (handy for people walking past). It uses a lot of mobile
data (about 10 MB a minute), so the radio stays the main way, and the page says so.

## 8. Music licensing (read once)

Playing copyrighted songs to the public over the air is, strictly speaking, a "public
performance", which the music licensing organisations (in the US: ASCAP, BMI, SESAC, GMR)
license. Many home light shows run without a licence and nobody minds a Part 15
transmitter that reaches one street, but it's your call. Royalty-free or Creative
Commons music, or songs you have permission for, avoid the question entirely.

## 9. Troubleshooting

* **The status line says "No sound output found on this computer".** Windows doesn't see a
  sound output: plug the cable in (some PCs switch the socket off when nothing is plugged
  in), check Settings → System → Sound → Output, then press ▶ again. The app looks again
  every few seconds, so the message goes once Windows sees the output (no restart needed).
* **"The sound stopped: the sound output stopped moving".** The sound card stopped playing
  without saying why (the transmitter's USB sound card unplugged, or the PC woke from sleep).
  The app tries once more from the same place by itself; if that doesn't work it pauses. Plug
  it back in and press ▶.
* **Silence in the car, but "On air" on the phone.** Check the transmitter is on and set to
  the same number as the car; the cable is in the headphone/line-out (not the microphone)
  socket; the Windows volume isn't muted; the right **Sound comes out of** is picked.
* **Hiss under the music.** Raise the Windows volume a little (80–90 %), move the
  transmitter nearer the street or higher, or try another free frequency.
* **Distorted, crunchy sound.** Lower the Windows volume (70 %) or the app's Volume.
* **Another station bleeds through, or the sound comes and goes in some cars.** The
  frequency isn't empty enough: scan again and pick another one, then reprint the sign.
* **A "ding" went out on the radio.** Turn off Windows' system sounds (step 2.4).
* **A song is skipped.** It has no sound on the PC: tap **Add the audio** on it and pick the
  file again.
* **Lights a little before or after the beat in the car.** Use the station's **Lights early
  / late** (step 5).
* **"This lights computer doesn't have the radio station yet".** Update the app on the PC.
* **On a Mac** the station plays through the Mac's own player, so its timing is a little
  less exact than on Windows; on a Raspberry Pi it plays through `aplay`. Windows is the
  most exact.

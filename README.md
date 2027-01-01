# X-mass Lights

Christmas (and Halloween) lights on Pimoroni Plasma 2350 W and Plasma Stick
2040 W boards, controlled from a web page or by Alexa, with no cloud service.
Every board joins the Wi-Fi; one is the server and the others follow it, all in
step. A Raspberry Pi, down to a Pi Zero W, can be the server or one of the
lights, with any of Pimoroni's Unicorn HATs, a string of LEDs, or none.

You need your own `device/secrets.py`: copy `device/secrets.example.py`.

**The page:** http://xmas-lights.local, or the server's address.

## Everyday jobs

| Job | How |
|---|---|
| List the boards and versions | `python3 tools/push.py` |
| Update every board over Wi-Fi | `python3 tools/push.py --all` |
| Update one | `python3 tools/push.py Stars` |
| Try it with no boards | `python3 tools/simulate.py --boards 4` |
| See a pattern in the terminal | `python3 tools/preview.py rainbow` |
| Set up a Raspberry Pi | see below: one command on the Pi |
| Run the tests | `python3 -B -m unittest discover -s tests` |

If `xmas-lights.local` is not found, add `--server` and the server's address to
`push.py`.

## Alexa

The server answers like a Philips Hue hub, so an Echo on the same network finds
the lights with no skill or account. Say "Alexa, discover devices", and again
after adding or renaming a board or group.

- "Alexa, turn on Decorations" (all of them), "set Dots to 40 percent",
  "set Dots to blue". Names are the boards and groups on the page. Leave the
  word "light" out of names: Alexa takes it as part of the command.
- "Alexa, turn on bedroom decorations": a group is its name and "decorations",
  as Alexa has rooms of its own called Bedroom and so on.
- "Alexa, turn on Candy cane": each pattern is there too, and goes to all boards.

http://xmas-lights.local/api/alexa lists the last things an Echo asked for.
This is not an official way in, so Amazon could stop it one day.

## The web page

Five tabs: Lights, Schedules, Groups, Status and Settings. Status shows a number
when a board needs a look. Press a board's name there for its details and to
restart it. Settings has two parts: the board's own, and the web server's (which
board is the server, page name, Alexa, location, password).

A schedule is a list of up to six **events** under **Time and Date**. Each one
turns the lights on, with its own pattern, or off, at a set time or before or
after sunset or sunrise. **Add event** adds the next one. An event at or before
the one above it on the clock is the next day, so on at 22:00 and off at 02:00
runs past midnight, and belongs to the day it started on. For example: on at
sunset with Fire, Candy cane at 00:00, off at 01:00. One event is fine too, such
as just off at 01:00. Tick **Once** to give each event its own date, such as on
24 Dec at 18:00 and off 26 Dec at 01:00; it runs once, and the days are not used.
While two schedules run at the same time, the one that started last is in charge.
After each event the server checks every board is showing it; one that missed
it (a Wi-Fi drop, say) is put right within a minute, unless its lights were
changed by hand since. The Status tab notes it.

The **CheerLights** pattern shows the colour people around the world have chosen
by posting #cheerlights and a colour (cheerlights.com). While a board shows it,
the server reads the colour every 30 seconds and passes it to the boards; a
change fades in over two seconds.

Some patterns have **modes**, under Brightness: CheerLights and Solid (Steady,
Flash, Chase, Random), Warm white (Steady, Sparkle), Candy cane (Chase, Still)
and Red and green (Swap, Chase). Every pattern keeps its own speed, and every
mode its own; Chase has its own block length.

**Hide this board**, in a board's settings, leaves lights not in use out of the
lists. It stays listed under Settings, to show it again. The Status tab says how
many are hidden, with a button to show them, and `xmas status` names them. A
hidden board that is plugged in still follows All lights, its groups and schedules.

The password is off until you switch it on. With it on, Echos must be found again
within 5 minutes ("Alexa, discover devices"); later, press "Let an Echo join"
first. The page is not encrypted, so do not reuse a password that matters. If it
is forgotten: `python3 tools/forget_password.py --server 192.168.1.50`.

## From a command line

`pi/xmas` does most of what the page does. It is one file, needs only Python,
and works on the server or any other computer in the house. `setup_pi.py` puts
it on the Pi, and updates keep it up to date there (a Pi set up before 0.9.22
needs `setup_pi.py` once more for that); elsewhere, copy it to a folder on
your PATH.

    xmas                        how everything is
    xmas off bedroom            a board, a group, or all of them if left out
    xmas pattern fire stars 2
    xmas brightness 40
    xmas name pi "Front window"
    xmas address my-lights      the page is then http://my-lights.local
    xmas server stars           make it the server; the one before becomes a client
    xmas wifi stars scan
    xmas update install
    xmas log -f
    xmas top                    live, with keys to control everything
    xmas --help

Add `--json` for use in scripts.

## The Plasma Stick

The Stick 2040 W has a quarter of the memory, so it is only ever a client: it
is not sent the server's part of the program, and cannot be made the server.

## Changing the Wi-Fi

Status, a board's name, "Change Wi-Fi" (or Settings): scan, choose a network,
type the password and press Join. The board restarts on that network. If it
cannot join, or does not find the other lights there within 2 minutes, it goes
back by itself. All the boards and
the server must be able to reach each other.

If your router is going to change, press "Save on every board" first: they move
to the new network when the present one goes away. A board keeps four networks,
as well as the one in `device/secrets.py`.

"ID" in Status makes a board's string and its own small light flash.

## New versions

With a Raspberry Pi as the server, Status has an Updates card. The Pi looks on
GitHub once a day, or at "Check now". "Update everything" does one board first,
then the rest one at a time, and the Pi last. Each runs the new version for a
minute before keeping it, and goes back if it does not work; at the first one
that does, the round stops. It can also do this by itself at a set hour.

Releases are signed. The Pi refuses a file that does not match `pi/release.pub`,
so to release from your own copy, make your own key (`private/release.key`),
replace `pi/release.pub`, change the address in `pi/updates.py`, and run
`tools/setup_pi.py`.

To make a release: change `VERSION` in `device/app/app.py`, commit, push, then
`python3 tools/release.py "What is new"`.

## The debug log

The Raspberry Pi keeps a log of everything: each message between the boards
(with repeats and lost ones; a Pi Zero leaves out the routine reports), each web request and change, Alexa, and once a
minute the health of the Pi and the boards. See it live at
http://xmas-lights.local/log, or through Status, "Full debug log".
`python3 tools/get_log.py` fetches all of it into `logs/`.

It is kept in `/var/lib/xmas-lights/log`, up to about 30 MB. If the program
freezes, the log says where. Passwords, keys and the location are left out.

## A new board

1. Copy its files somewhere safe, and put Pimoroni's firmware v1.1.0 on it
   (`firmware/`): hold BOOT, press RESET, and copy the file to the drive.
2. Copy `device/secrets.example.py` to `device/secrets.py` and fill in the
   Wi-Fi, if that is not done yet.
3. `python3 tools/setup_board.py` lists boards on USB. Then, for example:

       python3 tools/setup_board.py 3fa92c --name "Stars 2" --leds 66 --order BGR --string stars --role client

4. On the page, under **Board settings**, test the colours and find the number
   of LEDs.

## A Raspberry Pi

Any Raspberry Pi can be one of the lights, the server, or both. Its code is in
`pi/`; the app is the same one the boards run.

1. In Raspberry Pi Imager choose the Pi, **Raspberry Pi OS Lite** and the card.
   A Pi Zero W, Zero or Pi 1 needs the **32-bit** one; the others can have
   either. In the settings: a host name such as `xmas-pi`, the Wi-Fi (2.4 GHz
   for a Zero W), time zone, and SSH.
2. Start the Pi with the card, wait a few minutes, log in to it, and run:

       curl -fsSL https://raw.githubusercontent.com/Corteil/xmas-lights/main/pi/install.sh | sudo bash

   It asks which LEDs there are, and whether there is a server already. Run it
   again at any time to bring the Pi up to date; settings are kept. To change the
   LEDs later, choose the Pi in the page's Settings: **LEDs on this Pi**. To answer
   the questions beforehand:

       curl -fsSL https://raw.githubusercontent.com/Corteil/xmas-lights/main/pi/install.sh | sudo bash -s -- --leds none --server

If boards are set up already, give the Pi the same update key, or the server
cannot update it: the installer asks for it. Or do it all from the computer that
set up the boards, which has the key:

    python3 tools/setup_pi.py pi@xmas-pi.local --leds hat --name Unicorn

| `--leds` | What | Which Pi |
|---|---|---|
| `hat` | Unicorn HAT, 8x8 | any |
| `phat` | Unicorn pHAT, 8x4 | any |
| `hd` | Unicorn HAT HD or Ubercorn, 16x16 | any |
| `mini` | Unicorn HAT Mini, 17x7 | any |
| `string` | other WS2812 string or panel, up to 2000 (`--count 50`), data on GPIO 18 | any |
| `none` | no LEDs: the server and web page only | any |

A string needs its own 5 V supply, with its ground joined to the Pi's. Set
**Max current** on the page to suit the supply: it can be up to 100 A for a
string, and starts at 0.7 A, which is too little to light more than about 400
LEDs. Long strings move less smoothly, as 1000 LEDs take 30 ms to send, and more
so on a Pi Zero. The headphone socket is turned off, as it uses the same hardware
as some of the LEDs.

On a Pi 5 the HAT, pHAT and strings use Adafruit's NeoPixel driver for its PIO
chip. The installer fetches it from PyPI, and it needs up to date Raspberry Pi OS.

### Panels

Any board can have a panel. In Settings, the board, **Panel layout**: the number of
columns and rows, which corner the first LED is in, whether the wire goes along
the rows or the columns, and whether it zigzags. **Save** then lights the top row
red and the left column blue, to check it. Moving patterns such as Rainbow cross
the panel in the direction you choose, and Icicles run down each column.

In a lamp, or behind a diffuser, the colours of single LEDs mix. Set **Each colour
fills** to whole columns or whole rows, and **How many together** to 2 or more for
wider stripes. It is for every pattern: a Unicorn pHAT with 2 columns together
shows four blocks of colour.

The Unicorn HATs' wiring is filled in. It is used from the start on a new Pi; on
one set up before 0.9.26, tick the box to have it. If a panel is mounted on its
side, change the corner and rows or columns until the test looks right. Several
panels joined together only work if the wire goes through them as if they were one.

A Pi set up before 0.9.26 needs the installer once more before the page can offer
every kind.

After that `push.py` updates it with the rest.

### How many boards?

There is no fixed limit. A Pi Zero W as the server should manage about 50 boards
with no LEDs of its own, or about 25 with a panel. This is worked out from
measurements on a faster computer, not yet tried on a Zero W. A home router may
stop sooner: many allow only about 30 devices on 2.4 GHz.

## More than one server

Several **sets** of lights can share a Wi-Fi, each with its own server, page,
groups, schedules and Alexa names. They take no notice of each other.

- The usual set has no name, and its page is http://xmas-lights.local. One called
  `porch` is at http://xmas-porch.local, and to Alexa all of it is "Porch
  decorations", with patterns such as "porch rainbow".
- To start a set on a new Pi: tell the installer you want a second set, or use
  `--set porch --server`. A new board: `setup_board.py ... --set porch --role server`.
- To move a board: Settings, the board, **Set of lights**. Tick the box if it is
  to be the server there. If it finds no server in that set it comes back by
  itself in about 2 minutes. Then choose **Forget** for it in the old set.
- Each set has its own schedules, so set the location in each one.

All the boards in the usual set can stay on an older version. A board needs this
version before it can move.

## If the server board fails

Select another board's own page (its address with `/?stay`), and choose **Make
this board the server**. Or hold button A while plugging a board in. Groups and
schedules are kept on every board.

## Keep safe, and out of any repository

- `device/secrets.py`: the Wi-Fi password, and the key every update needs. If
  it is lost, every board has to be set up again over USB.
- `alexa/private/`: the key for the Alexa link. `alexa/GUIDE.md` sets that up.

## Adding a pattern

Add a file to `device/app/patterns/`, put its name in `ORDER`, and push. The
notes at the top of `patterns/__init__.py` explain what goes in it. Nothing
should flash more than three times a second.

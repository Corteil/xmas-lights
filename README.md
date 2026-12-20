# X-mass Lights

Christmas (and Halloween) lights on Pimoroni Plasma 2350 W and Plasma Stick
2040 W boards, controlled from a web page or by Alexa, with no cloud service.
Every board joins the Wi-Fi; one is the server and the others follow it, all in
step. A Raspberry Pi (up to a Pi 4) with a Unicorn HAT can be the server.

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
(with repeats and lost ones), each web request and change, Alexa, and once a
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

## A Raspberry Pi with a Unicorn HAT

A Pi up to a Pi 4, with the original 8x8 HAT, can be one of the lights, and the
server. Its code is in `pi/`; the app is the same one the boards run.

1. In Raspberry Pi Imager choose the Pi, **Raspberry Pi OS Lite (64-bit)** and
   the card. In the settings: host name `xmas-pi`, user `pi`, the Wi-Fi, time
   zone, and SSH with this computer's public key (`~/.ssh/id_ed25519.pub`).
2. Start the Pi with the card, wait a few minutes, then run:

       python3 tools/setup_pi.py pi@xmas-pi.local --name Unicorn

3. On the page, select it and choose **Make this board the server**, if wanted.

After that `push.py` updates it with the rest. Its headphone socket is turned
off, as the HAT uses the same hardware.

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

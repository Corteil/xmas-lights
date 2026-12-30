#!/bin/bash
# Puts the lights on this Raspberry Pi, or brings it up to date. On the Pi:
#
#   curl -fsSL https://raw.githubusercontent.com/Corteil/xmas-lights/main/pi/install.sh | sudo bash
#
# It asks what it needs to know. To answer beforehand, end with "sudo bash -s --" and any of:
#   --leds KIND      hat   Unicorn HAT, 8x8         hd    Unicorn HAT HD or Ubercorn, 16x16
#                    phat  Unicorn pHAT, 8x4        mini  Unicorn HAT Mini, 17x7
#                    none  no LEDs                  string  other WS2812 LEDs, data on GPIO 18
#   --count N        LEDs in a string (up to 2000)
#   --name NAME      its name on the page and for Alexa
#   --set NAME       its own set of lights, if there is more than one server here: a short
#                    word, such as porch. Without this: the usual set
#   --server         it looks after the other boards and has the web page
#   --client         it follows a server there is already
#   --key-file FILE  has the update key, if the boards have one
#   --ref NAME       a branch or tag on GitHub, in place of main
#
# Settings, groups and schedules already here are kept.
# tools/setup_pi.py runs this same script over SSH.

say() { echo "  $*"; }
stop() { echo "$*" >&2; exit 1; }

ask() {     # ask "question" "answer if just Enter": sets $answer
    answer=
    printf '%s ' "$1" >/dev/tty
    read -r answer </dev/tty || true
    [ -n "$answer" ] || answer=$2
}

main() {
    set -e
    here=/opt/xmas-lights data=/var/lib/xmas-lights
    leds='' count='' name='' role='' set='' keyfile='' ref=main from='' usual=''
    while [ $# -gt 0 ]; do
        case $1 in
            --leds|--count|--name|--set|--key-file|--ref|--from|--usual) [ $# -gt 1 ] || stop "$1 needs something after it" ;;
        esac
        case $1 in
            --leds) leds=$2; shift ;;
            --count) count=$2; shift ;;
            --name) name=$2; shift ;;
            --set) set=$2; [ -n "$set" ] || set=-; shift ;;
            --key-file) keyfile=$2; shift ;;
            --ref) ref=$2; shift ;;
            --from) from=$2; shift ;;       # a folder with the files, in place of GitHub
            --usual) usual=$2; shift ;;     # LEDs for a new Pi, when they are not said
            --server) role=server ;;
            --client) role=client ;;
            *) stop "What is $1? The top of pi/install.sh lists what can go here" ;;
        esac
        shift
    done
    [ "$(id -u)" = 0 ] || stop "Run it with sudo"
    model=$(tr -d '\0' 2>/dev/null </proc/device-tree/model || true)
    case $model in *"Raspberry Pi"*) ;; *) stop "This is not a Raspberry Pi" ;; esac
    case $leds in ''|hat|phat|hd|mini|string|none) ;; *) stop "--leds is hat, phat, hd, mini, string or none" ;; esac
    if [ -n "$count" ]; then
        case $count in *[!0-9]*|?????*) stop "--count is a number up to 2000" ;; esac
        [ "$count" -ge 1 ] && [ "$count" -le 2000 ] || stop "--count is a number up to 2000"
    fi
    good_set || stop "--set is up to 16 small letters, numbers and dashes, and not lights"
    [ -z "$keyfile" ] || [ -r "$keyfile" ] || stop "Cannot read $keyfile"
    [ "$(df --output=avail -m / | tail -1)" -gt 300 ] || stop "The card has less than 300 MB free"
    talk=''; if [ -z "$from" ] && { : >/dev/tty; } 2>/dev/null; then talk=yes; fi

    questions
    five=''      # a Pi 5 has another driver for WS2812 LEDs
    case $model in *"Raspberry Pi 5"*|*"Pi 500"*|*"Compute Module 5"*)
        five=yes
        case $leds in hat|phat|string)
            [ -e /dev/pio0 ] || stop "Those LEDs need newer software on a Pi 5. Run: sudo apt update && sudo apt full-upgrade, restart it, then this again" ;;
        esac ;;
    esac

    new=$(mktemp -d); trap 'rm -rf "$new"' EXIT
    packages
    files
    environment
    systemctl stop xmas-lights 2>/dev/null || true
    put
    start
}

good_set() { case $set in -|'') ;; lights|-*|*-|*[!a-z0-9-]*|?????????????????*) return 1 ;; esac; }

questions() {
    old=$(sed -n 's/.*"leds": *"\([a-z]*\)".*/\1/p' $data/pi.json 2>/dev/null || true)
    [ -n "$old" ] || [ ! -e $data/config.json ] || old=hat        # set up before there was a choice
    [ -n "$leds" ] || [ -n "$old" ] || leds=$usual
    if [ -z "$leds" ] && [ -z "$old" ]; then
        [ -n "$talk" ] || stop "Say which LEDs it has: --leds hat, phat, hd, mini, string or none"
        hat=$(tr -d '\0' 2>/dev/null </proc/device-tree/hat/product || true)
        case $hat in
            *Unicorn*HD*) guess=3 ;; *Unicorn*[Mm]ini*) guess=4 ;; "Unicorn HAT"*) guess=1 ;; *) guess='' ;;
        esac
        {   echo "What LEDs does this $model have?"
            echo "  1  Unicorn HAT (8x8)"
            echo "  2  Unicorn pHAT (8x4)"
            echo "  3  Unicorn HAT HD or Ubercorn (16x16)"
            echo "  4  Unicorn HAT Mini (17x7)"
            echo "  5  Other WS2812 LEDs, a string or a panel, data on GPIO 18"
            echo "  6  None: just the web page and server"
        } >/dev/tty
        while [ -z "$leds" ]; do
            ask "1 to 6${guess:+ (Enter for $guess)}:" "$guess"
            case $answer in 1) leds=hat ;; 2) leds=phat ;; 3) leds=hd ;; 4) leds=mini ;; 5) leds=string ;; 6) leds=none ;; esac
        done
    fi
    if [ "$leds" = string ] && [ -z "$count" ]; then
        [ -n "$talk" ] || stop "Say how many LEDs the string has: --count 50"
        while :; do
            ask "How many LEDs are on the string, 1 to 2000?" ""
            case $answer in ''|*[!0-9]*|?????*) continue ;; esac
            if [ "$answer" -ge 1 ] && [ "$answer" -le 2000 ]; then count=$answer; break; fi
        done
    fi
    if [ ! -e $data/config.json ] && [ -n "$talk" ]; then
        if [ -z "$role" ]; then
            ask "Is there already a server for the lights on this Wi-Fi? y or n (Enter for n):" n
            case $answer in
                [Yy]*)
                    role=client
                    if [ -z "$set" ]; then
                        ask "Follow that server? y, or n to run a second set of lights with its own (Enter for y):" y
                        case $answer in [Nn]*)
                            role=server
                            while [ -z "$set" ] || [ "$set" = - ] || ! good_set; do
                                ask "A short name for the new set, such as porch:" ""
                                set=$(printf %s "$answer" | tr 'A-Z ' 'a-z-')
                            done ;;
                        esac
                    fi ;;
                *) role=server ;;
            esac
        fi
        if [ -z "$name" ]; then ask "A name for it, such as Window (Enter for Pi):" Pi; name=$answer; fi
    fi
    # A new key would stop updates from a server that has another one
    key=''
    if [ -n "$keyfile" ]; then
        # just the key, or device/secrets.py
        key=$(sed -n 's/^ *UPDATE_KEY *= *["'\'']\([^"'\'']*\)["'\''].*/\1/p' "$keyfile")
        [ -n "$key" ] || key=$(tr -d ' \r\n' <"$keyfile")
    elif [ ! -e $data/secrets.json ] && [ -n "$talk" ]; then
        {   echo "Other boards already set up? Then this Pi needs their update key: UPDATE_KEY in"
            echo "device/secrets.py, on the computer that set them up. It does not show as you paste it."
        } >/dev/tty
        printf 'The key (Enter for a new one): ' >/dev/tty
        read -rs key </dev/tty || true
        echo >/dev/tty
    fi
    case $key in *[!0-9A-Za-z_-]*) stop "That does not look like an update key" ;; esac
    kind=${leds:-$old}
}

packages() {
    need=''
    list="avahi-daemon avahi-utils openssl ca-certificates python3-venv iw"
    [ -n "$five" ] || list="$list python3-dev gcc libc6-dev"
    for p in $list; do
        dpkg -s $p 2>/dev/null | grep -q "^Status: install ok installed" || need="$need $p"; done
    [ -n "$need" ] || return 0
    say "installing$need"
    for _ in 1 2 3; do apt-get -qq -o DPkg::Lock::Timeout=600 update && break; sleep 10; done
    DEBIAN_FRONTEND=noninteractive apt-get -qq -y -o DPkg::Lock::Timeout=600 install --no-install-recommends $need >/dev/null ||
        stop "Could not install those: is the Pi online? The lights have not been changed. It is safe to run this again"
}

files() {       # $src: app/ as it will run, and the few files that go outside it
    if [ -n "$from" ]; then src=$from; return; fi
    say "fetching the lights from GitHub"
    curl -fsSL --retry 3 "https://github.com/Corteil/xmas-lights/archive/$ref.tar.gz" -o "$new/x.tar.gz" ||
        stop "Could not fetch $ref from GitHub. Nothing has been changed"
    mkdir "$new/repo"; tar -xzf "$new/x.tar.gz" -C "$new/repo" --strip-components=1
    src=$new/repo/pi
    [ -e "$src/hats.py" ] || stop "That version is too old for this. Nothing has been changed"
    python3 -B "$new/repo/tools/pack_pi.py" "$src/app"
}

environment() {     # Python for it. All the drivers go in, so that the page can change the LEDs
    if [ -n "$five" ]; then
        driver=adafruit_raspberry_pi5_neopixel_write
        set -- --only-binary :all: --no-deps --require-hashes -r "$src/vendor/pi5.txt"
    else
        driver=rpi_ws281x
        set -- "$src"/vendor/*.tar.gz
    fi
    $here/env/bin/python -c "import $driver" 2>/dev/null && return 0
    if [ -n "$five" ]; then say "fetching the LED driver"; else say "building the LED driver: a few minutes on a Pi Zero"; fi
    # A new folder each time, so that the lights already running keep theirs if this fails
    rm -rf $here/env.new; mkdir -p $here; python3 -m venv $here/env.new
    $here/env.new/bin/python -m pip -q install --disable-pip-version-check "$@" || {
        case $five$kind in
            yeshd|yesmini|yesnone) say "it could not be fetched, but these lights do not need it"
                [ ! -x $here/env/bin/python ] || { rm -rf $here/env.new; return 0; } ;;
            *)  rm -rf $here/env.new
                stop "Could not install it. The lights have not been changed. It is safe to run this again" ;;
        esac; }
    rm -rf $here/env; mv $here/env.new $here/env
}

put() {
    mkdir -p $here; install -d -m 700 $data
    cp "$src/start.py" $here/; rm -f $here/host.py $here/debuglog.py $here/log.html
    install -m 644 "$src/xmas" $here/xmas
    cat > /usr/local/bin/xmas <<'END'
#!/bin/sh
# The copy the running version brought (each update has one), else the installer's
f=/run/xmas-lights/xmas; [ -r $f ] || f=/opt/xmas-lights/xmas
exec python3 "$f" "$@"
END
    chmod 755 /usr/local/bin/xmas
    printf asked > $data/why
    install -m 644 "$src/xmas-lights.service" /etc/systemd/system/
    rm -rf $data/app_a $data/boot.json; cp -r "$src/app" $data/app_a
    # The key goes in by a pipe: anybody can read a program's command line and settings
    printf '%s' "$key" | python3 -B "$src/settle.py" $data "$src" "$leds" "$count" "$name" "$role" "$set"
    chown -R root:root $here $data
}

start() {
    systemctl daemon-reload; systemctl -q enable xmas-lights
    boot=/boot/firmware/config.txt; [ -e $boot ] || boot=/boot/config.txt
    again=''
    keep() { [ -e $boot.before-lights ] || cp $boot $boot.before-lights; }
    if [ -z "$five" ] && grep -q "^dtparam=audio=on" $boot; then      # headphones use the same hardware as WS2812 LEDs
        keep; sed -i 's/^dtparam=audio=on/dtparam=audio=off/' $boot; fi
    if [ -z "$five" ] && lsmod | grep -q "^snd_bcm2835"; then again=yes; fi
    if ! grep -q "^dtparam=spi=on" $boot; then                      # for the HAT HD and Mini
        keep; printf '\n[all]\ndtparam=spi=on\n' >> $boot; fi
    [ -e /dev/spidev0.0 ] || again=yes
    if [ -n "$again" ]; then
        say "restarting the Pi, so that the LEDs work"
        (sleep 2; reboot) >/dev/null 2>&1 &
    else systemctl restart xmas-lights; fi
    [ -n "$from" ] || finished
}

finished() {
    echo "Done. Give it a minute or two, then open the lights page:"
    if grep -q '"role": *"server"' $data/config.json; then 
        s=$(sed -n 's/.*"set": *"\([a-z0-9-]*\)".*/\1/p' $data/config.json)
        echo "  http://xmas-${s:-lights}.local"
    else echo "  this Pi is on it, with the other lights"; fi
    if [ -e $data/new-key ]; then
        rm $data/new-key
        echo "It has a new update key. To add Plasma boards, put it in their device/secrets.py. See it with:"
        echo "  sudo cat $data/secrets.json"
    fi
}

main "$@"       # last, so that half a download does nothing

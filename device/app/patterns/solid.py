"""One colour: steady, flashing to a second colour, chasing or sparkling.
Pressing it again in the app moves to the next colour."""
import modes

NAME = "Solid"
LINE = ("chase",)
COLOURS = ((255, 0, 0), (255, 90, 0), (255, 200, 0), (0, 255, 0),
           (0, 200, 255), (0, 0, 255), (170, 0, 255), (255, 190, 110))
PICK = True     # shows one colour of the list at a time
FLASH = True    # has a second colour to flash to: the Flash mode (state.py)
CHOICES = (("steady", "Steady"), ("flash", "Flash"), ("chase", "Chase"), ("random", "Random"))
CHOICE_NAME = "Mode"
# Flash: two a second at full speed: over three can cause seizures
SPEEDS = {"flash": ("Flash speed", 2000), "chase": ("Chase speed", 120), "random": ("Change speed", 600)}
SIZE = (5, 1, 50)
SIZE_NAME = "Block length"
SIZE_FOR = ("chase",)


def make(colours, n, size=None, mm=100, second=None, choice="steady"):
    first = colours[0]
    colour = lambda t: first        # noqa: E731
    if choice == "flash":
        return modes.flash(n, colour, SPEEDS["flash"][1], second or (0, 0, 0))
    if choice == "chase":
        return modes.chase(n, colour, SPEEDS["chase"][1], max(1, (size or SIZE[0]) * 100 // max(1, mm)))
    if choice == "random":
        return modes.sparkle(n, colour, SPEEDS["random"][1])
    return modes.steady(n, colour)

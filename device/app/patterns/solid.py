"""One steady colour, or flashing between it and a second one.
Pressing it again in the app moves to the next colour."""
import fx

NAME = "Solid"
COLOURS = ((255, 0, 0), (255, 90, 0), (255, 200, 0), (0, 255, 0),
           (0, 200, 255), (0, 0, 255), (170, 0, 255), (255, 190, 110))
PICK = True     # shows one colour of the list at a time
FLASH = True    # can flash to a second colour
PERIOD = 2000   # two flashes a second at full speed: over three can cause seizures
SPEED = ("Flash speed", PERIOD)


def make(colours, n, size=None, mm=100, second=None):
    first = colours[0]

    def draw(buf, t):
        fx.fill(buf, n, *(second if second and t % PERIOD >= PERIOD // 2 else first))
    return draw

"""Fairy lights: steady, or a gentle sparkle."""
import modes

NAME = "Warm white"
COLOURS = ((255, 190, 110),)
CHOICES = (("steady", "Steady"), ("random", "Sparkle"))
CHOICE_NAME = "Mode"
SPEEDS = {"random": ("Sparkle speed", 800)}


def make(colours, n, size=None, mm=100, choice="steady"):
    c = colours[0]
    colour = lambda t: c        # noqa: E731
    if choice == "random":
        return modes.sparkle(n, colour, SPEEDS["random"][1], 90)    # never far from full
    return modes.steady(n, colour)

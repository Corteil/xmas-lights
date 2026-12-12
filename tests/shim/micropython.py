"""Lets the board's code run in ordinary Python, for tests and previews."""
import builtins


def viper(f):
    return f


native = viper


def const(x):
    return x


builtins.ptr8 = builtins.ptr16 = None    # only used as type names

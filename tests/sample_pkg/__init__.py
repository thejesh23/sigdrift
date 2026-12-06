"""Callables whose real signatures the tests document right and wrong."""


def loads(value, *, fmt=None):
    return value


def only_positional(data, /):
    return data


def takes_kwargs(**options):
    return options


def varargs(first, *rest):
    return first


class Widget:
    """A class with every kind of method."""

    def __init__(self, size, colour="red"):
        self.size = size

    def resize(self, width, height):
        return width, height

    @staticmethod
    def build(spec):
        return spec

    @classmethod
    def from_dict(cls, mapping):
        return cls(**mapping)


class Gadget(Widget):
    pass

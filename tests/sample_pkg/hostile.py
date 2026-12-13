"""Objects that fail when they are looked at. Nothing here is ever called."""


class _LazyProxy:
    """Fails until it is configured, as Django's ``LazyObject`` does: even
    ``isinstance()`` raises, because it asks for ``__class__``."""

    @property
    def __class__(self):
        raise RuntimeError("settings are not configured")

    def __call__(self, value):
        pass


settings = _LazyProxy()


class _Exits:
    """Attribute access that ends the process, as a lazily imported script
    with ``sys.exit(main())`` at module level does."""

    def __getattr__(self, name):
        print("loading plugins...")
        raise SystemExit(0)


plugins = _Exits()


def fine(value):
    pass

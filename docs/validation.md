# Validation

sigdrift is checked against two independent sources of truth on real projects,
with [`tools/validate.py`](../tools/validate.py):

1. **Parsing.** Every name sigdrift reads from the docs should appear in the
   project's published Sphinx inventory (`objects.inv`), which Sphinx itself
   produced. A missing name usually means sigdrift got the module or class
   nesting wrong, or read text Sphinx doesn't build.
2. **Keyword decisions.** sigdrift decides each documented keyword with
   `inspect.signature().bind_partial()`. The harness decides again from the
   function's code object (argument names, positional-only count, `**kwargs`),
   following `__wrapped__` to the real function. Callables written in C or Rust
   have no code object and are counted separately.

## Results (2026-12-06)

43 projects plus CPython's docs. Packages were installed from PyPI wheels, and
docs were taken from the git tag of the installed version.

| | |
|---|---|
| Keyword decisions confirmed by the code-object check | **13,484 of 13,484** |
| Parsed names found in Sphinx's inventory | **18,759 of 19,154 (97.9%)** |
| Projects matching their inventory exactly | 27 |

The remaining inventory gaps have known causes outside sigdrift:

- funcy: the run set `default-module funcy`, while funcy's own inventory uses bare names.
- moderngl: the published docs are newer than the release that was checked.
- Sphinx: its test fixtures and deliberately rendered `:no-index:` examples.
- A few rare nesting patterns.

| Project | Directives parsed | In Sphinx's inventory | Keyword decisions confirmed | Not in Python (C/Rust) | Signatures checked | Unresolved |
|---|---|---|---|---|---|---|
| aiohttp | 349 | 349/349 | 571/571 | 0 | 182 | 2 |
| bitstring | 156 | 156/156 | 166/166 | 0 | 109 | 0 |
| CPython (Doc/) | 7862 | 7652/7669 | 5352/5352 | 1402 | 3187 | 995 |
| cpython-before | 7862 | 7648/7669 | 5352/5352 | 1402 | 3187 | 995 |
| cryptography | 768 | 767/768 | 471/471 | 407 | 465 | 4 |
| distlib | 118 | 118/118 | 114/114 | 0 | 66 | 0 |
| doit | 10 | 1/2 | – | 0 | 0 | 0 |
| eventlet | 16 | 16/16 | 23/23 | 0 | 11 | 0 |
| funcy | 163 | 0/163 | 231/231 | 5 | 143 | 0 |
| h5py | 74 | 74/74 | 102/102 | 13 | 51 | 0 |
| llvmlite | 105 | 101/101 | 79/79 | 0 | 43 | 2 |
| lmfit | 4 | 2/4 | – | 0 | 0 | 2 |
| moderngl | 126 | 30/126 | 2/2 | 0 | 1 | 49 |
| multidict | 42 | 37/37 | – | 1 | 1 | 4 |
| mutagen | 6 | 6/6 | – | 0 | 0 | 1 |
| numba | 125 | 119/119 | 143/143 | 1 | 82 | 16 |
| pebble | 23 | 23/23 | 27/27 | 0 | 10 | 0 |
| Pillow | 72 | 66/72 | 145/145 | 7 | 38 | 8 |
| psycopg | 13 | 9/10 | 20/20 | 0 | 8 | 3 |
| psycopg2 | 112 | 112/112 | 20/20 | 0 | 7 | 21 |
| pycryptodome | 21 | n/a | 12/12 | 1 | 8 | 4 |
| pygame | 802 | 735/743 | – | 0 | 0 | 16 |
| pyinstaller | 3 | 3/3 | – | 0 | 0 | 1 |
| pynacl | 59 | 59/59 | 118/118 | 0 | 40 | 0 |
| pyopencl | 187 | 186/186 | 148/148 | 61 | 79 | 17 |
| pyOpenSSL | 8 | 8/8 | 2/2 | 0 | 1 | 0 |
| pyro5 | 21 | 21/21 | – | 0 | 0 | 9 |
| pysam | 3 | 3/3 | – | 0 | 0 | 1 |
| pyserial | 87 | 86/87 | 63/63 | 3 | 40 | 4 |
| pytest | 11 | 11/11 | – | 9 | 4 | 0 |
| python-rapidjson | 18 | 18/18 | – | 6 | 3 | 4 |
| scapy | 8 | 8/8 | – | 0 | 0 | 8 |
| scrapy | 114 | 114/114 | 53/53 | 2 | 26 | 21 |
| setuptools | 101 | 101/101 | 106/106 | 0 | 71 | 4 |
| simplejson | 13 | 13/13 | 113/113 | 0 | 13 | 0 |
| sphinx | 139 | 50/128 | 8/8 | 11 | 13 | 23 |
| tenacity | 12 | 6/6 | – | 0 | 0 | 12 |
| tornado | 12 | 12/12 | – | 0 | 0 | 1 |
| trio | 13 | 13/13 | 3/3 | 0 | 3 | 2 |
| ua-parser | 3 | n/a | – | 0 | 0 | 2 |
| yarl | 29 | 26/26 | 40/40 | 0 | 19 | 0 |

## Bugs this found (fixed after 0.5.0)

- Example directives inside `::` literal blocks and `code-block`s were read as
  real ones (Sphinx's docs).
- `automodule`, `autoclass` and `autoexception` didn't set the module or class
  for hand-written directives inside them (tornado, psycopg2, scrapy).
- A dotted name under a module of the same prefix was reported with the module
  twice (`asyncio.asyncio.subprocess.Process`). sigdrift now follows Sphinx: a
  submodule path is complete, and `datetime.now` under `datetime` is
  `datetime.datetime.now`.
- A function in a class body documented with `.. function::` lost its first
  parameter, as if it were `self` (numba's `cuda.shared.array`).
- `__name` parameters, positional-only by typing convention and stored as
  `_Class__name`, were reported as renamed instead of positional-only
  (psycopg's Protocol classes).

## Running it

```console
$ python tools/validate.py aiohttp path/to/aiohttp out.json \
    --inventory https://docs.aiohttp.org/en/stable/objects.inv
```

Run it with the Python environment that has the project and sigdrift
installed. `--inventory` also takes a local `objects.inv` file. Set
`SIGDRIFT_SRC=/path/to/sigdrift/src` to test an unreleased checkout.

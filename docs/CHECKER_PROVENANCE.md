# Where the vendored checker comes from

`core/vendor/motioncheck/` holds 21 modules of the MotionCheck checker 0.7.0rc1, the same ones as in `workbench/app/motioncheck/`. They come from
the owner's own checker repository, byte for byte, with one exception.

## Two edited docstrings

Example file names in the module docstrings of `identity.py` and `rules.py` named private projects. They were replaced by neutral names. No other
file of the checker was touched, and in these two nothing but the docstring:

| file | changed lines | SHA-256 before | SHA-256 now |
|---|---|---|---|
| `core/vendor/motioncheck/identity.py` | 54 | `17fb8d10497e51332c1bb879ec90b5fa51ddc323ced612882f38561c6f24b9dc` | `1322df3cd896fcb150be9a3799904ad5c077bb6b68d01b8c3d40c4d1f0bc4afb` |
| `core/vendor/motioncheck/rules.py` | 4, 5 | `6270015779288753e3956cbd070b10a1009568911adb6e019a4b5d5a595cd119` | `1a0aad26596ca3717de1bba2ab60aff545ed3e20b83619a19fd87e44104c2306` |
| `workbench/app/motioncheck/identity.py` | 54 | `17fb8d10497e51332c1bb879ec90b5fa51ddc323ced612882f38561c6f24b9dc` | `1322df3cd896fcb150be9a3799904ad5c077bb6b68d01b8c3d40c4d1f0bc4afb` |
| `workbench/app/motioncheck/rules.py` | 4, 5 | `6270015779288753e3956cbd070b10a1009568911adb6e019a4b5d5a595cd119` | `1a0aad26596ca3717de1bba2ab60aff545ed3e20b83619a19fd87e44104c2306` |

**The code is the same.** `tools` of the public tree cannot repeat this comparison, because the earlier files are not in it; it was made when the tree
was put together, with CPython 3.13.9, and it stops the assembly of the tree when one part does not hold:

1. the syntax trees of the old and the new file are equal (`ast.dump`) once the texts of the docstrings are left out;
2. the code objects compiled from them are equal in every part (byte code, names, constants, variables, flags, exception tables, all nested
   functions and classes), again without the docstring texts;
3. the files have the same number of lines, so line numbers in messages stay the same.

**Can the changed text reach a user?** Neither docstring is printed: the help texts of the command line come from the docstrings of `cli.py`,
`project.py`, `report.py`, `compare.py`, `doctor.py`, `init.py`, `reexport.py` and `holes/`, which are unchanged. `identity.py` and `rules.py` do not
use `__doc__`, and no other module reads it from them.

Other modules mention Circuitique (`cli.py`, `pair.py`). That is the public project whose results the command `pair` reads; the name is part of
the program's output and stays.

## The pins

`core/release/CHECKER_PINS.json` holds the SHA-256 of all 21 modules; the core's build and every start of the core compare them.
`tools/update_pins.py --check` compares both products.

| module | SHA-256 |
|---|---|
| `motioncheck/__init__.py` | `c921808062ccc2e769c8307521ded7410bbac1cc57469beb8006566610cb9acb` |
| `motioncheck/check.py` | `3ab2c8e005a71edd730c4fc4c4ef65a6939608fa93aea32e44339e69b32eb459` |
| `motioncheck/datums.py` | `f04d20a1b0139a0281ab326f2d63b04aa692cb5e645e687bb8f4afb2abc186fa` |
| `motioncheck/engine.py` | `271e2af8ecdf729f7afe5584b8a21705c8990c18621794201032513bd5998457` |
| `motioncheck/envelopes.py` | `3cd146d4f7d1864de27fc45f17b9e1c648bb5e44e6402d1ac28cbd5042db9003` |
| `motioncheck/errors.py` | `d6d3d9d2f122fefbb98aba7fb113ac241949bd838822d25e7139d26351892e7d` |
| `motioncheck/groups.py` | `af9dc56ae111373845bb78d3251819495f90f92044eafd1b3beda713f73d7684` |
| `motioncheck/identity.py` | `1322df3cd896fcb150be9a3799904ad5c077bb6b68d01b8c3d40c4d1f0bc4afb` |
| `motioncheck/mating.py` | `08357b7d8a17e33ea2838007366cad246b4e1a2daa102aa5cf7dbec16c07aea5` |
| `motioncheck/procedure.py` | `18ffa944b204a87252fe0d160485fdf907ffc5237c6de93fc530551d31790a22` |
| `motioncheck/project.py` | `be62e8f39ec67930922cbcfead953f70d0d9e8102c1ec4fc5853155b9999ff41` |
| `motioncheck/project_types.py` | `cb2cfb822eb5499edf97b5911812a958b0526a14037dcb9a2fe7cea172127bf9` |
| `motioncheck/replay.py` | `326061d396e0c64ad2c033de418b28596d7ba435b81a02c7e9a3623e79c4bb1d` |
| `motioncheck/rules.py` | `1a0aad26596ca3717de1bba2ab60aff545ed3e20b83619a19fd87e44104c2306` |
| `motioncheck/seat.py` | `1d87d48cef6174ccd397b9ebd7009fa85f6c96674b53c6fd223b6efab42bad09` |
| `motioncheck/seat_variation.py` | `d2e5ef818b3aa80996f76c8ff5e41f8be2912a2f3feee6730797384897a6ab67` |
| `motioncheck/sections.py` | `74873f7fd8284a7d3c3f61196db277c8154cfe073665cae7d13d196afffba4f6` |
| `motioncheck/slide.py` | `138ae5c677fa39cbbb7e76556ba589543af2eab2076f7d867ef310ef4be6ae20` |
| `motioncheck/step_loader.py` | `b5f5522d4046cd62a0b161cb703dbcf55ab7f61e4eca415c7656dcb7aeccb725` |
| `motioncheck/swing.py` | `7accb90818fac098e9eb713e9796abef97100c8b7bd6dcdb93e50a030fff924e` |
| `motioncheck/witnesses.py` | `3bc94c4de61be9ca9eb1616ef10138c7a82eab8224aafe52b7e5a216c822809d` |

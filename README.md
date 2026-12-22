<p align="center">
  <img src="docs/Logo/drapy-badge.svg" alt="Drapy" width="180">
</p>

<p align="center">
  <a href="https://github.com/richenberg/Drapy/releases/latest"><img src="https://img.shields.io/github/v/release/richenberg/Drapy?style=flat-square&color=8E44AD&label=Download" alt="Download"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-GPL--3.0-8E44AD?style=flat-square" alt="License: GPL-3.0"></a>
  <a href="https://www.blender.org/"><img src="https://img.shields.io/badge/Blender-5.1%2B-E87D0D?style=flat-square" alt="Blender 5.1+"></a>
  <a href="https://discord.gg/y8JbC4UEYw"><img src="https://img.shields.io/badge/Discord-The%20Richenberg%20Den-5865F2?style=flat-square" alt="Discord"></a>
</p>

# Drapy

A Blender addon that fits 3D clothing to a character body and transfers skinning
weights. Pure Python and numpy, no network calls, no account, no login. Tested on
Blender 5.1.1 with Python 3.13 and numpy 2.3.

A plain shrinkwrap is not enough on its own: it flattens the garment's
thickness, melts the rigid parts and stretches triangles until they fold over.
So the shrinkwrap is only the first of four stages, and the four run in short
alternating cycles rather than once in sequence.

```
Body mesh + garment mesh
        |
        v
  projection  ->  rigidity  ->  relaxation  ->  depenetration     (short cycles)
                                                  + probes inside the faces
        |
        v
  weight transfer
```

## What it does

* Fits a garment to a body while keeping the garment's own looseness, so a coat
  stays a coat instead of collapsing into a catsuit.
* Keeps buckles, buttons, plates and pockets rigid by solving a best rigid
  transform per painted cluster.
* Handles the T-pose garment on an A-pose body problem, in both of its forms
  (rig resting in T-pose, and rig resting in A-pose).
* Drops a too-high bust cup onto the character's chest with a single Empty as a
  marker, no painting involved.
* Transfers weights with per vertex uncertainty, smoothing only where the
  interpolation is in doubt.
* Lets you pull a spot into place by hand with a brush, solving only the
  brushed patch so the rest of the garment stays exactly where you left it.
  The stroke says where the fabric goes, the body says how it sits there, and
  one drag can be mirrored onto the other side.
* Keeps the shape the garment arrived in, so one button puts it back and you
  can start the fit over instead of correcting a result you do not want.
* Catches what passes **between** two garment vertices, by probing inside the
  faces the body actually crosses. A wrist or a shin narrower than the face it
  comes through is invisible to a test that only looks at vertices.
* Can hold the garment square, keeping every small patch of it the shape it
  started as, which is the one thing edge length and curvature cannot do. Off
  by default: it costs edge length distortion to buy it, and the numbers for
  that trade are in the documentation rather than hidden.
* Can keep the garment from passing through itself, which is what two layers
  pulled onto the same patch of body do. Off by default, and it does not undo a
  tangle the garment arrived with.
* Offers two relaxations rather than one, with the choice written down: the
  springs, which let cloth stretch on its way up over a relief, and as rigid as
  possible, which holds the original shape everywhere instead. Each wins on a
  different fixture, and the documentation says which and by how much.

## What it does not do

The honest list, measured against the commercial tool:

* No dynamic cloth simulation. The relaxation here is quasi static, with no
  drape or inertia. Blender's own Cloth modifier is mature and covers that case.
* No layering, so no collision between several stacked garments.
* No rigless pose warp. Baking to rest pose needs bones and weights to invert.
* No landmark auto rigging, which is pointless when the body already has a rig.
* No marketplace, no AI mesh generation, no mocap plugins.

## Install

Blender 4.2 and newer install it as an extension, from a zip:

```bash
bash tools/build_extension.sh
```

That writes `dist/drapy-0.1.0.zip`, which you drag onto Blender's window, or
pick under `Edit > Preferences > Add-ons > Install from Disk`. Blender builds
the zip itself, so a manifest it would reject never gets as far as a release.

The other way, and the one to use while editing the source, is to copy
`drapy/` into Blender's addons folder. On Windows:

```powershell
powershell -ExecutionPolicy Bypass -File tools\install.ps1
```

By hand, the destination is:

```
%APPDATA%\Blender Foundation\Blender\5.1\scripts\addons\drapy
```

Then enable it under `Edit > Preferences > Add-ons`, searching for "Drapy". The
panel shows up in the 3D viewport sidebar (press **N**) under the **Drapy** tab.

Blender always reads the installed copy, never this repo. If you edit the source
you have to install again and restart Blender, or press F3 and run Reload
Scripts. Running stale code has cost real debugging time here, see
[docs/development.md](docs/development.md).

## Quick start

1. Pick **Body** (the body mesh) and **Garment** (the garment).
2. Click **Fit to body**.
3. Under *Weights*, click **Transfer weights**.

That covers a garment already modelled around the right pose. For everything
else, including sleeves that will not leave the torso, breasts poking through
the fabric and garments that arrive in the wrong pose, read the tutorial.

The interface and the documentation are both in English. The original
Portuguese write up of the project is kept in full under `docs/`, unchanged.

## Documentation

| File | What is in it |
|---|---|
| [docs/tutorial.md](docs/tutorial.md) | Step by step, from first fit to the hard cases |
| [docs/algorithm.md](docs/algorithm.md) | How the four stages work and why each decision was made |
| [docs/troubleshooting.md](docs/troubleshooting.md) | Symptom to fix, with the measurement behind each one |
| [docs/testing.md](docs/testing.md) | The 18 headless tests and what each one locks down |
| [docs/development.md](docs/development.md) | Layout, install loop, and the traps that cost time |
| [docs/README.pt-BR.md](docs/README.pt-BR.md) | The original Portuguese write up, kept in full |

## Tests

```bash
bash tools/run_tests.sh
```

Twenty three headless Blender tests, most of them regressions for bugs that
actually
happened. They cover numerical stability, penetration, rigid shape
preservation, edge stretch and weight correctness. See [docs/testing.md](docs/testing.md) for
how to run them one at a time and for the two exit codes that look like failures
and are not.

## Getting help

- **[Discord](https://discord.gg/y8JbC4UEYw)** — the `#drapy-help` channel in The Richenberg Den. Post the body, the garment and what you tried; a screenshot of the fit says more than a description of it.
- **[Issues](https://github.com/richenberg/Drapy/issues)** — bugs and suggestions.

## License

GPL-3.0-or-later, full text in [LICENSE](LICENSE). A Blender addon that imports
`bpy` is a derived work of Blender, which is GPL, so this is the natural choice.
It also makes it possible to reuse code from other addons in the ecosystem.

Credits and references are at the end of [docs/algorithm.md](docs/algorithm.md).

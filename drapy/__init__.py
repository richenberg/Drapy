"""Drapy: automatic 3D garment fitting to a character body, inside Blender.

Four stages, run in short alternating cycles: projection (shrinkwrap), rigidity
by clusters, cloth relaxation and depenetration. Plus weight transfer with an
uncertainty estimate. The pipeline design follows METATAILOR, a third party
commercial tool used as a reference; no code was copied from it.

Everything runs locally. Nothing is sent over the network.

Documentation: https://github.com/richenberg/Drapy

SPDX-License-Identifier: GPL-3.0-or-later

Copyright (C) 2026 the Drapy authors.

This program is free software: you can redistribute it and/or modify it under
the terms of the GNU General Public License as published by the Free Software
Foundation, either version 3 of the License, or (at your option) any later
version. It is distributed in the hope that it will be useful, but WITHOUT ANY
WARRANTY. See the GNU General Public License for more details; a copy ships
with this program, in the LICENSE file.
"""

bl_info = {
    "name": "Drapy",
    "author": "Recomp local",
    "version": (0, 1, 0),
    "blender": (4, 2, 0),
    "location": "Viewport 3D > barra lateral (N) > Drapy",
    "description": "Ajusta roupas ao corpo: shrinkwrap, rigidez, relaxação, despenetração e transferência de pesos",
    "doc_url": "https://github.com/richenberg/Drapy",
    "license": "SPDX:GPL-3.0-or-later",
    "category": "Object",
}

# Recarregar o addon durante o desenvolvimento precisa reimportar os submódulos,
# senão o Blender serve as versões antigas que já estão em sys.modules.
if "props" in locals():
    import importlib
    for _m in ("core.meshdata", "core.project", "core.rigidity", "core.relax",
               "core.depen", "core.weights", "core.pipeline",
               "core.markers", "core.posewarp", "core.brush",
               "props", "ops", "ui"):
        _mod = locals().get(_m.split(".")[-1])
        if _mod is not None:
            importlib.reload(_mod)

from . import ops, props, ui  # noqa: E402

_MODULES = (props, ops, ui)


def register():
    for m in _MODULES:
        m.register()


def unregister():
    for m in reversed(_MODULES):
        m.unregister()

"""Diagnostic for chest clipping. READ ONLY: nothing is changed and nothing is saved.

How to use it, in the Blender session where the problem shows up:

    Scripting > Open > this file > Run

Pick Body and Garment in the Drapy panel first. The output goes to the system
console (Window > Toggle System Console) and to the Info editor as well.

It answers, in order, the only question that matters: is the garment going
through the chest *right now*, and if it is, is that the fit or the weights?
"""

import numpy as np
import bpy
from mathutils import Vector, bvhtree


def ev(obj, dg):
    """Vertices and triangles of the object as it looks on screen, in world space."""
    eo = obj.evaluated_get(dg)
    me = eo.to_mesh()
    mw = obj.matrix_world
    P = np.array([list(mw @ v.co) for v in me.vertices])
    me.calc_loop_triangles()
    T = [tuple(t.vertices) for t in me.loop_triangles]
    eo.to_mesh_clear()
    return P, T


def main():
    s = bpy.context.scene.drapy
    body, garment = s.body, s.garment
    if body is None or garment is None:
        print("### pick Body and Garment in the Drapy panel first")
        return

    dg = bpy.context.evaluated_depsgraph_get()
    BP, BT = ev(body, dg)
    GP, _ = ev(garment, dg)
    print("### body %s (%d v)   garment %s (%d v)" % (body.name, len(BP), garment.name, len(GP)))

    bvh = bvhtree.BVHTree.FromPolygons([Vector(p) for p in BP], BT)

    # --- where the chest is, according to the body's own weights ---
    gi = {g.name: g.index for g in body.vertex_groups}
    bset = {i for n, i in gi.items() if "breast" in n.lower() or "peito" in n.lower()}
    if not bset:
        print("### the body has no breast group; using the top third of the torso")
        zlo, zhi = BP[:, 2].min(), BP[:, 2].max()
        zlo, zhi = zlo + 0.76 * (zhi - zlo), zlo + 0.90 * (zhi - zlo)
    else:
        w = np.zeros(len(body.data.vertices))
        for vi, v in enumerate(body.data.vertices):
            w[vi] = sum(g.weight for g in v.groups if g.group in bset)
        chest = BP[: len(w)][w > 0.05]
        zlo, zhi = float(chest[:, 2].min()), float(chest[:, 2].max())
        print("### breast bones: %s" % sorted(n for n in gi if "breast" in n.lower()))
    print("### chest band: z %.3f .. %.3f" % (zlo, zhi))

    # --- penetration right now, in the pose on screen ---
    band = (GP[:, 2] >= zlo - 0.03) & (GP[:, 2] <= zhi + 0.03)
    sd = []
    for i in np.where(band)[0]:
        loc, nrm, _, _ = bvh.find_nearest(Vector(GP[i]), 0.3)
        if loc is None:
            continue
        sd.append(float(np.dot(GP[i] - np.array(loc), np.array(nrm))))
    sd = np.array(sd)
    if len(sd) == 0:
        print("### no garment vertex in the chest band: wrong piece?")
        return
    inside = sd < 0
    print("### %d garment vertices in the chest band" % len(sd))
    print("### GOING THROUGH RIGHT NOW: %d (%.1f%%)" % (inside.sum(), 100 * inside.mean()))
    if inside.any():
        print("### worst penetration: %.1f mm   mean of the ones inside: %.1f mm"
              % (-sd.min() * 1000, -sd[inside].mean() * 1000))
    print("### clearance of the ones outside: median %.1f mm" %
          (np.median(sd[~inside]) * 1000 if (~inside).any() else 0.0))

    # --- the same measurement with the skeleton at REST ---
    arm = next((m.object for m in body.modifiers if m.type == "ARMATURE" and m.object), None)
    if arm is None:
        return
    print("### skeleton: %s   pose_position=%s" % (arm.name, arm.data.pose_position))
    posed = [pb.name for pb in arm.pose.bones if pb.matrix_basis != pb.matrix_basis.Identity(4)]
    print("### bones away from rest (%d): %s" % (len(posed), posed[:12]))
    breast_posed = [n for n in posed if "breast" in n.lower()]
    print("### BREAST bones posed: %s" % (breast_posed or "none"))

    old = arm.data.pose_position
    try:
        arm.data.pose_position = "REST"
        dg2 = bpy.context.evaluated_depsgraph_get()
        dg2.update()
        BP2, BT2 = ev(body, dg2)
        GP2, _ = ev(garment, dg2)
        bvh2 = bvhtree.BVHTree.FromPolygons([Vector(p) for p in BP2], BT2)
        sd2 = []
        for i in np.where(band)[0]:
            loc, nrm, _, _ = bvh2.find_nearest(Vector(GP2[i]), 0.3)
            if loc is None:
                continue
            sd2.append(float(np.dot(GP2[i] - np.array(loc), np.array(nrm))))
        sd2 = np.array(sd2)
        ins2 = sd2 < 0
        print("### AT REST: going through %d (%.1f%%), worst %.1f mm"
              % (ins2.sum(), 100 * ins2.mean(), -sd2.min() * 1000 if len(sd2) else 0))
    finally:
        arm.data.pose_position = old
        bpy.context.evaluated_depsgraph_get().update()

    # --- verdict ---
    print("### ---------------- verdict ----------------")
    if inside.sum() == 0:
        print("### nothing is going through: what you see is shading or thickness, not geometry.")
    elif ins2.sum() > 0.5 * inside.sum():
        print("### it goes through AT REST too -> this is the FIT, and almost always")
        print("### the MATCH rather than the distance: over the breast the closest")
        print("### point on the body is the rib underneath it. Open the Bust panel,")
        print("### mark the cup on the piece and hit Fit again. Raising the")
        print("### 'Minimum clearance' alone will not help, because the target is wrong.")
    else:
        print("### it only goes through in the pose -> this is the WEIGHTS: the garment")
        print("### does not follow the chest. Mark the cup in the Bust panel and")
        print("### transfer the weights again; they will come from the breast bones")
        print("### instead of the torso ones.")

    # --- how much breast weight the garment got ---
    ggi = {g.name: g.index for g in garment.vertex_groups}
    gb = {i for n, i in ggi.items() if "breast" in n.lower()}
    if gb:
        tot = nv = 0.0
        for v in garment.data.vertices:
            x = sum(g.weight for g in v.groups if g.group in gb)
            tot += x
            nv += x > 0.01
        print("### garment: %d vertices with breast weight, sum %.1f" % (nv, tot))
    else:
        print("### the garment has NO breast group at all -> transfer the weights.")


main()

"""Scene properties, as they appear in the panel."""

from __future__ import annotations

import bpy
from bpy.props import (
    BoolProperty,
    EnumProperty,
    FloatProperty,
    IntProperty,
    PointerProperty,
    StringProperty,
)
from bpy.types import PropertyGroup

RIGIDITY_GROUP = "Drapy_Rigidity"
SHRINK_GROUP = "Drapy_ShrinkWeight"
BUST_GROUP = "Drapy_Bust"

# The addon was once called "metatailor_fit" and its groups carried an MT_
# prefix. Nobody who painted back then should lose that work just because the
# addon changed its name: the old names are still read, though never written.
LEGACY_GROUPS = {
    RIGIDITY_GROUP: "MT_Rigidity",
    SHRINK_GROUP: "MT_ShrinkWeight",
    BUST_GROUP: "MT_Bust",
}

# Bone and group names that mean the bust. "chest" is deliberately left out:
# in many rigs that is the ribcage bone rather than the breast, and including
# it would make the paired region swallow the whole torso.
BUST_WORDS = ("breast", "peito", "seio", "bust", "boob", "bosom", "mama")


def _is_mesh(self, obj):
    return obj.type == "MESH"


class DrapySettings(PropertyGroup):
    # ------------------------------------------------------------- objects
    body: PointerProperty(
        name="Body",
        description=(
            "The character mesh, used as the target. Nothing in it is "
            "modified: the addon only reads the surface and the weights"
        ),
        type=bpy.types.Object,
        poll=_is_mesh,
    )
    garment: PointerProperty(
        name="Garment",
        description=(
            "The piece to fit. This is the mesh the addon CHANGES. Make a "
            "copy first if you want to keep the original"
        ),
        type=bpy.types.Object,
        poll=_is_mesh,
    )

    # ----------------------------------------------------------------- fit
    preserve_looseness: BoolProperty(
        name="Preserve looseness",
        description=(
            "Keeps each vertex's own clearance: the loose hem, the open "
            "front, the wide sleeve. TURN OFF only for skin tight pieces. "
            "With it off, a coat becomes a catsuit"
        ),
        default=True,
    )
    tighten: FloatProperty(
        name="Tighten",
        description=(
            "Tightens the piece gradually, even with Preserve looseness on. "
            "0 (default) tightens nothing and respects the original drape; "
            "1 takes every vertex down to Minimum clearance, as if looseness "
            "were off. Use small values, 0.1 to 0.3, to take a piece in "
            "without losing its shape"
        ),
        default=0.0, min=0.0, max=1.0, precision=2,
    )
    offset: FloatProperty(
        name="Minimum clearance",
        description=(
            "How far the garment stays off the skin, at the least. Default "
            "4 mm. This is what keeps the piece from flattening against the "
            "body. RAISE it (8 to 15 mm) if skin shows through the fabric, or "
            "if the piece has thickness of its own. "
            "If the problem is only at the chest, do not raise this: use the "
            "Bust panel, because there it is the target that is wrong, not "
            "the distance to it"
        ),
        default=0.004, min=0.0, max=0.5, step=0.01, precision=4, unit="LENGTH",
    )
    max_distance: FloatProperty(
        name="Search range",
        description=(
            "How far to look for the body from each garment vertex. Default "
            "25 cm. Vertices that find no body within that stay where they "
            "are, and the report says how many. "
            "RAISE it if the piece starts far from the body and parts of it "
            "do not move. LOWER it only as a last resort: for a sleeve "
            "grabbing the torso the right cure is Match along the normal, not "
            "a shorter range"
        ),
        default=0.25, min=0.001, max=10.0, precision=3, unit="LENGTH",
    )
    require_face: BoolProperty(
        name="Require a real face",
        description=(
            "Before pushing a vertex, confirms with a ray that there is body "
            "surface in the direction of the correction. On by default. "
            "Protects against an OPEN BORDER in the body mesh: on a torso cut "
            "at the waist, the nearest point to a vertex just above the cut "
            "is the rim, and the rim's normal says that vertex is 30 cm "
            "INSIDE the body, so the correction teleports it away. "
            "On a closed mesh it changes nothing, measured: difference 0.0 m, "
            "and it costs around 2% of the time on a 12 thousand vertex "
            "shell. TURN IT OFF only if your body is closed and you want "
            "those 2% back"
        ),
        default=True,
    )
    guided_rays: BoolProperty(
        name="Match along the normal",
        description=(
            "Decides WHICH PART OF THE BODY each vertex matches by casting a "
            "ray into the piece, against its own normal, instead of taking "
            "the nearest point on the body. On by default. "
            "In the armpit and at the neckline a vertex sits between two "
            "surfaces facing each other: the sleeve is between arm and torso, "
            "and if the torso is nearer, the correction pushes the sleeve "
            "into the arm. The garment's normal knows the answer, because the "
            "body it dresses is on its inside. "
            "TURN IT OFF if the fit is too slow (it costs around 10%) or if "
            "the piece has flipped normals, where the guide points the wrong "
            "way and the nearest point is the better answer. "
            "Only has an effect with Preserve looseness ON"
        ),
        default=True,
    )
    normal_tolerance: FloatProperty(
        name="Normal tolerance",
        description=(
            "How much the garment normal and the body normal have to agree "
            "for a hit to count, as a cosine: 0 accepts anything up to 90°, "
            "1 demands identical directions, -1 accepts anything at all. "
            "RAISE it (0.3 to 0.5) if the back of the piece is grabbing the "
            "chest, or the front grabbing the back. "
            "Only has an effect with Preserve looseness OFF"
        ),
        default=0.0, min=-1.0, max=1.0, precision=2,
    )
    step: FloatProperty(
        name="Step",
        description=(
            "How much of the way to the target to travel per iteration. "
            "Default 0.6. Moving in steps lets the relaxation keep up and "
            "keeps the mesh from folding onto itself. "
            "LOWER it (0.3) if the piece is bunching up or making odd "
            "creases; raise it only if the fit is stopping halfway"
        ),
        default=0.6, min=0.05, max=1.0, precision=2,
    )
    iterations: IntProperty(
        name="Iterations",
        description=(
            "How many times to repeat the whole cycle: project, apply "
            "rigidity, relax and depenetrate. Default 6. "
            "RAISE it (10 to 15) if penetration is left over or the piece has "
            "not reached the body. Each iteration costs about the same, so "
            "doubling the number doubles the wait"
        ),
        default=6, min=1, max=60,
    )

    # ------------------------------------------------------------ rigidity
    use_rigidity: BoolProperty(
        name="Use rigidity",
        description=(
            f"Reads the '{RIGIDITY_GROUP}' vertex group on the garment. "
            "Whatever you paint there moves as a solid piece: it rotates and "
            "travels, but does not deform or change size. It is for buckles, "
            "buttons, plates and pockets, which a plain shrinkwrap melts"
        ),
        default=True,
    )
    rigidity_spread: IntProperty(
        name="Spread",
        description=(
            "Expands the rigid region by this many rings of vertices around "
            "what you painted, fading out. Default 0, no spread. "
            "RAISE it (2 to 4) when the edge of a hard piece wrinkles: the "
            "fabric right around it needs a transition"
        ),
        default=0, min=0, max=20,
    )
    rigidity_threshold: FloatProperty(
        name="Threshold",
        description=(
            "Minimum weight for a vertex to count as rigid. Default 0.05. "
            "Connected rigid vertices form a cluster, and a cluster moves as "
            "one solid piece. "
            "RAISE it if faint paint along the edges is gluing neighbouring "
            "hard pieces into a single block"
        ),
        default=0.05, min=0.0, max=1.0, precision=3,
    )

    # ------------------------------------------------------ shape matching
    shape_match: BoolProperty(
        name="Keep the local shape",
        description=(
            "Gives every vertex a small patch of its neighbours and keeps that "
            "patch the shape it started as, free to rotate and travel. "
            "Rigidity does this for what you painted, from one solid piece; "
            "this does it weakly everywhere, and it is the only stage that "
            "objects to SHEAR, which is the garment going out of square with "
            "every edge still at its proper length. "
            "TURN IT ON when a sleeve or a panel arrives skewed, with the "
            "seams no longer running where they were drawn"
        ),
        default=False,
    )
    shape_strength: FloatProperty(
        name="Strength",
        description=(
            "How much of the way towards the remembered shape each pass "
            "travels. Default 0.5. It is a preference and not a constraint: "
            "the projection and the relaxation both run after it and have the "
            "last word, which is deliberate, since cloth that will not shear "
            "is not cloth. "
            "LOWER it if the piece stops reaching the body"
        ),
        default=0.5, min=0.0, max=1.0, precision=2,
    )
    shape_rings: IntProperty(
        name="Patch size",
        description=(
            "How many rings of neighbours go into each vertex's patch. "
            "Default 1, which is the vertex and the ring around it. "
            "RAISE it to 2 to carry shape further per pass, on a dense mesh "
            "where one ring is a few millimetres across. It costs: the "
            "patches hold about 19 vertices instead of 7"
        ),
        default=1, min=1, max=3,
    )
    shape_iterations: IntProperty(
        name="Passes",
        description=(
            "Passes per cycle. Default 1. Each pass moves information one "
            "ring, so shape spreads slowly and the cycles do most of the "
            "work. "
            "RAISE it if skew survives the whole fit; lower it if the fit "
            "turned slow"
        ),
        default=1, min=0, max=10,
    )

    # ------------------------------------------------------ self collision
    self_collide: BoolProperty(
        name="Self collision",
        description=(
            "Keep the garment from passing through itself. Two layers of cloth "
            "pulled onto the same patch of body end up inside each other, and "
            "nothing else in the solver looks for that. OFF by default: it "
            "rebuilds a tree of the garment every pass, which is most of what "
            "a fit costs once it is on, and a piece with no folds has nothing "
            "for it to find"
        ),
        default=False,
    )
    self_thickness: FloatProperty(
        name="Thickness",
        description=(
            "How far apart two layers are kept, in metres. Think of it as the "
            "thickness of the fabric. Too small and layers sit visibly on top "
            "of each other; too large and a deliberate fold, a collar or a "
            "lapel, gets pushed open"
        ),
        default=0.002, min=0.0001, max=0.05, precision=4, unit="LENGTH",
    )
    self_strength: FloatProperty(
        name="Strength",
        description=(
            "How much of the correction each pass applies. 1 moves a crossed "
            "layer the whole way back. LOWER it if a fold pops open suddenly "
            "instead of easing apart"
        ),
        default=1.0, min=0.0, max=1.0, precision=2,
    )
    self_iterations: IntProperty(
        name="Passes per cycle",
        description=(
            "How many times a cycle the garment is checked against itself. One "
            "is usually enough, because the whole fit runs several cycles. "
            "Each pass costs another tree build, so raise it only if layers "
            "are still crossing at the end"
        ),
        default=1, min=1, max=8,
    )
    self_edges: BoolProperty(
        name="Edge against edge",
        description=(
            "Also separate two layers that cross with no corner of either "
            "inside the other, like the bars of a cross. The main test asks "
            "whether a corner is inside the other layer, and across a "
            "crossing of that shape the answer is no for every corner of "
            "both. ON: it only ever looks at the crossings the main test "
            "could not see, so it costs almost nothing and changes nothing "
            "elsewhere"
        ),
        default=True,
    )

    # ---------------------------------------------------------- relaxation
    relax_method: EnumProperty(
        name="Method",
        description="Which relaxation runs after the garment has been pulled in",
        items=[
            ("springs", "Springs",
             "Edge length inside a free band, plus local curvature. The "
             "default, and the one every measurement in the documentation was "
             "taken with. The band is what lets cloth stretch on its way up "
             "over a bulge, which is the whole reason a loose piece reaches a "
             "relief at all"),
            ("arap", "As rigid as possible",
             "Holds the shape of each vertex's own patch instead, under a "
             "rotation, so edge length and curvature both follow from it and "
             "SHEAR is held as well, which the springs never hold. It has no "
             "free band, so it asks for the original shape back everywhere at "
             "full strength. Costs about 40% more a pass. Try it on a piece "
             "that comes out the wrong SHAPE; keep the springs for a piece "
             "that will not reach the body"),
        ],
        default="springs",
    )
    arap_strength: FloatProperty(
        name="ARAP strength",
        description=(
            "How far each pass travels towards what the rotations ask for. "
            "Default 1, the whole way, which is the ordinary Jacobi sweep. "
            "LOWER it if the piece judders or overshoots on a coarse mesh. "
            "It does nothing unless Method is set to as rigid as possible"
        ),
        default=1.0, min=0.0, max=1.0, precision=2,
    )
    relax_iterations: IntProperty(
        name="Iterations",
        description=(
            "Relaxation passes inside EACH fit cycle. Default 4. Relaxation "
            "redistributes the mesh after the projection has pulled on it. "
            "RAISE it if triangles are stretched or bunched up; 0 turns it "
            "off and usually leaves the piece looking torn"
        ),
        default=4, min=0, max=40,
    )
    stretch_stiffness: FloatProperty(
        name="Stretch",
        description=(
            "Strength of the edge length spring INSIDE the free band. "
            "Default 0.5. Anything outside the band is corrected at full "
            "strength regardless, and this control does not affect that. "
            "To make the piece cover a bulge use 'Stretch up to', not this "
            "one: measured, taking this to zero covers as much as the band "
            "does but distorts more (peak 3.87x against 3.26x)"
        ),
        default=0.5, min=0.0, max=1.0, precision=2,
    )
    limit_fold: BoolProperty(
        name="Prevent flipping",
        description=(
            "Checks every relaxation step and undoes, on the guilty triangles "
            "only, the part of the correction that turned a triangle inside "
            "out. On by default. Once a triangle flips, the bending stiffness "
            "starts defending the wrong shape from then on. "
            "What it is worth depends entirely on Probe inside the faces. "
            "With the probes OFF it is the safety net it was built to be: at "
            "20 relaxation iterations the smallest triangle area improves 13 "
            "fold, from 1.7e-07 to 2.2e-06. With the probes ON, which is the "
            "default, it buys nothing measurable, because the cloth now "
            "covers the relief and the fold it guards against never forms. "
            "It is left on because the probes can be turned off, and then it "
            "matters again. It costs 6% to 9% of the time. "
            "TURN IT OFF only to measure its effect, or if you need those 9% "
            "and the probes are on"
        ),
        default=True,
    )
    stretch_min: FloatProperty(
        name="Shrink down to",
        description=(
            "Floor of the free edge length band, in multiples of the "
            "original. Default 0.95: almost no room to SHRINK, on purpose. "
            "What buys bulge coverage is the ceiling; loosening the floor "
            "only let triangles collapse (measured: at 0.65 an edge shrank to "
            "0.10 of its original length, against 0.34 at 0.95). "
            "LOWER it if the piece needs to gather at a waist or a cuff; "
            "RAISE it if the fabric is bunching instead of settling"
        ),
        default=0.95, min=0.1, max=1.0, precision=2,
    )
    stretch_max: FloatProperty(
        name="Stretch up to",
        description=(
            "Ceiling of the free edge length band, in multiples of the "
            "original. Default 1.6 (may stretch by 60%). This is the lever "
            "for bulge COVERAGE: measured on the bust, 1.35 uncovers no more "
            "breast than the stiff spring does, and 1.6 takes it from 835 "
            "down to 694. "
            "RAISE it if the piece cannot climb over a bulge; LOWER it if "
            "triangles are stretched and the fabric is thinning. Above 1.6 "
            "coverage stopped improving in the tests"
        ),
        default=1.6, min=1.0, max=4.0, precision=2,
    )
    stretch_inner: FloatProperty(
        name="Spring inside the band",
        description=(
            "How much an edge is still pulled back to its original length "
            "while it is INSIDE the band. Default 0.08, weak on purpose, just "
            "enough to keep the mesh from drifting. "
            "RAISE it if the mesh is going irregular in an area with no "
            "bulge; 0 lets it go completely inside the band"
        ),
        default=0.08, min=0.0, max=1.0, precision=2,
    )
    bend_stiffness: FloatProperty(
        name="Bend",
        description=(
            "How strongly each region's original curvature is preserved. "
            "Default 0.15. It holds creases and drape. "
            "RAISE it if the surface is rippling or wrinkling by itself; "
            "LOWER it if the piece is too stiff to follow the body"
        ),
        default=0.15, min=0.0, max=1.0, precision=2,
    )

    # ----------------------------------------------------------- paired bust
    use_bust: BoolProperty(
        name="Pair the bust",
        description=(
            "Ties the garment's bust region to the body's. Without it, a "
            "vertex over the breast finds the rib just below as its nearest "
            "point and settles there, leaving the breast outside the fabric"
        ),
        default=True,
    )
    bust_marker: PointerProperty(
        name="Marker",
        description=(
            "An Empty placed at the tip of the cup on the GARMENT, where it "
            "sits today. The addon takes two things from it: which part of "
            "the piece is the cup (a Radius around the marker) and where it "
            "has to go (the tip of the character's breast). "
            "Put the marker against the fabric, with surface snapping if you "
            "can. A marker left in the air a few centimetres off the cloth "
            "takes the cup with it, past the breast"
        ),
        type=bpy.types.Object,
    )
    bust_mirror: BoolProperty(
        name="Mirror",
        description=(
            "Gives you the marker on the other side automatically, reflected "
            "across the body's axis, so you only place one. "
            "The mirror is across the BODY's axis, not the scene's x=0, so "
            "the character can stand away from the origin. "
            "TURN IT OFF for an asymmetric chest and place the second marker "
            "by hand in Marker on the other side"
        ),
        default=True,
    )
    bust_marker_r: PointerProperty(
        name="Marker on the other side",
        description=(
            "The second marker, for when Mirror is off. It is only used in "
            "that case"
        ),
        type=bpy.types.Object,
    )
    bust_radius: FloatProperty(
        name="Radius",
        description=(
            "How much of the garment the marker takes with it. Default 8 cm. "
            "Near the marker the fabric is pulled in full and it lets go "
            "gradually towards the edge, leaving no crease. "
            "RAISE it if only the tip of the cup comes down and the rest "
            "stays behind. LOWER it if the piece is being pulled well past "
            "the chest, into the shoulder or the belly. The Check button says "
            "how many vertices were caught"
        ),
        default=0.08, min=0.005, max=0.5, precision=3, unit="LENGTH",
    )
    bust_body_marker: PointerProperty(
        name="Marker on the body",
        description=(
            "Optional, and almost never needed: an Empty at the tip of the "
            "breast on the BODY. It is only for rigs with no breast bone "
            "(breast, bust, boob, seio, peito…), where the addon cannot find "
            "the target on its own. The Check button tells you when that is "
            "the case. With Mirror on, this one is mirrored too"
        ),
        type=bpy.types.Object,
    )
    bust_offset: FloatProperty(
        name="Bust clearance",
        description=(
            "Clearance ON TOP of the rest of the piece, on the vertices "
            "marked as bust. Default 6 mm, added to Minimum clearance: with "
            "both at their defaults the cup sits 10 mm off the skin and the "
            "rest 4 mm. "
            "It applies both in the projection and in the depenetration. "
            "RAISE it if the nipple still shows through the fabric"
        ),
        default=0.006, min=0.0, max=0.1, precision=4, unit="LENGTH",
    )

    # ------------------------------------------------------- depenetration
    depenetrate: BoolProperty(
        name="Depenetrate",
        description=(
            "Last stage of each cycle: pushes out whatever ended up inside "
            "the skin. It is the safety net for armpits, crotches and "
            "creases. Turning it off almost always leaves penetration behind"
        ),
        default=True,
    )
    depen_margin: FloatProperty(
        name="Margin",
        description=(
            "How far from the skin to stop a vertex that was pushed out. "
            "Default 2 mm. "
            "Move it together with Minimum clearance: raising the clearance "
            "alone does little, because this stage runs last and brings the "
            "vertex back to the margin. For a piece with thickness, 5 mm"
        ),
        default=0.002, min=0.0, max=0.5, precision=4, unit="LENGTH",
    )
    depen_strength: FloatProperty(
        name="Strength",
        description=(
            "What fraction of the correction to apply per cycle. Default 1, "
            "which corrects everything at once. "
            "LOWER it (0.3 to 0.5) if the piece is jumping or jittering "
            "between iterations. It then converges more slowly, but steadily"
        ),
        default=1.0, min=0.0, max=1.0, precision=2,
    )
    depen_lower_fade: FloatProperty(
        name="Fade out at the bottom",
        description=(
            "Fades the depenetration out over the lower band of the piece, as "
            "a fraction of its height. 0.1 = the bottom 10%. Default 0. "
            "RAISE it to keep hems, cuffs and boot shafts from being inflated "
            "off the ankle"
        ),
        default=0.0, min=0.0, max=0.5, precision=2,
    )
    depen_upper_fade: FloatProperty(
        name="Fade out at the top",
        description=(
            "The same, over the upper band: 0.1 = the top 10%. Default 0. "
            "Useful for collars and armholes. "
            "CAREFUL on a short top: there the chest is in the upper band, "
            "and fading out sends the breast through the fabric"
        ),
        default=0.0, min=0.0, max=0.5, precision=2,
    )
    probe_faces: BoolProperty(
        name="Probe inside the faces",
        description=(
            "Tests points inside each face as well, not only its corners. "
            "Without this, anything thinner than a face can pass between two "
            "vertices and come through the fabric with all three corners "
            "still reading as outside: a wrist, a shin, a finger, the edge "
            "of a shoulder blade. "
            "Only the faces the body really crosses are tested, so on a piece "
            "that is already clean it costs almost nothing"
        ),
        default=True,
    )
    probe_levels: IntProperty(
        name="Probe detail",
        description=(
            "How far to subdivide a face the body is coming through. Each "
            "level splits it into four, and a level is only spent where the "
            "answer is still in doubt. Default 3, which finds something about "
            "an eighth of the width of the face it comes through. "
            "RAISE it if something thin still shows through a face much wider "
            "than it is; lower it if the fit turned slow on a heavy mesh"
        ),
        default=3, min=0, max=6,
    )

    # ------------------------------------------------------------- weights
    weight_search: FloatProperty(
        name="Search range",
        description=(
            "How far to look for skin to copy weights from. Default 10 cm. A "
            "vertex that finds no body within that radius gets no weight at "
            "all and does not follow the skeleton. "
            "RAISE it if parts of the garment stay put when the body moves"
        ),
        default=0.1, min=0.001, max=5.0, precision=3, unit="LENGTH",
    )
    weight_smooth: IntProperty(
        name="Smoothing",
        description=(
            "Smoothing passes, applied ONLY where the transfer was in doubt. "
            "Default 6. "
            "RAISE it if seams or hard creases show up when animating; "
            "LOWER it if the garment is too soft in detailed areas, such as "
            "fingers or the contour of the breast"
        ),
        default=6, min=0, max=40,
    )
    weight_uncertainty: FloatProperty(
        name="Doubt threshold",
        description=(
            "The level of uncertainty at which to start smoothing. Default "
            "0.35. Uncertainty comes from diverging normals, distance to the "
            "skin and disagreement with the neighbours. "
            "LOWER smooths more area; HIGHER keeps more definition and only "
            "touches what is genuinely doubtful"
        ),
        default=0.35, min=0.0, max=1.0, precision=2,
    )
    max_influences: IntProperty(
        name="Bones per vertex",
        description=(
            "At most how many bones may influence each vertex; the rest are "
            "dropped and the survivors renormalised. Default 4, which is what "
            "game engines usually accept. "
            "RAISE it to 8 if you are staying in Blender and notice quality "
            "loss at the shoulder or the hip. 0 prunes nothing"
        ),
        default=4, min=0, max=16,
    )
    add_armature: BoolProperty(
        name="Add modifier",
        description=(
            "Creates the Armature modifier on the garment pointing at the "
            "body's skeleton, if there is not one already. Without it the "
            "garment has the weights but does not follow the skeleton: it "
            "stays put in space"
        ),
        default=True,
    )

    # --------------------------------------------------------------- brush
    brush_radius: FloatProperty(
        name="Brush radius",
        description=(
            "The size of the area one stroke grabs, in metres. At the centre "
            "the cloth follows the mouse completely; at the edge it does not "
            "follow at all, with a smooth transition in between. The mouse "
            "wheel also changes it while the brush is running"
        ),
        default=0.06, min=0.002, max=0.5, step=0.1, precision=3, unit="LENGTH",
    )
    brush_rings: IntProperty(
        name="Slack rings",
        description=(
            "How many rings of vertices beyond the brush take part in the "
            "solve. They are where the stretch from the stroke goes: at zero "
            "the stretched cloth stops dead at the edge of the brush and the "
            "seam shows. More rings make a softer and slightly costlier "
            "stroke"
        ),
        default=2, min=0, max=8,
    )
    brush_settle: IntProperty(
        name="Settle on release",
        description=(
            "Solver iterations run when the mouse button is released. During "
            "the drag it runs one per event, so the brush keeps up with your "
            "hand; on release it is worth spending more and letting the patch "
            "come to rest"
        ),
        default=8, min=1, max=40,
    )
    brush_tighten: FloatProperty(
        name="Settle onto the body",
        description=(
            "What happens to the cloth when you let go. 1 (default) lays the "
            "patch back onto the body at Minimum clearance, so the stroke "
            "decides WHERE the fabric sits and the body decides how it sits. "
            "0 leaves it exactly where your hand left it, floating if that is "
            "where you dropped it. Values in between keep part of the slack. "
            "During the drag this is always 0, so the cloth follows the cursor"
        ),
        default=1.0, min=0.0, max=1.0, precision=2,
    )
    brush_running: BoolProperty(
        name="Brush running",
        description=(
            "Set while the pull brush has the viewport. It is what lights the "
            "button up, and it is not meant to be clicked: the brush turns it "
            "on when it starts and off when it leaves"
        ),
        default=False,
        options={"SKIP_SAVE"},
    )
    brush_mirror: BoolProperty(
        name="Mirror",
        description=(
            "Applies every stroke on the other side as well, reflected "
            "through the garment's own middle, so both sleeves or both hips "
            "take the same correction from one drag. Both sides settle in the "
            "same solve, so a stroke across the middle leaves the seam on the "
            "middle instead of pulling it sideways"
        ),
        default=False,
    )

    # ------------------------------------------------------------- general
    use_rest_pose: BoolProperty(
        name="Work in rest pose",
        description=(
            "Puts the skeleton in rest pose during the fit and the weight "
            "transfer, and gives the pose back at the end. Use it when the "
            "garment was modelled in a different pose from the body's current "
            "one, for example a T-pose garment on an A-pose body. Without it "
            "the sleeve stays far from the arm and the weights come from the "
            "torso"
        ),
        default=True,
    )
    pose_angle: FloatProperty(
        name="Arm angle",
        description=(
            "Angle of the arms below horizontal in the temporary pose. "
            "0° = T-pose, which is how most garments are modelled"
        ),
        # Degrees, not radians: the operator reads the value directly.
        default=0.0, min=-30.0, max=90.0, step=100, precision=0,
    )
    temp_pose: StringProperty(
        name="Stored pose",
        description="The skeleton's pose before the temporary one, to give it back later",
        default="",
        options={"HIDDEN"},
    )
    temp_pose_armature: StringProperty(
        name="Skeleton of the stored pose",
        default="",
        options={"HIDDEN"},
    )
    use_evaluated_body: BoolProperty(
        name="Body with modifiers",
        description=(
            "Fits to the body as it APPEARS on screen, with modifiers, shape "
            "keys and pose applied. On is almost always right: that is the "
            "body the viewer sees. "
            "Turn it off only to aim at the base mesh, before modifiers. With "
            "a breast shape key active, for instance, turning it off fits the "
            "garment to the smaller bust and the body then comes through"
        ),
        default=True,
    )


CLASSES = (DrapySettings,)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
    bpy.types.Scene.drapy = PointerProperty(type=DrapySettings)


def unregister():
    del bpy.types.Scene.drapy
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)

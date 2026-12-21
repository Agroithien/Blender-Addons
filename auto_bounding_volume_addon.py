bl_info = {
    "name": "Auto Bounding Volume Generator",
    "author": "OpenAI",
    "version": (1, 0, 0),
    "blender": (5, 0, 0),
    "location": "View3D > Sidebar > Auto Bounds",
    "description": "Generate tight bounds, convex hulls, voxel wraps, and collision proxies from selected objects",
    "category": "Object",
}

import bpy
import bmesh
from mathutils import Vector, Matrix
from math import radians


# ------------------------------------------------------------
# Geometry collection
# ------------------------------------------------------------

def source_objects(context):
    """Return selected geometry objects and collection-instance empties."""
    result = []
    for obj in context.selected_objects:
        if obj.get("abv_generated", False):
            continue
        if obj.type in {'MESH', 'CURVE', 'SURFACE', 'FONT', 'META'}:
            result.append(obj)
        elif (obj.type == 'EMPTY'
              and obj.instance_type == 'COLLECTION'
              and obj.instance_collection is not None):
            result.append(obj)
    return result


def _same_original(a, b):
    if a is None or b is None:
        return False
    try:
        return a.original == b.original
    except Exception:
        return a == b


def evaluated_geometry(objects, depsgraph):
    """Collect evaluated world-space vertices and polygon faces.

    Supports ordinary objects and collection-instance empties. For an
    instance, depsgraph object instances provide the fully evaluated transform,
    including the collection-instance Empty's translation/rotation/scale.
    """
    all_points = []
    all_verts = []
    all_faces = []

    for source in objects:
        candidates = []
        if (source.type == 'EMPTY' and source.instance_type == 'COLLECTION'
                and source.instance_collection is not None):
            # Collection members appear in the depsgraph as evaluated instances.
            for inst in depsgraph.object_instances:
                if not inst.is_instance:
                    continue
                if _same_original(inst.parent, source):
                    candidates.append((inst.object, inst.matrix_world.copy()))
        else:
            evaluated = source.evaluated_get(depsgraph)
            candidates.append((evaluated, evaluated.matrix_world.copy()))

        for evaluated, world_matrix in candidates:
            mesh = None
            try:
                mesh = evaluated.to_mesh()
                if mesh is None or not mesh.vertices:
                    continue
                base = len(all_verts)
                transformed = [world_matrix @ v.co for v in mesh.vertices]
                all_points.extend(transformed)
                all_verts.extend([tuple(v) for v in transformed])
                all_faces.extend([
                    tuple(base + i for i in poly.vertices)
                    for poly in mesh.polygons
                ])
            finally:
                if mesh:
                    evaluated.to_mesh_clear()

    return all_points, all_verts, all_faces


def evaluated_world_vertices(objects, depsgraph):
    points, _verts, _faces = evaluated_geometry(objects, depsgraph)
    return points


def make_mesh_object(name, verts, faces, collection):
    mesh = bpy.data.meshes.new(name + "_Mesh")
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    collection.objects.link(obj)
    if len(mesh.polygons):
        bm = bmesh.new()
        bm.from_mesh(mesh)
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        bm.to_mesh(mesh)
        bm.free()
        mesh.update()
    obj["abv_generated"] = True
    obj["abv_original_rotation"] = [0.0, 0.0, 0.0]
    return obj


def get_output_collection(context):
    name = "Auto Bounding Volumes"
    coll = bpy.data.collections.get(name)
    if coll is None:
        coll = bpy.data.collections.new(name)
        context.scene.collection.children.link(coll)
    return coll


# ------------------------------------------------------------
# Box fitting
# ------------------------------------------------------------

def box_geometry(points, oriented=True, padding=0.0):
    if not points:
        raise ValueError("No vertices were found in the selected geometry.")

    if oriented and len(points) >= 3:
        # Principal-component orientation. NumPy is bundled with Blender.
        import numpy as np
        arr = np.array([[p.x, p.y, p.z] for p in points], dtype=float)
        center_np = arr.mean(axis=0)
        centered = arr - center_np
        covariance = np.cov(centered.T)
        values, vectors = np.linalg.eigh(covariance)
        axes_np = vectors[:, values.argsort()[::-1]]
        if np.linalg.det(axes_np) < 0:
            axes_np[:, 2] *= -1
        axes = Matrix((
            (float(axes_np[0, 0]), float(axes_np[0, 1]), float(axes_np[0, 2])),
            (float(axes_np[1, 0]), float(axes_np[1, 1]), float(axes_np[1, 2])),
            (float(axes_np[2, 0]), float(axes_np[2, 1]), float(axes_np[2, 2])),
        ))
        center = Vector(center_np.tolist())
        local = [axes.transposed() @ (p - center) for p in points]
        mins = [min(v[i] for v in local) - padding for i in range(3)]
        maxs = [max(v[i] for v in local) + padding for i in range(3)]
        corners = []
        for x in (mins[0], maxs[0]):
            for y in (mins[1], maxs[1]):
                for z in (mins[2], maxs[2]):
                    corners.append(center + axes @ Vector((x, y, z)))
    else:
        mins = [min(p[i] for p in points) - padding for i in range(3)]
        maxs = [max(p[i] for p in points) + padding for i in range(3)]
        corners = [
            Vector((x, y, z))
            for x in (mins[0], maxs[0])
            for y in (mins[1], maxs[1])
            for z in (mins[2], maxs[2])
        ]

    # Corner order matches the six quads below.
    faces = [
        (0, 1, 3, 2), (4, 6, 7, 5),
        (0, 4, 5, 1), (2, 3, 7, 6),
        (0, 2, 6, 4), (1, 5, 7, 3),
    ]
    return [tuple(v) for v in corners], faces


# ------------------------------------------------------------
# Convex hull
# ------------------------------------------------------------

def convex_hull_geometry(points):
    bm = bmesh.new()
    try:
        for p in points:
            bm.verts.new(p)
        bm.verts.ensure_lookup_table()
        result = bmesh.ops.convex_hull(
            bm, input=list(bm.verts), use_existing_faces=False
        )
        verts = [g for g in result["geom"] if isinstance(g, bmesh.types.BMVert)]
        faces = [g for g in result["geom"] if isinstance(g, bmesh.types.BMFace)]
        if len(verts) < 4 or not faces:
            raise ValueError("Could not form a 3D convex hull. Try a box or voxel wrap.")
        index = {v: i for i, v in enumerate(verts)}
        return (
            [tuple(v.co) for v in verts],
            [tuple(index[v] for v in f.verts) for f in faces],
        )
    finally:
        bm.free()


# ------------------------------------------------------------
# Voxel wrap / concave-style surface
# ------------------------------------------------------------

def voxel_wrap(context, objects, settings, name):
    # Build a single world-space source mesh from evaluated ordinary objects
    # and/or evaluated members of selected collection instances.
    depsgraph = context.evaluated_depsgraph_get()
    _points, all_verts, all_faces = evaluated_geometry(objects, depsgraph)

    if not all_faces:
        raise ValueError(
            "Voxel wrap found no mesh faces. Check that the linked collection "
            "contains mesh geometry and that its instance is enabled."
        )

    coll = get_output_collection(context)
    temp_mesh = bpy.data.meshes.new(name + "_VoxelSource")
    temp_mesh.from_pydata(all_verts, [], all_faces)
    temp_mesh.update()
    temp = bpy.data.objects.new(name + "_VoxelTemp", temp_mesh)
    coll.objects.link(temp)

    try:
        # Remesh operates on the combined evaluated source mesh.
        bpy.ops.object.select_all(action='DESELECT')
        temp.select_set(True)
        context.view_layer.objects.active = temp
        temp.data.remesh_voxel_size = settings.voxel_size
        temp.data.remesh_voxel_adaptivity = settings.voxel_adaptivity
        bpy.ops.object.voxel_remesh()

        if settings.voxel_smooth:
            smooth = temp.modifiers.new("ABV_Smooth", 'SMOOTH')
            smooth.factor = settings.smooth_factor
            smooth.iterations = settings.smooth_iterations
            bpy.context.view_layer.objects.active = temp
            bpy.ops.object.modifier_apply(modifier=smooth.name)

        # Optional positive shell thickness expands the wrap approximately.
        if settings.padding > 0:
            solid = temp.modifiers.new("ABV_Offset", 'SOLIDIFY')
            solid.thickness = settings.padding * 2.0
            solid.offset = 1.0
            bpy.context.view_layer.objects.active = temp
            bpy.ops.object.modifier_apply(modifier=solid.name)

        final_mesh = temp.data.copy()
        final_mesh.name = name + "_Mesh"
        final = bpy.data.objects.new(name, final_mesh)
        coll.objects.link(final)
        final["abv_generated"] = True
        final["abv_original_rotation"] = [0.0, 0.0, 0.0]
        return final
    finally:
        bpy.data.objects.remove(temp, do_unlink=True)


# ------------------------------------------------------------
# Generation operators
# ------------------------------------------------------------

class ABV_OT_generate(bpy.types.Operator):
    bl_idname = "abv.generate"
    bl_label = "Generate Bounding Volume"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings = context.scene.abv_settings
        sources = source_objects(context)
        if not sources:
            self.report({'ERROR'}, "Select mesh objects or a linked Collection Instance Empty.")
            return {'CANCELLED'}

        coll = get_output_collection(context)
        depsgraph = context.evaluated_depsgraph_get()

        try:
            batches = [[o] for o in sources] if settings.output_mode == 'INDIVIDUAL' else [sources]
            created = []

            for batch_index, batch in enumerate(batches):
                label = batch[0].name if settings.output_mode == 'INDIVIDUAL' else "Combined"
                name = settings.output_name or ("ABV_" + label)

                if settings.method == 'VOXEL':
                    # Voxel operation consumes current selection, so temporarily select this batch.
                    bpy.ops.object.select_all(action='DESELECT')
                    for item in batch:
                        item.select_set(True)
                    context.view_layer.objects.active = batch[0]
                    obj = voxel_wrap(context, batch, settings, name)
                else:
                    pts = evaluated_world_vertices(batch, depsgraph)
                    if len(pts) < 4:
                        raise ValueError("Not enough evaluated vertices in selection.")
                    if settings.method == 'BOX_PCA':
                        verts, faces = box_geometry(pts, True, settings.padding)
                        obj = make_mesh_object(name, verts, faces, coll)
                    elif settings.method == 'BOX_WORLD':
                        verts, faces = box_geometry(pts, False, settings.padding)
                        obj = make_mesh_object(name, verts, faces, coll)
                    elif settings.method == 'HULL':
                        verts, faces = convex_hull_geometry(pts)
                        obj = make_mesh_object(name, verts, faces, coll)
                    else:
                        raise ValueError("Unknown fit method.")

                obj["abv_source_names"] = ", ".join(o.name for o in batch)
                obj["abv_method"] = settings.method
                obj["abv_original_rotation"] = list(obj.rotation_euler)
                created.append(obj)

            bpy.ops.object.select_all(action='DESELECT')
            for obj in created:
                obj.select_set(True)
            if created:
                context.view_layer.objects.active = created[-1]
            self.report({'INFO'}, "Created %d bounding volume(s)." % len(created))
            return {'FINISHED'}

        except Exception as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}


class ABV_OT_reset_rotation(bpy.types.Operator):
    bl_idname = "abv.reset_rotation"
    bl_label = "Reset Rotation"
    bl_options = {'REGISTER', 'UNDO'}

    mode: bpy.props.EnumProperty(
        name="Reset Mode",
        items=[
            ('WORLD_PRESERVE', "World Axes (Preserve Shape)", "Bake rotation into mesh vertices; keep the same world-space shape"),
            ('WORLD_REBOX', "World Axes (Recalculate Box)", "Rebuild an axis-aligned box around the current generated geometry"),
            ('GENERATED', "Original Generated Orientation", "Restore the rotation stored when the volume was created"),
        ],
        default='WORLD_PRESERVE',
    )

    @classmethod
    def description(cls, context, properties):
        return properties.mode.replace('_', ' ').title()

    def execute(self, context):
        targets = [o for o in context.selected_objects if o.get("abv_generated", False)]
        if not targets:
            self.report({'ERROR'}, "Select a generated Auto Bounding Volume.")
            return {'CANCELLED'}

        for obj in targets:
            if self.mode == 'GENERATED':
                stored = obj.get("abv_original_rotation", [0.0, 0.0, 0.0])
                obj.rotation_euler = stored
                continue

            if self.mode == 'WORLD_PRESERVE':
                # Bake object rotation into local mesh coordinates, preserving world-space shape.
                # Bake the object's complete world-space linear transform
                # (rotation and scale) into the mesh, preserving its visible shape.
                linear = obj.matrix_world.to_3x3()
                for v in obj.data.vertices:
                    v.co = linear @ v.co
                obj.data.update()
                world_location = obj.matrix_world.translation.copy()
                obj.parent = None
                obj.location = world_location
                obj.rotation_euler = (0.0, 0.0, 0.0)
                obj.scale = (1.0, 1.0, 1.0)
                continue

            # Rebuild a world-aligned AABB from current evaluated world vertices.
            depsgraph = context.evaluated_depsgraph_get()
            pts = evaluated_world_vertices([obj], depsgraph)
            verts, faces = box_geometry(pts, False, 0.0)
            new_mesh = bpy.data.meshes.new(obj.name + "_WorldBox")
            new_mesh.from_pydata(verts, [], faces)
            new_mesh.update()
            old_mesh = obj.data
            obj.data = new_mesh
            obj.matrix_world = Matrix.Identity(4)
            if old_mesh.users == 0:
                bpy.data.meshes.remove(old_mesh)

        self.report({'INFO'}, "Rotation reset operation completed.")
        return {'FINISHED'}


class ABV_OT_apply_rotation(bpy.types.Operator):
    bl_idname = "abv.apply_rotation"
    bl_label = "Apply Rotation (Preserve Shape)"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        bpy.ops.abv.reset_rotation(mode='WORLD_PRESERVE')
        return {'FINISHED'}


class ABV_OT_delete_generated(bpy.types.Operator):
    bl_idname = "abv.delete_generated"
    bl_label = "Delete Generated Volumes"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        targets = [o for o in context.selected_objects if o.get("abv_generated", False)]
        if not targets:
            self.report({'WARNING'}, "Select generated volumes to delete.")
            return {'CANCELLED'}
        for obj in targets:
            bpy.data.objects.remove(obj, do_unlink=True)
        return {'FINISHED'}


class ABV_OT_set_wire(bpy.types.Operator):
    bl_idname = "abv.set_wire"
    bl_label = "Toggle Wire Display"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        targets = [o for o in context.selected_objects if o.get("abv_generated", False)]
        for obj in targets:
            obj.display_type = 'WIRE' if obj.display_type != 'WIRE' else 'SOLID'
            obj.show_in_front = True
        return {'FINISHED'}


# ------------------------------------------------------------
# Settings and panel
# ------------------------------------------------------------

class ABV_Settings(bpy.types.PropertyGroup):
    method: bpy.props.EnumProperty(
        name="Fit Method",
        items=[
            ('BOX_PCA', "Oriented Box (PCA)", "Tight rotated rectangular box"),
            ('BOX_WORLD', "World-Axis Box", "Axis-aligned bounding box"),
            ('HULL', "Convex Hull", "Tight convex envelope around all vertices"),
            ('VOXEL', "Voxel Wrap", "Concave-style unified wrap; detail depends on voxel size"),
        ],
        default='VOXEL',
    )
    output_mode: bpy.props.EnumProperty(
        name="Output",
        items=[
            ('COMBINED', "Combined", "One volume around the complete selection"),
            ('INDIVIDUAL', "Individual", "One volume per selected object"),
        ],
        default='COMBINED',
    )
    output_name: bpy.props.StringProperty(name="Output Name", default="ABV_BoundingVolume")
    padding: bpy.props.FloatProperty(name="Padding", default=0.02, min=0.0, max=1000.0, precision=4)
    voxel_size: bpy.props.FloatProperty(name="Voxel Size", default=0.05, min=0.001, max=10.0, precision=4)
    voxel_adaptivity: bpy.props.FloatProperty(name="Adaptivity", default=0.0, min=0.0, max=1.0)
    voxel_smooth: bpy.props.BoolProperty(name="Smooth Result", default=False)
    smooth_factor: bpy.props.FloatProperty(name="Smooth Factor", default=0.5, min=0.0, max=2.0)
    smooth_iterations: bpy.props.IntProperty(name="Smooth Iterations", default=3, min=0, max=50)


class ABV_PT_panel(bpy.types.Panel):
    bl_label = "Auto Bounding Volumes"
    bl_idname = "ABV_PT_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Auto Bounds"

    def draw(self, context):
        layout = self.layout
        s = context.scene.abv_settings

        box = layout.box()
        box.label(text="Geometry Fitting", icon='MESH_DATA')
        box.prop(s, "method", text="")
        if s.method == 'VOXEL':
            box.prop(s, "voxel_size")
            box.prop(s, "voxel_adaptivity")
            box.prop(s, "voxel_smooth")
            if s.voxel_smooth:
                box.prop(s, "smooth_factor")
                box.prop(s, "smooth_iterations")
        box.prop(s, "padding")

        box = layout.box()
        box.label(text="Output", icon='OUTLINER_COLLECTION')
        box.prop(s, "output_mode", text="")
        box.prop(s, "output_name")

        layout.operator("abv.generate", icon='MESH_CUBE', text="Generate Bounding Volume")

        box = layout.box()
        box.label(text="Rotation Tools", icon='ORIENTATION_GIMBAL')
        op = box.operator("abv.reset_rotation", text="Reset to World (Preserve Shape)", icon='LOOP_BACK')
        op.mode = 'WORLD_PRESERVE'
        op = box.operator("abv.reset_rotation", text="Reset to World (Recalculate Box)", icon='CUBE')
        op.mode = 'WORLD_REBOX'
        op = box.operator("abv.reset_rotation", text="Restore Generated Orientation", icon='RECOVER_LAST')
        op.mode = 'GENERATED'

        box = layout.box()
        box.label(text="Generated Volume Tools", icon='MODIFIER')
        box.operator("abv.set_wire", text="Toggle Wire Display", icon='SHADING_WIRE')
        box.operator("abv.delete_generated", text="Delete Selected Generated", icon='TRASH')


classes = (
    ABV_Settings,
    ABV_OT_generate,
    ABV_OT_reset_rotation,
    ABV_OT_apply_rotation,
    ABV_OT_delete_generated,
    ABV_OT_set_wire,
    ABV_PT_panel,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.abv_settings = bpy.props.PointerProperty(type=ABV_Settings)


def unregister():
    del bpy.types.Scene.abv_settings
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    register()

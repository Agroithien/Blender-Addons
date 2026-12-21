bl_info = {
    "name": "Deparent and Rename Mesh as Parent",
    "author": "Jalaj",
    "version": (1, 0, 0),
    "blender": (4, 5, 0),
    "location": "View3D > Object Context Menu",
    "description": "De-parent selected mesh, rename it as parent, and optionally remove parent.",
    "category": "Object",
}

import bpy

class OBJECT_OT_deparent_rename(bpy.types.Operator):
    bl_idname = "object.deparent_rename_parent"
    bl_label = "Batch Deparent and Rename"
    bl_description = "Deparent ALL selected meshes, grouped by parent, and rename them to their parent's name. Optionally remove parents."
    bl_options = {'REGISTER', 'UNDO'}

    remove_parent: bpy.props.BoolProperty(
        name="Remove Parent",
        default=False,
        description="Delete parent objects after all children are deparented"
    )

    def execute(self, context):
        selected = [o for o in context.selected_objects if o.parent]
        if not selected:
            self.report({'ERROR'}, "No selected objects with parents.")
            return {'CANCELLED'}

        # Group selected objects by parent
        parent_groups = {}
        for obj in selected:
            parent_groups.setdefault(obj.parent, []).append(obj)

        # Process each parent group
        for parent_obj, children in parent_groups.items():
            parent_name = parent_obj.name

            # Deparent each child
            for child in children:
                child.select_set(True)
                context.view_layer.objects.active = child
                bpy.ops.object.parent_clear(type='CLEAR_KEEP_TRANSFORM')
                child.name = parent_name

            # Delete parent if requested and still exists
            if self.remove_parent and parent_obj in bpy.data.objects:
                if len(parent_obj.children) == 0:  # no remaining children
                    bpy.data.objects.remove(parent_obj, do_unlink=True)

        return {'FINISHED'}


class OBJECT_MT_deparent_menu(bpy.types.Menu):
    bl_label = "Deparent Tools"
    bl_idname = "OBJECT_MT_deparent_menu"

    def draw(self, context):
        layout = self.layout
        layout.operator(OBJECT_OT_deparent_rename.bl_idname)


def menu_func(self, context):
    self.layout.separator()
    self.layout.operator(OBJECT_OT_deparent_rename.bl_idname, icon='UNLINKED')


class OBJECT_PT_deparent_panel(bpy.types.Panel):
    bl_label = "Deparent Tools"
    bl_idname = "OBJECT_PT_deparent_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'Edit'

    def draw(self, context):
        layout = self.layout
        layout.operator(OBJECT_OT_deparent_rename.bl_idname)


def register():
    bpy.utils.register_class(OBJECT_OT_deparent_rename)
    bpy.utils.register_class(OBJECT_PT_deparent_panel)
    # removed menu append(menu_func)


def unregister():
    bpy.utils.unregister_class(OBJECT_PT_deparent_panel)
    bpy.utils.unregister_class(OBJECT_OT_deparent_rename)(menu_func)


if __name__ == "__main__":
    register()
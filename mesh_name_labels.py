bl_info = {
    "name": "Mesh Name Labels",
    "blender": (4, 2, 0),
    "category": "Object",
    "author": "Jalaj",
    "location": "Sidebar > Item Tab",
    "description": "Creates a text label at the same location as the selected meshes, rotated to face the camera",
}

import bpy

class OBJECT_OT_add_text_labels(bpy.types.Operator):
    """Add text labels at the same location as selected meshes, rotated to face the camera"""
    bl_idname = "object.add_text_labels"
    bl_label = "Add Text Labels"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        scene = context.scene
        scale = scene.text_label_scale
        rot_x = scene.text_label_rotation_x
        rot_y = scene.text_label_rotation_y
        rot_z = scene.text_label_rotation_z

        selected_objects = [obj for obj in context.selected_objects if obj.type in {'MESH', 'EMPTY'}]
        if not selected_objects:
            self.report({'WARNING'}, "Select at least one mesh object")
            return {'CANCELLED'}

        collection_name = "Text Labels"
        if collection_name not in bpy.data.collections:
            text_collection = bpy.data.collections.new(collection_name)
            context.scene.collection.children.link(text_collection)
        else:
            text_collection = bpy.data.collections[collection_name]

        for obj in selected_objects:
            label_name = obj.name + "_label"
            if label_name in bpy.data.objects:
                continue

            text_data = bpy.data.curves.new(name=obj.name + "_text", type='FONT')
            text_obj = bpy.data.objects.new(name=label_name, object_data=text_data)
            text_data.body = obj.name

            text_collection.objects.link(text_obj)
            text_obj.location = obj.location
            text_obj.scale = (scale, scale, scale)
            text_obj.rotation_euler = (rot_x, rot_y, rot_z)

        return {'FINISHED'}

class PANEL_PT_mesh_text(bpy.types.Panel):
    """Panel for Mesh Name Labels"""
    bl_label = "Mesh Name Labels"
    bl_idname = "PANEL_PT_mesh_text"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'Item'

    def draw(self, context):
        layout = self.layout
        scene = context.scene

        layout.operator(OBJECT_OT_add_text_labels.bl_idname, text="Add Text Labels")
        layout.prop(scene, "text_label_scale")
        layout.prop(scene, "text_label_rotation_x")
        layout.prop(scene, "text_label_rotation_y")
        layout.prop(scene, "text_label_rotation_z")

classes = [OBJECT_OT_add_text_labels, PANEL_PT_mesh_text]

def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.text_label_scale = bpy.props.FloatProperty(name="Text Scale", default=0.02, min=0.001, max=10.0)
    bpy.types.Scene.text_label_rotation_x = bpy.props.FloatProperty(name="Rotation X", default=1.5708, subtype='ANGLE')  # 90 degrees in radians
    bpy.types.Scene.text_label_rotation_y = bpy.props.FloatProperty(name="Rotation Y", default=0.0, subtype='ANGLE')
    bpy.types.Scene.text_label_rotation_z = bpy.props.FloatProperty(name="Rotation Z", default=0.0, subtype='ANGLE')

def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
    del bpy.types.Scene.text_label_scale
    del bpy.types.Scene.text_label_rotation_x
    del bpy.types.Scene.text_label_rotation_y
    del bpy.types.Scene.text_label_rotation_z

if __name__ == "__main__":
    register()

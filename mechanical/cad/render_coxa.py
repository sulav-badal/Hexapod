import bpy,math,os
from mathutils import Vector
R=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.makedirs(os.path.join(R, 'reports'), exist_ok=True)
bpy.ops.wm.open_mainfile(filepath=R+'/cad/hexapod_prototype.blend')
masters=bpy.data.collections['Parametric master parts'];masters.hide_viewport=False;masters.hide_render=False
for o in bpy.context.scene.objects:
 o.hide_render=o.type not in ['CAMERA','LIGHT'];o.hide_set(False)
o=bpy.data.objects['coxa_bracket'];o.hide_render=False
mat=bpy.data.materials.new('R3 blue grey');mat.use_nodes=True;mat.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value=(.17,.28,.34,1);mat.node_tree.nodes['Principled BSDF'].inputs['Roughness'].default_value=.5;o.data.materials.clear();o.data.materials.append(mat)
s=bpy.context.scene;cam=s.camera;cam.location=(100,95,70);cam.rotation_euler=(Vector((18,0,3))-cam.location).to_track_quat('-Z','Y').to_euler();cam.data.ortho_scale=90
s.render.resolution_x=1200;s.render.resolution_y=900;s.cycles.samples=24;s.render.filepath=R+'/reports/coxa_R3.png';bpy.ops.render.render(write_still=True)

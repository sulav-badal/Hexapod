import bpy,bmesh,math,json,os
from mathutils import Matrix,Vector
R=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.makedirs(os.path.join(R, 'reports'), exist_ok=True)
bpy.ops.wm.open_mainfile(filepath=R+'/cad/hexapod_prototype.blend')
masters=bpy.data.collections['Parametric master parts'];masters.hide_viewport=False;bpy.context.view_layer.update()
source={o.name:o for o in masters.objects}
for o in list(bpy.context.scene.objects):
 if o not in list(masters.objects):o.hide_render=True;o.hide_set(True)
assembly=bpy.data.collections.new('Mated structural assembly');bpy.context.scene.collection.children.link(assembly)
items=[]
leg_frames=[]
def place(name,label,T):
 src=source[name];o=src.copy();o.data=src.data.copy();assembly.objects.link(o);o.name=label;o.matrix_world=T@src.matrix_world;o.hide_render=False;o.hide_set(False);items.append(o);return o
I=Matrix.Identity(4)
place('bottom_chassis','Bottom with stationary yaw idlers',I)
place('top_chassis_integrated_standoffs','Lid and 42mm posts',I)
place('battery_sled','Battery sled engaged',Matrix.Translation((0,0,-30)))
for accessory in ['battery_rail_left','battery_rail_right','battery_latch_receiver']:place(accessory,accessory,I)
for i,ang in enumerate([45,-45,90,-90,135,-135],1):
 a=math.radians(ang);C=Matrix.Translation((65*math.cos(a),65*math.sin(a),17))@Matrix.Rotation(a,4,'Z')
 F=C@Matrix.Translation((22,0,0))@Matrix.Rotation(math.radians(35),4,'Y')
 T=F@Matrix.Translation((50,0,0))@Matrix.Rotation(math.radians(80),4,'Y')
 leg_frames.append((i,a,C,F,T))
 place('coxa_bracket',f'Coxa {i}',C);place('femur_link',f'Femur {i}',F);place('tibia_link',f'Tibia {i}',T)
bpy.context.view_layer.update()
def bbox(o):
 v=[o.matrix_world@Vector(c) for c in o.bound_box];return [(min(p[k] for p in v),max(p[k] for p in v)) for k in range(3)]
def volume_intersection(a,b):
 aa=bbox(a);bb=bbox(b)
 if any(aa[k][1]<=bb[k][0]+.0001 or bb[k][1]<=aa[k][0]+.0001 for k in range(3)):return 0
 c=a.copy();c.data=a.data.copy();bpy.context.collection.objects.link(c);c.hide_set(False);bpy.context.view_layer.objects.active=c
 m=c.modifiers.new('Assembly intersection','BOOLEAN');m.operation='INTERSECT';m.solver='EXACT';m.object=b;bpy.ops.object.modifier_apply(modifier=m.name)
 bm=bmesh.new();bm.from_mesh(c.data);vol=abs(bm.calc_volume());bm.free();bpy.data.objects.remove(c,do_unlink=True);return vol
collisions=[]
for i,a in enumerate(items):
 for b in items[i+1:]:
  v=volume_intersection(a,b)
  if v>.05:collisions.append(dict(a=a.name,b=b.name,intersection_mm3=v))
json.dump(dict(pose=dict(femur_degrees=35,knee_relative_degrees=80),structural_components=len(items),collisions=collisions),open(R+'/reports/assembly_collision_audit.json','w'),indent=2)
# Independently sweep each hip against its stationary chassis/sled/lid.
yaw_samples=[]
for angle in [-15,-10,-5,0,5,10,15]:
 i,a,C,F,T=leg_frames[0]
 src=source['coxa_bracket'];o=src.copy();o.data=src.data.copy();assembly.objects.link(o)
 o.matrix_world=C@Matrix.Rotation(math.radians(angle),4,'Z')@src.matrix_world;bpy.context.view_layer.update()
 vals=[volume_intersection(o,fixed) for fixed in items[:6]]
 yaw_samples.append(dict(degrees=angle,max_intersection_mm3=max(vals),by_fixed_part=dict(zip([v.name for v in items[:6]],vals))));bpy.data.objects.remove(o,do_unlink=True)
json.dump(yaw_samples,open(R+'/reports/yaw_range_audit.json','w'),indent=2)
# Eighteen conservative servo body reference envelopes, deliberately excluded from STLs.
reference=bpy.data.collections.new('18 servo reference envelopes');bpy.context.scene.collection.children.link(reference)
servo_mat=bpy.data.materials.new('Servo cases');servo_mat.use_nodes=True;servo_mat.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value=(.16,.19,.24,1)
for i,a,C,F,T in leg_frames:
 for label,transform,center,dims in [
  ('Yaw',Matrix.Rotation(a,4,'Z'),(59.4,0,17.5),(22.8,12.5,18)),
  ('Hip pitch',C,(27.6,.5,0),(22.8,18,12.5)),
  ('Knee pitch',F,(55.6,.5,0),(22.8,18,12.5))]:
  bpy.ops.mesh.primitive_cube_add(size=1);o=bpy.context.object;o.name=f'{label} servo {i} clearance envelope';o.dimensions=dims;bpy.ops.object.transform_apply(location=False,rotation=False,scale=True)
  o.matrix_world=transform@Matrix.Translation(center)
  for collection in list(o.users_collection):collection.objects.unlink(o)
  reference.objects.link(o);o.data.materials.append(servo_mat)
# Gearbox and 3mm exposed spline reference envelopes from the supplied drawing.
gear_collisions=[]
for i,a,C,F,T in leg_frames:
 for joint,base,axis in [('Yaw',Matrix.Rotation(a,4,'Z')@Matrix.Translation((65,0,26.5)),'Z'),('Hip pitch',C@Matrix.Translation((22,9.5,0)),'Y'),('Knee pitch',F@Matrix.Translation((50,9.5,0)),'Y')]:
  for section,radius,center,depth in [('Gearbox',6.25,6,12),('Spline',2.5,13.5,3)]:
   bpy.ops.mesh.primitive_cylinder_add(vertices=64,radius=radius,depth=depth)
   o=bpy.context.object;o.name=f'{joint} {section} {i}'
   Taxis=Matrix.Rotation(math.pi/2,4,'X') if axis=='Y' else Matrix.Identity(4)
   offset=(0,center,0) if axis=='Y' else (0,0,center)
   o.matrix_world=base@Matrix.Translation(offset)@Taxis
   bpy.context.view_layer.update()
   for structural in items:
    v=volume_intersection(o,structural)
    if v>.02:gear_collisions.append(dict(servo=o.name,part=structural.name,intersection_mm3=v))
   for coll in list(o.users_collection):coll.objects.unlink(o)
   reference.objects.link(o);o.data.materials.append(servo_mat)
json.dump(gear_collisions,open(R+'/reports/gearbox_clearance_audit.json','w'),indent=2)
masters.hide_render=True;masters.hide_viewport=True
# Materials set on complete scene for clear assembly render.
mat=bpy.data.materials.new('A4 black PLA');mat.use_nodes=True;mat.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value=(.12,.19,.24,1);mat.node_tree.nodes['Principled BSDF'].inputs['Roughness'].default_value=.45
for o in items:o.data.materials.clear();o.data.materials.append(mat)
scene=bpy.context.scene
for o in scene.objects:
 if o.type in ['LIGHT','CAMERA']:o.hide_render=False;o.hide_set(False)
cam=scene.camera;cam.location=(330,-410,300);cam.rotation_euler=(Vector((0,0,-12))-cam.location).to_track_quat('-Z','Y').to_euler();cam.data.ortho_scale=340
scene.render.filepath=R+'/reports/mated_assembly.png'
bpy.ops.wm.save_as_mainfile(filepath=R+'/cad/hexapod_assembled.blend')
if not os.environ.get('SKIP_RENDER'):bpy.ops.render.render(write_still=True)
print(json.dumps(collisions))

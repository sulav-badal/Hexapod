"""Parametric prototype, mm. Unmeasured interfaces explicitly recorded in parameters.json."""
import bpy, bmesh, math, json, os, struct
from mathutils import Vector, Matrix
ROOT=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for directory in ('cad', 'exports', 'reports', 'plates'):
 os.makedirs(os.path.join(ROOT, directory), exist_ok=True)
bpy.ops.object.select_all(action='SELECT'); bpy.ops.object.delete(use_global=False)
bpy.context.scene.unit_settings.system='METRIC'; bpy.context.scene.unit_settings.scale_length=.001
P=dict(revision=3, pocket=[23.8,13.3,18.5], pocket_is_finished_dimension=True,
 pilot=1.8, tab_pitch=27.7, shaft_from_front=5.8, horn_hub_diameter=7.9,
 horn_arm_length=18.0, horn_arm_width_assumed=6.2, horn_depth=1.8,
 idler_diameter=3.2, idler_axle_nominal_diameter=3.0, body_diameter=154, internal_spacing=42, links=[22,50,70],
 hip_axis_radius=65,yaw_link_height=17,gearbox_and_spline_height_from_ear=15.0,horn_seating_plane_from_ear=14.3,printer='Bambu Lab P2S',nozzle=.4,material='PLA',primary_ams='A4',backup_ams=None,
 backup_identical_user_confirmed=False,status='R3 revised parts — physical fit verification pending',
 unverified=['Horn arm width and servo tab elevation/projection','PCB mounting patterns',
 'Actual horn thickness and bearing fit','Joint swept-volume collision and loaded torque'])
L,W,D=P['pocket']; OFFSET=5.6
P.update(pocket_center_from_shaft=OFFSET, idler_bearing='683ZZ 3x7x3', cable_exit='paired side notches at both case ends', source='Miuzei product drawing linked from manuals.plus B0BWJ26PX2', horn_cheek_inner=22.0)

json.dump(P,open(ROOT+'/cad/parameters.json','w'),indent=2)
def box(name,xyz,dims):
 bpy.ops.mesh.primitive_cube_add(size=1,location=xyz); o=bpy.context.object;o.name=name;o.dimensions=dims;bpy.ops.object.transform_apply(location=False,rotation=False,scale=True);return o
def cyl(name,xyz,r,d,axis='Z',vertices=96):
 bpy.ops.mesh.primitive_cylinder_add(vertices=vertices,radius=r,depth=d,location=xyz);o=bpy.context.object;o.name=name
 if axis=='Y':o.rotation_euler[0]=math.pi/2
 if axis=='X':o.rotation_euler[1]=math.pi/2
 bpy.ops.object.transform_apply(location=False,rotation=False,scale=True);return o
def boolean(a,b,op='DIFFERENCE'):
 bpy.context.view_layer.objects.active=a;m=a.modifiers.new(op,'BOOLEAN');m.operation=op;m.solver='MANIFOLD';m.object=b;bpy.ops.object.modifier_apply(modifier=m.name);bpy.data.objects.remove(b,do_unlink=True);return a
def add(a,b):return boolean(a,b,'UNION')
def hole(a,xyz,r,d,axis='Z'):boolean(a,cyl('cutter',xyz,r,d,axis))
def prism(name,poly,length,center_y=0):
 n=len(poly);v=[(x,y+center_y,z) for y in [-length/2,length/2] for x,z in poly];f=[tuple(reversed(range(n))),tuple(range(n,2*n))]+[(i,(i+1)%n,(i+1)%n+n,i+n) for i in range(n)]
 me=bpy.data.meshes.new(name);me.from_pydata(v,[],f);me.update();o=bpy.data.objects.new(name,me);bpy.context.collection.objects.link(o)
 bm=bmesh.new();bm.from_mesh(me);bmesh.ops.recalc_face_normals(bm,faces=bm.faces);bm.to_mesh(me);bm.free();return o
parts={}
def finalize(o,name):
 o.name=name
 bm=bmesh.new();bm.from_mesh(o.data);bmesh.ops.remove_doubles(bm,verts=list(bm.verts),dist=.00001);bmesh.ops.recalc_face_normals(bm,faces=bm.faces);bm.to_mesh(o.data);bm.free()
 backup=o.data.copy();bpy.context.view_layer.objects.active=o
 bevel=o.modifiers.new('Edge relief 0.35mm','BEVEL');bevel.width=.35;bevel.segments=2;bevel.limit_method='ANGLE';bevel.angle_limit=math.radians(45);bevel.use_clamp_overlap=True;bpy.ops.object.modifier_apply(modifier=bevel.name)
 bm=bmesh.new();bm.from_mesh(o.data);bmesh.ops.remove_doubles(bm,verts=list(bm.verts),dist=.00001);bmesh.ops.recalc_face_normals(bm,faces=bm.faces)
 if any(not e.is_manifold for e in bm.edges):o.data=backup
 else:bm.to_mesh(o.data)
 bm.free();parts[name]=o;return o
# Chassis: 3.5 mm floor, six radially oriented yaw servo pockets.
bottom=cyl('bottom',(0,0,1.75),77,3.5,vertices=96)
angles=[45,-45,90,-90,135,-135]
for deg in angles:
 a=math.radians(deg);r=65; center=r-OFFSET
 def radial_box(rad,z,dims):
  o=box('radial_feature',(rad*math.cos(a),rad*math.sin(a),z),dims);o.rotation_euler[2]=a;return o
 # Integrated stationary hip cradle and idler floor, within the two-tier chassis.
 holder=box('rounded_hip_cradle',(0,0,13.25),(22.6,19,26.5))
 add(holder,box('holder_core',(0,0,13.25),(32.6,9,26.5)))
 for sx in [-1,1]:
  for sy in [-1,1]:add(holder,cyl('holder_corner',(sx*11.3,sy*4.5,13.25),5,26.5))
 # Constrain the front cradle to a concentric arc for hip-yaw clearance.
 relief=box('yaw sweep corner relief',(OFFSET+15,0,13.25),(30,40,28))
 boolean(relief,cyl('keep concentric front',(OFFSET,0,13.25),10.8,30));boolean(holder,relief)
 holder.matrix_world=Matrix.Translation((center*math.cos(a),center*math.sin(a),0))@Matrix.Rotation(a,4,'Z')@holder.matrix_world
 bpy.context.view_layer.update();add(bottom,holder)
 boolean(bottom,radial_box(center,26.5-D/2+.5,(L,W,D+1))) # floor Z7, mouth Z26.5
 for dr in [-P['tab_pitch']/2,P['tab_pitch']/2]:
  hole(bottom,((center+dr)*math.cos(a),(center+dr)*math.sin(a),22),P['pilot']/2,12)
 hole(bottom,(r*math.cos(a),r*math.sin(a),4),1.6,12)
 nut=cyl('M3 captive nut',(r*math.cos(a),r*math.sin(a),1.3),5.8/math.sqrt(3),2.8,vertices=6);boolean(bottom,nut)
 # Side exits let the lead leave beside the ear, preserving the central mounting boss.
 for end in [-1,1]:
  relief=box('wire bend clearance',(center+end*12.1,0,20.5),(1.2,10,8));relief.matrix_world=Matrix.Rotation(a,4,'Z')@relief.matrix_world;bpy.context.view_layer.update();boolean(bottom,relief)
  for side in [-1,1]:
   cut=box('cable side exit',(center+end*9.8,side*7.1,21.5),(5.8,7,12))
   cut.matrix_world=Matrix.Rotation(a,4,'Z')@cut.matrix_world;bpy.context.view_layer.update();boolean(bottom,cut)
 boolean(bottom,radial_box(39,1.75,(10,5,12)))
 boolean(bottom,radial_box(39,10,(10,5,5)))
# Drop battery by 5mm to clear moving lower yaw cheeks. Rail flanks remain 45 degrees.
for x in [-25,25]:
 rail=prism('male_dovetail',[(x-5,-8),(x+5,-8),(x+2,-5),(x+2,0),(x-2,0),(x-2,-5)],66)
 for yy in [-22,22]:
  hole(rail,(x,yy,-3),1.1,12);hole(bottom,(x,yy,1.75),1.35,8)
 finalize(rail,'battery_rail_left' if x<0 else 'battery_rail_right')
receiver=box('latch_receiver',(15,-41.7,-2.5),(8,14,5))
boolean(receiver,box('catch',(15,-41.7,-2),(4,4,8)))
for yy in [-46.7,-36.7]:
 hole(receiver,(15,yy,-2.5),.8,7);hole(bottom,(15,yy,1.75),1.1,8)
finalize(receiver,'battery_latch_receiver')
# six through fasteners (posts integrated with lid, six fewer loose parts)
posts=[(68*math.cos(math.radians(a)),68*math.sin(math.radians(a))) for a in [0,60,120,180,240,300]]
for x,y in posts:hole(bottom,(x,y,0),1.7,15)
finalize(bottom,'bottom_chassis')
top=cyl('top',(0,0,47.25),77,3.5,vertices=96)
for x,y in posts:
 add(top,cyl('42mm_standoff',(x,y,24.55),4,42.1));hole(top,(x,y,24),1.4,50)
# Two PCA9685 boards share one footprint using 12mm hardware spacers; ESP32 sits alongside.
for cx,cy,dx,dy in [(-12,0,25.4,55.9),(25,0,20,45)]:
 for sx in [-1,1]:
  for sy in [-1,1]:
   x,y=cx+sx*dx/2,cy+sy*dy/2
   add(top,cyl('PCB_boss',(x,y,42.8),3,5.6));hole(top,(x,y,42.5),1.1,7)
# ventilation away from electronics mounting bosses
for x in [-52,-44,44,52]:boolean(top,box('vent',(x,0,47.25),(4,35,12)))
finalize(top,'top_chassis_integrated_standoffs')
# Battery cavity floor at z2, internal 78(y) x38(x) x21(z).
sled=box('sled',(0,0,12.5),(46,86,25))
boolean(sled,box('battery_cavity',(0,0,16),(38,78,28)))
# Rail runners outside cavity, groove clearance .35 normal offset at sloping walls.
for x in [-25,25]:
 add(sled,box('runner',(x,0,22.5),(12,86,5)))
 # Top-open dovetail; coordinates mapped from chassis underside.
 boolean(sled,prism('female_dovetail',[(x-5.844975,21.65),(x+5.844975,21.65),(x+2.494975,25),(x+2.494975,28),(x-2.494975,28),(x-2.494975,25)],90))
# rear wire exit 12 x8 with bevelled entrance edges (larger exterior relief)
boolean(sled,box('wire_exit',(0,42,21),(12,8,8)))
# True 45 degree external chamfer, throat 12x8 at Y42.
cv=[(x,y,21+z) for y,halfwidth,halfheight in [(42,6,4),(44,8,6)] for x,z in [(-halfwidth,-halfheight),(halfwidth,-halfheight),(halfwidth,halfheight),(-halfwidth,halfheight)]]
cm=bpy.data.meshes.new('wire_chamfer');cm.from_pydata(cv,[],[(3,2,1,0),(4,5,6,7),(0,1,5,4),(1,2,6,5),(2,3,7,6),(3,0,4,7)]);cm.update()
co=bpy.data.objects.new('wire_chamfer',cm);bpy.context.collection.objects.link(co)
bm=bmesh.new();bm.from_mesh(cm);bmesh.ops.recalc_face_normals(bm,faces=bm.faces);bm.to_mesh(cm);bm.free();boolean(sled,co)
# Cantilever in front wall: 25 length across x, 1.8 thickness in y, 6 height.
boolean(sled,box('latch_isolation',(5,-41,22),(29,5,10)))
add(sled,box('cantilever',(4,-42.1,22),(27,1.8,6)))
# anchored left end overlapping side/front wall, tooth vertical 2 mm
add(sled,box('anchor',(-10,-41.5,22),(5,3,6)))
add(sled,box('catch_tooth',(15,-41.7,26),(3,2.6,2.2)))
add(sled,box('pull_tab',(15,-46,22),(10,8,2.4)))
finalize(sled,'battery_sled')
# Generic moving double-shear C yoke, shaft along Y, proximal pivot origin.
# Horn and opposite M3 screw counterbore are coaxial. Servo cradle at distal joint.
def clevis(name,length,distal=True,taper=False):
 o=box(name,(7.5,-19.5,0),(45,4,18))
 for sy in [-1,1]:
  add(o,box('cheek',(7.5,24.0 if sy>0 else -19.5,0),(45,4,18)))
  hole(o,(0,24.0 if sy>0 else -19.5,0),1.6 if sy<0 else 2.75,8,'Y')
 # horn arm recess on inside of A, towards +x
 boolean(o,box('horn_arm',(P['horn_arm_length']/2,22.0+(P['horn_depth']-.1)/2,0),(P['horn_arm_length'],P['horn_depth']+.1,P['horn_arm_width_assumed'])))
 boolean(o,cyl('horn_hub',(0,22.0+(P['horn_depth']-.1)/2,0),P['horn_hub_diameter']/2,P['horn_depth']+.1,'Y'))
 hole(o,(0,-20.05,0),3.6,3.1,'Y')
 # Two screws through an adjustable arm slot positively retain the plastic horn.
 boolean(o,box('horn fastening slot',(11.5,24,0),(9,8,1.8)))
 for x in [7,16]:hole(o,(x,24,0),.9,8,'Y')
 # Outboard crossmember joins both cheeks beyond proximal servo case.
 add(o,box('outboard_crossmember',(28.0,2,0),(4,46,12)))
 # Coxa yaw axis is Z, femur/tibia pitch axes are Y.
 if name=='coxa':
  boolean(o,box('pitch travel tip relief',(35,0,0),(11.2,60,60)))
  o.matrix_world=Matrix.Rotation(math.pi/2,4,'X')@o.matrix_world; bpy.context.view_layer.update()
 # rigid spine to distal pivot / foot (wide root, tapered tip)
 if taper:
  add(o,prism('tapered_link',[(28.0,-6),(length,-4),(length,4),(28.0,6)],12))
 else:add(o,box('link',((length+28.0)/2,0,0),(abs(length-28.0)+2,12,12)))
 if distal:
  # Finished blind receiver: mouth Y=9.5, floor Y=9.5-D. Front X=axis-5.8.
  add(o,box('servo_receiver',(length+OFFSET+(.325 if name=='coxa' else 0),9.5-(D+7)/2,0),(33.35 if name=='coxa' else 34,D+7,20)))
  boolean(o,box('servo_case_pocket',(length+OFFSET,9.5-D/2+.5,0),(L,D+1,W)))
  for dx in [-P['tab_pitch']/2,P['tab_pitch']/2]:hole(o,(length+OFFSET+dx,0,0),.9,50,'Y')
  hole(o,(length,9.5-D-3,0),1.6,10,'Y')
  nut=cyl('M3 captive nut',(length,9.5-D-7+1.3,0),5.8/math.sqrt(3),2.8,'Y',vertices=6);boolean(o,nut)
  # Lead escapes sideways beneath either mounting ear. Slot avoids its screw center.
  for end in [-1,1]:
   boolean(o,box('wire bend clearance',(length+OFFSET+end*12.1,3.5,0),(1.2,8,10)))
   for side in [-1,1]:
    boolean(o,box('cable exit',(length+OFFSET+end*9.8,4.5,side*7.6),(5.8,12,8)))
  # A shallow flared mouth removes the sharp insertion edge.
  boolean(o,box('pocket entry',(length+OFFSET,9.4,0),(L+.5,.4,W+.5)))
 else:
  add(o,cyl('foot',(length,0,0),8,10,'X'))
  hole(o,(length+4,0,0),5.5,4,'X')
 return o
femur=finalize(clevis('femur',50),'femur_link')
tibia=finalize(clevis('tibia',70,False,True),'tibia_link')
coxa=clevis('coxa',22)
# Proximal yaw and distal pitch axes orthogonal; interference not yet resolved.
finalize(coxa,'coxa_bracket')
# Verify each master and export binary STL preserving millimetres.
report=[]
def vertices_world(o):return [o.matrix_world@v.co for v in o.data.vertices]
def stl(o,path,transform=None):
 o.data.calc_loop_triangles(); vs=vertices_world(o)
 if transform:vs=[transform@v for v in vs]
 with open(path,'wb') as f:
  f.write(b'HEXAPOD R3 - units mm - physical fit pending'.ljust(80,b' '));f.write(struct.pack('<I',len(o.data.loop_triangles)))
  for tri in o.data.loop_triangles:
   a,b,c=[vs[i] for i in tri.vertices];n=(b-a).cross(c-a).normalized();f.write(struct.pack('<12fH',*n,*a,*b,*c,0))
for name,o in parts.items():
 bm=bmesh.new();bm.from_mesh(o.data)
 bad=sum(not e.is_manifold for e in bm.edges)
 unseen=set(bm.verts);comps=0
 while unseen:
  comps+=1; todo=[unseen.pop()]
  while todo:
   v=todo.pop()
   for e in v.link_edges:
    u=e.other_vert(v)
    if u in unseen:unseen.remove(u);todo.append(u)
 volume=bm.calc_volume(signed=True);bm.free()
 report.append(dict(part=name,nonmanifold_edges=bad,connected_components=comps,volume_mm3=volume))
 qty=6 if name in ['coxa_bracket','femur_link','tibia_link'] else 1
 for i in range(qty):stl(o,ROOT+'/exports/'+name+(f'_{i+1:02}' if qty==6 else '')+'.stl')
json.dump(report,open(ROOT+'/reports/mesh_validation.json','w'),indent=2)
# Print orientation and four fixed plate arrangements; >= 15 mm bbox gap.
def oriented(o,rotate):
 R=Matrix.Rotation(math.radians(rotate),4,'X');vs=[R@v for v in vertices_world(o)];lo=Vector(tuple(min(v[k] for v in vs) for k in range(3)));hi=Vector(tuple(max(v[k] for v in vs) for k in range(3)));return Matrix.Translation(-lo)@R,hi-lo
layouts=[ [('bottom_chassis',0,15,35),('battery_sled',0,185,65)], [('top_chassis_integrated_standoffs',180,45,45),('battery_rail_left',180,220,35),('battery_rail_right',180,220,125),('battery_latch_receiver',180,220,215)], [], []]
# fit coxa/femur in 3 columns, 4 rows; actual extents checked below.
for i in range(6):layouts[2].append(('coxa_bracket',90,12+(i%3)*80,18+(i//3)*63))
for i in range(6):layouts[2].append(('femur_link',90,20+(i%2)*105,144+(i//2)*36))
for i in range(6):layouts[3].append(('tibia_link',90,30+(i%2)*110,35+(i//2)*55))
plate_report=[]
for p,entries in enumerate(layouts,1):
 bpy.ops.object.select_all(action='DESELECT');plate_objects=[];boxes=[]
 for i,(name,rot,x,y) in enumerate(entries):
  o=parts[name];T,size=oriented(o,rot);T=Matrix.Translation((x,y,0))@T
  path=f'{ROOT}/plates/plate_{p}_{i+1:02}_{name}.stl';stl(o,path,T)
  boxes.append(dict(part=name,min=[x,y,0],max=[x+size.x,y+size.y,size.z]))
 gaps=[]
 for i,a in enumerate(boxes):
  for b in boxes[i+1:]:
   dx=max(0,a['min'][0]-b['max'][0],b['min'][0]-a['max'][0]);dy=max(0,a['min'][1]-b['max'][1],b['min'][1]-a['max'][1]);gaps.append(math.hypot(dx,dy))
 plate_report.append(dict(plate=p,objects=boxes,min_bbox_gap=min(gaps) if gaps else None,in_bounds=all(b['max'][0]<=251 and b['max'][1]<=251 for b in boxes)))
json.dump(plate_report,open(ROOT+'/reports/plate_layout.json','w'),indent=2)
# Exploded six-leg packaging assembly; preserved master models in hidden collection.
masters=bpy.data.collections.new('Parametric master parts');bpy.context.scene.collection.children.link(masters)
for o in parts.values():
 for c in list(o.users_collection):c.objects.unlink(o)
 masters.objects.link(o)
masters.hide_render=True;masters.hide_viewport=True
mat=bpy.data.materials.new('PLA primary A4');mat.diffuse_color=(.035,.4,.43,1);mat.use_nodes=True;mat.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value=(.035,.4,.43,1)
def instance(master,name,T):
 o=master.copy();o.data=master.data.copy();bpy.context.scene.collection.objects.link(o);o.name=name;o.matrix_world=T@master.matrix_world;o.data.materials.append(mat);return o

for accessory in ['battery_rail_left','battery_rail_right','battery_latch_receiver']:instance(parts[accessory],accessory,Matrix.Identity(4))
instance(bottom,'Bottom chassis',Matrix.Identity(4));instance(top,'Lid exploded +35mm',Matrix.Translation((0,0,35)));instance(sled,'Sled exploded',Matrix.Translation((0,0,-48)))
for i,deg in enumerate(angles):
 a=math.radians(deg);R=Matrix.Rotation(a,4,'Z')
 for master,dist,z,label in [(coxa,83,23,'Coxa'),(femur,125,23,'Femur'),(tibia,198,23,'Tibia')]:
  instance(master,f'{label} {i+1} exploded',Matrix.Translation((dist*math.cos(a),dist*math.sin(a),z))@R)
 # 3 explicit non-exported servo case envelopes per leg
 for dist in [59,105,175]:
  s=box('MG90S pocket envelope — revision 2',(dist*math.cos(a),dist*math.sin(a),22),(L,W,D));s.rotation_euler[2]=a
  m=bpy.data.materials.get('Servo dark') or bpy.data.materials.new('Servo dark');m.diffuse_color=(.05,.06,.08,1);m.use_nodes=True;m.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value=(.05,.06,.08,1);s.data.materials.append(m)
scene=bpy.context.scene;scene.render.engine='CYCLES';scene.cycles.samples=24;scene.render.resolution_x=1400;scene.render.resolution_y=1100;scene.render.resolution_percentage=100
world=scene.world;world.use_nodes=True;world.node_tree.nodes['Background'].inputs[0].default_value=(.15,.18,.22,1);world.node_tree.nodes['Background'].inputs[1].default_value=.8
bpy.ops.object.light_add(type='AREA',location=(0,-200,500));bpy.context.object.data.energy=1500000;bpy.context.object.data.shape='DISK';bpy.context.object.data.size=450
bpy.ops.object.camera_add(location=(430,-530,540));cam=bpy.context.object;cam.rotation_euler=(Vector((0,0,10))-cam.location).to_track_quat('-Z','Y').to_euler();cam.data.type='ORTHO';cam.data.ortho_scale=630;scene.camera=cam
for area in bpy.context.screen.areas:
 if area.type=='VIEW_3D':area.spaces.active.region_3d.view_distance=620
bpy.ops.wm.save_as_mainfile(filepath=ROOT+'/cad/hexapod_prototype.blend')
scene.render.filepath=ROOT+'/reports/exploded_assembly.png';
if not os.environ.get('SKIP_RENDER'): bpy.ops.render.render(write_still=True)
print(json.dumps(report));print(json.dumps(plate_report))

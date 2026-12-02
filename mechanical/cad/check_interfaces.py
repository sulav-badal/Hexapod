import bpy,bmesh,math,json,os
from mathutils import Vector,Matrix
from mathutils.bvhtree import BVHTree
R=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.makedirs(os.path.join(R, 'reports'), exist_ok=True)
bpy.ops.wm.open_mainfile(filepath=R+'/cad/hexapod_prototype.blend');bpy.data.collections['Parametric master parts'].hide_viewport=False;bpy.context.view_layer.update()
P=json.load(open(R+'/cad/parameters.json'));offset=P['pocket_center_from_shaft'];results=[]
def cast(o,v,d):
 o.data.calc_loop_triangles();tree=BVHTree.FromPolygons([o.matrix_world@v.co for v in o.data.vertices],[list(t.vertices) for t in o.data.loop_triangles],all_triangles=True)
 hit=tree.ray_cast(Vector(v),Vector(d),200)[0];return hit

def check(label,v,e,tol=.03):results.append(dict(check=label,actual=v,expected=e,passed=abs(v-e)<tol))
def intersection(a,b):
 o=a.copy();o.data=a.data.copy();bpy.context.collection.objects.link(o);bpy.context.view_layer.objects.active=o
 m=o.modifiers.new('audit','BOOLEAN');m.operation='INTERSECT';m.solver='EXACT';m.object=b;bpy.ops.object.modifier_apply(modifier=m.name)
 bm=bmesh.new();bm.from_mesh(o.data);v=abs(bm.calc_volume());bm.free();bpy.data.objects.remove(o,do_unlink=True);return v

def cube(c,d):
 bpy.ops.mesh.primitive_cube_add(size=1,location=c);o=bpy.context.object;o.dimensions=d;bpy.ops.object.transform_apply(location=False,rotation=False,scale=True);return o
for name,l in [('coxa_bracket',22),('femur_link',50)]:
 o=bpy.data.objects[name];c=(l+offset,-4,0)
 for axis,expected,label in [(0,23.8,'pocket length'),(2,13.3,'pocket width')]:
  neg=[0,0,0];pos=[0,0,0];neg[axis]=-1;pos[axis]=1;v=cast(o,c,pos)[axis]-cast(o,c,neg)[axis];check(name+' '+label,v,expected)
 floor=cast(o,(l+offset,9,0),(0,-1,0));check(name+' depth',9.5-floor.y,18.5)
 body=cube((l+offset,.5,0),(22.8,18,12.5));v=intersection(o,body);bpy.data.objects.remove(body,do_unlink=True);check(name+' body clearance volume',v,0,.01)
 for end in [-1,1]:
  # Rectangular bend allowance below each ear connects to side opening.
  wire=cube((l+offset+end*12.1,3.5,0),(.8,3,18));v=intersection(o,wire);bpy.data.objects.remove(wire,do_unlink=True);check(name+' cable route '+str(end),v,0,.01)
  x=l+offset+end*27.7/2
  a=cast(o,(x,-4,0),(-1,0,0));b=cast(o,(x,-4,0),(1,0,0));check(name+' ear pilot '+str(end),b.x-a.x,1.8)
for name in ['femur_link','tibia_link']:
 o=bpy.data.objects[name]
 a=cast(o,(0,-20,0),(0,0,-1));b=cast(o,(0,-20,0),(0,0,1));check(name+' bearing seat',b.z-a.z,7.2)
 # Three millimeter metal spline needs clear central access beyond the horn recess.
 a=cast(o,(0,24.2,0),(0,0,-1));b=cast(o,(0,24.2,0),(0,0,1));check(name+' shaft/screw access',b.z-a.z,5.5)
for parent,child,dist in [('coxa_bracket','femur_link',22),('femur_link','tibia_link',50)]:
 for angle in [-60,-30,0,30,60,80]:
  a=bpy.data.objects[parent];src=bpy.data.objects[child];o=src.copy();o.data=src.data.copy();bpy.context.collection.objects.link(o);o.matrix_world=Matrix.Translation((dist,0,0))@Matrix.Rotation(math.radians(angle),4,'Y')@src.matrix_world;bpy.context.view_layer.update();v=intersection(a,o);bpy.data.objects.remove(o,do_unlink=True);check(parent+' pitch '+str(angle),v,0,.05)
json.dump(results,open(R+'/reports/interface_audit.json','w'),indent=2);print(json.dumps(results))

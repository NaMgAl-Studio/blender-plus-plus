"""Independent actual RENDER final geometry -> query-view foreign pixel oracle.
Uses only full keys/world vertices/original triangles and actual FLOAT32 matrices.
No candidate GPU IDs/radiance/Film enter this computation. Foreign visibility
with another foreground surface is explicitly ambiguous, never silently black.
"""
from mathutils import Matrix,Vector
from mathutils.geometry import intersect_ray_tri

def matrix(values):
    if len(values)!=16:raise ValueError('Incomplete original query matrix')
    return Matrix([[values[4*c+r] for c in range(4)] for r in range(4)])

def foreign_pixel_centres(expected,meta,foreign_object_uid):
    width,height=meta['extent'];view=matrix(meta['view_matrix']);projection=matrix(meta['projection_matrix']);iv=view.inverted();ip=projection.inverted();origin=iv.translation
    result={}
    for y in range(height):
        for x in range(width):
            near=ip@Vector((2*(x+.5)/width-1,2*(y+.5)/height-1,-1,1));far=ip@Vector((2*(x+.5)/width-1,2*(y+.5)/height-1,1,1))
            world=iv@Vector((near.x/near.w,near.y/near.w,near.z/near.w,1));world_far=iv@Vector((far.x/far.w,far.y/far.w,far.z/far.w,1));direction=(world.xyz-origin).normalized();tmin=(world.xyz-origin).length;tmax=(world_far.xyz-origin).length;hits=[]
            for row in expected:
                key=tuple(row['key'][:3])+(tuple(row['key'][3]),)
                for tri in row['triangles']:
                    vertices=[Vector(row['world_vertices'][i]) for i in tri['vertices']]
                    hit=intersect_ray_tri(*vertices,direction,origin,True)
                    if hit is not None:
                        distance=(hit-origin).dot(direction)
                        # Match the actual raster clip interval. A mirror at the
                        # ray origin can have a positive roundoff intersection
                        # ~1e-6 away; it is not foreground of a view with near~.1.
                        # No epsilon is invented and in-range blockers still fail.
                        if tmin<=distance<=tmax:
                            hits.append((distance,key,tri['primitive_id']))
            foreign=[hit for hit in hits if hit[1][0]==foreign_object_uid]
            if foreign:
                first=min(foreign)
                if any(hit[0]<first[0] and hit[1]!=first[1] for hit in hits):
                    raise ValueError('Foreign visibility requires actual foreground coverage evaluation')
                # Exact geometric ties retain all full logical instance identities.
                # The native covered winner may choose any of these equal-depth
                # faces; an arbitrary CPU lexicographic key is not its oracle.
                result[y*width+x]={hit[1] for hit in foreign if hit[0]==first[0]}
    return result

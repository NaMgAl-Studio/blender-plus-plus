"""Independent P1-T07 absorption inputs and analytic camera-ray reference.
No renderer, candidate output, fitted threshold, or user approval is used.
Camera clipping and Blackman-Harris support follow the locked original sources.
"""
import math
import struct
WIDTH=HEIGHT=512
SEEDS=(0,1,17,42,65535)
SAMPLES=(256,1024)
CASES=('vacuum_outside','single_outside','overlap_outside','single_inside','overlap_inside')
LENS=50.0
SENSOR=36.0
CLIP_START=0.1
FILTER_WIDTH=1.5

def f32(x):
    return struct.unpack('<f',struct.pack('<f',x))[0]

def recipe(name):
    if name not in CASES:
        raise ValueError('Unknown P1 volume case: '+str(name))
    inside=name.endswith('_inside')
    boxes=[]
    for index,(sigma,zmin,zmax,backend) in enumerate((
        ((.2,.5,1.),-1.,1.,'EV'),
        ((.1,.25,.5),-.75,1.25,'CY'),
    )):
        if name.startswith('vacuum_') or (index==1 and not name.startswith('overlap_')):
            continue
        color=tuple(f32(1-x) for x in sigma)
        actual_sigma=tuple(f32(1-x) for x in color)
        camera_z=0. if inside else 5.
        start_z=camera_z-f32(CLIP_START)
        axial_length=max(0.,min(start_z,zmax)-zmin)
        boxes.append(dict(id=index+1,backend_intent=backend,zmin=zmin,zmax=zmax,
                          xy_half_extent=8.,sigma_nominal=sigma,absorption_color=color,
                          sigma_from_original_float_inputs=actual_sigma,
                          axial_length_from_actual_near_clip=axial_length))
    return dict(id=name,camera_z=0. if inside else 5.,camera_lens=LENS,
                camera_sensor_width=SENSOR,camera_clip_start=f32(CLIP_START),
                camera_type='PERSP',filter_type='BLACKMAN_HARRIS',filter_width=FILTER_WIDTH,
                boxes=boxes,world_background=(1.,1.,1.),no_surface=True,
                no_scattering=True,renderer='ORIGINAL_CYCLES_CPU',
                hybrid_backend_intent_is_not_original_execution=True)

def optical_depth_axial(spec):
    return tuple(math.fsum(b['sigma_from_original_float_inputs'][c]*
                          b['axial_length_from_actual_near_clip'] for b in spec['boxes'])
                 for c in range(3))

def ray_rgba(spec,x,y):
    tau=optical_depth_axial(spec)
    px=(x-WIDTH*.5)*SENSOR/(LENS*WIDTH)
    py=(y-HEIGHT*.5)*SENSOR/(LENS*HEIGHT)
    factor=math.sqrt(1+px*px+py*py)
    return tuple(math.exp(-t*factor) for t in tau)+(1.,)

def filter_bounds(spec,x,y):
    # Original film.cpp doubles BLACKMAN_HARRIS width, then samples half
    # width symmetrically. Thus actual support radius is RNA filter_width.
    radius=spec['filter_width']
    scale=SENSOR/(LENS*WIDTH)
    xs=((x+.5-WIDTH*.5-radius)*scale,(x+.5-WIDTH*.5+radius)*scale)
    ys=((y+.5-HEIGHT*.5-radius)*scale,(y+.5-HEIGHT*.5+radius)*scale)
    closest=lambda v:0. if v[0]<=0<=v[1] else min(abs(v[0]),abs(v[1]))
    rmin=closest(xs)**2+closest(ys)**2
    rmax=max(abs(v) for v in xs)**2+max(abs(v) for v in ys)**2
    tau=optical_depth_axial(spec)
    lower=tuple(math.exp(-t*math.sqrt(1+rmax)) for t in tau)+(1.,)
    upper=tuple(math.exp(-t*math.sqrt(1+rmin)) for t in tau)+(1.,)
    return lower,upper

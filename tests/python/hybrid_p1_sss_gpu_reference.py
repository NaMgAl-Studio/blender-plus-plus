"""Strict consumer of sealed independent ORIGINAL GPU raster geometry masks.
Read-only test oracle; no values are passed to the renderer or material graph.
Every original raw UINT32 header, draw binding and exact view is revalidated.
"""
import hashlib,json,struct
from pathlib import Path

def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def load(path):return json.loads(Path(path).read_text(encoding='utf8'))
def fullkey(b):return (b['object_name'],b['parent_name'] or '',b['is_instance'],tuple(b['persistent_id']))
def geometry(rows,candidate=False):
    data=[]
    for row in rows:
        k=(row['object_name'],row['parent_name'] or '',row['key'][2],tuple(row['key'][3])) if candidate else fullkey(row)
        # Native RENDER inputs use tuple corners/indices while JSON uses lists.
        # Canonicalize the container representation ONLY, never values/order.
        data.append(dict(key=k,negative=row['negative'],world_vertices=tuple(tuple(v) for v in row['world_vertices']),triangles=tuple((tri['primitive_id'],tri['slot'],tuple(tri['corners']),tuple(tri['vertices'])) for tri in row['triangles'])))
    return sorted(data,key=lambda r:repr(r['key']))

def named_native_foreign_pixels(render_rows,bindings,object_ids,object_name):
    """Rebind actual numeric native fullkeys to exact named RENDER fullkeys.
    JSON/native integer IDs remain exact. No resource ordinal, position or
    color inference; duplicate, incomplete or foreign full bindings fail.
    This is test-only identity representation, never a renderer input.
    """
    bykey={};named=set()
    for row in render_rows:
        raw=row['key'];key=tuple(raw[:3])+(tuple(raw[3]),)
        name=(row['object_name'],row['parent_name'] or '',raw[2],tuple(raw[3]))
        if key in bykey or name in named:raise ValueError('Duplicate real RENDER full identity')
        bykey[key]=name;named.add(name)
    resources={};instances=set();seen=set()
    for b in bindings:
        key=(b['object_uid'],b['parent_uid'],b['is_instance'],tuple(b['persistent_id']))
        rid=b['resource_index']
        if key not in bykey or key in seen or rid<=0 or rid in resources or b['instance_id'] in instances:raise ValueError('Wrong/duplicate native full RENDER binding')
        resources[rid]=bykey[key];instances.add(b['instance_id']);seen.add(key)
    if seen!=set(bykey):raise ValueError('Incomplete native full RENDER binding domain')
    result={}
    for pixel,rid in enumerate(object_ids):
        if rid:
            if rid not in resources:raise ValueError('Unbound actual native scratch identity')
            if resources[rid][0]==object_name:result[pixel]=resources[rid]
    return result

def mask_tuple(rows):return [[pixel,tuple(k[:3])+(tuple(k[3]),)] for pixel,k in rows]

class OriginalGpuRasterReference:
    def __init__(self,path,path_kind):
        self.path=Path(path).resolve();self.sha256=sha(self.path);seal=load(self.path)
        if seal['status']!='SEALED_INDEPENDENT_ORIGINAL_GPU_RASTER_GEOMETRY_FULL64_NOT_SHADING_OR_P1' or seal['path_kind']!=path_kind or not seal['checks'] or not all(c['passed'] for c in seal['checks']) or seal['pass_count']!=len(seal['checks']):raise ValueError('Invalid or wrong-domain original GPU geometry seal')
        for field in ('reference','command','build','neutrality','original_binary','producer','fixture'):
            source=seal[field]
            if sha(source['path'])!=source['sha256']:raise ValueError('Original geometry provenance changed: '+field)
        for source in seal['source_files']:
            if sha(source['path'])!=source['sha256']:raise ValueError('Original geometry source changed: '+source['path'])
        ref=load(seal['reference']['path']);build=load(seal['build']['path']);neutral=load(seal['neutrality']['path']);command=load(seal['command']['path'])
        if build['status']!='BUILT_ORIGINAL_RASTER_FULLKEY_IDENTITY_OBSERVER_NOT_RUNTIME_ACCEPTED_OR_P1' or not build['original_source_binary_objects_unchanged'] or not build['candidate_binary_unchanged'] or build['binary_sha256']!=ref['binary_sha256'] or command['status']!='SUCCESS' or command['exit_code']!=0:raise ValueError('Original GPU build/command is not validated')
        config=Path(seal['build']['path']).parent/'build-config.json'
        if sha(config)!=build['config_sha256'] or load(config)['source_commit']!='d13f752e3b9c4f8c261cda552b1021f8bcc0382c':raise ValueError('Original GPU source commit or isolated build config changed')
        if neutral['status']!='PASS_ALL25_ORIGINAL_EEVEE_PARTS_PIXELBITS_UNCHANGED_WITH_FP32_OBSERVER_NOT_PARENT_OR_P1' or not all(c['passed'] for c in neutral['checks']):raise ValueError('Original GPU observer neutrality not accepted')
        if ref['candidate_geometry_used_to_generate_reference'] or ref['candidate_radiance_or_textures_used'] or ref['real_materials_compiled_as_other_backend']:raise ValueError('Reference is not an independent geometry-only raster probe')
        if sha(ref['controls'])!=ref['controls_sha256']:raise ValueError('Original view controls changed')
        controls=Path(ref['controls']).read_bytes()
        if len(controls)!=20+64*128 or struct.unpack('<5I',controls[:20])!=(0x56535042,1,64,16,16):raise ValueError('Original view controls incomplete')
        self.geometry=geometry(ref['original_geometry']);domains={};views={}
        for domain in ('fullscene','foreign_potential_only'):
            source=ref['domains'][domain]
            if sha(source['bindings_path'])!=source['bindings_sha256'] or len(source['samples'])!=64:raise ValueError('Original raster binding/sample inventory changed')
            bindings={};keys={}
            for b in [json.loads(line) for line in Path(source['bindings_path']).read_text(encoding='utf8').splitlines() if line]:
                rid=b['resource_index'];k=fullkey(b)
                if rid<=0 or (rid in bindings and bindings[rid]!=k) or (k in keys and keys[k]!=rid):raise ValueError('Duplicate/cross-bound original draw resource')
                bindings[rid]=k;keys[k]=rid
            rows=[]
            for sample,row in enumerate(source['samples']):
                if row['sample']!=sample or sha(row['metadata'])!=row['metadata_sha256'] or sha(row['header'])!=row['header_sha256']:raise ValueError('Original raw raster record modified')
                meta=load(row['metadata']);packed=struct.pack('<32f',*(meta['view_matrix']+meta['projection_matrix']))
                if meta['sample']!=sample or meta['extent']!=[16,16] or meta['header_layers']!=2 or packed!=controls[20+128*sample:20+128*(sample+1)]:raise ValueError('Original raster view control mismatch')
                raw=Path(row['header']).read_bytes()
                if len(raw)!=2048:raise ValueError('Original UINT32 raster header incomplete')
                header=struct.unpack('<512I',raw);mask=[]
                for pixel in range(256):
                    if header[pixel]&0xfff:
                        rid=header[256+pixel]
                        if rid not in bindings:raise ValueError('Unbound original GPU texel identity')
                        if bindings[rid][0]=='OriginalMappingNeighbour':mask.append([pixel,bindings[rid]])
                if mask!=mask_tuple(row['foreign_pixels']):raise ValueError('Declared raster mask disagrees with actual original raw header')
                rows.append(mask);views[sample]=packed
            domains[domain]=rows
        if domains['fullscene']!=domains['foreign_potential_only']:raise ValueError('Foreign geometry is occluded; native material-coverage oracle still needed')
        if len(seal['samples'])!=64:raise ValueError('Sealed raster mask subset')
        for sample,row in enumerate(seal['samples']):
            if row['sample']!=sample or mask_tuple(row['foreign_pixels'])!=domains['fullscene'][sample] or struct.pack('<32f',*(row['view_matrix']+row['projection_matrix']))!=views[sample]:raise ValueError('Seal mask/control does not match original native raster bytes')
        self.masks={sample:{pixel:{key} for pixel,key in mask} for sample,mask in enumerate(domains['fullscene'])};self.views=views

    def expected(self,original_render_rows,meta):
        if geometry(original_render_rows,True)!=self.geometry:raise ValueError('Native scene geometry/fullkey domain differs from independent original raster')
        sample=meta['sample']
        if sample not in self.views or meta['extent']!=[16,16] or meta['pixel']!=[8,7] or struct.pack('<32f',*(meta['view_matrix']+meta['projection_matrix']))!=self.views[sample]:raise ValueError('Actual native query view outside frozen original GPU reference domain')
        if sha(self.path)!=self.sha256:raise ValueError('Original raster seal changed during capture')
        return self.masks[sample]

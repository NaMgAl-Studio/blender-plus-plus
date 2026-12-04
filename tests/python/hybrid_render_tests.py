"""Strict host-side P1 manifest runner. A suite PASS is NOT phase completion.
Reference exploration/validation never returns acceptance success (exit0).
All original R01-R08/C01-C07/T01-T08 and real approvals remain mandatory.
"""
from __future__ import annotations
import argparse
import array
import datetime as dt
import hashlib
import json
import math
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time
import traceback

SCHEMA_VERSION = 1
DECISION_REVISION = 'USER-2026-10-06-ALL-RECOMMENDATIONS'
P1_TESTS = tuple('P1-T%02d' % i for i in range(1, 9))
P1_SUBCASES = {
 'P1-T01': ('P1-T01-C07',), 'P1-T02': ('P1-T02-C02',),
 'P1-T03': ('P1-T03-C01', 'P1-T03-C05'), 'P1-T04': ('P1-T04-C02',),
 'P1-T05': ('P1-T05-C03', 'P1-T05-C04'), 'P1-T06': ('P1-T06-C05',),
 'P1-T07': ('P1-T07-C05', 'P1-T07-C06', 'P1-T07-C07'), 'P1-T08': ('P1-T08-C04',),
}
P1_SUBCASE_IDS = tuple(x for parent in P1_TESTS for x in P1_SUBCASES[parent])
SEEDS, SAMPLES = (0, 1, 17, 42, 65535), (256, 1024)
FRAMES, SHUFFLED = tuple(range(1, 49)), (48, 1, 24, 2, 47, 23)
SHA = re.compile(r'^[0-9a-f]{64}$')
EXECUTORS = {'ORIGINAL_EEVEE_GPU', 'ORIGINAL_CYCLES_CPU', 'INDEPENDENT_REFERENCE', 'STRUCTURAL'}
class SpecError(ValueError):
    """Missing frozen specification, never a rendering PASS."""
class EvidenceError(ValueError):
    """Actual command or evidence violates its frozen specification."""
def require(value, message, cls=SpecError):
    if not value: raise cls(message)
def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''): h.update(block)
    return h.hexdigest()
def _pairs(rows):
    result = {}
    for key, value in rows:
        require(key not in result, 'Duplicate JSON key: ' + key)
        result[key] = value
    return result
def _nonfinite(value):
    raise SpecError('Non-finite JSON number: ' + value)
def load_json(path):
    return json.loads(Path(path).read_text(encoding='utf8'), object_pairs_hook=_pairs, parse_constant=_nonfinite)
def canonical_hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode('utf8')).hexdigest()
def frozen_refs(*values):
    refs={}
    def visit(value):
        if type(value) is dict:
            if set(value)=={'path','sha256'}:
                path=file_ref(value); key=str(path)
                require(key not in refs or refs[key]==value['sha256'],'Same file has inconsistent frozen hashes')
                refs[key]=value['sha256']
            else:
                for child in value.values(): visit(child)
        elif type(value) is list:
            for child in value: visit(child)
    for value in values: visit(value)
    return refs
def assert_frozen(refs):
    require(all(Path(p).is_file() and digest(p)==h for p,h in refs.items()),'Frozen source/input/reference/approval/ROI/spec artifact changed',EvidenceError)

def object_keys(value, required, optional=(), label='object'):
    require(type(value) is dict, label + ' must be an object')
    require(set(required) <= value.keys(), label + ' missing: ' + str(set(required) - value.keys()))
    require(value.keys() <= set(required) | set(optional), label + ' unknown: ' + str(value.keys() - set(required) - set(optional)))
def integer(value, minimum, maximum=None, label='integer'):
    require(type(value) is int and value >= minimum and (maximum is None or value <= maximum), 'Invalid ' + label)
    return value
def unique_strings(value, label, nonempty=True):
    require(type(value) is list and (not nonempty or bool(value)) and all(type(v) is str and v for v in value) and len(value) == len(set(value)), 'Invalid/duplicate ' + label)
    return value
def file_ref(value, label='file'):
    object_keys(value, ('path', 'sha256'), label=label)
    p = Path(value['path'])
    require(p.is_absolute() and p.is_file(), label + ' must be an existing absolute file')
    require(type(value['sha256']) is str and SHA.fullmatch(value['sha256']), label + ' SHA256 required')
    require(digest(p) == value['sha256'], label + ' hash mismatch: ' + str(p))
    return p.resolve()
def owned_file(root, relative):
    require(type(relative) is str and relative and not Path(relative).is_absolute() and ':' not in relative and '\\' not in relative and '..' not in Path(relative).parts, 'Output must be an owned relative POSIX path')
    root = Path(root).resolve(); p = (root / relative).resolve()
    require(p.is_relative_to(root), 'Output path escapes owned directory')
    return p

def read_f32(path, expected):
    data = Path(path).read_bytes()
    require(len(data) == expected * 4, 'Raw float32 extent mismatch: ' + str(path), EvidenceError)
    values = array.array('f'); require(values.itemsize == 4, 'Host float is not binary32', EvidenceError)
    values.frombytes(data)
    if sys.byteorder != 'little': values.byteswap()
    require(all(math.isfinite(x) for x in values), 'Nonfinite raw image', EvidenceError)
    return values
def roi_mask(path, pixels):
    data = Path(path).read_bytes()
    require(len(data) == pixels and set(data) <= {0, 1} and any(data), 'ROI must be nonempty exact U8 mask', EvidenceError)
    return data
def image_metrics(reference, candidate, channels, mask, epsilon):
    """MAX_ABS/RMSE/relative, each channel AND entire declared ROI."""
    require(type(channels) is int and channels > 0 and len(reference) == len(candidate) == len(mask) * channels, 'Image/channel/ROI mismatch', EvidenceError)
    require(type(epsilon) in (int, float) and math.isfinite(epsilon) and epsilon > 0, 'Frozen positive epsilon required')
    require(set(mask) <= {0, 1} and any(mask), 'Empty/invalid metric ROI', EvidenceError)
    require(all(math.isfinite(x) for x in reference) and all(math.isfinite(x) for x in candidate), 'NaN/Inf metric input', EvidenceError)
    per_channel, all_sq, all_ref, overall_max, count = [], [], [], 0.0, 0
    for c in range(channels):
        indices = [i * channels + c for i, covered in enumerate(mask) if covered]
        sq = math.fsum((float(candidate[i]) - float(reference[i])) ** 2 for i in indices)
        ref = math.fsum(float(reference[i]) ** 2 for i in indices)
        n = len(indices); rmse = math.sqrt(sq / n); rms = math.sqrt(ref / n)
        maximum = max(abs(float(candidate[i]) - float(reference[i])) for i in indices)
        require(all(math.isfinite(v) for v in (rmse, rms, maximum)), 'Metric overflow', EvidenceError)
        per_channel.append(dict(MAX_ABS=maximum, RMSE=rmse, RELATIVE_RMSE=rmse / max(rms, epsilon), REFERENCE_RMS=rms, elements=n))
        all_sq.append(sq); all_ref.append(ref); count += n; overall_max = max(overall_max, maximum)
    rmse = math.sqrt(math.fsum(all_sq) / count); rms = math.sqrt(math.fsum(all_ref) / count)
    return dict(channels=per_channel, all=dict(MAX_ABS=overall_max, RMSE=rmse, RELATIVE_RMSE=rmse / max(rms, epsilon), REFERENCE_RMS=rms, elements=count), roi_pixels=sum(mask), epsilon=epsilon)
def temporal_metrics(r0, r1, c0, c1, channels, mask, epsilon):
    """D_t=(C_t-C_t-1)-(R_t-R_t-1), NOT candidate-only smoothness."""
    require(all(len(x) == len(r0) for x in (r1, c0, c1)), 'Temporal extent mismatch', EvidenceError)
    return image_metrics([float(y)-float(x) for x,y in zip(r0,r1)], [float(y)-float(x) for x,y in zip(c0,c1)], channels, mask, epsilon)
def edge_drift(reference, candidate, width, height):
    """Exact symmetric Euclidean Hausdorff pixels, without downsampling."""
    require(len(reference) == len(candidate) == width*height and set(reference) <= {0,1} and set(candidate) <= {0,1}, 'Invalid edge masks', EvidenceError)
    a=[(i%width,i//width) for i,v in enumerate(reference) if v]; b=[(i%width,i//width) for i,v in enumerate(candidate) if v]
    require(a and b, 'Empty edge mask is not an NPR positive witness', EvidenceError)
    def distance(source,target): return max(min((x-u)**2+(y-v)**2 for u,v in target) for x,y in source)
    ab,ba=distance(a,b),distance(b,a)
    return dict(MAX_EDGE_DRIFT=math.sqrt(max(ab,ba)), reference_to_candidate=math.sqrt(ab), candidate_to_reference=math.sqrt(ba), reference_edges=len(a), candidate_edges=len(b))
def shadow_key(row): return tuple(row[k] for k in ('material','occluder','receiver','light','shadow_policy'))
def expected_shadow_matrix():
    result={(m,o,r,l,p) for m in ('opaque','alpha_hole','two_transparent','colored_transparent','hair','true_displacement') for o in ('EV','CY') for r in ('EV','CY') for l in ('POINT','AREA','SUN') for p in ('SOURCE_COMPATIBLE','ENHANCED_RGB')}
    for r in ('EV','CY'):
        for l in ('POINT','AREA','SUN'):
            for p in ('SOURCE_COMPATIBLE','ENHANCED_RGB'):
                result.add(('osl','CY',r,l,p))
                for origin in ('EV','CY'): result.add(('medium',origin,r,l,p))
    require(len(result)==180,'Internal180 matrix corruption'); return result

def expected_secondary_matrix():
    return {(p,r,v,e) for p in ('SOURCE_COMPATIBLE','ENHANCED') for r in ('MIRROR','TWO_GLASS') for v in (False,True) for e in ('LOCAL_NPR','NESTED_NPR','SCREEN_RAYCAST','SSS')}


def validate_settings(s):
    object_keys(s, ('width','height','seeds','samples','frames','sequence_modes','max_bounces','transparent_max_bounces','denoising','adaptive_sampling','view_transform','look','exposure','gamma','raw_color_space','ocio'))
    integer(s['width'],512,label='formal width'); integer(s['height'],512,label='formal height')
    require(type(s['seeds']) is list and type(s['samples']) is list and all(type(x) is int for x in s['seeds']+s['samples']) and s['seeds']==list(SEEDS) and s['samples']==list(SAMPLES), 'Formal five seeds and256/1024 are mandatory')
    require(type(s['frames']) is list and all(type(x) is int for x in s['frames']) and s['frames']==list(FRAMES), 'All48 formal frames required')
    require(set(unique_strings(s['sequence_modes'],'sequence modes'))=={'CONTINUOUS','COLD_FRAME','SHUFFLED','HISTORY_PURGED'}, 'Required time/history modes omitted')
    integer(s['max_bounces'],12); integer(s['transparent_max_bounces'],16)
    require(s['denoising'] is False and s['adaptive_sampling'] is False, 'Raw tests cannot denoise/adapt')
    require(type(s['exposure']) in (int,float) and type(s['gamma']) in (int,float) and (s['view_transform'],s['look'],s['exposure'],s['gamma'],s['raw_color_space'])==('Standard','None',0,1,'SCENE_LINEAR'), 'Color protocol mismatch')
    file_ref(s['ocio'],'OCIO configuration')

def threshold_payload(value): return {k:v for k,v in value.items() if k!='approval'}
def validate_thresholds(value,register,acceptance):
    if not acceptance and value.get('status')=='UNFROZEN_REFERENCE_COLLECTION':
        object_keys(value, ('schema_version','decision_revision','status','profiles'))
        require(type(value['schema_version']) is int and value['schema_version']==SCHEMA_VERSION and value['decision_revision']==DECISION_REVISION and value['profiles']=={}, 'Invalid reference-only threshold stub')
        return value
    object_keys(value, ('schema_version','decision_revision','frozen_at','calibration_references','profiles'), ('approval',), 'thresholds')
    require(type(value['schema_version']) is int and value['schema_version']==SCHEMA_VERSION and value['decision_revision']==DECISION_REVISION, 'Threshold schema/revision mismatch')
    frozen=dt.datetime.fromisoformat(value['frozen_at'])
    require(frozen.tzinfo is not None and frozen<=dt.datetime.now(dt.timezone.utc), 'Threshold freeze must be past and timezone-aware')
    require(type(value['calibration_references']) is list and value['calibration_references'], 'Independent noise calibration required')
    for ref in value['calibration_references']: file_ref(ref,'calibration reference')
    require(type(value['profiles']) is dict and value['profiles'],'No threshold profiles')
    for name,p in value['profiles'].items():
        object_keys(p, ('quantity','epsilon','rois'), ('temporal','edge'), 'profile '+name)
        require(p['quantity'] in ('RGBA','DEPTH','COVERAGE','EDGE'),'Unknown metric quantity')
        require(type(p['epsilon']) in (int,float) and math.isfinite(p['epsilon']) and p['epsilon']>0,'Positive frozen epsilon required')
        require(type(p['rois']) is list and p['rois'],'ROI thresholds required')
        names=[]
        for roi in p['rois']:
            object_keys(roi,('id','mask','MAX_ABS','RMSE','RELATIVE_RMSE')); require(type(roi['id']) is str and roi['id'],'Named critical ROI required'); names.append(roi['id']); file_ref(roi['mask'],'ROI mask')
            for k in ('MAX_ABS','RMSE','RELATIVE_RMSE'):
                require(type(roi[k]) in (int,float) and math.isfinite(roi[k]) and roi[k]>=0,'Invalid frozen '+k)
        require(len(names)==len(set(names)) and 'FULL' in names and len(names)>=2,'Full image AND critical ROI required')
        for section,keys in [('temporal',('MAX_ABS','RMSE','RELATIVE_RMSE')),('edge',('MAX_EDGE_DRIFT',))]:
            if section in p:
                object_keys(p[section],keys)
                require(all(type(p[section][k]) in (int,float) and math.isfinite(p[section][k]) and p[section][k]>=0 for k in keys),'Invalid '+section+' bounds')
    if acceptance:
        approval=load_json(file_ref(value.get('approval'),'threshold approval'))
        object_keys(approval,('id','authority','status','approved_at','threshold_payload_sha256','decision_revision','record'))
        require(approval['authority']=='USER' and approval['status']=='APPROVED' and approval['decision_revision']==DECISION_REVISION and type(approval['record']) is str and approval['record'].strip(),'Explicit user approval required')
        approved=dt.datetime.fromisoformat(approval['approved_at'])
        require(approved.tzinfo is not None and frozen<=approved<=dt.datetime.now(dt.timezone.utc),'Invalid approval chronology')
        require(approval['threshold_payload_sha256']==canonical_hash(threshold_payload(value)),'Approval is for another threshold payload')
        f=next((f for f in register.get('followups',[]) if f['id']=='FUP-11'),None)
        require(f and f['status']=='CLOSED' and type(f['value']) is dict and f['value'].get('approval_id')==approval['id'] and f['value'].get('threshold_payload_sha256')==approval['threshold_payload_sha256'],'FUP-11 still open/not bound to this approval')
    return value

def validate_outputs(case,s,thresholds,acceptance):
    outputs=case['required_outputs']; require(type(outputs) is list and outputs,'Required outputs missing')
    identities,paths=set(),set(); render_roles={'raw','depth','ids','coverage','settings','trace','preview','ledger'}
    quantities={'raw':('F32_LE',['R','G','B','A'],'RGBA'),'depth':('F32_LE',['Z'],'DEPTH'),'coverage':('F32_LE',['COVERAGE'],'COVERAGE'),'ids':('U64_LE',['INSTANCE','PRIMITIVE','MATERIAL'],None),'edge':('U8',['EDGE'],'EDGE')}
    for o in outputs:
        object_keys(o,('id','role','path'),('dtype','width','height','channels','seed','samples','frame','sequence_mode','observer','group','profile','phases'))
        require(type(o['id']) is str and o['id'] and o['id'] not in identities and o['path'] not in paths,'Duplicate artifact identity/path')
        identities.add(o['id']); paths.add(o['path']); owned_file(Path.cwd(),o['path'])
        require(o['role'] in render_roles|{'edge','legacy_suite'},'Unknown artifact role')
        phases=o.get('phases',['reference','candidate']); require(set(unique_strings(phases,'artifact phases'))<={'reference','candidate'},'Unknown artifact phase')
        if o['role'] in quantities:
            require(set(phases)=={'reference','candidate'},'Measured outputs need both independent reference and candidate')
            dtype,channels,quantity=quantities[o['role']]
            require(o.get('dtype')==dtype and o.get('channels')==channels,'Raw/half/ID/channel protocol mismatch')
            require(o.get('width')==s['width'] and o.get('height')==s['height'],'Artifact resolution changed')
            require(type(o.get('seed')) is int and o['seed'] in SEEDS and type(o.get('samples')) is int and o['samples'] in SAMPLES and type(o.get('frame')) is int and o['frame'] in FRAMES,'Artifact seed/sample/frame invalid')
            require(o.get('sequence_mode') in s['sequence_modes'],'Artifact time/history mode missing')
            integer(o.get('observer'),0,case['observers']-1)
            require(type(o.get('group')) is str and o['group'],'Artifact semantic group required')
            if quantity:
                profile=o.get('profile'); require(type(profile) is str and profile,'Explicit quantity-specific threshold profile required')
                if acceptance or thresholds.get('status')!='UNFROZEN_REFERENCE_COLLECTION':
                    require(profile in thresholds['profiles'] and thresholds['profiles'][profile]['quantity']==quantity,'Wrong/missing metric quantity budget')
    if case['kind']=='RENDER' and case['outcome']=='POSITIVE':
        require(render_roles<={o['role'] for o in outputs},'RawRGBA/depth/U64identities/coverage/settings/trace/preview/ledger inventory incomplete')
        expected={(seed,samples,frame,mode,observer) for seed in SEEDS for samples in SAMPLES for mode in s['sequence_modes'] for frame in (SHUFFLED if mode=='SHUFFLED' and case['animated'] else FRAMES if case['animated'] else (1,)) for observer in range(case['observers'])}
        for role in ('raw','depth','ids','coverage'):
            rows=[o for o in outputs if o['role']==role]
            for group in {o['group'] for o in rows}:
                values=[(o['seed'],o['samples'],o['frame'],o['sequence_mode'],o['observer']) for o in rows if o['group']==group]
                require(len(values)==len(set(values)) and set(values)==expected,'Missing formal '+role+' seed/sample/frame/history/observer rows')
            if role!='ids' and case['animated'] and (acceptance or thresholds.get('status')!='UNFROZEN_REFERENCE_COLLECTION'):
                require(all('temporal' in thresholds['profiles'][o['profile']] for o in rows),'Animated quantity lacks temporal budgets')
        if case['coordinates'].get('effect') in ('LOCAL_NPR','NESTED_NPR'):
            edges=[o for o in outputs if o['role']=='edge']; require(edges,'NPR edges omitted')
            values=[(o['seed'],o['samples'],o['frame'],o['sequence_mode'],o['observer']) for o in edges]
            require(len(values)==len(set(values)) and set(values)==expected,'Required NPR edge rows omitted')
            if acceptance or thresholds.get('status')!='UNFROZEN_REFERENCE_COLLECTION': require(all('edge' in thresholds['profiles'][o['profile']] for o in edges),'NPR drift budget omitted')

def validate_manifest(m,thresholds,selected,acceptance):
    object_keys(m,('schema_version','stage','decision_revision','decision_register','policy_profile','source','binaries','settings','required_cases','required_subcases','cases'))
    require(type(m['schema_version']) is int and m['schema_version']==SCHEMA_VERSION and m['stage']=='P1' and m['decision_revision']==DECISION_REVISION,'Unsupported schema/stage/revision')
    register=load_json(file_ref(m['decision_register'],'decision register'))
    require(register.get('revision_id')==DECISION_REVISION and len(register.get('entries',[]))==38,'Approved38 register required')
    file_ref(m['policy_profile'],'policy profile'); object_keys(m['source'],('commit','dirty_diff','cmake_cache','stage_document','dependencies'))
    require(m['source']['commit']=='d13f752e3b9c4f8c261cda552b1021f8bcc0382c','Locked commit mismatch')
    for name in ('dirty_diff','cmake_cache','stage_document'): file_ref(m['source'][name],name)
    require(type(m['source']['dependencies']) is list and m['source']['dependencies'],'Dependency snapshots required')
    for ref in m['source']['dependencies']: file_ref(ref,'dependency snapshot')
    object_keys(m['binaries'],('candidate','reference'))
    for name in ('candidate','reference'): file_ref(m['binaries'][name],name+' binary')
    require(m['binaries']['candidate']['sha256']!=m['binaries']['reference']['sha256'],'Candidate cannot be its own original reference')
    validate_settings(m['settings']); require(selected=='ALL' or selected in P1_TESTS+P1_SUBCASE_IDS,'Unknown requested P1 case')
    required=unique_strings(m['required_cases'],'required cases'); subcases=unique_strings(m['required_subcases'],'required subcases')
    targets=P1_TESTS if selected=='ALL' else (selected.split('-C')[0],)
    require(set(required)==set(targets),'Original parent cases missing/extra')
    require(set(subcases)=={x for parent in targets for x in P1_SUBCASES[parent]},'Required approved C subcases omitted/extra')
    validate_thresholds(thresholds,register,acceptance)
    cases=m['cases']; require(type(cases) is list and cases,'Empty case manifest')
    ids,coverage=set(),{name:set() for name in required+subcases}; shadows,secondary,dynamics=set(),set(),set()
    for c in cases:
        object_keys(c,('id','test_ids','E_ids','kind','outcome','fixture_generator','args','inputs','reference_mode','expected_executor','required_outputs','timeout_seconds','min_checks','coordinates','animated','observers'),('expected_failure',))
        name=c['id']; require(type(name) is str and re.fullmatch(r'[A-Za-z0-9_-]{1,128}',name) and name not in ids,'Invalid/duplicate case id'); ids.add(name)
        tests=unique_strings(c['test_ids'],'case test IDs'); require(set(tests)<=set(coverage),'Unknown/nonrequested test coverage ID')
        require(set(unique_strings(c['E_ids'],'E IDs'))<={'E%02d'%i for i in range(1,19)},'Unknown E ID')
        require(c['kind'] in ('RENDER','STRUCTURAL') and c['outcome'] in ('POSITIVE','NEGATIVE'),'Invalid kind/outcome')
        require(type(c['animated']) is bool,'animated must be bool'); integer(c['observers'],1); integer(c['timeout_seconds'],1); integer(c['min_checks'],1)
        file_ref(c['fixture_generator'],'fixture generator'); require(type(c['args']) is list and all(type(arg) is str and '\x00' not in arg and arg.split('=')[0] not in ('--out','--hybrid-stage-phase','--hybrid-stage-case','--hybrid-stage-manifest','--hybrid-stage-thresholds') for arg in c['args']),'Fixture arguments cannot override runner-owned output/phase/spec fields or contain NUL')
        require(type(c['inputs']) is list and c['inputs'],'Frozen original input files required')
        for ref in c['inputs']: file_ref(ref,'original input')
        require(c['reference_mode'] in ('ORIGINAL','ANALYTIC','INDEPENDENT'),'Candidate cannot supply reference')
        require(set(unique_strings(c['expected_executor'],'executors'))<=EXECUTORS,'Unknown executor')
        if c['outcome']=='NEGATIVE':
            object_keys(c.get('expected_failure'),('error_code',)); require(type(c['expected_failure']['error_code']) is str and c['expected_failure']['error_code'],'Exact negative semantic error required')
        else: require('expected_failure' not in c,'Positive cannot pass by refusal')
        if c['kind']=='RENDER': require(set(c['expected_executor'])-{'STRUCTURAL'},'Render needs actual renderer executor')
        coordinates=c['coordinates']; require(type(coordinates) is dict and 'domain' in coordinates,'Explicit coordinates required')
        validate_outputs(c,m['settings'],thresholds,acceptance)
        for test in tests: coverage[test].add(c['outcome'])
        if c['outcome']=='POSITIVE' and coordinates['domain']=='shadow':
            key=shadow_key(coordinates); require(c['kind']=='RENDER' and 'P1-T03' in tests and key in expected_shadow_matrix(),'Not a real180-cell shadow positive'); shadows.add(key)
        if c['outcome']=='POSITIVE' and coordinates['domain']=='secondary':
            key=tuple(coordinates[k] for k in ('node_policy','path','visible','effect'))
            require(type(coordinates['visible']) is bool and key in expected_secondary_matrix() and c['kind']=='RENDER' and c['animated'] and c['observers']>=2 and 'P1-T04' in tests,'Missing real32x48/two-observer secondary witness'); secondary.add(key)
        if c['outcome']=='POSITIVE' and coordinates['domain']=='shadow_dynamic':
            key=(coordinates.get('material'),coordinates.get('shadow_policy'))
            require(key[0] in ('hair','true_displacement','colored_transparent','osl') and key[1] in ('SOURCE_COMPATIBLE','ENHANCED_RGB') and c['kind']=='RENDER' and c['animated'],'Invalid shadow48 dynamics'); dynamics.add(key)
    if 'P1-T01' in targets:
        require(any(c['outcome']=='POSITIVE' and 'P1-T01' in c['test_ids'] and any(o['role']=='legacy_suite' and 'candidate' in o.get('phases',['reference','candidate']) for o in c['required_outputs']) for c in cases),'Original43 suite cannot be omitted from T01')
    for test in required: require(coverage[test]=={'POSITIVE','NEGATIVE'},'Original parent needs positive AND negative: '+test)
    for test in subcases: require('POSITIVE' in coverage[test],'Required C positive omitted: '+test)
    if 'P1-T03' in targets:
        require(shadows==expected_shadow_matrix(),'All180 dual-policy cells required')
        require(dynamics=={(m,p) for m in ('hair','true_displacement','colored_transparent','osl') for p in ('SOURCE_COMPATIBLE','ENHANCED_RGB')},'Prescribed48-frame shadow dynamics omitted')
    if 'P1-T04' in targets: require(secondary==expected_secondary_matrix(),'All32 secondary-policy bases required')
    return cases


def windows_peak_working_set(process):
    """OS cumulative per-process peak, including a terminal process handle.
    This is NOT GPU VRAM or the sum of auxiliary/helper processes.
    """
    require(os.name=='nt','This P1 reference host still needs non-Windows peak-memory accounting')
    import ctypes
    import ctypes.wintypes as w
    class Counters(ctypes.Structure):
        _fields_=[('cb',w.DWORD),('PageFaultCount',w.DWORD)]+[(n,ctypes.c_size_t) for n in ('PeakWorkingSetSize','WorkingSetSize','QuotaPeakPagedPoolUsage','QuotaPagedPoolUsage','QuotaPeakNonPagedPoolUsage','QuotaNonPagedPoolUsage','PagefileUsage','PeakPagefileUsage')]
    read=ctypes.WinDLL('psapi',use_last_error=True).GetProcessMemoryInfo
    read.argtypes=[w.HANDLE,ctypes.POINTER(Counters),w.DWORD]; read.restype=w.BOOL
    counters=Counters(); counters.cb=ctypes.sizeof(counters)
    require(read(w.HANDLE(int(process._handle)),ctypes.byref(counters),counters.cb), 'GetProcessMemoryInfo failed; no invented zero peak', EvidenceError)
    return int(counters.PeakWorkingSetSize)

def execute_phase(binary,generator,args,phase,case,manifest_path,thresholds_path,output,timeout):
    """Only owned process trees are terminated. Preserve failed launch too."""
    require(os.name=='nt','Portable peak-memory accounting remains unimplemented for this P1 reference host')
    command=[str(binary),'--background','--factory-startup','--debug-memory','--disable-autoexec','--python-exit-code','17','--python',str(generator),'--','--hybrid-stage-phase',phase,'--hybrid-stage-case',case,'--hybrid-stage-manifest',str(manifest_path),'--hybrid-stage-thresholds',str(thresholds_path),'--out',str(output),*args]
    record=dict(command=command,phase=phase,started_at=dt.datetime.now(dt.timezone.utc).isoformat(),status='STARTING')
    log=output.parent/(phase+'.log'); record_path=output.parent/(phase+'-command.json'); start=time.monotonic()
    require(not record_path.exists(),'Refuse to overwrite command evidence')
    def save(): record_path.write_text(json.dumps(record,indent=2),encoding='utf8')
    save()
    try:
        with log.open('x',encoding='utf8') as stream:
            flags=getattr(subprocess,'CREATE_NO_WINDOW',0)|getattr(subprocess,'CREATE_NEW_PROCESS_GROUP',0)
            try:
                process=subprocess.Popen(command,stdout=stream,stderr=subprocess.STDOUT,cwd=output.parent,creationflags=flags)
            except Exception:
                record.update(status='FAILED_TO_START',error=traceback.format_exc(),exit_code=None); raise
            record.update(pid=process.pid,status='RUNNING'); save()
            try:
                record['exit_code']=process.wait(timeout=timeout)
                record['status']='SUCCESS' if record['exit_code']==0 else 'FAILED'
            except subprocess.TimeoutExpired:
                if process.poll() is None:
                    subprocess.run(['taskkill.exe','/PID',str(process.pid),'/T','/F'],stdout=stream,stderr=subprocess.STDOUT,check=False,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                record['exit_code']=process.wait(); record['status']='TIMEOUT'
            try:
                record['peak_memory_bytes']=windows_peak_working_set(process)
                record['peak_memory_scope']='WINDOWS_OWNER_PROCESS_PEAK_WORKING_SET_NOT_VRAM_OR_HELPER_SUM'
            except Exception:
                record.update(status='FAILED_MEMORY_OBSERVATION',error=traceback.format_exc()); raise
    finally:
        record.update(elapsed_seconds=time.monotonic()-start,finished_at=dt.datetime.now(dt.timezone.utc).isoformat())
        if log.exists(): record.update(log=str(log),log_sha256=digest(log))
        save()
    require(record['status']=='SUCCESS','Child failure/timeout/crash is NOT typed negative acceptance',EvidenceError)
    return record

def verify_native_trace(rows,case,declared):
    """Protocol values must come from actual native/reference execution.
    A label, empty object, or a synthetic probe is not a secondary-path witness.
    Native provenance still needs review of the frozen fixture/executor code.
    """
    required={'epoch','generation','query_id','path_id','frame','seed','samples','sample','time','bounce','instance_id','primitive_id','material_id','source_id','light_sample_id','backend','evaluator','image_id','event','sequence_mode','observer','actual_ray_origin'}
    seen=set(); secondary=False
    for row in rows:
        require(type(row) is dict and required<=row.keys(),'Native trace lacks actual context/identity/time/sample fields',EvidenceError)
        for key in ('epoch','generation','query_id','path_id','instance_id','primitive_id','material_id','source_id','light_sample_id'):
            require(type(row[key]) is int and 0<=row[key]<(1<<64),'Native trace lost full uint64 identity',EvidenceError)
        require(all(row[key]>0 for key in ('epoch','generation','query_id')),'Zero native epoch/generation/query',EvidenceError)
        image=declared.get(row['image_id']); require(image and image['role']=='raw','Trace bound to unknown/non-Combined image',EvidenceError)
        require(all(type(row[k]) is int and row[k]==image[k] for k in ('frame','seed','samples','observer')) and row['sequence_mode']==image['sequence_mode'],'Actual trace sample/time/observer differs from image',EvidenceError)
        require(type(row['sample']) is int and 0<=row['sample']<row['samples'] and type(row['bounce']) is int and row['bounce']>=0 and type(row['time']) in (int,float) and math.isfinite(row['time']),'Actual native sample/depth/time invalid',EvidenceError)
        require(row['backend'] in ('EV','CY','INDEPENDENT') and row['evaluator'] in EXECUTORS-{'STRUCTURAL'} and type(row['event']) is str and row['event'],'No actual renderer event in trace',EvidenceError)
        require(row['actual_ray_origin'] in ('INTEGRATOR_CAMERA','INTEGRATOR_BSDF','NATIVE_SHADOW_RAY','INDEPENDENT_SOLVER'),'Fabricated ray-kind probe is not a native path',EvidenceError)
        if row['actual_ray_origin']=='INTEGRATOR_BSDF' and row['bounce']>0: secondary=True
        if row['event']=='SHADOW': require(row['source_id']>0 and row['light_sample_id']>0,'Shadow is not bound to an actual source/sample',EvidenceError)
        seen.add(row['image_id'])
    if case['coordinates'].get('domain')=='secondary': require(secondary,'True mirror/two-glass integration missing',EvidenceError)
    return seen

def verify_phase(case,phase,directory,binary_sha,manifest,manifest_sha,thresholds_sha):
    result_path=directory/'results.json'; result=load_json(result_path)
    object_keys(result,('schema_version','status','case_id','phase','binary_sha256','manifest_sha256','thresholds_sha256','settings','checks','executors','artifacts','reported_coordinates','candidate_results_used','environment'),('error_code',))
    require(type(result['schema_version']) is int and result['schema_version']==SCHEMA_VERSION and result['case_id']==case['id'] and result['phase']==phase and result['binary_sha256']==binary_sha and result['manifest_sha256']==manifest_sha and result['thresholds_sha256']==thresholds_sha,'Result version/identity/binary/spec mismatch',EvidenceError)
    status='VERIFIED_EXPECTED_FAILURE' if case['outcome']=='NEGATIVE' else 'COMPLETE_ACTUAL_EXECUTION'
    require(result['status']==status,'Refusal/skip/capture is not positive execution',EvidenceError)
    if case['outcome']=='NEGATIVE': require(result.get('error_code')==case['expected_failure']['error_code'],'Wrong negative semantic error',EvidenceError)
    checks=result['checks']; require(type(checks) is list and len(checks)>=case['min_checks'] and all(type(c) is dict and c.get('passed') is True and type(c.get('name')) is str and c['name'] for c in checks),'Missing/empty/failed checks',EvidenceError)
    require(len({c['name'] for c in checks})==len(checks),'Duplicate check names',EvidenceError)
    require(result['candidate_results_used'] is False and result['reported_coordinates']==case['coordinates'],'Contaminated reference or wrong actual coordinates',EvidenceError)
    require(result['settings']==manifest['settings'],'Actual settings differ from frozen settings',EvidenceError)
    environment=result['environment']; object_keys(environment,('os','cpu','gpu','driver','eevee_graphics_backend','cycles_device','reference_has_hybrid_rna'))
    require(all(type(environment[k]) is str and environment[k] for k in ('os','cpu','gpu','driver')),'Actual hardware/driver observations required',EvidenceError)
    executions=result['executors']; require(type(executions) is list and executions and all(e.get('name') in EXECUTORS and type(e.get('calls')) is int and e['calls']>0 for e in executions),'No actual executor witness',EvidenceError)
    names={e['name'] for e in executions}
    if 'ORIGINAL_EEVEE_GPU' in names: require(environment['eevee_graphics_backend'] in ('OPENGL','VULKAN','METAL'),'Unknown actual EV graphics backend',EvidenceError)
    if 'ORIGINAL_CYCLES_CPU' in names: require(environment['cycles_device']=='CPU','Unapproved CPU/GPU fallback',EvidenceError)
    if phase=='candidate': require(set(case['expected_executor'])<=names,'Required evaluator missing',EvidenceError)
    elif case['reference_mode']=='ORIGINAL': require(environment['reference_has_hybrid_rna'] is False,'Reference is not the independent original renderer',EvidenceError)
    declared={o['id']:o for o in case['required_outputs'] if phase in o.get('phases',['reference','candidate'])}; artifacts=result['artifacts']
    require(type(artifacts) is list and len(artifacts)==len(declared) and len({a.get('id') for a in artifacts})==len(artifacts),'Missing/duplicate artifacts',EvidenceError)
    found={}; trace_images=set()
    for item in artifacts:
        object_keys(item,('id','path','sha256','bytes'))
        require(item['id'] in declared and item['path']==declared[item['id']]['path'],'Wrong artifact identity/path',EvidenceError)
        path=owned_file(directory,item['path']); require(path.is_file() and type(item['bytes']) is int and item['bytes']>0 and path.stat().st_size==item['bytes'] and digest(path)==item['sha256'],'Artifact missing/empty/hash changed',EvidenceError)
        spec=declared[item['id']]; pixels=spec.get('width',0)*spec.get('height',0)
        if spec['role'] in ('raw','depth','coverage'):
            values=read_f32(path,pixels*len(spec['channels']))
            if spec['role']=='coverage': require(all(0<=v<=1 for v in values),'Coverage outside[0,1]',EvidenceError)
        if spec['role']=='ids': require(path.stat().st_size==pixels*len(spec['channels'])*8,'Canonical U64 identity extent mismatch',EvidenceError)
        if spec['role']=='edge': roi_mask(path,pixels)
        if spec['role']=='trace':
            with path.open('r',encoding='utf8') as stream: rows=[json.loads(line,object_pairs_hook=_pairs,parse_constant=_nonfinite) for line in stream if line.strip()]
            require(rows and all(type(row) is dict for row in rows),'Empty/malformed trace',EvidenceError)
            if case['kind']=='RENDER' and case['outcome']=='POSITIVE': trace_images.update(verify_native_trace(rows,case,declared))
        if spec['role']=='settings': require(load_json(path)==manifest['settings'],'Settings artifact mismatch',EvidenceError)
        if spec['role']=='legacy_suite':
            suite=load_json(path)
            require(suite.get('blender_sha256')==binary_sha and len(suite.get('stages',[]))>=43 and all(s.get('status')=='SUCCESS' for s in suite['stages']),'Original43 retained suite missing/mixed hash',EvidenceError)
        found[item['id']]=dict(spec=spec,path=path,sha256=item['sha256'])
    if case['kind']=='RENDER' and case['outcome']=='POSITIVE': require({i for i,o in declared.items() if o['role']=='raw'}<=trace_images,'Actual native trace omitted declared image states',EvidenceError)
    return dict(result=str(result_path),result_sha256=digest(result_path),artifacts=found)

def compare_case(case,reference,candidate,thresholds):
    if case['outcome']=='NEGATIVE' or case['kind']=='STRUCTURAL': return dict(kind='STRUCTURAL_OR_TYPED_NEGATIVE',metric_images=0)
    measurements,frames=[],{}
    for identity,r in reference['artifacts'].items():
        spec=r['spec']; role=spec['role']
        if role not in ('raw','depth','coverage','ids','edge'): continue
        require(identity in candidate['artifacts'],'Measured candidate artifact omitted',EvidenceError)
        c=candidate['artifacts'][identity]
        require(digest(r['path'])==r['sha256'] and digest(c['path'])==c['sha256'],'Reference/candidate mutated after verification',EvidenceError)
        if role in ('raw','depth','coverage'):
            profile=thresholds['profiles'][spec['profile']]; n=spec['width']*spec['height']*len(spec['channels'])
            rv,cv=read_f32(r['path'],n),read_f32(c['path'],n)
            for roi in profile['rois']:
                mask=roi_mask(file_ref(roi['mask']),spec['width']*spec['height'])
                if roi['id']=='FULL': require(all(mask),'FULL ROI cannot omit any texel',EvidenceError)
                metrics=image_metrics(rv,cv,len(spec['channels']),mask,profile['epsilon'])
                require(all(row[k]<=roi[k] for row in [metrics['all'],*metrics['channels']] for k in ('MAX_ABS','RMSE','RELATIVE_RMSE')),'Image exceeds frozen per-channel/ROI budget',EvidenceError)
                measurements.append(dict(artifact=identity,role=role,roi=roi['id'],metrics=metrics))
            key=(spec['group'],role,spec['seed'],spec['samples'],spec['sequence_mode'],spec['observer'])
            frames.setdefault(key,{})[spec['frame']]=(r,c)
        elif role=='ids':
            require(r['path'].read_bytes()==c['path'].read_bytes(),'Canonical full U64 identity differs',EvidenceError)
            measurements.append(dict(artifact=identity,role=role,exact_U64_equal=True))
        elif role=='edge':
            profile=thresholds['profiles'][spec['profile']]; require('edge' in profile,'NPR edge drift budget missing')
            metrics=edge_drift(roi_mask(r['path'],spec['width']*spec['height']),roi_mask(c['path'],spec['width']*spec['height']),spec['width'],spec['height'])
            require(metrics['MAX_EDGE_DRIFT']<=profile['edge']['MAX_EDGE_DRIFT'],'NPR edge drift exceeded',EvidenceError)
            measurements.append(dict(artifact=identity,edge=metrics))
    temporal=[]
    if case['animated']:
        for key,rows in frames.items():
            if key[4]=='SHUFFLED': continue  # Other three full48 modes retain every neighbour.
            for frame in range(2,49):
                require(frame in rows and frame-1 in rows,'Temporal neighbours missing',EvidenceError)
                r0,c0=rows[frame-1]; r1,c1=rows[frame]; spec=r1['spec']; profile=thresholds['profiles'][spec['profile']]; n=spec['width']*spec['height']*len(spec['channels'])
                for roi in profile['rois']:
                    mask=roi_mask(file_ref(roi['mask']),spec['width']*spec['height'])
                    metrics=temporal_metrics(read_f32(r0['path'],n),read_f32(r1['path'],n),read_f32(c0['path'],n),read_f32(c1['path'],n),len(spec['channels']),mask,profile['epsilon'])
                    require(all(row[k]<=profile['temporal'][k] for row in [metrics['all'],*metrics['channels']] for k in ('MAX_ABS','RMSE','RELATIVE_RMSE')),'Temporal difference exceeds approved bounds',EvidenceError)
                    temporal.append(dict(group=list(key),frame=frame,roi=roi['id'],metrics=metrics))
    require(measurements,'No actual raw comparison',EvidenceError)
    return dict(kind='RAW_RGBA_DEPTH_COVERAGE_U64_AND_ROI_METRICS',measurements=measurements,temporal=temporal)

def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('stage','case','blender','reference-blender','manifest','thresholds','outdir'): parser.add_argument('--'+name,required=True)
    parser.add_argument('--mode',choices=('acceptance','reference'),default='acceptance'); parser.add_argument('--validate-only',action='store_true')
    args=parser.parse_args(argv); out=Path(args.outdir); require(out.is_absolute(),'Use new absolute output directory'); out.mkdir(parents=True,exist_ok=False)
    report=dict(schema_version=SCHEMA_VERSION,status='RUNNING',scope='Requested frozen P1 manifest only; NOT phase completion or replacement for original P1 gates',p1_complete=False,started_at=dt.datetime.now(dt.timezone.utc).isoformat(),commands=[],cases=[])
    code=1
    try:
        require(args.stage=='P1','Other stage implementations remain unavailable')
        mp,tp=Path(args.manifest),Path(args.thresholds); require(mp.is_absolute() and tp.is_absolute(),'Absolute frozen spec paths required')
        manifest,thresholds=load_json(mp),load_json(tp); cases=validate_manifest(manifest,thresholds,args.case,args.mode=='acceptance')
        for key,binary in (('candidate',args.blender),('reference',args.reference_blender)):
            require(Path(binary).is_absolute() and Path(binary).resolve()==Path(manifest['binaries'][key]['path']).resolve() and digest(binary)==manifest['binaries'][key]['sha256'],'CLI binary differs from manifest')
        report.update(manifest_sha256=digest(mp),thresholds_sha256=digest(tp),candidate_binary_sha256=digest(args.blender),reference_binary_sha256=digest(args.reference_blender))
        frozen=frozen_refs(manifest,thresholds); frozen.update({str(p):digest(p) for p in (mp,tp)})
        (out/'manifest.json').write_bytes(mp.read_bytes()); (out/'thresholds.json').write_bytes(tp.read_bytes())
        if args.validate_only:
            report['status']='VALIDATED_MANIFEST_NOT_EXECUTED_OR_ACCEPTED'; return 2
        refs,candidates={},{}
        # Every independent reference finishes before ANY candidate is started.
        for c in cases:
            parent=out/c['id']; parent.mkdir(); directory=parent/'reference'
            command=execute_phase(args.reference_blender,file_ref(c['fixture_generator']),c['args'],'reference',c['id'],mp,tp,directory,c['timeout_seconds']); report['commands'].append(command)
            refs[c['id']]=verify_phase(c,'reference',directory,report['reference_binary_sha256'],manifest,report['manifest_sha256'],report['thresholds_sha256'])
            frozen.update({str(a['path']):a['sha256'] for a in refs[c['id']]['artifacts'].values()}); frozen[refs[c['id']]['result']]=refs[c['id']]['result_sha256']
            assert_frozen(frozen)
        if args.mode=='reference':
            report['status']='CAPTURED_REFERENCES_NOT_ACCEPTED_NO_CANDIDATE_EXECUTED'; code=2
        else:
            # Recheck real approval, sources and input/binary hashes after reference work.
            validate_manifest(load_json(mp),load_json(tp),args.case,True); assert_frozen(frozen)
            for c in cases:
                directory=out/c['id']/'candidate'
                command=execute_phase(args.blender,file_ref(c['fixture_generator']),c['args'],'candidate',c['id'],mp,tp,directory,c['timeout_seconds']); report['commands'].append(command)
                candidates[c['id']]=verify_phase(c,'candidate',directory,report['candidate_binary_sha256'],manifest,report['manifest_sha256'],report['thresholds_sha256'])
                metrics=compare_case(c,refs[c['id']],candidates[c['id']],thresholds)
                file=out/c['id']/'metrics.json'; file.write_text(json.dumps(metrics,indent=2,allow_nan=False),encoding='utf8')
                report['cases'].append(dict(id=c['id'],test_ids=c['test_ids'],outcome=c['outcome'],status='PASS_REQUESTED_CASE',metrics=str(file),metrics_sha256=digest(file)))
                frozen.update({str(a['path']):a['sha256'] for a in candidates[c['id']]['artifacts'].values()}); frozen[candidates[c['id']]['result']]=candidates[c['id']]['result_sha256']
                assert_frozen(frozen)
            require(len(report['cases'])==len(cases),'Requested case omission',EvidenceError)
            report['status']='PASS_REQUESTED_P1_MANIFEST_NOT_PHASE_COMPLETION'; code=0
    except SpecError:
        report.update(status='BLOCKED_SPEC_NOT_ACCEPTED',error=traceback.format_exc()); code=3
    except Exception:
        report.update(status='FAILED_NOT_ACCEPTED',error=traceback.format_exc()); code=1
    finally:
        report['finished_at']=dt.datetime.now(dt.timezone.utc).isoformat(); (out/'results.json').write_text(json.dumps(report,indent=2,allow_nan=False),encoding='utf8'); print(report['status'],'p1_complete=false',flush=True)
    return code
if __name__=='__main__': raise SystemExit(main())

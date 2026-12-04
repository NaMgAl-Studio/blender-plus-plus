"""Lossless full-identity shadow sample comparison and capture streaming.
No Blender dependency and no matching by radiance, geometry or first-seen order.
This module is an evidence helper, never rendering/P1 acceptance by itself.
"""
from copy import deepcopy
import hashlib
import json
import math
from pathlib import Path
import re

def _freeze(value):
    if isinstance(value,(tuple,list)): return tuple(_freeze(x) for x in value)
    if type(value) in (str,int,bool): return value
    raise ValueError('Identity contains an unsupported/float component')

def _finite(value):
    if isinstance(value,(tuple,list)): return all(_finite(x) for x in value)
    if type(value) is dict: return all(type(k) is str and _finite(x) for k,x in value.items())
    if type(value) is float: return math.isfinite(value)
    return type(value) in (str,int,bool) or value is None

def full_request_identity(row):
    if not isinstance(row,(list,tuple)) or len(row)!=6: raise ValueError('Unbound receiver/sample row')
    x,y,instance,primitive,material,sample=row
    if any(type(v) is not int or v<0 for v in (x,y,primitive)) or type(material) is not str or not material:
        raise ValueError('Invalid exact receiver pixel/primitive/material')
    if not isinstance(instance,(list,tuple)) or len(instance)!=4 or not instance[0]: raise ValueError('Missing complete named instance key')
    if type(instance[2]) is not bool or len(instance[3])!=8: raise ValueError('Missing instance/PID identity')
    if type(sample) is not dict: raise ValueError('Missing original native sample payload')
    source=sample.get('light_source_id')
    if not isinstance(source,(list,tuple)) or len(source) not in (2,5): raise ValueError('Source must be authoritative full key, never numeric/ordinal guess')
    if len(source)==2:
        if source[0]!='NATIVE_WORLD_NONE_COMPONENT' or source[1] not in (2,3,4): raise ValueError('Unknown dormant world source')
    elif not source[0] or not source[1] or type(source[3]) is not bool or len(source[4])!=8:
        raise ValueError('Missing full light object/data/parent/PID key')
    fields=('shadow_policy_id','shadow_policy_version','shadow_owner','native_light_type','domain_flags','native_ray_index','native_ray_count')
    if any(type(sample.get(k)) is not int or sample[k]<0 for k in fields): raise ValueError('Invalid integer sample identity')
    if not 0<=sample['native_ray_index']<sample['native_ray_count']: raise ValueError('Native ray index/count mismatch')
    if type(sample.get('original_map_hit')) is not bool: raise ValueError('Missing original map decision')
    for name in ('origin','direction','joint_visibility'):
        value=sample.get(name)
        if not isinstance(value,(list,tuple)) or len(value)!=3 or any(type(x) not in (int,float) or not math.isfinite(x) for x in value): raise ValueError('Missing/nonfinite native '+name)
    for name in ('length','native_light_color_magnitude'):
        value=sample.get(name)
        if type(value) not in (int,float) or not math.isfinite(value): raise ValueError('Missing/nonfinite native '+name)
    if not _finite(row): raise ValueError('Nonfinite/unsupported complete sample payload')
    return (x,y,_freeze(instance),primitive,material,_freeze(source),*(sample[k] for k in fields))

def full_request_map(rows):
    """ONLY distinct authoritative identity order is irrelevant. Keep all payload.
    Duplicate keys fail even when their payloads are identical: no deduplication,
    averaging, sorting by color/direction, or dropping native requests.
    """
    result={}
    for row in rows:
        key=full_request_identity(row)
        if key in result: raise ValueError('Duplicate complete native shadow request key; estimator role unresolved')
        result[key]=deepcopy(row)
    return result

def normalize_event_samples(event):
    result=dict(event)
    if 'joint_samples_and_receivers' not in result: raise ValueError('Missing bound sample/receiver pairs')
    result['joint_samples_and_receivers']=full_request_map(result['joint_samples_and_receivers'])
    return result

def sha_file(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''): h.update(block)
    return h.hexdigest()

def _pairs(rows):
    out={}
    for k,v in rows:
        if k in out: raise ValueError('Duplicate JSON key '+k)
        out[k]=v
    return out

def _bad(value): raise ValueError('Nonfinite JSON token '+value)
def _float(value):
    result=float(value)
    if not math.isfinite(result): raise ValueError('Nonfinite JSON float '+value)
    return result

class CaptureResultStream:
    """Stream every result of the actual four-field native capture JSON.
    No feature/depth/request count is truncated. Python integers keep uint64.
    A whole large shadow event is decoded, then released before its successor.
    """
    def __init__(self,path,chunk_chars=4*1024*1024):
        if type(chunk_chars) is not int or chunk_chars<1: raise ValueError('Invalid streaming storage quantum')
        self.path=Path(path); self.chunk=chunk_chars; self.file=None; self.buffer=''; self.eof=False; self.header=None
        self.decoder=json.JSONDecoder(object_pairs_hook=_pairs,parse_constant=_bad,parse_float=_float)
    def __enter__(self):
        self.file=self.path.open('r',encoding='utf8')
        while True:
            match=re.search(r'"results"\s*:\s*\[',self.buffer)
            if match:
                prefix=self.buffer[:match.start()].rstrip().rstrip(',')+'}'
                self.header=self.decoder.decode(prefix)
                if set(self.header)!={'mode','expected','expected_lights'}: raise ValueError('Unexpected capture header, not original native schema')
                self.buffer=self.buffer[match.end():]; return self
            self._fill()
            if self.eof: raise ValueError('Missing native results array')
    def _fill(self):
        chunk=self.file.read(self.chunk)
        if chunk: self.buffer+=chunk
        else: self.eof=True
    def __iter__(self):
        first=True
        while True:
            self.buffer=self.buffer.lstrip()
            while not self.buffer and not self.eof: self._fill(); self.buffer=self.buffer.lstrip()
            if self.buffer.startswith(']'):
                self.buffer=self.buffer[1:]
                while not self.eof: self._fill()
                if self.buffer.strip()!='}': raise ValueError('Extra/malformed data after native results')
                return
            if not first:
                if not self.buffer.startswith(','): raise ValueError('Missing native result delimiter')
                self.buffer=self.buffer[1:].lstrip()
            while True:
                self.buffer=self.buffer.lstrip()
                try: value,end=self.decoder.raw_decode(self.buffer); break
                except json.JSONDecodeError:
                    if self.eof: raise
                    self._fill()
            if type(value) is not dict: raise ValueError('Native result is not an object')
            self.buffer=self.buffer[end:]; first=False
            yield value
    def __exit__(self,*exc):
        if self.file: self.file.close()

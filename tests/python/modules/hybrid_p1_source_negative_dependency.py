"""Exact fail-closed negative dependency guard. NEVER positive node support.
An intentionally unsupported Enhanced Raycast material can block the original
view resource preflight even when the current hit is a Source deferred panel.
Only that named material dependency and an untouched/no-Film failure qualify.
"""
def require(value,message):
    if not value:raise AssertionError(message)

def identity(value):
    if type(value) is str:
        require(value.isascii() and value.isdigit(),'Invalid decimal identity')
        value=int(value)
    require(type(value) is int and 0<value<1<<64,'Invalid lossless uint64 identity')
    return value

def zero_key(value):
    return type(value) in (list,tuple) and len(value)==4 and all(type(x) is int and x==0 for x in value)

def validate_dependency_refusal(query,event,snapshot,profile,expected_refusal,target,markers):
    require(profile=='ENHANCED' and expected_refusal=='NativeForwardViewOrderedScreenOrHoldoutServiceUnavailable',
            'Dependency refusal is ONLY an explicit unsupported Enhanced-domain negative')
    expected='HybridRasterOrderedDependencyOrVolumeNotConnected:MA'+target
    require(query['status']==event['status']==expected,'Not the exact named original-view dependency')
    materials={identity(x['id']):x for x in snapshot['materials']}
    require(len(materials)==len(snapshot['materials']),'Duplicate material identity')
    targets=[m for m in materials.values() if m['name']==target]
    require(len(targets)==1 and targets[0]['backend']==1 and targets[0]['node_semantics']==1,
            'Missing actual unsupported Enhanced EV target')
    medium=materials[identity(event['material_id'])]
    require(medium['name'] in markers and medium['backend']==1 and medium['node_semantics']==0,
            'Not a real Source panel hit under the negative dependency')
    instances={identity(x['id']):x for x in snapshot['instances']}
    require(instances[identity(event['instance_id'])]['name'] in markers,'Foreign panel instance')
    identity(event['primitive_id'])
    require(event['backend']==1 and event['shadow_event'] is False and event['bounce']>0,
            'Not an actual native secondary EV event')
    require(event['node_semantics']==-1 and event['native_state_untouched'] is True and
            event['resumed_once'] is False and tuple(query['combined'])==(0.,0.,0.,1.),
            'Refusal consumed state or published a response')
    f=event['forward_query'];d=event['deferred_query']
    require(type(f['version']) is int and f['version']==1 and f['requested'] is False and
            f['evaluated'] is False and f['shader_uuid']==0 and zero_key(f['actual_gpu_key']),
            'Refusal fabricated forward execution')
    require(type(d['version']) is int and d['version']==1 and d['evaluated'] is False and
            d['shader_uuid']==0 and zero_key(d['actual_gpu_key']),
            'Refusal fabricated deferred execution')
    require(event['source_view_ready'] is False and event['raster_uuid_keys_validated']==0 and
            event['source_view_primitive_bindings']==[] and
            event['native_subsurface_neighbourhood'] is False and event['subsurface_sample_len']==0 and
            event['node_query_submissions']==0 and event['node_query_prefix_replayed'] is False,
            'Refusal claimed a prepared view/SSS/node service')
    rows=query['contribution_ledger']['records']
    require(bool(rows) and all(r['estimator']!=7 and tuple(r['delta'])==(0.,0.,0.,0.) for r in rows),
            'Unsupported dependency wrote Film or accepted an EV response')
    return True

"""Exact cross-process native payload comparison with one scoped exception.
Original node_unique_id seeds bNode.identifier from creation time. Freshly
created trees need not share these local IDs. Do NOT normalize path/Film,
material/instance/primitive IDs, epoch/time or any other integer/float field.
"""
import math
import struct

def require(value,message):
    if not value:raise AssertionError(message)

def strict_equal(left,right):
    if type(left) is not type(right):return False
    if type(left) is dict:
        return left.keys()==right.keys() and all(strict_equal(left[k],right[k]) for k in left)
    if type(left) is list:
        return len(left)==len(right) and all(strict_equal(a,b) for a,b in zip(left,right))
    if type(left) is float:
        return math.isfinite(left) and math.isfinite(right) and struct.pack('<d',left)==struct.pack('<d',right)
    return left==right

def exact_native_payload(left,right,expected_parents=192):
    require(type(left) is dict and type(right) is dict and left.keys()==right.keys(),'Capture keys differ')
    require(type(left['results']) is list and len(left['results'])==expected_parents and
            len(right['results'])==expected_parents,'Incomplete native stream')
    require(strict_equal(left['results'],right['results']),'Actual native path/state/Film payload changed')
    for key in left:
        if key not in ('snapshot','results'):
            require(strict_equal(left[key],right[key]),'Capture field changed: '+key)
    a,b=left['snapshot'],right['snapshot']
    require(a.keys()==b.keys(),'Snapshot keys differ')
    for key in a:
        if key!='materials':require(strict_equal(a[key],b[key]),'Snapshot geometry/context changed: '+key)
    require(type(a['materials']) is list and type(b['materials']) is list and
            bool(a['materials']) and len(a['materials'])==len(b['materials']),
            'Incomplete material table')
    allocation=[];seen=set()
    for first,second in zip(a['materials'],b['materials']):
        require(first.keys()==second.keys() and 'output_identifier' in first,'Material keys differ')
        require(first['id'] not in seen,'Duplicate material identity');seen.add(first['id'])
        for row in (first,second):
            identifier=row['output_identifier']
            require(type(identifier) is int and 0<identifier<(1<<31),
                    'Invalid creation-scoped output-node identifier')
        for key in first:
            if key!='output_identifier':require(strict_equal(first[key],second[key]),'Material semantic/identity changed: '+key)
        allocation.append(dict(material_id=first['id'],material_name=first['name'],
                               output_target=first['output_target'],
                               left_local_node_id=first['output_identifier'],
                               right_local_node_id=second['output_identifier']))
    return dict(native_payload_and_geometry_exact=True,
                creation_scoped_output_node_ids=allocation,
                only_exception='snapshot.materials[*].output_identifier;fresh original node creation-time allocation',
                no_path_Film_or_uint64_identity_normalization=True)

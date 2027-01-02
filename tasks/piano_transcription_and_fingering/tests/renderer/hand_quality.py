"""Trusted full-hand surface sampling, independently of submitted rig labels."""
import numpy as np
from mathutils import Vector
from surface_geometry import TipSampler, install_tip_attributes


def source_regions(obj):
    regions={}
    for side in ('L','R'):
        for finger in ('thumb','index','middle','ring','pinky'):
            stem='thumb' if finger=='thumb' else 'f_'+finger
            groups={g.index for g in obj.vertex_groups if g.name.startswith('DEF-'+stem+'.') and g.name.endswith('.'+side)}
            regions[side+'_'+finger]=[v.index for v in obj.data.vertices
                if sum(g.weight for g in v.groups if g.group in groups)>.5]
        group=obj.vertex_groups['DEF-hand.'+side].index
        regions[side+'_palm']=[v.index for v in obj.data.vertices
            if sum(g.weight for g in v.groups if g.group==group)>.5]
    if not all(regions.values()):raise ValueError('Source hand region membership missing')
    return {'quality_'+name:ids for name,ids in regions.items()}


class HandSampler(TipSampler):
    def __init__(self,obj,regions,depsgraph,to_board):
        install_tip_attributes(obj,regions)
        super().__init__(obj,regions,depsgraph,to_board,spacing=.004)


def solid_penetration(regions,surface,collision_m):
    """Sample the actual key volume, not its infinite upper plane.

    Opposed vertical rays establish the material slab at each XY. A second
    nearest-surface check rejects bevel/grazing contacts. This does not classify
    hands merely below/outside the key as penetrating its solid volume.
    """
    low,high=surface['bounds'];tree=surface['tree'];result={}
    for name,data in regions.items():
        p=data['points']
        candidates=p[np.all((p>low+.0002)&(p<high-.0002),axis=1)]
        maximum=0.;count=0;witness=None
        for point in candidates:
            top=tree.ray_cast(Vector((point[0],point[1],high[2]+.02)),Vector((0,0,-1)),float(high[2]-low[2]+.04))[0]
            bottom=tree.ray_cast(Vector((point[0],point[1],low[2]-.02)),Vector((0,0,1)),float(high[2]-low[2]+.04))[0]
            if top is None or bottom is None or not bottom.z<point[2]<top.z:continue
            nearest,_,_,distance=tree.find_nearest(Vector(point))
            if nearest is not None and distance>collision_m:
                count+=1
                if distance>maximum:maximum=float(distance);witness=point.tolist()
        if count:result[name]={'penetrating_samples':count,'maximum_depth_m':maximum,'witness':witness}
    return result

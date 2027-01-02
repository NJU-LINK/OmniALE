"""Blender BVH point-to-surface and supplied-view visibility measurements."""
import argparse
import json
from pathlib import Path
import sys
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

p=argparse.ArgumentParser()
p.add_argument('--reference',required=True,type=Path)
p.add_argument('--submission',required=True,type=Path)
p.add_argument('--cameras',required=True,type=Path)
p.add_argument('--protocol',required=True,type=Path)
p.add_argument('--output',required=True,type=Path)
a=p.parse_args(sys.argv[sys.argv.index('--')+1:])
protocol=json.loads(a.protocol.read_text(encoding='utf-8'))
cameras=json.loads(a.cameras.read_text(encoding='utf-8'))
diagonal=protocol['reference_diagonal']


def make_bvh(triangles):
    if not len(triangles):return None
    xyz=triangles.reshape(-1,3)
    return BVHTree.FromPolygons(xyz.tolist(),np.arange(len(xyz)).reshape(-1,3).tolist(),all_triangles=True,epsilon=0)


def sample(tris,n,seed):
    if not len(tris):return np.empty((0,3))
    area=np.linalg.norm(np.cross(tris[:,1]-tris[:,0],tris[:,2]-tris[:,0]),axis=1)/2
    if area.sum()==0:return np.empty((0,3))
    rng=np.random.default_rng(seed);indices=rng.choice(len(tris),n,p=area/area.sum())
    uv=rng.random((n,2));r=np.sqrt(uv[:,0]);bary=np.column_stack([1-r,r*(1-uv[:,1]),r*uv[:,1]])
    return np.einsum('nij,ni->nj',tris[indices],bary)


def visible(points,bvh):
    result=np.zeros(len(points),dtype=bool)
    eps=diagonal*1e-4
    for view in ['I1','I2','I3']:
        c=cameras['cameras'][view]
        position=np.asarray(c['position_world'],dtype=float)
        cv=np.asarray(c['world_to_camera_opencv'])
        q=points@cv[:3,:3].T+cv[:3,3]
        k=np.asarray(cameras['K'])
        u=k[0,0]*q[:,0]/q[:,2]+k[0,2];v=k[1,1]*q[:,1]/q[:,2]+k[1,2]
        active=(~result)&(q[:,2]>0)&(u>=0)&(u<1280)&(v>=0)&(v<720)
        for i in np.flatnonzero(active):
            ray=points[i]-position;distance=np.linalg.norm(ray);direction=ray/distance
            hit=bvh.ray_cast(Vector(position),Vector(direction),distance+eps)
            if hit[0] is not None and np.linalg.norm(np.asarray(hit[0])-points[i])<=eps:result[i]=True
    return result


def distances(points,bvh):
    if bvh is None:return np.full(len(points),np.inf)
    return np.asarray([bvh.find_nearest(Vector(point))[3] for point in points],dtype=float)


def summary(ref_distance,sub_distance):
    result={}
    for fraction in protocol['diagnostic_F1_tolerance_fractions']:
        tau=diagonal*fraction
        recall=float(np.mean(ref_distance<=tau)) if len(ref_distance) else 0
        precision=float(np.mean(sub_distance<=tau)) if len(sub_distance) else 0
        result[str(fraction)]={'tolerance':tau,'precision':precision,'recall':recall,'f1':2*precision*recall/(precision+recall) if precision+recall else 0}
    return result


result={'protocol':protocol['revision'],'reference_diagonal':diagonal,'primary_tolerance_fraction':.005,'frames':{},'alignment':'Fixed coordinates and time; no registration'}
for frame in protocol['frames']:
    ref=np.load(a.reference/f'mesh-{frame:04d}.npz')['triangles']
    sub=np.load(a.submission/f'mesh-{frame:04d}.npz')['triangles']
    rb,sb=make_bvh(ref),make_bvh(sub)
    rp=sample(ref,protocol['F1_surface_sample_count_per_merged_surface'],protocol['surface_seed_reference']+frame);sp=sample(sub,protocol['F1_surface_sample_count_per_merged_surface'],protocol['surface_seed_candidate']+frame)
    rv=visible(rp,rb) if rb else np.zeros(len(rp),dtype=bool)
    sv=visible(sp,sb) if sb else np.zeros(len(sp),dtype=bool)
    dr,ds=distances(rp,sb),distances(sp,rb)
    self_dist=distances(rp[:1000],rb)
    assert len(self_dist) and self_dist.max()<diagonal*1e-5
    shifted=make_bvh(ref+np.array([diagonal*.1,0,0]))
    shift_dist=distances(rp[:1000],shifted)
    assert np.mean(shift_dist<=diagonal*.005)<.95
    row={'reference_triangles':len(ref),'submission_triangles':len(sub),'reference_visible_samples':int(rv.sum()),'submission_visible_samples':int(sv.sum()),'all_surface':summary(dr,ds),'input_visible_surface':summary(dr[rv],ds[sv]),'mean_visible_reference_to_submission':float(np.mean(dr[rv])) if rv.any() and sb else None,'mean_visible_submission_to_reference':float(np.mean(ds[sv])) if sv.any() else None,'controls':{'reference_self_max_distance':float(self_dist.max()),'shifted_reference_recall_at_primary_threshold':float(np.mean(shift_dist<=diagonal*.005))}}
    result['frames'][str(frame)]=row
    print('GEOMETRY_MEASURED',frame,row['input_visible_surface']['0.005']['f1'],flush=True)
result['mean_F1']=float(np.mean([row['input_visible_surface']['0.005']['f1'] for row in result['frames'].values()]))
result['mean_F1_diagnostic']={str(f):float(np.mean([r['input_visible_surface'][str(f)]['f1'] for r in result['frames'].values()])) for f in protocol['diagnostic_F1_tolerance_fractions']}
a.output.write_text(json.dumps(result,indent=2,allow_nan=False),encoding='utf-8')
print('GEOMETRY_COMPLETE',result['mean_F1'],flush=True)

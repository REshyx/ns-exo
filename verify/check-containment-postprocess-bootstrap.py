#!/usr/bin/env python3
"""Only bounded fixed-config refusals, with no dataset/native access."""
import copy
import importlib.util
import json
from pathlib import Path

root=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('post_outer',root/'experiments/ddconf/containment_postprocess_bootstrap.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
good=dict(schema_version=1,kind='ns_exo_containment_postprocess_outer_config',resources=module.RESOURCES,
    origin_project=str(module.APP),utility_project=str(module.SDK),output=str(module.PREP/'execution/postprocess'),
    driver=dict(sha256=module.DRIVER_SHA),build=dict(sha256=module.BUILD_SHA),profile=dict(sha256=module.PROFILE_SHA),
    membership_sha256='e3000e207c31c618b57953f4dde2146bf3ddb9efc148fc829f17add4b1e09e58',pde_qualified=False,performance_qualified=False)
module.validate(good);checks=1
for key,value in [('schema_version',2),('kind','generation'),('origin_project','/other'),('utility_project','/other'),('output','/other'),
                  ('membership_sha256','0'*64),('driver',dict(sha256='0'*64)),('build',dict(sha256='0'*64)),
                  ('profile',dict(sha256='0'*64)),('pde_qualified',True),('performance_qualified',True)]:
    bad=copy.deepcopy(good);bad[key]=value
    try:module.validate(bad)
    except ValueError:checks+=1
    else:raise AssertionError('Unreviewed config accepted: '+key)
for key,value in [('nodes',2),('ranks',4),('cores_per_rank',0),('memory_mb_per_rank',0),('exclusive',True),
                  ('child_seconds',0),('outer_alarm_seconds',0),('native_seconds',0)]:
    bad=copy.deepcopy(good);bad['resources'][key]=value
    try:module.validate(bad)
    except ValueError:checks+=1
    else:raise AssertionError('Unreviewed shared-node budget accepted: '+key)
print(json.dumps(dict(passed=True,checks=checks,scope='Synthetic metadata protocol only',actual_submissions=0,actual_native_queries=0,large_payload_read=False)))

#!/usr/bin/env python3
"""Bounded shape/refusal checks; no geometry reads or native execution."""
import copy
import importlib.util
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('outer',ROOT/'experiments/ddconf/global_containment_bootstrap.py')
outer=importlib.util.module_from_spec(spec);spec.loader.exec_module(outer)
base=dict(schema_version=1,kind='ns_exo_global_containment_outer_config',resources=outer.RESOURCES,
          origin_project=str(outer.APP),utility_project=str(outer.SDK),output=str(outer.PREP/'execution/diagnostic'),
          driver=dict(sha256=outer.BINARY_SHA),build=dict(sha256=outer.BUILD_SHA),profile=dict(sha256=outer.PROFILE_SHA),
          expected_fine_nodes=7183990,expected_coarse_cells=156679,max_predicate_pairs=2000000000,
          chunk_nodes=16384,leaf_size=16,coordinate_units='cm',tolerances=[1e-10,1e-8,1e-6],
          large_hash_scope='native_allocation_only',pde_qualified=False,performance_qualified=False)
outer.validate_shape(base);checks=1
changes=[('schema_version',2),('kind','generation'),('origin_project','/different'),('utility_project','/different'),
         ('output','/different'),('expected_fine_nodes',37563960),('expected_coarse_cells',156678),
         ('max_predicate_pairs',0),('chunk_nodes',65536),('leaf_size',32),('coordinate_units','mm'),
         ('tolerances',[1e-8]),('large_hash_scope','login'),('pde_qualified',True),('performance_qualified',True),
         ('driver',dict(sha256='0'*64)),('build',dict(sha256='0'*64)),('profile',dict(sha256='0'*64))]
for key,value in changes:
    bad=copy.deepcopy(base);bad[key]=value
    try:outer.validate_shape(bad)
    except ValueError:checks+=1
    else:raise AssertionError('Bad fixed configuration accepted: '+key)
for key,value in [('nodes',2),('ranks',4),('cores_per_rank',0),('memory_mb_per_rank',0),('exclusive',False),
                  ('child_seconds',0),('outer_alarm_seconds',0),('native_seconds',0)]:
    bad=copy.deepcopy(base);bad['resources'][key]=value
    try:outer.validate_shape(bad)
    except ValueError:checks+=1
    else:raise AssertionError('Bad fixed budget accepted: '+key)
try:outer.check_pin(dict(path='/missing',sha256='0'*64))
except ValueError:checks+=1
else:raise AssertionError('Incomplete proof accepted')
print(json.dumps(dict(passed=True,checks=checks,scope='Synthetic bounded outer configuration only',
                      actual_native_queries=0,actual_submissions=0,large_payload_read=False)))

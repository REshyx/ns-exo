"""Record actual rank environment; unset settings are explicit, not inferred."""
import os

BASE_KEYS = (
    'UCX_TLS', 'UCX_NET_DEVICES', 'UCX_SHM_DEVICES', 'UCX_SELF_DEVICES',
    'UCX_UNIFIED_MODE', 'UCX_MEMTYPE_CACHE', 'UCX_IB_GID_INDEX', 'UCX_IB_ADDR_TYPE',
    'UCX_MAX_RNDV_RAILS', 'UCX_RNDV_THRESH', 'OMPI_MCA_pml', 'OMPI_MCA_btl',
    'OMPI_MCA_coll', 'OMPI_MCA_coll_hcoll_enable', 'OMPI_MCA_coll_ucc_enable',
    'OMPI_MCA_coll_ucg_enable',
)


def keys(environment=None):
    environment = os.environ if environment is None else environment
    return sorted(set(BASE_KEYS) | {key for key in environment
                                   if key.startswith(('UCX_', 'UCG_', 'HCOLL_'))})


def snapshot(environment=None, stage='after_launcher_before_exec'):
    environment = os.environ if environment is None else environment
    recorded = keys(environment)
    return {'schema_version': 1, 'stage': stage, 'recorded_keys': recorded,
            'values': {key: environment.get(key) for key in recorded}}


def forwarded_keys(environment=None):
    environment = os.environ if environment is None else environment
    return [key for key in keys(environment) if key in environment]


def validate_scope(platform, allocated_hosts, environment=None):
    environment = os.environ if environment is None else environment
    tls = environment.get('UCX_TLS')
    selected = {token.strip() for token in (tls or '').split(',') if token.strip()}
    shared_only = bool(selected) and selected.issubset({'sm', 'shm', 'self'})
    if platform == 'szcs' and shared_only and len(allocated_hosts) != 1:
        raise ValueError('UCX shared-memory-only transport requires exactly one allocated host')
    return {'shared_memory_only': shared_only, 'allocated_host_count': len(allocated_hosts),
            'scope': 'Shared-memory-only diagnostic is verified only within one node; other transports require their own gate.'}


def validate(records, requested):
    errors = []
    expected = requested['values']
    for record in records:
        observed = record.get('transport_environment', {})
        if observed.get('schema_version') != 1 or observed.get('stage') != 'after_launcher_before_exec':
            errors.append('rank %s is missing actual transport environment' % record.get('rank'))
            continue
        values = observed.get('values', {})
        if not set(BASE_KEYS).issubset(values):
            errors.append('rank %s did not record the baseline transport keys' % record.get('rank'))
        if sorted(values) != observed.get('recorded_keys'):
            errors.append('rank %s has inconsistent recorded transport keys' % record.get('rank'))
        for key, value in expected.items():
            if value is not None and values.get(key) != value:
                errors.append('rank %s did not receive requested %s' % (record.get('rank'), key))
    return {'passed': bool(records) and not errors, 'errors': errors,
            'scope': 'Actual rank process environment before exec; not proof of internally selected UCX wire transport.'}

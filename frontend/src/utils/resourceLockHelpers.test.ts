import { describe, it, expect } from 'vitest';
import {
  isResourceLockHeldByCurrent,
  resolveEffectiveResourceLock,
  type ResourceLockEntry,
} from './resourceLockHelpers';

describe('resourceLockHelpers', () => {
  it('disambiguates own-node remote peer leases across local services', () => {
    const remoteLocks: ResourceLockEntry[] = [
      {
        resource_key: 'service:8:mediamtx:canal1',
        service_type: 'mediamtx',
        resource_path: 'canal1',
        service_id: 8,
        owner_type: 'remote_peer',
        owner_id: 'fgp_k_node1',
        owner_name: 'Encoder Node 1',
        is_own_lease: true,
      },
    ];

    const localLocks: ResourceLockEntry[] = [
      {
        resource_key: 'peer:2:8:mediamtx:canal1',
        service_type: 'mediamtx',
        resource_path: 'canal1',
        peer_node_id: 2,
        service_id: 8,
        owner_type: 'service',
        owner_id: 10,
        owner_name: 'Programa A',
      },
    ];

    const resolved = resolveEffectiveResourceLock(remoteLocks, localLocks, 'mediamtx', 'canal1', {
      peer_node_id: 2,
      peer_service_id: 8,
    });

    expect(resolved?.owner_name).toBe('Programa A');
    expect(resolved?.local_owner_resolved).toBe(true);
    // Service 10 owns the lock; sibling Service 11 on the same node must see collision!
    expect(isResourceLockHeldByCurrent(resolved, 10, false)).toBe(true);
    expect(isResourceLockHeldByCurrent(resolved, 11, false)).toBe(false);
    expect(isResourceLockHeldByCurrent(resolved, null, false)).toBe(false);
  });

  it('reports foreign remote peer locks as held by another owner', () => {
    const remoteLocks: ResourceLockEntry[] = [
      {
        resource_key: 'service:8:icecast:/live.mp3',
        service_type: 'icecast',
        resource_path: '/live.mp3',
        service_id: 8,
        owner_type: 'remote_peer',
        owner_id: 'fgp_k_other_node',
        owner_name: 'Remote Encoder 2',
        is_own_lease: false,
      },
    ];

    const resolved = resolveEffectiveResourceLock(remoteLocks, [], 'icecast', 'live.mp3', {
      peer_node_id: 2,
      peer_service_id: 8,
    });

    expect(resolved?.owner_name).toBe('Remote Encoder 2');
    expect(isResourceLockHeldByCurrent(resolved, 10, false)).toBe(false);
  });
});

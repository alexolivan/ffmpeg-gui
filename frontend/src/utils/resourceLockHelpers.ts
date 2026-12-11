export interface ResourceLockEntry {
  resource_key?: string;
  lock_key?: string;
  service_type?: string;
  resource_path?: string;
  target_type?: string;
  target_id?: number | string | null;
  service_id?: number | string | null;
  peer_node_id?: number | string | null;
  owner_type?: string;
  owner_id?: number | string | null;
  owner_name?: string;
  is_own_lease?: boolean;
  local_owner_resolved?: boolean;
}

export interface ResourceLockQueryTarget {
  peer_node_id?: number | null;
  peer_service_id?: number | null;
  provider_service_id?: number | null;
  host?: string | null;
}

function pathsMatch(serviceType: 'icecast' | 'mediamtx', lockPath: string | undefined, cleanPath: string): boolean {
  if (!lockPath) return false;
  if (lockPath === cleanPath) return true;
  if (serviceType === 'icecast') {
    const normalizedClean = cleanPath.startsWith('/') ? cleanPath : `/${cleanPath}`;
    return lockPath === normalizedClean;
  }
  return lockPath.replace(/^\/+/, '') === cleanPath.replace(/^\/+/, '');
}

/**
 * Find the matching resource lock inside a local or remote lock array.
 */
export function findMatchingResourceLock(
  locks: ResourceLockEntry[],
  serviceType: 'icecast' | 'mediamtx',
  pathOrMount: string,
  target: ResourceLockQueryTarget
): ResourceLockEntry | null {
  if (!pathOrMount) return null;
  const cleanPath = pathOrMount.trim();
  const match = locks.find((l) => {
    if (l.service_type !== serviceType && l.service_type !== 'generic') return false;
    if (!pathsMatch(serviceType, l.resource_path, cleanPath)) return false;

    const lockSvcId = l.service_id ?? l.target_id;
    const lockKey = l.lock_key ?? l.resource_key ?? '';

    if (target.peer_node_id && target.peer_service_id) {
      if (l.peer_node_id !== undefined && l.peer_node_id !== null) {
        if (String(l.peer_node_id) !== String(target.peer_node_id)) return false;
      }
      if (lockSvcId !== undefined && lockSvcId !== null) {
        return String(lockSvcId) === String(target.peer_service_id);
      }
      return true;
    }

    if (target.provider_service_id && lockSvcId !== undefined && lockSvcId !== null) {
      return String(lockSvcId) === String(target.provider_service_id);
    }

    if (target.host && lockKey && lockKey.includes(target.host)) {
      return true;
    }
    return true;
  });
  return match || null;
}

/**
 * Resolve effective lock ownership for local or remote federated targets.
 * When a remote peer reports `is_own_lease`, cross-checks local locks so a second service
 * on the same node sees the actual local sibling owner rather than "this process".
 */
export function resolveEffectiveResourceLock(
  remoteLocks: ResourceLockEntry[],
  localLocks: ResourceLockEntry[],
  serviceType: 'icecast' | 'mediamtx',
  pathOrMount: string,
  target: ResourceLockQueryTarget
): ResourceLockEntry | null {
  if (!pathOrMount) return null;

  if (!target.peer_node_id) {
    return findMatchingResourceLock(localLocks, serviceType, pathOrMount, target);
  }

  const remoteLock = findMatchingResourceLock(remoteLocks, serviceType, pathOrMount, target);
  const localPeerLock = findMatchingResourceLock(localLocks, serviceType, pathOrMount, target);

  if (!remoteLock) {
    return localPeerLock;
  }

  if (remoteLock.is_own_lease === true && localPeerLock) {
    return {
      ...remoteLock,
      owner_type: localPeerLock.owner_type,
      owner_id: localPeerLock.owner_id,
      owner_name: localPeerLock.owner_name,
      local_owner_resolved: true,
    };
  }

  return remoteLock;
}

/**
 * Determine whether a resolved resource lock belongs to the currently edited service or task.
 */
export function isResourceLockHeldByCurrent(
  lock: ResourceLockEntry | null,
  currentProcessId: number | string | null | undefined,
  isTask: boolean
): boolean {
  if (!lock) return false;
  if (lock.local_owner_resolved) {
    if (!currentProcessId) return false;
    const expectedOwnerType = isTask ? 'task' : 'service';
    return lock.owner_type === expectedOwnerType && String(lock.owner_id) === String(currentProcessId);
  }
  if (lock.is_own_lease === true) return true;
  if (!currentProcessId) return false;
  const expectedOwnerType = isTask ? 'task' : 'service';
  return lock.owner_type === expectedOwnerType && String(lock.owner_id) === String(currentProcessId);
}

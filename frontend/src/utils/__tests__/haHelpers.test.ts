import { describe, expect, it } from 'vitest';
import {
  formatApiErrorDetail,
  formatLockRemainingSeconds,
  getHaBadgeMeta,
  getHaBuildSyncBadgeMeta,
  getHaServiceSyncBadgeMeta,
  isHaStandbyBlockedError,
  normalizeHaVerifyPeerEntry,
  shouldBlockAlwaysOnForOutput,
  shouldShowStandbyArmAction,
  slugifyHaStorageKey,
  summarizeElectionQuorum,
  validateHaElectionParams,
  validateHaHysteresis,
} from '../haHelpers';

describe('haHelpers', () => {
  it('computes badge metadata across active, standby, always_on, transitioning, and flapping states', () => {
    expect(getHaBadgeMeta({ ha_enabled: false })).toBeNull();

    const active = getHaBadgeMeta(
      { ha_enabled: true, ha_trigger_key: 'vip1', ha_policy: 'master_only', ha_desired_running: true },
      { key: 'vip1', last_state: 'active', runtime_state: 'active', is_flapping: false }
    );
    expect(active?.state).toBe('active');
    expect(active?.isStandby).toBe(false);

    const armed = getHaBadgeMeta(
      { ha_enabled: true, ha_trigger_key: 'vip1', ha_policy: 'master_only', ha_desired_running: true },
      { key: 'vip1', last_state: 'standby', runtime_state: 'standby', is_flapping: false }
    );
    expect(armed?.state).toBe('standby_armed');
    expect(armed?.isStandby).toBe(true);

    const paused = getHaBadgeMeta(
      { ha_enabled: true, ha_trigger_key: 'vip1', ha_policy: 'master_only', ha_desired_running: false },
      { key: 'vip1', last_state: 'standby', runtime_state: 'standby', is_flapping: false }
    );
    expect(paused?.state).toBe('standby_paused');

    const promoting = getHaBadgeMeta(
      { ha_enabled: true, ha_trigger_key: 'vip1', ha_policy: 'master_only' },
      { key: 'vip1', last_state: 'standby', runtime_state: 'promoting', is_flapping: true }
    );
    expect(promoting?.state).toBe('promoting');
    expect(promoting?.isTransitioning).toBe(true);
    expect(promoting?.isFlapping).toBe(true);

    const alwaysOn = getHaBadgeMeta(
      { ha_enabled: true, ha_trigger_key: 'vip1', ha_policy: 'always_on' },
      { key: 'vip1', last_state: 'standby', runtime_state: 'standby', is_flapping: false }
    );
    expect(alwaysOn?.state).toBe('always_on');
  });

  it('blocks always_on policy for direct file or tee->file outputs', () => {
    expect(shouldBlockAlwaysOnForOutput({ type: 'icecast' })).toBe(false);
    expect(shouldBlockAlwaysOnForOutput({ type: 'file', storage_id: 2 })).toBe(true);
    expect(
      shouldBlockAlwaysOnForOutput({
        type: 'tee',
        tee_targets: [{ type: 'srt' }, { type: 'file', storage_id: 2 }],
      })
    ).toBe(true);
  });

  it('shows Arm/Disarm button only for master_only services on standby nodes', () => {
    expect(shouldShowStandbyArmAction({ ha_enabled: false }, { last_state: 'standby' })).toBe(false);
    expect(
      shouldShowStandbyArmAction({ ha_enabled: true, ha_policy: 'always_on' }, { last_state: 'standby' })
    ).toBe(false);
    expect(
      shouldShowStandbyArmAction({ ha_enabled: true, ha_policy: 'master_only' }, { last_state: 'active' })
    ).toBe(false);
    expect(
      shouldShowStandbyArmAction({ ha_enabled: true, ha_policy: 'master_only' }, { last_state: 'standby' })
    ).toBe(true);
  });

  it('validates HA hysteresis bounds and identifies standby blocked errors', () => {
    expect(validateHaHysteresis(3, 1, 300, 4).valid).toBe(true);
    expect(validateHaHysteresis(2, 5, 300, 4).valid).toBe(false);
    expect(validateHaHysteresis(-1, 0, 300, 4).valid).toBe(false);
    expect(validateHaHysteresis(3, 1, 5, 4).valid).toBe(false);

    expect(isHaStandbyBlockedError({ code: 'HA_STANDBY_BLOCKED' })).toBe(true);
    expect(isHaStandbyBlockedError({ code: 'OTHER' })).toBe(false);
  });

  it('computes HA-2A Forge build sync badges, API error formatting, and storage key slugs', () => {
    expect(getHaBuildSyncBadgeMeta(false, 'synced')).toBeNull();
    expect(getHaBuildSyncBadgeMeta(true, 'synced')?.defaultLabel).toBe('HA: SYNCED');
    expect(getHaBuildSyncBadgeMeta(true, 'build_drift')?.defaultLabel).toBe('HA: DRIFT');
    expect(getHaBuildSyncBadgeMeta(true, 'not_ready')?.defaultLabel).toBe('HA: NOT READY');
    expect(getHaBuildSyncBadgeMeta(true, 'sync_conflict')?.defaultLabel).toBe('HA: CONFLICT');

    expect(formatApiErrorDetail({ code: 'HA_BUILD_IN_USE', message: 'Used by active service' }, 'Fallback')).toBe(
      '[HA_BUILD_IN_USE] Used by active service'
    );
    expect(formatApiErrorDetail([{ loc: ['body', 'name'], msg: 'field required' }], 'Fallback')).toBe(
      'field required'
    );
    expect(formatApiErrorDetail({ reason: 'locked' }, 'Fallback')).toBe('{"reason":"locked"}');
    expect(formatApiErrorDetail('Plain error', 'Fallback')).toBe('Plain error');
    expect(formatApiErrorDetail(null, 'Fallback')).toBe('Fallback');

    expect(slugifyHaStorageKey('Shared NAS Media #1')).toBe('shared_nas_media_1');
    expect(slugifyHaStorageKey('___nas-pool___')).toBe('nas-pool');

    const off = normalizeHaVerifyPeerEntry({
      peer_id: 1,
      peer_name: 'Test1',
      result: 'offline',
      error: 'HTTP 403: consent missing',
    });
    expect(off.state).toBe('offline');
    expect(off.detail).toBe('HTTP 403: consent missing');
    expect(off.toneClass).toContain('amber');

    const ok = normalizeHaVerifyPeerEntry({ peer_id: 2, peer_name: 'Test3', result: 'verified' });
    expect(ok.state).toBe('verified');
    expect(ok.toneClass).toContain('emerald');

    const bad = normalizeHaVerifyPeerEntry({ peer_id: 3, peer_name: 'TestX', result: 'failed', reason: 'missing' });
    expect(bad.state).toBe('failed');
    expect(bad.detail).toBe('missing');
    expect(bad.toneClass).toContain('red');
  });

  it('computes HA-2B service sync badge metadata and formats lock countdowns', () => {
    expect(getHaServiceSyncBadgeMeta(false, 'synced', 2)).toBeNull();

    const synced = getHaServiceSyncBadgeMeta(true, 'synced', 4, null);
    expect(synced?.state).toBe('synced');
    expect(synced?.revision).toBe(4);
    expect(synced?.defaultLabel).toBe('SYNCED v4');
    expect(synced?.toneClass).toContain('emerald');

    const conflict = getHaServiceSyncBadgeMeta(true, 'sync_conflict', 3, 'Split-brain');
    expect(conflict?.state).toBe('sync_conflict');
    expect(conflict?.errorDetail).toBe('Split-brain');
    expect(conflict?.toneClass).toContain('red');

    const pending = getHaServiceSyncBadgeMeta(true, 'pending_pull', 2);
    expect(pending?.toneClass).toContain('amber');

    expect(formatLockRemainingSeconds(300)).toBe('05:00');
    expect(formatLockRemainingSeconds(65)).toBe('01:05');
    expect(formatLockRemainingSeconds(-4)).toBe('00:00');
  });

  it('validates HA-3A cluster_election heartbeat, lease TTL, and demote invariants', () => {
    expect(validateHaElectionParams(2, 10, 1).valid).toBe(true);
    expect(validateHaElectionParams(0, 10, 1).valid).toBe(false);
    expect(validateHaElectionParams(11, 40, 1).valid).toBe(false);
    expect(validateHaElectionParams(2, 5, 1).valid).toBe(false);
    expect(validateHaElectionParams(3, 8, 1).valid).toBe(false); // 8 < 3*3
    expect(validateHaElectionParams(2, 6, 6).valid).toBe(false); // ttl must exceed demote grace
  });

  it('summarizes election quorum state cleanly for human-facing UI', () => {
    const baseTrigger = {
      id: 1,
      key: 'lab_election',
      name: 'Lab',
      trigger_type: 'cluster_election',
      hold_off_seconds: 3,
      demote_grace_seconds: 1,
      flap_window_seconds: 300,
      flap_threshold: 4,
      health_enabled: true,
      is_flapping: false,
      flap_count_in_window: 0,
      effective_hold_off: 3,
    };

    const active = summarizeElectionQuorum({
      ...baseTrigger,
      last_state: 'active',
      runtime_state: 'active',
      election: {
        trigger_key: 'lab_election',
        epoch: 3,
        votes_granted: 3,
        quorum_required: 2,
        voters_total: 3,
        leader_node_id: 'uuid-1',
        leader_name: 'test1',
        lease_remaining_seconds: 9,
        peer_votes: [
          { name: 'local', vote_granted: true, reason: 'LEASE_RENEWED' },
          { name: 'test5', vote_granted: true, reason: 'LEASE_RENEWED' },
          { name: 'z800', vote_granted: true, reason: 'LEASE_RENEWED' },
        ],
      },
    });
    expect(active.isActive).toBe(true);
    expect(active.votesGranted).toBe(3);
    expect(active.onlineVoters).toBe(3);
    expect(active.leaderLabel).toBe('test1');

    const standby = summarizeElectionQuorum({
      ...baseTrigger,
      last_state: 'standby',
      runtime_state: 'standby',
      election: {
        trigger_key: 'lab_election',
        epoch: 3,
        votes_granted: 0,
        quorum_required: 2,
        voters_total: 3,
        leader_node_id: 'uuid-1',
        leader_name: 'test1',
        lease_remaining_seconds: 0,
        peer_votes: [
          { name: 'local', vote_granted: false, reason: 'LEASE_HELD_BY_OTHER' },
          { name: 'test1', vote_granted: false, reason: 'LEASE_HELD_BY_OTHER' },
          { name: 'z800', vote_granted: false, reason: 'LEASE_HELD_BY_OTHER' },
        ],
      },
    });
    expect(standby.hasLeader).toBe(true);
    expect(standby.onlineVoters).toBe(3);
    expect(standby.leaderLabel).toBe('test1');

    const noQuorum = summarizeElectionQuorum({
      ...baseTrigger,
      last_state: 'standby',
      runtime_state: 'standby',
      election: {
        trigger_key: 'lab_election',
        epoch: 3,
        votes_granted: 0,
        quorum_required: 2,
        voters_total: 3,
        leader_node_id: null,
        lease_remaining_seconds: 0,
        peer_votes: [
          { name: 'local', vote_granted: true, reason: 'LEASE_ACQUIRED' },
          { name: 'test5', vote_granted: false, reason: 'OFFLINE' },
          { name: 'z800', vote_granted: false, reason: 'OFFLINE' },
        ],
      },
    });
    expect(noQuorum.hasLeader).toBe(false);
    expect(noQuorum.onlineVoters).toBe(1);

    const blocked = summarizeElectionQuorum({
      ...baseTrigger,
      last_state: 'standby',
      runtime_state: 'standby',
      election: {
        trigger_key: 'lab_election',
        epoch: 3,
        votes_granted: 0,
        quorum_required: 2,
        voters_total: 3,
        lease_remaining_seconds: 0,
        readiness_blocked_reason: 'build not ready',
      },
    });
    expect(blocked.blockedReason).toBe('build not ready');
  });
});

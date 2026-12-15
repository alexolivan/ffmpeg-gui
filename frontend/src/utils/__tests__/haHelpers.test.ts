import { describe, expect, it } from 'vitest';
import {
  getHaBadgeMeta,
  isHaStandbyBlockedError,
  shouldBlockAlwaysOnForOutput,
  shouldShowStandbyArmAction,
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
});

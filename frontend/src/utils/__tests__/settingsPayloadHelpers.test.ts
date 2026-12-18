import { describe, it, expect } from 'vitest';
import {
  CLOUDHUB_MANAGED_SETTINGS_KEYS,
  stripCloudHubManagedFields,
} from '../settingsPayloadHelpers';

describe('stripCloudHubManagedFields', () => {
  it('removes all CloudHub-managed keys without mutating original payload', () => {
    const raw = {
      node_name: 'Ingest3',
      theme: 'studio-dark',
      ha_weight: 120,
      cloudhub_enabled: false,
      cloudhub_url: null,
      cloudhub_node_id: null,
      cloudhub_sso_enabled: false,
      cloudhub_org_name: null,
      cloudhub_group_name: null,
      cloudhub_tunnel_secret: 'stale-secret',
    };
    const snapshot = { ...raw };

    const cleaned = stripCloudHubManagedFields(raw);

    expect(raw).toEqual(snapshot);
    for (const key of CLOUDHUB_MANAGED_SETTINGS_KEYS) {
      expect(Object.prototype.hasOwnProperty.call(cleaned, key)).toBe(false);
    }
    expect(cleaned).toEqual({
      node_name: 'Ingest3',
      theme: 'studio-dark',
      ha_weight: 120,
    });
  });

  it('returns identical values when no CloudHub keys are present', () => {
    const raw = { node_name: 'Test1', language: 'es', ha_weight: 100 };
    const cleaned = stripCloudHubManagedFields(raw);
    expect(cleaned).toEqual(raw);
    expect(cleaned).not.toBe(raw);
  });
});

/** CloudHub fields managed exclusively by CloudHubSettingsCard and enrollment endpoints. */
export const CLOUDHUB_MANAGED_SETTINGS_KEYS = [
  'cloudhub_enabled',
  'cloudhub_url',
  'cloudhub_node_id',
  'cloudhub_sso_enabled',
  'cloudhub_org_name',
  'cloudhub_group_name',
  'cloudhub_tunnel_secret',
] as const;

/** Return a shallow copy of settings payload without CloudHub-managed keys so general saves never overwrite them with stale auth context state. */
export function stripCloudHubManagedFields<T extends Record<string, any>>(payload: T): Partial<T> {
  const clean: Record<string, any> = { ...payload };
  for (const key of CLOUDHUB_MANAGED_SETTINGS_KEYS) {
    delete clean[key];
  }
  return clean as Partial<T>;
}

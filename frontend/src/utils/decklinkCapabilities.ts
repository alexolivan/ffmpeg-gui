export interface DecklinkPortCapabilityTarget {
  video_input_connections?: number;
  num_sub_devices: number;
  available_profiles?: ReadonlyArray<unknown>;
  supports_full_duplex?: boolean;
}

export function hasConfigurableProfiles(dev: DecklinkPortCapabilityTarget): boolean {
  return Boolean(dev.available_profiles && dev.available_profiles.length > 0);
}

export function hasLegacyConfigurableDuplex(dev: DecklinkPortCapabilityTarget): boolean {
  return !hasConfigurableProfiles(dev) && dev.num_sub_devices > 1;
}

export function hasConfigurablePortOptions(dev: DecklinkPortCapabilityTarget): boolean {
  return Boolean(
    (dev.video_input_connections || 0) > 0 ||
      hasConfigurableProfiles(dev) ||
      dev.num_sub_devices > 1
  );
}

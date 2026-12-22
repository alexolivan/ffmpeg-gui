import { describe, it, expect } from 'vitest';
import {
  buildSuggestedInstallPlan,
  resolveHostGpuFlags,
} from '../forgeDepsHelpers';

const missingAllGpuDeps = {
  libva: { type: 'optional', installed: false },
  libdrm: { type: 'optional', installed: false },
  vainfo: { type: 'optional', installed: false },
  clang: { type: 'optional', installed: false },
  'nvidia-cuda-dev': { type: 'optional', installed: false },
  libcuda1: { type: 'optional', installed: false },
  'libnvidia-encode1': { type: 'optional', installed: false },
};

describe('forgeDepsHelpers', () => {
  it('excludes VAAPI deps on NVIDIA-only host across debian, fedora, and arch with package deduplication', () => {
    const deb = buildSuggestedInstallPlan({
      dependencies: missingAllGpuDeps,
      activeEngineTab: 'ffmpeg',
      distro: 'debian',
      hasNvidia: true,
      hasVaapi: false,
    });
    expect(deb.excludedNvidiaDeps).toEqual([]);
    expect(deb.excludedVaapiDeps).toEqual(['libva', 'libdrm', 'vainfo']);
    expect(deb.command).toContain('libcuda1');
    expect(deb.command).toContain('libnvidia-encode1');
    expect(deb.command).not.toContain('libva-dev');

    const fed = buildSuggestedInstallPlan({
      dependencies: missingAllGpuDeps,
      activeEngineTab: 'ffmpeg',
      distro: 'fedora',
      hasNvidia: true,
      hasVaapi: false,
    });
    expect(fed.packages.filter((p) => p === 'xorg-x11-drv-nvidia-cuda-libs')).toHaveLength(1);
    expect(fed.command).toContain('sudo dnf install -y');
    expect(fed.command).not.toContain('libva-devel');

    const arch = buildSuggestedInstallPlan({
      dependencies: missingAllGpuDeps,
      activeEngineTab: 'ffmpeg',
      distro: 'arch',
      hasNvidia: true,
      hasVaapi: false,
    });
    expect(arch.packages.filter((p) => p === 'nvidia-utils')).toHaveLength(1);
    expect(arch.command).toContain('sudo pacman -S --needed --noconfirm');
    expect(arch.command).not.toContain('libva-utils');
  });

  it('excludes NVIDIA deps on VAAPI-only host and maps vainfo to libva-utils on fedora/arch', () => {
    const fed = buildSuggestedInstallPlan({
      dependencies: missingAllGpuDeps,
      activeEngineTab: 'ffmpeg',
      distro: 'fedora',
      hasNvidia: false,
      hasVaapi: true,
    });
    expect(fed.excludedNvidiaDeps).toEqual(['clang', 'nvidia-cuda-dev', 'libcuda1', 'libnvidia-encode1']);
    expect(fed.excludedVaapiDeps).toEqual([]);
    expect(fed.packages).toEqual(['libva-devel', 'libdrm-devel', 'libva-utils']);

    const arch = buildSuggestedInstallPlan({
      dependencies: missingAllGpuDeps,
      activeEngineTab: 'ffmpeg',
      distro: 'arch',
      hasNvidia: false,
      hasVaapi: true,
    });
    expect(arch.packages).toEqual(['libva', 'libdrm', 'libva-utils']);
  });

  it('keeps both NVIDIA and VAAPI deps on dual-GPU host and returns empty command on CPU-only host', () => {
    const dual = buildSuggestedInstallPlan({
      dependencies: missingAllGpuDeps,
      activeEngineTab: 'ffmpeg',
      distro: 'debian',
      hasNvidia: true,
      hasVaapi: true,
    });
    expect(dual.excludedNvidiaDeps).toEqual([]);
    expect(dual.excludedVaapiDeps).toEqual([]);
    expect(dual.missingDeps).toHaveLength(7);

    const cpuOnly = buildSuggestedInstallPlan({
      dependencies: missingAllGpuDeps,
      activeEngineTab: 'ffmpeg',
      distro: 'debian',
      hasNvidia: false,
      hasVaapi: false,
    });
    expect(cpuOnly.missingDeps).toEqual([]);
    expect(cpuOnly.command).toBe('');
    expect(cpuOnly.excludedNvidiaDeps).toHaveLength(4);
    expect(cpuOnly.excludedVaapiDeps).toHaveLength(3);
  });

  it('prefers backend host_gpu flags and falls back to hardware_detected telemetry', () => {
    expect(
      resolveHostGpuFlags(
        { host_gpu: { nvidia: true, vaapi: false } },
        { capabilities: { nvenc: { available: false, hardware_detected: false }, vaapi: { available: true } } }
      )
    ).toEqual({ hasNvidia: true, hasVaapi: false });

    expect(
      resolveHostGpuFlags(
        null,
        { capabilities: { nvenc: { available: false, hardware_detected: true }, vaapi: { available: false } } }
      )
    ).toEqual({ hasNvidia: true, hasVaapi: false });
  });
});

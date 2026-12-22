export type LinuxDistro = 'debian' | 'fedora' | 'arch';

export const NVIDIA_GPU_DEPS = [
  'clang',
  'nvidia-cuda-dev',
  'libcuda1',
  'libnvidia-encode1',
] as const;

export const VAAPI_GPU_DEPS = ['libva', 'libdrm', 'vainfo'] as const;

export const DISTRO_PACKAGE_MAPPING: Record<LinuxDistro, Record<string, string>> = {
  debian: {
    cmake: 'cmake',
    git: 'git',
    make: 'make',
    gcc: 'gcc build-essential',
    'pkg-config': 'pkg-config',
    'yasm/nasm': 'yasm nasm',
    libx264: 'libx264-dev',
    libx265: 'libx265-dev',
    libssl: 'libssl-dev',
    'libxml-2.0': 'libxml2-dev',
    libxml2: 'libxml2-dev',
    libxslt: 'libxslt1-dev',
    libogg: 'libogg-dev',
    libcurl: 'libcurl4-openssl-dev',
    librhash: 'librhash-dev',
    libigloo: 'libigloo-dev',
    curl: 'curl',
    libva: 'libva-dev',
    libdrm: 'libdrm-dev',
    libmp3lame: 'libmp3lame-dev',
    libvorbis: 'libvorbis-dev',
    'avahi-daemon': 'avahi-daemon avahi-utils',
    libopus: 'libopus-dev',
    libvpx: 'libvpx-dev',
    libfreetype: 'libfreetype-dev',
    libharfbuzz: 'libharfbuzz-dev',
    libfontconfig: 'libfontconfig1-dev',
    libfribidi: 'libfribidi-dev',
    vainfo: 'vainfo',
    'nvidia-cuda-dev': 'nvidia-cuda-dev',
    libcuda1: 'libcuda1',
    'libnvidia-encode1': 'libnvidia-encode1',
    clang: 'clang',
    libfdk_aac: 'libfdk-aac-dev',
    meson: 'meson',
    ninja: 'ninja-build',
    libasound2: 'libasound2-dev',
    libpulse: 'libpulse-dev',
    'libdbus-1': 'libdbus-1-dev',
    libudev: 'libudev-dev',
    libzmq: 'libzmq3-dev',
  },
  fedora: {
    cmake: 'cmake',
    git: 'git',
    make: 'make',
    gcc: 'gcc gcc-c++',
    'pkg-config': 'pkgconfig',
    'yasm/nasm': 'yasm nasm',
    libx264: 'x264-devel',
    libx265: 'x265-devel',
    libssl: 'openssl-devel',
    'libxml-2.0': 'libxml2-devel',
    libxml2: 'libxml2-devel',
    libxslt: 'libxslt-devel',
    libogg: 'libogg-devel',
    libcurl: 'libcurl-devel',
    librhash: 'rhash-devel',
    libigloo: 'libigloo-devel',
    curl: 'curl',
    libva: 'libva-devel',
    libdrm: 'libdrm-devel',
    libmp3lame: 'lame-devel',
    libvorbis: 'libvorbis-devel',
    'avahi-daemon': 'avahi',
    libopus: 'opus-devel',
    libvpx: 'libvpx-devel',
    libfreetype: 'freetype-devel',
    libharfbuzz: 'harfbuzz-devel',
    libfontconfig: 'fontconfig-devel',
    libfribidi: 'fribidi-devel',
    vainfo: 'libva-utils',
    'nvidia-cuda-dev': 'cuda-toolkit',
    libcuda1: 'xorg-x11-drv-nvidia-cuda-libs',
    'libnvidia-encode1': 'xorg-x11-drv-nvidia-cuda-libs',
    clang: 'clang',
    libfdk_aac: 'fdk-aac-free-devel',
    meson: 'meson',
    ninja: 'ninja-build',
    libasound2: 'alsa-lib-devel',
    libpulse: 'pulseaudio-libs-devel',
    'libdbus-1': 'dbus-devel',
    libudev: 'systemd-devel',
    libzmq: 'zeromq-devel',
  },
  arch: {
    cmake: 'cmake',
    git: 'git',
    make: 'make',
    gcc: 'gcc',
    'pkg-config': 'pkgconf',
    'yasm/nasm': 'yasm nasm',
    libx264: 'x264',
    libx265: 'x265',
    libssl: 'openssl',
    'libxml-2.0': 'libxml2',
    libxml2: 'libxml2',
    libxslt: 'libxslt',
    libogg: 'libogg',
    libcurl: 'curl',
    librhash: 'rhash',
    libigloo: 'libigloo',
    curl: 'curl',
    libva: 'libva',
    libdrm: 'libdrm',
    libmp3lame: 'lame',
    libvorbis: 'libvorbis',
    'avahi-daemon': 'avahi',
    libopus: 'opus',
    libvpx: 'libvpx',
    libfreetype: 'freetype2',
    libharfbuzz: 'harfbuzz',
    libfontconfig: 'fontconfig',
    libfribidi: 'fribidi',
    vainfo: 'libva-utils',
    'nvidia-cuda-dev': 'cuda',
    libcuda1: 'nvidia-utils',
    'libnvidia-encode1': 'nvidia-utils',
    clang: 'clang',
    libfdk_aac: 'libfdk-aac',
    meson: 'meson',
    ninja: 'ninja',
    libasound2: 'alsa-lib',
    libpulse: 'libpulse',
    'libdbus-1': 'dbus',
    libudev: 'systemd-libs',
    libzmq: 'zeromq',
  },
};

export function getSingleInstallCommand(depName: string, distro: LinuxDistro): string {
  const pkgName = DISTRO_PACKAGE_MAPPING[distro]?.[depName] || depName;
  if (distro === 'debian') {
    return `sudo apt install -y ${pkgName}`;
  }
  if (distro === 'fedora') {
    return `sudo dnf install -y ${pkgName}`;
  }
  if (distro === 'arch') {
    return `sudo pacman -S --needed --noconfirm ${pkgName}`;
  }
  return '';
}

export function resolveHostGpuFlags(
  buildDeps: { host_gpu?: { nvidia?: boolean; vaapi?: boolean } } | null | undefined,
  systemTelemetry: any
): { hasNvidia: boolean; hasVaapi: boolean } {
  const backendNvidia = buildDeps?.host_gpu?.nvidia;
  const backendVaapi = buildDeps?.host_gpu?.vaapi;

  const hasNvidia =
    typeof backendNvidia === 'boolean'
      ? backendNvidia
      : Boolean(
          systemTelemetry?.capabilities?.nvenc?.hardware_detected ||
            systemTelemetry?.capabilities?.nvenc?.available ||
            (typeof systemTelemetry?.gpu?.vendor === 'string' &&
              systemTelemetry.gpu.vendor.toLowerCase().includes('nvidia'))
        );

  const hasVaapi =
    typeof backendVaapi === 'boolean'
      ? backendVaapi
      : Boolean(systemTelemetry?.capabilities?.vaapi?.available);

  return { hasNvidia, hasVaapi };
}

export interface SuggestedInstallPlan {
  missingDeps: string[];
  packages: string[];
  excludedNvidiaDeps: string[];
  excludedVaapiDeps: string[];
  command: string;
}

export function buildSuggestedInstallPlan(params: {
  dependencies?: Record<string, { type?: string; installed?: boolean }> | null;
  activeEngineTab: string;
  distro: LinuxDistro;
  hasNvidia: boolean;
  hasVaapi: boolean;
}): SuggestedInstallPlan {
  const deps = params.dependencies || {};
  const missingRequired = Object.entries(deps)
    .filter(([, info]) => info?.type === 'required' && !info?.installed)
    .map(([name]) => name);

  const missingOptional = Object.entries(deps)
    .filter(([, info]) => info?.type === 'optional' && !info?.installed)
    .map(([name]) => name);

  let missingDeps = [...missingRequired, ...missingOptional];
  const excludedNvidiaDeps: string[] = [];
  const excludedVaapiDeps: string[] = [];

  if (params.activeEngineTab === 'ffmpeg') {
    if (!params.hasNvidia) {
      const nvidiaSet = new Set<string>(NVIDIA_GPU_DEPS);
      missingDeps = missingDeps.filter((dep) => {
        if (nvidiaSet.has(dep)) {
          excludedNvidiaDeps.push(dep);
          return false;
        }
        return true;
      });
    }
    if (!params.hasVaapi) {
      const vaapiSet = new Set<string>(VAAPI_GPU_DEPS);
      missingDeps = missingDeps.filter((dep) => {
        if (vaapiSet.has(dep)) {
          excludedVaapiDeps.push(dep);
          return false;
        }
        return true;
      });
    }
  }

  const distroPkgs = DISTRO_PACKAGE_MAPPING[params.distro] || {};
  const seenTokens = new Set<string>();
  const packages: string[] = [];

  for (const dep of missingDeps) {
    const rawPkg = distroPkgs[dep] || dep;
    for (const token of rawPkg.split(/\s+/).filter(Boolean)) {
      if (!seenTokens.has(token)) {
        seenTokens.add(token);
        packages.push(token);
      }
    }
  }

  let command = '';
  if (packages.length > 0) {
    const targetPkgs = packages.join(' ');
    if (params.distro === 'debian') {
      command = `sudo apt-get update && sudo apt-get install -y ${targetPkgs}`;
    } else if (params.distro === 'fedora') {
      command = `sudo dnf install -y ${targetPkgs}`;
    } else if (params.distro === 'arch') {
      command = `sudo pacman -S --needed --noconfirm ${targetPkgs}`;
    }
  }

  return {
    missingDeps,
    packages,
    excludedNvidiaDeps,
    excludedVaapiDeps,
    command,
  };
}

export interface WatchdogCounters {
  process?: number;
  silence?: number;
  black?: number;
  freeze?: number;
}

export interface WatchdogLastTrip {
  sensor?: string;
  sensors?: string[];
  reaction?: string;
  at?: string;
}

export interface WatchdogTelemetry {
  counters?: WatchdogCounters;
  total_trips?: number;
  recent_restarts?: number;
  window_minutes?: number;
  is_flapping?: boolean;
  flapping_threshold?: number;
  consecutive_signal_restarts?: number;
  signal_restart_backoff_seconds?: number;
  last_trip?: WatchdogLastTrip | null;
}

export interface SignalWatchdogState {
  state?: string;
  silence?: boolean;
  black?: boolean;
  freeze?: boolean;
  tripped_sensors?: string[];
  active_input_slot?: 'primary' | 'fallback';
  switch_reason?: 'normal' | 'watchdog_alarm' | 'manual_override';
  last_switch_at?: string | null;
  manual_primary_ack?: boolean;
  [key: string]: unknown;
}

export function getWatchdogCounterSummary(telemetry?: WatchdogTelemetry | null): {
  process: number;
  silence: number;
  black: number;
  freeze: number;
  totalTrips: number;
  isFlapping: boolean;
} {
  const counters = telemetry?.counters || {};
  const process = Number(counters.process || 0);
  const silence = Number(counters.silence || 0);
  const black = Number(counters.black || 0);
  const freeze = Number(counters.freeze || 0);
  const totalTrips = Number(telemetry?.total_trips ?? (process + silence + black + freeze));
  return {
    process,
    silence,
    black,
    freeze,
    totalTrips,
    isFlapping: Boolean(telemetry?.is_flapping),
  };
}

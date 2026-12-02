import { useEffect, useMemo, useState } from 'react';
import { useTelemetry } from '../context/TelemetryContext';
import {
  extractPhysicalDeviceBindings,
  type PhysicalDeviceUsageEntry,
  type ProcessOrTaskLike,
} from '../utils/physicalDeviceUsage';

/**
 * Collects active and configured physical video I/O bindings (DeckLink & V4L2)
 * across live telemetry services and scheduled tasks.
 */
export function usePhysicalDeviceBindings(enabled: boolean): PhysicalDeviceUsageEntry[] {
  const { telemetry, taskExecutions } = useTelemetry();
  const [tasks, setTasks] = useState<ProcessOrTaskLike[]>([]);

  useEffect(() => {
    if (!enabled) return;
    let active = true;
    fetch('/tasks')
      .then((res) => (res.ok ? res.json() : []))
      .then((data) => {
        if (active && Array.isArray(data)) {
          setTasks(data);
        }
      })
      .catch(() => {
        // Non-fatal: live service telemetry bindings remain available
      });

    return () => {
      active = false;
    };
  }, [enabled]);

  return useMemo(() => {
    if (!enabled) return [];
    const runningTaskIds = new Set<number | string>();
    if (Array.isArray(taskExecutions)) {
      for (const exec of taskExecutions) {
        if (exec && (exec.status === 'running' || exec.status === 'pending') && exec.task_id !== undefined) {
          runningTaskIds.add(exec.task_id);
        }
      }
    }
    return extractPhysicalDeviceBindings(
      Array.isArray(telemetry) ? (telemetry as unknown as ProcessOrTaskLike[]) : [],
      tasks,
      runningTaskIds
    );
  }, [enabled, telemetry, taskExecutions, tasks]);
}

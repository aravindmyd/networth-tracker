/** Pure state helper for the net-worth snapshot trend cards on Dashboard and History. */

export type SnapshotChartState = 'empty' | 'single' | 'trend';

/**
 * Classifies how the net-worth history section should render:
 * - `'empty'` when there are no snapshots (or invalid/negative counts)
 * - `'single'` when exactly one baseline snapshot exists
 * - `'trend'` when two or more snapshots are available to plot
 */
export function snapshotChartState(count: number): SnapshotChartState {
  if (!Number.isFinite(count) || Math.floor(count) <= 0) return 'empty';
  return Math.floor(count) === 1 ? 'single' : 'trend';
}

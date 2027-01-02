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

export interface OwnerHistorySeries {
  owner: string;
  snapshots: ReadonlyArray<{ month: string; net_worth_paise: number }>;
}

export interface MemberNetWorthShareItem {
  owner: string;
  netWorthPaise: number;
  sharePct: number;
  barWidthPct: number;
}

export interface MemberNetWorthShare {
  month: string;
  totalPaise: number;
  items: MemberNetWorthShareItem[];
}

/**
 * Computes per-member net-worth share for the latest month present across scoped owner snapshots.
 * Returns null when no owner snapshot breakdown rows exist yet.
 */
export function buildLatestMemberShare(
  seriesList: ReadonlyArray<OwnerHistorySeries>,
): MemberNetWorthShare | null {
  let latestMonth: string | null = null;
  for (const series of seriesList) {
    for (const snap of series.snapshots) {
      if (latestMonth === null || snap.month > latestMonth) {
        latestMonth = snap.month;
      }
    }
  }
  if (!latestMonth) return null;

  const raw: { owner: string; netWorthPaise: number }[] = [];
  for (const series of seriesList) {
    const match = series.snapshots.find((snap) => snap.month === latestMonth);
    if (match) {
      raw.push({ owner: series.owner, netWorthPaise: match.net_worth_paise });
    }
  }
  if (raw.length === 0) return null;

  raw.sort((a, b) => b.netWorthPaise - a.netWorthPaise || a.owner.localeCompare(b.owner));

  const totalPaise = raw.reduce((sum, item) => sum + item.netWorthPaise, 0);
  const positiveTotal = raw.reduce((sum, item) => sum + Math.max(0, item.netWorthPaise), 0);

  const items: MemberNetWorthShareItem[] = raw.map((item) => {
    const sharePct =
      positiveTotal > 0 ? (Math.max(0, item.netWorthPaise) / positiveTotal) * 100 : 0;
    return {
      owner: item.owner,
      netWorthPaise: item.netWorthPaise,
      sharePct,
      barWidthPct: sharePct,
    };
  });

  return { month: latestMonth, totalPaise, items };
}

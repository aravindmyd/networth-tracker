import type { Asset, Goal, GoalStatus } from './api';
import type { FieldErrors } from './formErrors';
import { formatInrSummary, rupeesToPaise } from './format.ts';
import { categoryLabel } from './labels.ts';

export type GoalDraftLink = {
  link_type: 'asset' | 'category';
  target: string;
  allocation_pct: string;
};

export type GoalDraft = {
  id?: number;
  name: string;
  target: string;
  target_date: string;
  owner: string;
  status: GoalStatus;
  notes: string;
  links: GoalDraftLink[];
};

const GOAL_STATUS_LABELS: Record<string, string> = {
  active: 'Active',
  achieved: 'Achieved',
  paused: 'Paused',
  archived: 'Archived',
};

export function goalStatusLabel(status: string): string {
  return Object.hasOwn(GOAL_STATUS_LABELS, status) ? GOAL_STATUS_LABELS[status] : status;
}

export function goalStatusClass(
  status: string,
): 'status-active' | 'status-achieved' | 'status-paused' | 'status-muted' {
  if (status === 'active') return 'status-active';
  if (status === 'achieved') return 'status-achieved';
  if (status === 'paused') return 'status-paused';
  return 'status-muted';
}

export function goalProgressPctLabel(goal: Pick<Goal, 'progress_pct'>): string {
  const pct = Number.isFinite(goal.progress_pct) ? goal.progress_pct : 0;
  return `${pct.toFixed(1)}% funded`;
}

export function goalProgressBarValue(goal: Pick<Goal, 'progress_pct'>): number {
  const pct = Number.isFinite(goal.progress_pct) ? goal.progress_pct : 0;
  return Math.max(0, Math.min(100, Math.round(pct)));
}

export type MemberGoalSummary = {
  key: string;
  label: string;
  owner: string | null;
  goalCount: number;
  targetPaise: number;
  currentPaise: number;
  progressPct: number;
  barValue: number;
};

/**
 * Group goals by owner (with unassigned goals grouped under "Shared").
 * Named members are ordered by target corpus descending (tie-break alphabetically),
 * and Shared is placed last.
 */
export function summarizeGoalsByMember(
  goals: ReadonlyArray<Pick<Goal, 'owner' | 'target_amount_paise' | 'current_paise'>>,
): MemberGoalSummary[] {
  const buckets = new Map<
    string,
    { label: string; owner: string | null; goalCount: number; targetPaise: number; currentPaise: number }
  >();
  for (const goal of goals) {
    const trimmed = goal.owner?.trim() ?? '';
    const isShared = trimmed === '';
    const key = isShared ? '__shared' : trimmed.toLowerCase();
    const existing = buckets.get(key);
    if (existing) {
      existing.goalCount += 1;
      existing.targetPaise += goal.target_amount_paise;
      existing.currentPaise += goal.current_paise;
    } else {
      buckets.set(key, {
        label: isShared ? 'Shared' : trimmed,
        owner: isShared ? null : trimmed,
        goalCount: 1,
        targetPaise: goal.target_amount_paise,
        currentPaise: goal.current_paise,
      });
    }
  }
  const items: MemberGoalSummary[] = [...buckets.entries()].map(([key, bucket]) => {
    const progressPct =
      bucket.targetPaise > 0 ? (bucket.currentPaise / bucket.targetPaise) * 100 : 0;
    return {
      key,
      ...bucket,
      progressPct,
      barValue: Math.max(0, Math.min(100, Math.round(progressPct))),
    };
  });
  return items.sort((a, b) => {
    if (a.owner === null && b.owner !== null) return 1;
    if (a.owner !== null && b.owner === null) return -1;
    return b.targetPaise - a.targetPaise || a.label.localeCompare(b.label);
  });
}

export function goalRemainingView(
  goal: Pick<Goal, 'remaining_paise'>,
): { text: string; tone: 'default' | 'positive' } {
  if (goal.remaining_paise <= 0) return { text: 'Fully funded', tone: 'positive' };
  return { text: formatInrSummary(goal.remaining_paise), tone: 'default' };
}

export function goalPaceView(
  goal: Pick<Goal, 'remaining_paise' | 'required_monthly_paise'>,
): { text: string; tone: 'default' | 'muted' } {
  if (goal.remaining_paise <= 0) return { text: 'None', tone: 'muted' };
  if (goal.required_monthly_paise == null) return { text: 'Not set', tone: 'muted' };
  return { text: formatInrSummary(goal.required_monthly_paise), tone: 'default' };
}

export function goalTimeLeftView(
  goal: Pick<Goal, 'target_date' | 'past_due' | 'months_left'>,
): { text: string; tone: 'default' | 'muted' | 'negative' } {
  if (!goal.target_date) return { text: 'No deadline', tone: 'muted' };
  if (goal.past_due) return { text: '0 months left', tone: 'negative' };
  if (goal.months_left != null) {
    return {
      text: `${goal.months_left} ${goal.months_left === 1 ? 'month' : 'months'} left`,
      tone: 'default',
    };
  }
  return { text: 'Not set', tone: 'muted' };
}

export function goalLinkLabel(
  link: Pick<Goal['links'][number], 'link_type' | 'asset_id' | 'category'>,
  assetsById: ReadonlyMap<number, Pick<Asset, 'id' | 'name'>>,
): string {
  if (link.link_type === 'asset') {
    const asset = link.asset_id != null ? assetsById.get(link.asset_id) : undefined;
    return asset?.name ?? 'Inactive or unavailable asset';
  }
  return categoryLabel(link.category ?? '');
}

export function validateGoalDraft(draft: GoalDraft): {
  errors: FieldErrors<string>;
  order: string[];
} {
  const errors: FieldErrors<string> = {};
  const order: string[] = ['name', 'target'];

  if (!draft.name.trim()) errors.name = 'Enter a goal name.';
  const amount = rupeesToPaise(draft.target);
  if (amount === null || amount <= 0) {
    errors.target = 'Enter a target amount greater than zero.';
  }

  const seen = new Set<string>();
  draft.links.forEach((link, index) => {
    const targetKey = `link-${index}-target`;
    const pctKey = `link-${index}-pct`;
    order.push(targetKey, pctKey);

    const target = link.target.trim();
    if (!target) {
      errors[targetKey] = 'Choose an asset or category.';
    } else {
      const duplicateKey = `${link.link_type}:${target}`;
      if (seen.has(duplicateKey)) {
        errors[targetKey] = 'Already linked in another row.';
      } else {
        seen.add(duplicateKey);
      }
    }

    const rawPct = link.allocation_pct.trim();
    const pct = Number(rawPct);
    if (rawPct === '' || !Number.isInteger(pct) || pct < 1 || pct > 100) {
      errors[pctKey] = 'Enter a whole number from 1 to 100.';
    }
  });

  return { errors, order };
}

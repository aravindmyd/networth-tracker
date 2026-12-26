/** Pure interaction state helpers for the interactive allocation donut. */

export interface DonutInteractionState {
  /** Mouse/pen hover slice; touch taps use focus + lastTouchTap instead. */
  hoverIndex: number | null;
  /** Roving keyboard focus / current slice index. */
  focusedIndex: number;
  /** Whether a slice group currently holds focus (keyboard, touch or mouse). */
  focusInside: boolean;
  /** Escape temporarily hides the tooltip/highlight without moving focus. */
  dismissed: boolean;
  /** First touch tap index; a second tap on the same slice activates it. */
  lastTouchTap: number | null;
}

export interface DonutClickResult {
  state: DonutInteractionState;
  activate: boolean;
}

export const INITIAL_DONUT_INTERACTION: DonutInteractionState = {
  hoverIndex: null,
  focusedIndex: 0,
  focusInside: false,
  dismissed: false,
  lastTouchTap: null,
};

/** Resolve the visible active slice, giving pointer hover priority over dismissal. */
export function activeDonutIndex(
  state: DonutInteractionState,
  externalIndex: number | null = null,
): number | null {
  if (state.hoverIndex !== null) return state.hoverIndex;
  if (state.dismissed) return null;
  if (
    externalIndex !== null &&
    Number.isFinite(externalIndex) &&
    externalIndex >= 0
  ) {
    return Math.floor(externalIndex);
  }
  return state.focusInside ? state.focusedIndex : null;
}

export function donutHover(
  state: DonutInteractionState,
  index: number | null,
): DonutInteractionState {
  return { ...state, hoverIndex: index };
}

export function donutLeave(state: DonutInteractionState): DonutInteractionState {
  return state.hoverIndex === null ? state : { ...state, hoverIndex: null };
}

export function donutFocus(
  state: DonutInteractionState,
  index: number,
): DonutInteractionState {
  return {
    ...state,
    hoverIndex: null,
    focusedIndex: index,
    focusInside: true,
    dismissed: false,
  };
}

export function donutBlur(
  state: DonutInteractionState,
  movingWithinChart = false,
): DonutInteractionState {
  // Moving focus between sibling slices keeps the chart's armed touch/focus state.
  if (movingWithinChart) return state;
  return {
    ...state,
    focusInside: false,
    dismissed: false,
    lastTouchTap: null,
  };
}

/** Detect assistive-tech/synthetic activation clicks with detail 0 or zero/non-finite coords. */
export function isSyntheticDonutClick(
  pointerType: string,
  detail: number,
  clientX: number,
  clientY: number,
): boolean {
  if (pointerType === 'touch') return false;
  if (detail === 0) return true;
  if (!Number.isFinite(clientX) || !Number.isFinite(clientY)) return true;
  return clientX === 0 && clientY === 0;
}

/** Resolve a slice-specific action label or fall back to the current default prop. */
export function resolveDonutActionLabel(
  segmentActionLabel: string | undefined,
  defaultActionLabel: string,
): string {
  return segmentActionLabel || defaultActionLabel;
}

export function donutEscape(state: DonutInteractionState): DonutInteractionState {
  return {
    ...state,
    hoverIndex: null,
    dismissed: true,
    lastTouchTap: null,
  };
}

export function donutKeyMove(
  state: DonutInteractionState,
  index: number,
): DonutInteractionState {
  return {
    ...state,
    hoverIndex: null,
    focusedIndex: index,
    focusInside: true,
    dismissed: false,
    lastTouchTap: null,
  };
}

/** Keyboard roving index for arrows/Home/End; null for unrelated keys or empty data. */
export function donutKeyIndex(
  key: string,
  current: number,
  count: number,
): number | null {
  if (!Number.isFinite(count) || count <= 0) return null;
  const last = Math.floor(count) - 1;
  const base = Number.isFinite(current)
    ? Math.max(0, Math.min(last, Math.floor(current)))
    : 0;
  if (key === 'ArrowRight' || key === 'ArrowDown') return Math.min(last, base + 1);
  if (key === 'ArrowLeft' || key === 'ArrowUp') return Math.max(0, base - 1);
  if (key === 'Home') return 0;
  if (key === 'End') return last;
  return null;
}

export function isDonutActivationKey(key: string): boolean {
  return key === 'Enter' || key === ' ' || key === 'Spacebar';
}

export function donutPointerCancel(
  state: DonutInteractionState,
): DonutInteractionState {
  return state.lastTouchTap === null ? state : { ...state, lastTouchTap: null };
}

/** Click/tap slice resolution: touch requires a second tap on the same slice to activate. */
export function donutClick(
  state: DonutInteractionState,
  index: number,
  pointerType: string,
): DonutClickResult {
  if (pointerType === 'touch') {
    const activate = state.lastTouchTap === index;
    return {
      activate,
      state: {
        ...state,
        hoverIndex: null,
        focusedIndex: index,
        focusInside: true,
        dismissed: false,
        lastTouchTap: activate ? null : index,
      },
    };
  }
  return {
    activate: true,
    state: {
      ...state,
      hoverIndex: null,
      focusedIndex: index,
      focusInside: true,
      dismissed: false,
      lastTouchTap: null,
    },
  };
}

/** Assistive-tech/synthetic activation opens the currently focused/roving slice. */
export function donutSyntheticActivate(
  state: DonutInteractionState,
  index: number,
): DonutInteractionState {
  return {
    ...state,
    hoverIndex: null,
    focusedIndex: index,
    focusInside: true,
    dismissed: false,
    lastTouchTap: null,
  };
}

/** Pointerdown outside the chart clears hover/tooltip and stale touch double-tap state. */
export function donutOutsidePointerDown(
  state: DonutInteractionState,
  pointerType: string,
): DonutInteractionState {
  return {
    ...state,
    hoverIndex: null,
    dismissed: true,
    lastTouchTap: null,
    focusInside: pointerType === 'touch' ? false : state.focusInside,
  };
}

/** Reset interaction state when segment data changes, restoring focus by identity. */
export function resolveDonutFocusIndex(
  previousKey: string | null,
  previousIndex: number,
  nextKeys: readonly string[],
): number | null {
  if (!Array.isArray(nextKeys) || nextKeys.length === 0) return null;
  if (previousKey !== null) {
    const found = nextKeys.indexOf(previousKey);
    if (found >= 0) return found;
  }
  const fallback = Number.isFinite(previousIndex) ? Math.floor(previousIndex) : 0;
  return Math.max(0, Math.min(nextKeys.length - 1, fallback));
}

export function donutResetForData(
  nextFocusIndex: number | null,
  keepFocus: boolean,
): DonutInteractionState {
  return {
    hoverIndex: null,
    focusedIndex: nextFocusIndex ?? 0,
    focusInside: keepFocus && nextFocusIndex !== null,
    dismissed: false,
    lastTouchTap: null,
  };
}

export function donutClearDismissed(
  state: DonutInteractionState,
): DonutInteractionState {
  return state.dismissed ? { ...state, dismissed: false } : state;
}

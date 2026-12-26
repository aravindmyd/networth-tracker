import test from 'node:test';
import assert from 'node:assert/strict';
import {
  INITIAL_DONUT_INTERACTION,
  activeDonutIndex,
  donutBlur,
  donutClearDismissed,
  donutClick,
  donutEscape,
  donutFocus,
  donutHover,
  donutKeyIndex,
  donutKeyMove,
  donutLeave,
  donutOutsidePointerDown,
  donutPointerCancel,
  donutResetForData,
  donutSyntheticActivate,
  isDonutActivationKey,
  isSyntheticDonutClick,
  resolveDonutActionLabel,
  resolveDonutFocusIndex,
} from '../src/donutInteraction.ts';

test('initial interaction is inactive until hovered or focused', () => {
  assert.equal(activeDonutIndex(INITIAL_DONUT_INTERACTION), null);
  assert.equal(activeDonutIndex(INITIAL_DONUT_INTERACTION, 2), 2);
});

test('hover has priority over keyboard focus and pointer leave restores focus unless dismissed', () => {
  let state = donutFocus(INITIAL_DONUT_INTERACTION, 1);
  assert.equal(activeDonutIndex(state), 1);
  state = donutHover(state, 3);
  assert.equal(activeDonutIndex(state), 3);
  state = donutLeave(state);
  assert.equal(activeDonutIndex(state), 1);

  state = donutEscape(state);
  assert.equal(activeDonutIndex(state), null);
  // Moving over a slice previews it even after Escape; leaving keeps focus dismissed.
  state = donutHover(state, 3);
  assert.equal(activeDonutIndex(state), 3);
  state = donutLeave(state);
  assert.equal(activeDonutIndex(state), null);

  // Keyboard navigation re-opens the tooltip and moves the roving focus.
  state = donutKeyMove(state, 2);
  assert.equal(activeDonutIndex(state), 2);
  assert.equal(state.dismissed, false);
  assert.equal(state.lastTouchTap, null);
});

test('pointer hover over empty chart area restores the focused slice', () => {
  let state = donutFocus(INITIAL_DONUT_INTERACTION, 1);
  state = donutHover(state, 0);
  assert.equal(activeDonutIndex(state), 0);
  state = donutHover(state, null);
  assert.equal(activeDonutIndex(state), 1);
});

test('focus and blur manage keyboard focus state without dropping hover state', () => {
  let state = donutHover(INITIAL_DONUT_INTERACTION, 2);
  state = donutFocus(state, 1);
  assert.equal(state.hoverIndex, null);
  assert.equal(activeDonutIndex(state), 1);
  state = donutBlur(state);
  assert.equal(state.focusInside, false);
  assert.equal(state.dismissed, false);
  assert.equal(state.lastTouchTap, null);
  assert.equal(activeDonutIndex(state), null);
});

test('touch click requires a second tap on the same slice before activation', () => {
  let state = donutFocus(INITIAL_DONUT_INTERACTION, 0);
  const first = donutClick(state, 2, 'touch');
  assert.equal(first.activate, false);
  assert.equal(first.state.lastTouchTap, 2);
  assert.equal(activeDonutIndex(first.state), 2);
  // A focus event between tap and click must not erase the armed touch index.
  const focused = donutFocus(first.state, 2);
  assert.equal(focused.lastTouchTap, 2);

  const second = donutClick(focused, 2, 'touch');
  assert.equal(second.activate, true);
  assert.equal(second.state.lastTouchTap, null);

  // Tapping another slice starts a fresh first-tap selection.
  const other = donutClick(second.state, 3, 'touch');
  assert.equal(other.activate, false);
  assert.equal(other.state.lastTouchTap, 3);

  // Mouse click activates immediately and clears touch state.
  const mouse = donutClick(other.state, 1, 'mouse');
  assert.equal(mouse.activate, true);
  assert.equal(mouse.state.hoverIndex, null);
  assert.equal(mouse.state.lastTouchTap, null);
  assert.equal(activeDonutIndex(mouse.state), 1);
});

test('touch switch A to B to B arms B despite focus moving inside the chart', () => {
  // Tap A: arm A.
  let state = donutFocus(INITIAL_DONUT_INTERACTION, 0);
  state = donutClick(state, 0, 'touch').state;
  assert.equal(state.lastTouchTap, 0);
  // Tap B: focus moving from A to sibling B must not clear state, then click arms B.
  state = donutBlur(state, true);
  assert.equal(state.lastTouchTap, 0);
  state = donutFocus(state, 1);
  const tapB = donutClick(state, 1, 'touch');
  assert.equal(tapB.activate, false);
  assert.equal(tapB.state.lastTouchTap, 1);
  // Focus event after click still preserves armed B.
  state = donutFocus(tapB.state, 1);
  assert.equal(state.lastTouchTap, 1);
  // Second tap on B activates immediately (no third tap).
  const tapBAgain = donutClick(state, 1, 'touch');
  assert.equal(tapBAgain.activate, true);
  assert.equal(tapBAgain.state.lastTouchTap, null);

  // Direct A -> B -> B without any blur/focus event also activates on second B tap.
  let direct = donutClick(donutFocus(INITIAL_DONUT_INTERACTION, 0), 0, 'touch').state;
  const directB = donutClick(direct, 1, 'touch');
  assert.equal(directB.activate, false);
  assert.equal(directB.state.lastTouchTap, 1);
  const directBAgain = donutClick(directB.state, 1, 'touch');
  assert.equal(directBAgain.activate, true);
});

test('synthetic click detection handles detail 0 / zero or non-finite coords after touch state', () => {
  assert.equal(isSyntheticDonutClick('mouse', 0, 0, 0), true);
  assert.equal(isSyntheticDonutClick('mouse', 0, 120, 240), true);
  assert.equal(isSyntheticDonutClick('mouse', 1, 0, 0), true);
  assert.equal(isSyntheticDonutClick('mouse', 1, Number.NaN, 20), true);
  assert.equal(isSyntheticDonutClick('pen', 1, 20, Number.POSITIVE_INFINITY), true);
  assert.equal(isSyntheticDonutClick('mouse', 1, 120, 240), false);
  assert.equal(isSyntheticDonutClick('touch', 0, 0, 0), false);
  assert.equal(isSyntheticDonutClick('touch', 1, 120, 240), false);
});

test('default action label prop is resolved at render time when no segment override exists', () => {
  assert.equal(resolveDonutActionLabel(undefined, 'View assets'), 'View assets');
  assert.equal(resolveDonutActionLabel('View assets in Other', 'View assets'), 'View assets in Other');
  assert.equal(resolveDonutActionLabel('', 'View updated default'), 'View updated default');
});

test('outside pointerdown clears active state and stale touch double-tap state', () => {
  let state = donutClick(donutFocus(INITIAL_DONUT_INTERACTION, 0), 2, 'touch').state;
  const outsideTouch = donutOutsidePointerDown(state, 'touch');
  assert.equal(outsideTouch.hoverIndex, null);
  assert.equal(outsideTouch.dismissed, true);
  assert.equal(outsideTouch.lastTouchTap, null);
  assert.equal(outsideTouch.focusInside, false);
  assert.equal(activeDonutIndex(outsideTouch), null);

  // Mouse outside click preserves keyboard focus (focusInside) but hides the tooltip.
  state = donutFocus(INITIAL_DONUT_INTERACTION, 1);
  const outsideMouse = donutOutsidePointerDown(state, 'mouse');
  assert.equal(outsideMouse.focusInside, true);
  assert.equal(outsideMouse.dismissed, true);
  assert.equal(outsideMouse.lastTouchTap, null);
  assert.equal(activeDonutIndex(outsideMouse), null);
  assert.equal(activeDonutIndex(donutClearDismissed(outsideMouse)), 1);
});

test('pointercancel resets the pending touch double-tap index', () => {
  const state = donutClick(donutFocus(INITIAL_DONUT_INTERACTION, 0), 1, 'touch').state;
  assert.equal(state.lastTouchTap, 1);
  const canceled = donutPointerCancel(state);
  assert.equal(canceled.lastTouchTap, null);
  assert.equal(donutPointerCancel(canceled), canceled);
});

test('keyboard roving index handles arrows, Home/End, bounds and activation keys', () => {
  assert.equal(donutKeyIndex('ArrowRight', 0, 4), 1);
  assert.equal(donutKeyIndex('ArrowDown', 2, 4), 3);
  assert.equal(donutKeyIndex('ArrowRight', 3, 4), 3);
  assert.equal(donutKeyIndex('ArrowLeft', 2, 4), 1);
  assert.equal(donutKeyIndex('ArrowUp', 0, 4), 0);
  assert.equal(donutKeyIndex('Home', 3, 4), 0);
  assert.equal(donutKeyIndex('End', 0, 4), 3);
  assert.equal(donutKeyIndex('End', 0, 0), null);
  assert.equal(donutKeyIndex('Tab', 0, 4), null);
  assert.equal(donutKeyIndex('ArrowRight', Number.NaN, 4), 1);
  assert.equal(isDonutActivationKey('Enter'), true);
  assert.equal(isDonutActivationKey(' '), true);
  assert.equal(isDonutActivationKey('Spacebar'), true);
  assert.equal(isDonutActivationKey('Tab'), false);
});

test('synthetic activation focuses the target slice and clears dismissal/hover/touch state', () => {
  let state = donutFocus(INITIAL_DONUT_INTERACTION, 0);
  state = donutEscape(state);
  state = donutHover(state, 2);
  state = donutClick(state, 3, 'touch').state;
  const activated = donutSyntheticActivate(state, 1);
  assert.equal(activated.hoverIndex, null);
  assert.equal(activated.focusedIndex, 1);
  assert.equal(activated.focusInside, true);
  assert.equal(activated.dismissed, false);
  assert.equal(activated.lastTouchTap, null);
  assert.equal(activeDonutIndex(activated), 1);
});

test('data changes resolve roving focus by identity and clamp removed slices', () => {
  assert.equal(resolveDonutFocusIndex('debt', 2, ['real_estate', 'debt', 'equity']), 1);
  assert.equal(resolveDonutFocusIndex('missing', 9, ['a', 'b', 'c']), 2);
  assert.equal(resolveDonutFocusIndex('missing', -4, ['a', 'b', 'c']), 0);
  assert.equal(resolveDonutFocusIndex('a', 0, []), null);

  const kept = donutResetForData(1, true);
  assert.deepEqual(kept, {
    hoverIndex: null,
    focusedIndex: 1,
    focusInside: true,
    dismissed: false,
    lastTouchTap: null,
  });
  assert.equal(activeDonutIndex(kept), 1);

  const removed = donutResetForData(null, true);
  assert.equal(removed.focusInside, false);
  assert.equal(removed.focusedIndex, 0);
  assert.equal(activeDonutIndex(removed), null);

  const unfocused = donutResetForData(2, false);
  assert.equal(unfocused.focusInside, false);
  assert.equal(activeDonutIndex(unfocused), null);
});

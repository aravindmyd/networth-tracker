/** Tiny modal ownership stack so Escape/Tab only act on the top dialog. */

const stack: symbol[] = [];

export function pushModal(): symbol {
  const token = Symbol('modal');
  stack.push(token);
  return token;
}

export function removeModal(token: symbol): void {
  const index = stack.lastIndexOf(token);
  if (index >= 0) stack.splice(index, 1);
}

export function isTopModal(token: symbol): boolean {
  return stack.length > 0 && stack[stack.length - 1] === token;
}

export function hasOpenModal(): boolean {
  return stack.length > 0;
}

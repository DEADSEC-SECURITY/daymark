import { DestroyRef, inject, signal } from '@angular/core';

export function viewportMatches(query: string) {
  const media = matchMedia(query);
  const matches = signal(media.matches);
  const update = (event: MediaQueryListEvent) => matches.set(event.matches);
  media.addEventListener('change', update);
  inject(DestroyRef).onDestroy(() => media.removeEventListener('change', update));
  return matches.asReadonly();
}

/**
 * True while the content area beside the sidebar is at most `width` pixels wide. This is the same box the
 * `workspace` container queries measure, so a layout switch made in code agrees with the styles.
 */
export function workspaceWithin(width: number) {
  const area = document.querySelector<HTMLElement>('main.workspace');
  if (!area || typeof ResizeObserver === 'undefined') return viewportMatches(`(max-width: ${width}px)`);
  const style = getComputedStyle(area);
  const matches = signal(area.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight) <= width);
  const observer = new ResizeObserver(([entry]) => matches.set(entry.contentRect.width <= width));
  observer.observe(area);
  inject(DestroyRef).onDestroy(() => observer.disconnect());
  return matches.asReadonly();
}

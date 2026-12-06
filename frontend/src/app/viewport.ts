import { DestroyRef, inject, signal } from '@angular/core';

export function viewportMatches(query: string) {
  const media = matchMedia(query);
  const matches = signal(media.matches);
  const update = (event: MediaQueryListEvent) => matches.set(event.matches);
  media.addEventListener('change', update);
  inject(DestroyRef).onDestroy(() => media.removeEventListener('change', update));
  return matches.asReadonly();
}

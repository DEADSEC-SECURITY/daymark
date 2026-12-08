import { ApplicationRef, DestroyRef, Injectable, inject } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { SwUpdate } from '@angular/service-worker';
import { exhaustMap, filter, first, fromEvent, merge, switchMap, take, timer } from 'rxjs';

const UPDATE_INTERVAL_MS = 60_000;

@Injectable({ providedIn: 'root' })
export class PwaUpdates {
  private readonly app = inject(ApplicationRef);
  private readonly destroyRef = inject(DestroyRef);
  private readonly updates = inject(SwUpdate);

  start(): void {
    if (!this.updates.isEnabled) return;

    this.updates.versionUpdates.pipe(
      filter(event => event.type === 'VERSION_READY'),
      take(1),
      // Once the full build is cached, wait for the current edit to finish.
      switchMap(() => timer(0, 1_000).pipe(filter(() => this.canReload()), take(1))),
      takeUntilDestroyed(this.destroyRef),
    ).subscribe(() => {
      // A full navigation lets Angular switch the shell and lazy chunks together.
      window.location.reload();
    });

    this.app.isStable.pipe(
      first(stable => stable),
      switchMap(() => merge(
        timer(0, UPDATE_INTERVAL_MS),
        fromEvent(document, 'visibilitychange'),
        fromEvent(window, 'focus'),
        fromEvent(window, 'online'),
      )),
      filter(() => this.isAvailable()),
      exhaustMap(() => this.updates.checkForUpdate().catch(() => false)),
      takeUntilDestroyed(this.destroyRef),
    ).subscribe();
  }

  private isAvailable(): boolean {
    return document.visibilityState === 'visible' && navigator.onLine;
  }

  private canReload(): boolean {
    return this.isAvailable()
      && !document.querySelector('dialog[open], [data-defer-pwa-update]')
      && !document.activeElement?.matches('input:not([readonly]), textarea:not([readonly]), select, [contenteditable="true"]')
      && !Array.from(document.querySelectorAll<HTMLInputElement>('input[data-pwa-draft]'))
        .some(input => input.value !== input.defaultValue);
  }
}

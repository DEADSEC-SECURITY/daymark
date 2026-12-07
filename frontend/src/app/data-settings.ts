import { Component, inject, signal } from '@angular/core';
import { MonarchImport } from './monarch-import';
import { PreviewStore } from './preview-store';

@Component({
  selector: 'daymark-data-settings',
  imports: [MonarchImport],
  template: `
    <section class="panel settings-panel" aria-labelledby="settings-data">
      <header class="panel-heading settings-heading">
        <h2 id="settings-data">Data</h2>
        @if (store.live) {
          <button class="button" type="button" [disabled]="!store.profile().accounts.length"
            (click)="importProfile.set(store.activeId())">Import history</button>
        }
      </header>
      @if (!store.live) { <p class="secondary">Import history is available in a connected Daymark installation.</p> }
      @else if (store.profile().accounts.length) { <p class="secondary">Import transactions or balance history from a Monarch CSV.</p> }
      @else { <p class="secondary">Connect an account before importing history.</p> }
      @if (importNote()?.profile === store.activeId()) { <p class="change-status" role="status">{{ importNote()?.message }}</p> }
    </section>
    @if (importProfile() === store.activeId()) {
      <daymark-monarch-import (closed)="importProfile.set(null)" (imported)="imported($event)" />
    }
  `,
})
export default class DataSettings {
  readonly store = inject(PreviewStore);
  readonly importProfile = signal<string | null>(null);
  readonly importNote = signal<{profile: string; message: string} | null>(null);

  imported(result: {imported: number; skipped: number}): void {
    this.importProfile.set(null);
    this.importNote.set({profile: this.store.activeId(), message: `Imported ${result.imported} · Skipped ${result.skipped}`});
  }
}

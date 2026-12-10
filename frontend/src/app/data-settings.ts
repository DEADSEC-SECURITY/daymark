import { Component, inject, signal } from '@angular/core';
import { MonarchImport } from './monarch-import';
import { PreviewStore } from './preview-store';

@Component({
  selector: 'daymark-data-settings',
  imports: [MonarchImport],
  template: `
    <section class="panel settings-card settings-data" aria-labelledby="settings-data">
      <header class="panel-heading settings-heading">
        <div>
          <h2 id="settings-data">Import history</h2>
          @if (!store.live) { <p class="secondary">Import history is available in a connected Daymark installation.</p> }
          @else if (store.profile().accounts.length) { <p class="secondary">Import CSV history or transactions from a bank or credit-card OFX statement.</p> }
          @else { <p class="secondary">Connect an account before importing history.</p> }
        </div>
        @if (store.live) {
          <button class="button primary" type="button" [disabled]="!store.profile().accounts.length"
            (click)="importProfile.set(store.activeId())">Import file</button>
        }
      </header>
      @if (importNote()?.profile === store.activeId()) { <p class="status-note" role="status">{{ importNote()?.message }}</p> }
    </section>
    @if (store.live && store.isOwner()) {
      <section class="panel settings-card" aria-labelledby="settings-export">
        <header class="panel-heading settings-heading">
          <div><h2 id="settings-export">Export transactions</h2>
            <p class="secondary">Download the ledger in its original currencies.</p></div>
          <a class="button" [href]="'/api/profiles/' + store.activeId() + '/export/transactions.csv'" download>Download CSV</a>
        </header>
      </section>
    }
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

import { Component, inject, signal } from '@angular/core';
import { MonarchImport } from './monarch-import';
import { PreviewStore } from './preview-store';

@Component({
  selector: 'daymark-data-settings',
  imports: [MonarchImport],
  template: `
    <div class="settings-stack settings-narrow">
      <section class="panel settings-card" aria-labelledby="settings-data">
        <header class="panel-heading settings-heading"><h2 id="settings-data">Import and export</h2></header>
        <div class="settings-row">
          <span><strong>Import history</strong>
            @if (!store.live) { <small>Import history is available in a connected Daymark installation.</small> }
            @else if (store.profile().accounts.length) { <small>Add past transactions from a CSV file or a bank or credit-card OFX statement.</small> }
            @else { <small>Connect an account before importing history.</small> }
          </span>
          @if (store.live) {
            <button class="button primary" type="button" [disabled]="!store.profile().accounts.length"
              (click)="importProfile.set(store.activeId())">Import file</button>
          }
        </div>
        @if (importNote()?.profile === store.activeId()) { <p class="status-note" role="status">{{ importNote()?.message }}</p> }
        @if (store.live && store.isOwner()) {
          <div class="settings-row">
            <span><strong>Export transactions</strong>
              <small>Download the whole ledger as a CSV file, in its original currencies.</small></span>
            <a class="button" [href]="'/api/profiles/' + store.activeId() + '/export/transactions.csv'" download>Download CSV</a>
          </div>
        }
      </section>
    </div>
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

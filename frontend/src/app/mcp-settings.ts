import { Component, effect, inject, signal } from '@angular/core';
import { PreviewStore } from './preview-store';

interface Credential { id: string; label: string; expiresAt: string }

@Component({
  selector: 'daymark-mcp-settings',
  template: `
    <section class="panel settings-panel" aria-labelledby="hermes-access">
      <h2 id="hermes-access">Hermes access</h2>
      <p class="secondary">A credential lets Hermes read this profile’s accounts, transactions, spending, and sync status.</p>
      <form class="form-stack" (submit)="create($event, label.value)">
        <label>Credential name<input #label required maxlength="80" placeholder="Hermes" autocomplete="off"></label>
        <div><button class="button" [disabled]="busy()">Create read-only credential</button></div>
      </form>
      @if (issued()) {
        <p class="preview-note">Copy this credential now. Daymark displays it once. It expires in 30 days.</p>
        <label class="form-stack">Credential<input [value]="issued()" readonly autocomplete="off" spellcheck="false"></label>
        <p class="preview-note">MCP endpoint <code>{{ endpoint }}</code></p>
        <button type="button" class="text-action" (click)="issued.set('')">Hide credential</button>
      }
      @if (error()) { <p class="form-error" role="alert">{{ error() }}</p> }
      <ul class="rule-list">
        @for (credential of credentials(); track credential.id) {
          <li class="rule-row">
            <strong>{{ credential.label }}</strong>
            <button type="button" class="text-action" [disabled]="busy()" (click)="revoke(credential.id)">Revoke</button>
          </li>
        }
      </ul>
    </section>
  `,
})
export class McpSettings {
  readonly store = inject(PreviewStore);
  readonly credentials = signal<Credential[]>([]);
  readonly issued = signal('');
  readonly error = signal('');
  readonly busy = signal(false);
  readonly endpoint = location.origin + '/mcp';

  constructor() {
    effect(() => {
      const id = this.store.activeId();
      this.issued.set('');
      this.credentials.set([]);
      if (id && this.store.isOwner()) void this.fetch(id);
    });
  }

  async create(event: Event, label: string): Promise<void> {
    event.preventDefault();
    const id = this.store.activeId();
    this.error.set('');
    this.issued.set('');
    this.busy.set(true);
    try {
      const credential = await this.store.api.profile<{ token: string }>(id, 'POST', '/mcp-tokens', { label, days: 30 });
      if (id === this.store.activeId()) this.issued.set(credential.token);
      await this.fetch(id);
    } catch (error) { this.showError(error, id); }
    finally { this.busy.set(false); }
  }

  async revoke(token: string): Promise<void> {
    const id = this.store.activeId();
    this.error.set('');
    this.issued.set('');
    this.busy.set(true);
    try {
      await this.store.api.profile(id, 'DELETE', '/mcp-tokens/' + encodeURIComponent(token));
      await this.fetch(id);
    } catch (error) { this.showError(error, id); }
    finally { this.busy.set(false); }
  }

  private async fetch(id: string): Promise<void> {
    try {
      const rows = await this.store.api.profile<Credential[]>(id, 'GET', '/mcp-tokens');
      if (id === this.store.activeId()) this.credentials.set(rows);
    } catch (error) { this.showError(error, id); }
  }

  private showError(error: unknown, profile: string): void {
    if (profile === this.store.activeId()) this.error.set(error instanceof Error ? error.message : 'Unable to manage credentials.');
  }
}

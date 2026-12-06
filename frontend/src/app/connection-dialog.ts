import { Component, DestroyRef, computed, inject, input, output, signal } from '@angular/core';
import { Icon } from './icon';
import type { BankStatus } from './live-api';
import { PreviewStore } from './preview-store';
import { Modal } from './ui';

@Component({
  selector: 'daymark-connection-dialog',
  imports: [Modal, Icon],
  template: `
    <daymark-modal [title]="reconnect() ? 'Reconnect bank' : step() === 'launch' ? 'Add account' : 'Choose accounts to add'" (dismissed)="closed.emit()">
      @if (store.live) {
        @if (reconnect(); as target) {
          <p class="secondary">Sign in to {{ target.institution }} again to resume syncing your existing accounts.</p>
        } @else {
          <p class="secondary">Connect a bank through Plaid to sync balances and transactions.</p>
        }
        @if (store.api.session()?.plaidEnvironment === 'sandbox') { <p class="preview-note">Plaid Sandbox uses test accounts.</p> }
        @if (error()) { <p class="form-error" role="alert">{{ error() }}</p> }
        @if (link(); as connection) {
          @if (openedAutomatically()) {
            <p class="secondary">Finish in the Plaid tab, then check the connection here.</p>
          } @else {
            <p class="secondary">Open Plaid in a new tab, then come back here to check the connection.</p>
          }
          <div class="modal-actions">
            <a class="button" [href]="connection.url" target="_blank" rel="noopener noreferrer">{{ openedAutomatically() ? 'Reopen Plaid' : 'Open Plaid' }}</a>
            <button class="button primary" type="button" (click)="check()" [disabled]="busy()">Check connection</button>
          </div>
        } @else {
          <div class="modal-actions">
            <button class="button" type="button" (click)="closed.emit()">Cancel</button>
            <button class="button primary" type="button" (click)="begin()" [disabled]="busy() || !store.api.session()?.plaidConfigured">{{ reconnect() ? 'Reconnect with Plaid' : 'Connect with Plaid' }}</button>
          </div>
          @if (!store.api.session()?.plaidConfigured) { <p class="preview-note">Plaid credentials have not been configured.</p> }
        }
      } @else if (step() === 'launch') {
        <p class="secondary">Connect a bank through Plaid to sync balances and transactions.</p>
        <p class="preview-note">The preview uses a sample credit union.</p>
        <div class="modal-actions">
          <button class="button" type="button" (click)="closed.emit()">Cancel</button>
          <button class="button primary" type="button" (click)="step.set('review')">Preview bank connection <svg lucideIcon="arrow-right"></svg></button>
        </div>
      } @else {
        <p class="secondary">Select the accounts to import from Summit Credit Union.</p>
        @if (store.connections().length) {
          <div class="connection-options">
            @for (account of store.connections(); track account.id) {
              <label class="checkbox-row">
                <input type="checkbox" [checked]="selection().includes(account.id)" (change)="toggle(account.id, $event)">
                <span><strong>{{ account.name }}</strong><small>{{ account.kind === 'savings' ? 'Savings' : 'Checking' }} · ••{{ account.mask }}</small></span>
              </label>
            }
          </div>
          <p class="secondary">Daymark will sync balances and transactions for selected accounts.</p>
        } @else {
          <p class="preview-note">Both sample accounts are already connected.</p>
        }
        <div class="modal-actions">
          <button class="button" type="button" (click)="closed.emit()">Cancel</button>
          <button class="button primary" type="button" [disabled]="!count()" (click)="complete()">
            Add {{ count() }} {{ count() === 1 ? 'account' : 'accounts' }}
          </button>
        </div>
      }
    </daymark-modal>
  `,
})
export class ConnectionDialog {
  readonly store = inject(PreviewStore);
  readonly reconnect = input<BankStatus | null>(null);
  private readonly profile = this.store.activeId();
  readonly closed = output<void>();
  readonly added = output<void>();
  readonly step = signal<'launch' | 'review'>('launch');
  readonly selection = signal(this.store.connections().slice(0, 1).map((account) => account.id));
  readonly count = computed(() => this.selection().length);
  readonly link = signal<{ id: string; url: string } | null>(null);
  readonly error = signal('');
  readonly busy = signal(false);
  readonly openedAutomatically = signal(false);
  private readonly lifecycle = inject(DestroyRef);

  async begin(): Promise<void> {
    if (this.busy()) return;
    // Open before awaiting the Link token so browsers recognize the click as the user gesture.
    const pending = this.openPlaidTab();
    const dispose = this.lifecycle.onDestroy(() => pending?.close());
    this.busy.set(true);
    this.error.set('');
    try {
      const link = await this.store.startLink(this.profile, this.reconnect()?.id);
      if (this.lifecycle.destroyed) return;
      this.openedAutomatically.set(this.navigatePlaidTab(pending, link.url));
      this.link.set(link);
    } catch (error) {
      pending?.close();
      if (!this.lifecycle.destroyed) this.error.set(error instanceof Error ? error.message : 'Unable to start Plaid.');
    } finally {
      if (!this.lifecycle.destroyed) {
        dispose();
        this.busy.set(false);
      }
    }
  }

  private openPlaidTab(): Window | null {
    let tab: Window | null = null;
    try {
      tab = window.open('about:blank', '_blank');
      if (tab) {
        tab.opener = null;
        tab.document.title = 'Opening Plaid';
        tab.document.body.textContent = 'Opening your secure Plaid session…';
      }
      return tab;
    } catch {
      tab?.close();
      return null;
    }
  }

  private navigatePlaidTab(tab: Window | null, url: string): boolean {
    if (!tab || tab.closed) return false;
    try {
      tab.location.replace(url);
      return true;
    } catch {
      tab.close();
      return false;
    }
  }

  async check(): Promise<void> {
    const connection = this.link();
    if (!connection) return;
    this.busy.set(true);
    this.error.set('');
    try {
      const status = await this.store.completeLink(this.profile, connection.id);
      if (status === 'linked' || status === 'reconnected') this.added.emit();
      else if (status === 'closed') {
        this.link.set(null);
        this.error.set(this.reconnect() ? 'Plaid did not restore the connection. Try reconnecting again.' : 'Plaid closed before an account was connected.');
      }
      else this.error.set('Plaid is still waiting for the connection to finish.');
    } catch (error) { this.error.set(error instanceof Error ? error.message : 'Unable to check Plaid.'); }
    finally { this.busy.set(false); }
  }

  toggle(id: string, event: Event): void {
    const checked = (event.target as HTMLInputElement).checked;
    this.selection.update((all) => checked ? [...all, id] : all.filter((entry) => entry !== id));
  }

  complete(): void {
    if (!this.count() || !this.store.isOwner()) return;
    this.store.connect(this.selection());
    this.added.emit();
  }
}

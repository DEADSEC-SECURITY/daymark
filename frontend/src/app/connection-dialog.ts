import { Component, DestroyRef, OnInit, computed, inject, input, output, signal, viewChild } from '@angular/core';
import { BankProviderSetup, type AdditionalProvider } from './bank-provider-setup';
import { Icon, type IconName } from './icon';
import { IbkrSetup } from './ibkr-setup';
import { ManualAccount } from './manual-account';
import type { BankStatus } from './live-api';
import { PreviewStore } from './preview-store';
import { Modal } from './ui';
import { VehicleEditor } from './vehicle-editor';

type Provider = 'plaid' | 'ibkr' | 'manual' | 'car' | AdditionalProvider;
export type ConnectionResult = { provider: Provider; accountId?: string };

const providers: { id: Provider; name: string; description: string; icon: IconName }[] = [
  { id: 'plaid', name: 'Plaid', description: 'Banks, credit cards, and more', icon: 'accounts' },
  { id: 'teller', name: 'Teller', description: 'US banks and credit cards', icon: 'accounts' },
  { id: 'enablebank', name: 'Enable Banking', description: 'European bank accounts, including Portugal', icon: 'accounts' },
  { id: 'ibkr', name: 'Interactive Brokers', description: 'Direct brokerage balance sync', icon: 'reports' },
  { id: 'manual', name: 'Manual account', description: 'Track balances and activity yourself', icon: 'wallet' },
  { id: 'car', name: 'Car', description: 'Track vehicle value and equity', icon: 'car' },
];

@Component({
  selector: 'daymark-connection-dialog',
  imports: [Modal, Icon, IbkrSetup, ManualAccount, VehicleEditor, BankProviderSetup],
  template: `
    @if (mode() === 'car') {
      <daymark-vehicle-editor (closed)="mode.set('choose')" (saved)="added.emit({provider: 'car', accountId: $event.id})" />
    } @else if (mode() === 'manual') {
      <daymark-manual-account (closed)="mode.set('choose')" (created)="added.emit({provider: 'manual', accountId: $event})" />
    } @else {
    <daymark-modal [title]="title()" (dismissed)="dismiss()">
      @if (mode() === 'choose') {
        <p class="secondary">Choose how to add an account.</p>
        <div class="provider-options">
          @for (provider of choices; track provider.id) {
            @if (store.live || provider.id === 'plaid' || provider.id === 'ibkr') {
              <button class="provider-option" type="button" (click)="choose(provider.id)">
                <span class="provider-icon"><svg [lucideIcon]="provider.icon"></svg></span>
                <span class="provider-copy"><strong>{{ provider.name }}</strong><small>{{ provider.description }}</small></span>
                <svg lucideIcon="arrow-right"></svg>
              </button>
            }
          }
        </div>
      } @else if (mode() === 'ibkr') {
        <daymark-ibkr-setup [target]="reconnect()" (back)="goBack()" (connected)="added.emit({provider: 'ibkr'})" />
      } @else if (additionalProvider(); as provider) {
        <daymark-bank-provider-setup [provider]="provider" [target]="reconnect()" (back)="goBack()"
          (connected)="added.emit({provider})" />
      } @else if (store.live) {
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
            @if (!reconnect()) { <button class="button" type="button" (click)="goBack()" [disabled]="busy()">Back</button> }
            <a class="button" [href]="connection.url" target="_blank" rel="noopener noreferrer">{{ openedAutomatically() ? 'Reopen Plaid' : 'Open Plaid' }}</a>
            <button class="button primary" type="button" (click)="check()" [disabled]="busy()">Check connection</button>
          </div>
        } @else {
          <div class="modal-actions">
            <button class="button" type="button" (click)="goBack()">{{ reconnect() ? 'Cancel' : 'Back' }}</button>
            <button class="button primary" type="button" (click)="begin()" [disabled]="busy() || !store.api.session()?.plaidConfigured">{{ reconnect() ? 'Reconnect with Plaid' : 'Connect with Plaid' }}</button>
          </div>
          @if (!store.api.session()?.plaidConfigured) { <p class="preview-note">Plaid credentials have not been configured.</p> }
        }
      } @else if (step() === 'launch') {
        <p class="secondary">Connect a bank through Plaid to sync balances and transactions.</p>
        <p class="preview-note">The preview uses a sample credit union.</p>
        <div class="modal-actions">
          <button class="button" type="button" (click)="goBack()">{{ reconnect() ? 'Cancel' : 'Back' }}</button>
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
          <button class="button" type="button" (click)="goBack()">{{ reconnect() ? 'Cancel' : 'Back' }}</button>
          <button class="button primary" type="button" [disabled]="!count()" (click)="complete()">
            Add {{ count() }} {{ count() === 1 ? 'account' : 'accounts' }}
          </button>
        </div>
      }
    </daymark-modal>
    }
  `,
  styles: `
    .provider-options { display: grid; gap: 8px; margin: 14px 0 4px; }
    .provider-option { display: grid; grid-template-columns: 40px minmax(0,1fr) auto; align-items: center;
      gap: 12px; min-height: 65px; width: 100%; padding: 10px 14px; border: 1px solid var(--line);
      border-radius: 10px; background: var(--panel); color: var(--ink); text-align: left; font: inherit; cursor: pointer; }
    .provider-option:hover { border-color: var(--strong-line); background: #fcfcfa; }
    .provider-option:focus-visible { outline: 2px solid var(--focus); outline-offset: 2px; }
    .provider-icon { display: grid; place-items: center; width: 36px; height: 36px; border-radius: 9px; background: var(--teal-soft); color: var(--teal-dark); }
    .provider-icon svg { width: 18px; height: 18px; }
    .provider-copy strong { font-weight: 620; }
    .provider-copy { display: grid; gap: 2px; }
    .provider-copy small { color: var(--muted); }
    .provider-option > svg { width: 16px; height: 16px; color: var(--muted); }
  `,
})
export class ConnectionDialog implements OnInit {
  readonly store = inject(PreviewStore);
  readonly reconnect = input<BankStatus | null>(null);
  readonly initialProvider = input<AdditionalProvider | null>(null);
  private readonly profile = this.store.activeId();
  readonly closed = output<void>();
  readonly added = output<ConnectionResult>();
  readonly choices = providers;
  readonly mode = signal<'choose' | Provider>('choose');
  private readonly ibkrSetup = viewChild(IbkrSetup);
  private readonly bankSetup = viewChild(BankProviderSetup);
  readonly additionalProvider = computed(() => {
    const mode = this.mode();
    return mode === 'enablebank' || mode === 'teller' ? mode : null;
  });
  readonly step = signal<'launch' | 'review'>('launch');
  readonly selection = signal(this.store.connections().slice(0, 1).map((account) => account.id));
  readonly count = computed(() => this.selection().length);
  readonly link = signal<{ id: string; url: string } | null>(null);
  readonly error = signal('');
  readonly busy = signal(false);
  readonly openedAutomatically = signal(false);
  private readonly lifecycle = inject(DestroyRef);

  readonly title = computed(() => this.mode() === 'ibkr' ? 'Interactive Brokers'
    : this.mode() === 'enablebank' ? 'Enable Banking'
    : this.mode() === 'teller' ? 'Teller'
    : this.reconnect() ? 'Reconnect bank'
    : this.step() === 'review' ? 'Choose accounts to add'
    : this.mode() === 'plaid' ? 'Connect with Plaid' : 'Add account');

  ngOnInit(): void {
    const target = this.reconnect();
    const source = target?.environment;
    if (source) this.mode.set(source === 'ibkr' || source === 'enablebank' || source === 'teller' ? source : 'plaid');
    else this.mode.set(this.initialProvider() ?? 'choose');
  }

  choose(provider: Provider): void {
    this.mode.set(provider);
    if (provider === 'plaid' && this.store.live && this.store.api.session()?.plaidConfigured) void this.begin();
  }

  goBack(): void {
    if (this.reconnect()) { this.dismiss(); return; }
    if (this.busy()) return;
    this.error.set('');
    this.link.set(null);
    this.step.set('launch');
    this.mode.set('choose');
  }

  dismiss(): void {
    if (!this.ibkrSetup()?.saving() && !this.bankSetup()?.busy()) this.closed.emit();
  }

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
      if (status === 'linked' || status === 'reconnected') this.added.emit({provider: 'plaid'});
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
    this.added.emit({provider: 'plaid'});
  }
}
